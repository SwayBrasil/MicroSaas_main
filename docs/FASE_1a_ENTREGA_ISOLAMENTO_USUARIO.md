# Fase 1a — Entrega: Isolamento por usuário

## 1. RESUMO EXECUTIVO

**O que foi alterado**
- Todas as listagens e acessos a threads, mensagens, contatos e takeover passaram a validar que o recurso pertence ao usuário logado (`user_id`).
- Foram adicionados um helper em `main.py` (`_get_owned_thread_or_404`) e dois em `crm.py` (`_get_owned_thread_or_404`, `_get_owned_contact_or_404`) para centralizar a validação e evitar repetição.
- Listagens passaram a ser filtradas por `Thread.user_id == user.id` (threads) e por thread do usuário (contacts via join).

**Problema resolvido**
- Antes, `GET /threads` e `GET /contacts` retornavam todos os registros do banco, e endpoints que recebiam `thread_id` ou `contact_id` não verificavam se o recurso era do usuário autenticado. Um usuário A podia ver ou alterar threads/contatos do usuário B conhecendo apenas os IDs.

**Risco mitigado**
- Vazamento de dados entre usuários (IDOR). Agora, recurso inexistente ou de outro usuário resulta em 404, sem revelar existência do recurso.

---

## 2. ARQUIVOS ALTERADOS

| Arquivo | Alterações |
|---------|------------|
| `api/app/main.py` | Helper `_get_owned_thread_or_404`; filtro em `list_threads`; ownership em `get_thread`, `update_thread_endpoint`, `delete_thread`, `get_messages`, `send_message`, `stream_thread`, `ws_thread`. |
| `api/app/routers/crm.py` | Helpers `_get_owned_thread_or_404` e `_get_owned_contact_or_404`; filtro em `list_contacts`; ownership em `get_contact_by_thread` (via helper em `_get_or_create_contact`), `get_contact`, `create_contact`, `update_contact`, `add_tag`, `remove_tag`, `add_note`, `delete_note`, `create_reminder`, `update_reminder`, `list_reminders`. |
| `api/app/routers/takeover.py` | Verificação de ownership em `set_takeover` e `human_reply`. |

---

## 3. MUDANÇAS POR ARQUIVO

### 3.1 `api/app/main.py`

**Funções modificadas**

| Função | Motivo | Validação adicionada |
|--------|--------|----------------------|
| **Nova:** `_get_owned_thread_or_404(db, thread_id, user_id)` | Evitar repetição e padronizar: recurso não encontrado ou de outro usuário → 404. | Busca thread por id; se não existir ou `t.user_id != user_id`, levanta `HTTPException(404, "Thread not found")`. |
| `list_threads` | Impedir que um usuário veja threads de outros. | Query com `.filter(Thread.user_id == user.id)`. |
| `get_thread` | Impedir acesso a thread de outro usuário. | Filtro na query: `.filter(Thread.id == thread_id, Thread.user_id == user.id)`; se não achar, 404. |
| `update_thread_endpoint` | Impedir alteração de thread de outro usuário. | Mesmo filtro na query; 404 se não achar. |
| `delete_thread` | Impedir exclusão de thread de outro usuário. | Usa `_get_owned_thread_or_404(db, thread_id, user.id)` antes de deletar. |
| `get_messages` | Impedir leitura de mensagens de thread de outro usuário. | Chama `_get_owned_thread_or_404(db, thread_id, user.id)` antes de listar mensagens. |
| `send_message` | Impedir envio em thread de outro usuário. | Usa `_get_owned_thread_or_404(db, thread_id, user.id)` e mantém `t` para o resto do fluxo. |
| `stream_thread` | Impedir SSE em thread de outro usuário. | Após obter `t`, verifica `if not t or t.user_id != user.id` → 404. |
| `ws_thread` | Impedir WebSocket em thread de outro usuário. | Após obter `t`, verifica `if not t or t.user_id != user.id` → close com reason "Thread not found". |

**Pontos principais da validação**
- Thread: ownership sempre por `Thread.user_id == user.id`. Resposta de “não autorizado” é 404 com mensagem “Thread not found” para não indicar que o recurso existe.

---

### 3.2 `api/app/routers/crm.py`

**Funções modificadas**

| Função | Motivo | Validação adicionada |
|--------|--------|----------------------|
| **Novas:** `_get_owned_thread_or_404(db, thread_id, user_id)`, `_get_owned_contact_or_404(db, contact_id, user_id)` | Padronizar ownership: contato “pertence” ao usuário quando a thread do contato pertence ao usuário. | Thread: mesmo critério de main. Contact: carrega contact, depois thread; se thread não existir ou `thread.user_id != user_id` → 404 "Contact not found". |
| `_get_or_create_contact` | Garantir que só se obtém/cria contato para thread do usuário. | Primeira linha chama `_get_owned_thread_or_404(db, thread_id, user_id)`; criação de contato só ocorre para thread já validada. |
| `list_contacts` | Listar apenas contatos cuja thread é do usuário. | `db.query(Contact).join(Thread, Contact.thread_id == Thread.id).filter(Thread.user_id == user.id).order_by(...)`. |
| `get_contact` | Impedir acesso a contato de outro usuário. | Usa `_get_owned_contact_or_404(db, contact_id, user.id)`. |
| `create_contact` | Impedir criar contato em thread de outro usuário. | Substitui `db.get(Thread, ...)` por `_get_owned_thread_or_404(db, payload.thread_id, user.id)`. |
| `update_contact` | Impedir alterar contato de outro usuário. | Usa `_get_owned_contact_or_404(db, contact_id, user.id)`. |
| `add_tag` | Impedir adicionar tag em contato de outro usuário. | Usa `_get_owned_contact_or_404(db, contact_id, user.id)`. |
| `remove_tag` | Impedir remover tag de contato de outro usuário. | Usa `_get_owned_contact_or_404(db, contact_id, user.id)`. |
| `add_note` | Impedir adicionar nota em contato de outro usuário. | Usa `_get_owned_contact_or_404(db, contact_id, user.id)`. |
| `delete_note` | Impedir remover nota de contato de outro usuário. | Usa `_get_owned_contact_or_404(db, contact_id, user.id)`. |
| `create_reminder` | Impedir criar lembrete em contato de outro usuário. | Usa `_get_owned_contact_or_404(db, contact_id, user.id)`. |
| `update_reminder` | Impedir alterar lembrete de contato de outro usuário. | Usa `_get_owned_contact_or_404(db, contact_id, user.id)`. |
| `list_reminders` | Impedir listar lembretes de contato de outro usuário. | Usa `_get_owned_contact_or_404(db, contact_id, user.id)`. |

**Pontos principais da validação**
- Ownership de contato é definido pela thread: `Contact.thread_id` → `Thread.user_id`. Não se usa apenas `Contact.user_id` para não depender de consistência entre contact e thread; assim a fonte da verdade é a thread.

---

### 3.3 `api/app/routers/takeover.py`

**Funções modificadas**

| Função | Motivo | Validação adicionada |
|--------|--------|----------------------|
| `set_takeover` | Impedir ativar/desativar takeover em thread de outro usuário. | Após `t = db.get(Thread, thread_id)`: `if not t or t.user_id != user.id: raise HTTPException(404, "Thread not found")`. |
| `human_reply` | Impedir enviar resposta humana em thread de outro usuário. | Mesma verificação após obter a thread. |

**Pontos principais da validação**
- Mesmo critério de main: 404 com “Thread not found” quando a thread não existe ou não pertence ao usuário.

---

## 4. DETALHAMENTO DAS PROTEÇÕES

### Threads
- **Listagem:** apenas threads com `Thread.user_id == user.id`.
- **Leitura (get_thread):** query já filtra por `Thread.id` e `Thread.user_id`; sem resultado → 404.
- **Atualização (update_thread_endpoint):** mesma query; sem resultado → 404.
- **Exclusão (delete_thread):** `_get_owned_thread_or_404`; em caso de não pertencer → 404 antes de qualquer deleção.
- **Stream (SSE) e WebSocket:** após carregar a thread, verificação `t.user_id != user.id` → 404 ou close.

### Messages
- **Listagem (get_messages):** exige thread owned; `_get_owned_thread_or_404(db, thread_id, user.id)` antes de consultar mensagens.
- **Envio (send_message):** exige thread owned; usa `_get_owned_thread_or_404` e mantém o mesmo comportamento para o dono da thread.

### Contacts / CRM
- **Listagem:** contatos cuja thread pertence ao usuário (`Contact` join `Thread`, `Thread.user_id == user.id`).
- **Leitura por thread (get_contact_by_thread):** `_get_or_create_contact` chama `_get_owned_thread_or_404`; thread de outro usuário → 404.
- **Leitura por id (get_contact):** `_get_owned_contact_or_404` (valida via thread).
- **Criação:** thread obrigatoriamente owned via `_get_owned_thread_or_404`.
- **Atualização, tags, notas, lembretes:** todos usam `_get_owned_contact_or_404` antes de operar no contato.

### Takeover
- **set_takeover e human_reply:** ambas checam `t.user_id != user.id` após obter a thread; em caso negativo → 404.

---

## 5. PONTOS EXTRA ENCONTRADOS

Além dos endpoints citados no escopo, foram tratados:

| Endpoint | Arquivo | Correção |
|----------|---------|----------|
| `GET /threads/{thread_id}/stream` | main.py | Verificação `t.user_id != user.id` após obter a thread; 404 se não pertencer ao usuário. |
| `WebSocket /ws/threads/{thread_id}` | main.py | Mesma verificação; em caso de não pertencer, `websocket.close(code=1008, reason="Thread not found")`. |

Nenhum outro endpoint que receba `thread_id` ou `contact_id` do cliente e opere em recurso isolado por usuário foi encontrado sem essa proteção. Rotas de debug (ex.: `/debug/fix-threads-meta`) não foram alteradas por não receberem id de recurso do usuário e por serem de manutenção.

---

## 6. POSSÍVEIS IMPACTOS

- **Comportamento para o dono do recurso:** inalterado; as mesmas operações continuam permitidas para o usuário que já era dono da thread/contato.
- **Comportamento para outro usuário:** antes podia ver/alterar com o ID alheio; agora recebe 404. Frontend que dependesse de “ver todas as threads” de qualquer usuário passaria a ver só as do usuário logado (comportamento esperado).
- **Performance:** listagens de threads e contacts passam a usar filtro por `user_id`/join; com índices em `Thread.user_id` e `Contact.thread_id` (já existentes), o impacto é mínimo.
- **Contratos de API:** inalterados; não foi adicionado parâmetro novo nem mudado formato de resposta; apenas o conjunto de dados retornados (listagens) e o resultado de acessos a IDs alheios (404).

---

## 7. PRÓXIMO PASSO RECOMENDADO

**Fase 2a (modelagem de banco para multi-tenant):** introduzir modelos `Tenant` e `Agent`, colunas `tenant_id` em `User` e `Thread` (e opcionalmente em `Contact`), e migração que cria tenant/agent default e preenche `tenant_id`/`agent_id` nos registros existentes. Em seguida, trocar progressivamente as validações de ownership de `user_id` para `tenant_id` (e, onde fizer sentido, escopo por `agent_id`), mantendo o mesmo padrão: helper “owned or 404” e listagens filtradas por tenant. Não implementar ainda login central, branding ou feature flags; apenas preparar o esquema de dados e a lógica de isolamento por tenant.
