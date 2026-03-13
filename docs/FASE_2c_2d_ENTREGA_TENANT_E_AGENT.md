# Fase 2c + 2d — Entrega: Isolamento por tenant e resolução de agent no webhook

## 1. RESUMO EXECUTIVO

**O que foi implementado**

- **Fase 2c — Isolamento por tenant:** As rotas protegidas passaram a usar `tenant_id` como critério principal de isolamento quando o usuário tem `user.tenant_id` definido. Usuários do mesmo tenant passam a ver e operar os mesmos dados (threads, contatos, stats); usuários de outro tenant recebem 404. Usuários sem tenant (legado) continuam com isolamento por `user_id`.
- **Fase 2d — Resolução de agent no webhook:** Criada a função `resolve_agent_from_webhook(db, to_e164=..., zapi_instance_id=...)`, que resolve o `Agent` (e seu `Tenant`) por número do negócio ou `zapi_instance_id`. O fluxo de mensagens WhatsApp (Twilio e Z-API) passou a:
  - Resolver agent/tenant no início do processamento.
  - Buscar/criar thread por `tenant_id` + `external_user_phone` e associar `tenant_id`, `agent_id` e `user_id` (owner do agent).
  - Usar blocklist/no_automation de `agent.settings` quando existirem, com fallback para as listas globais.
  - Usar `agent.welcome_message` na primeira interação do dia, com fallback para `WELCOME_MESSAGE_FIRST_DAY`.
  - Chamar `run_llm(..., instructions_override=agent.prompt_text)` quando o agente tiver `prompt_text`; caso contrário, usa o prompt global.
- **Config por agent (preparação e uso parcial):** `run_llm` passou a aceitar `instructions_override`. Blocklist e no_automation aceitam sets opcionais (uso em `agent.settings["blocklist_e164"]` e `agent.settings["no_automation_e164"]`). Contato criado/atualizado no webhook recebe `tenant_id` quando aplicável.

**O que mudou no isolamento por tenant**

- Listagens e leitura de threads, mensagens, contatos e stats passam a filtrar por `Thread.tenant_id == user.tenant_id` quando `user.tenant_id` não é nulo; caso contrário, mantêm filtro por `Thread.user_id == user.id`.
- Helpers `_get_tenant_thread_or_404` e `_get_tenant_contact_or_404` (em `main.py` e em `crm.py`/`takeover.py`) aplicam essa regra e retornam 404 para recurso inexistente ou de outro tenant.

**O que mudou no fluxo de webhook**

- **Twilio:** Envia `to_e164` (campo "To" do form normalizado) para `_process_incoming_whatsapp_message`; o agent é resolvido por `whatsapp_phone_e164`.
- **Z-API (batcher):** O callback de flush chama `_process_incoming_whatsapp_message(..., zapi_instance_id=os.getenv("ZAPI_INSTANCE_ID"))`; o agent é resolvido por `zapi_instance_id`.
- **Z-API (fromMe — humano):** Passou a usar `resolve_agent_from_webhook(db, zapi_instance_id=os.getenv("ZAPI_INSTANCE_ID"))` para buscar/criar thread por `tenant_id` e `external_user_phone` e preencher `tenant_id`/`agent_id`/`user_id`.
- **Meta:** Continua com o fluxo próprio (owner + thread por `user_id`); não chama `_process_incoming_whatsapp_message` nesta etapa. Pode ser refatorado em fase seguinte para usar `_process_incoming` com `to_e164` de `metadata.display_phone_number`.

**O que mudou no uso de agent**

- Thread criada ou encontrada no webhook passa a ter `tenant_id` e `agent_id` definidos; o owner é o `agent.owner` ou fallback por env.
- Blocklist e no_automation podem vir de `agent.settings`; welcome message e prompt da LLM vêm de `agent.welcome_message` e `agent.prompt_text` quando preenchidos.
- Na rota `POST /threads/{thread_id}/messages`, quando a thread tem `agent_id`, o prompt do agente é usado na chamada a `run_llm`.

---

## 2. ARQUIVOS ALTERADOS

| Arquivo | Alterações |
|--------|------------|
| `api/app/main.py` | `_get_tenant_thread_or_404`; list_threads/get_thread/update_thread/delete_thread/get_messages/send_message/stream_thread/ws_thread usam escopo por tenant; create_thread define `tenant_id` e opcionalmente `agent_id`; `_stats_thread_scope` e stats filtrados por tenant/user; `resolve_agent_from_webhook`; `_process_incoming_whatsapp_message` com `to_e164`/`zapi_instance_id`, blocklist/no_automation/welcome/run_llm por agent; Twilio passa `to_e164`; Z-API batcher passa `zapi_instance_id`; Z-API fromMe usa agent/tenant; `is_blocked_number` e `is_no_automation_number` com overrides opcionais; send_message usa `instructions_override` do agent da thread. |
| `api/app/routers/crm.py` | `_get_tenant_thread_or_404`, `_get_tenant_contact_or_404`; `_get_or_create_contact(thread_id, user, db)`; list_contacts e todos os endpoints de contact/tag/note/reminder usam escopo por tenant. |
| `api/app/routers/takeover.py` | `_get_tenant_thread_or_404`; set_takeover e human_reply validam por tenant/user. |
| `api/app/services/llm_service.py` | `run_llm(..., instructions_override=None)`; system prompt usa `instructions_override` quando fornecido, senão `AGENT_INSTRUCTIONS`. |

---

## 3. ISOLAMENTO POR TENANT

**Rotas que passaram a usar tenant_id (quando `user.tenant_id` está definido)**

- **Threads:** `GET /threads`, `GET /threads/{id}`, `PATCH /threads/{id}`, `DELETE /threads/{id}`, `GET /threads/{id}/messages`, `POST /threads/{id}/messages`, `GET /threads/{id}/stream`, WebSocket `ws/threads/{id}`.
- **CRM:** `GET /contacts`, `GET /contacts/thread/{thread_id}`, `GET /contacts/{id}`, `POST /contacts`, `PATCH /contacts/{id}`, tags, notes, reminders.
- **Takeover:** `POST /threads/{id}/takeover`, `POST /threads/{id}/human-reply`.
- **Stats:** `GET /stats` (threads, mensagens, last_activity, messages_by_day, msgs_all, lead_levels, rows_hour, threads_by_day, origins, threads_with_response).

**Lógica de ownership/escopo**

- Se `user.tenant_id` não é nulo: exige `resource.tenant_id == user.tenant_id` (para thread/contact via thread). Assim, todos os usuários do mesmo tenant compartilham as mesmas threads/contatos.
- Se `user.tenant_id` é nulo: mantém `resource.user_id == user.id` (comportamento legado).

**Uso de user_id mantido**

- `user_id` continua sendo preenchido em threads e contatos (owner/creator). O controle de acesso é feito por `tenant_id` quando existir; caso contrário, por `user_id`. Assim, não se abre acesso indevido entre tenants.

---

## 4. RESOLUÇÃO DE AGENT

**Como o agent é resolvido**

- **Twilio:** `to_e164` = normalização do campo "To" do form (número do negócio que recebeu). Busca `Agent` por `whatsapp_phone_e164` (comparação normalizada). Se não achar, usa tenant default e primeiro agent desse tenant.
- **Z-API (batcher e fromMe):** `zapi_instance_id` = `os.getenv("ZAPI_INSTANCE_ID")`. Busca `Agent` por `zapi_instance_id`. Fallback: tenant default e primeiro agent.
- **Meta:** Ainda não usa `resolve_agent_from_webhook`; continua com owner por env e thread por `user_id`. Em fase futura pode passar `to_e164` de `value.metadata.display_phone_number` e chamar `_process_incoming_whatsapp_message`.

**Campos do payload usados**

- Twilio: `From` (cliente), `To` (negócio → `to_e164`).
- Z-API: instance identificada via env `ZAPI_INSTANCE_ID` (batcher e fromMe não recebem instance no payload no fluxo atual).

**Fallback quando não for possível resolver**

- Se nenhum agent for encontrado por `zapi_instance_id` nem por `to_e164`, usa o tenant com `slug == "default"` e o primeiro agent desse tenant (criado no seed da Fase 2a). Se não existir tenant/agent default, `resolve_agent_from_webhook` levanta `RuntimeError`; no bloco Z-API fromMe há tratamento que cai no fluxo legado (owner por env, thread por `user_id`).

---

## 5. THREAD + CONTEXTO

**Como a thread passa a receber tenant_id e agent_id**

- No webhook, após resolver `(agent, tenant)` e owner, a thread é buscada por `(Thread.tenant_id == tenant.id, Thread.external_user_phone == from_e164)` (com normalização). Se não existir, é criada com `user_id=owner.id`, `tenant_id=tenant.id`, `agent_id=agent.id`, `title`, `external_user_phone`, `meta`. Se existir thread em outro tenant com o mesmo número (busca “global”), ela é atualizada com `tenant_id`, `agent_id` e `user_id` e reutilizada.

**Busca/criação da thread**

- Primeiro: por `tenant_id` + `external_user_phone` normalizado.
- Depois: dentro do mesmo tenant, por `external_user_phone` normalizado em todas as threads do tenant.
- Por último: em qualquer tenant, por número normalizado; em caso de match, atualiza essa thread com o tenant/agent/owner atuais.

**Relação com owner_user_id**

- O owner da conversa é `agent.owner` (User). Se o agent não tiver owner, usa o usuário de fallback (env `INBOX_OWNER_EMAIL` ou primeiro usuário). A thread fica com `user_id = owner.id` para compatibilidade com listagens e serialização.

---

## 6. CONFIG POR AGENT

**O que já passou a usar Agent**

- **Prompt:** `run_llm(..., instructions_override=agent.prompt_text)` no webhook e, na API, `instructions_override` do agent da thread quando `thread.agent_id` está definido.
- **Welcome:** Primeira interação do dia usa `agent.welcome_message` se existir; senão `WELCOME_MESSAGE_FIRST_DAY`.
- **Blocklist:** Se `agent.settings["blocklist_e164"]` existir (lista ou string comma-separated), é normalizada para um set e passada como `blocklist_override` para `is_blocked_number(from_e164, blocklist_override=...)`.
- **No-automation:** Se `agent.settings["no_automation_e164"]` existir, é usada como `no_automation_override` em `is_no_automation_number(from_e164, no_automation_override=...)`.
- **Contact:** Criação/atualização de contato no webhook preenche `contact.tenant_id = tenant.id` quando o modelo tiver o campo.

**O que ainda está em fallback global**

- Blocklist e no_automation quando o agent não define em `settings`; prompt quando `agent.prompt_text` está vazio; welcome quando `agent.welcome_message` está vazio. Catálogo e regras de casamento continuam com a lógica global (catálogo pode ser migrado para `agent.settings["catalog_config"]` em fase futura).

**run_llm**

- Assinatura: `run_llm(message, thread_history=..., takeover=False, instructions_override=None)`.
- Se `instructions_override` for não vazio, é usado como system prompt; caso contrário, usa `AGENT_INSTRUCTIONS` (env/arquivo).

---

## 7. COMPATIBILIDADE

- **Tenant default + agent default:** O seed da Fase 2a cria tenant "default" e um agent para esse tenant. Com um único cliente (ex.: Thatamimos), tudo continua associado a esse tenant/agent; o comportamento permanece o mesmo.
- **Usuário com tenant_id:** Vê apenas dados do seu tenant; múltiplos usuários do mesmo tenant veem as mesmas threads/contatos.
- **Usuário sem tenant_id:** Continua com isolamento por `user_id` (compatível com contas antigas sem tenant).
- **Webhooks:** Twilio e Z-API passam a resolver agent; na configuração atual (um número/uma instance), o agent default é sempre resolvido e as threads ganham `tenant_id`/`agent_id`. Nada quebra para o cenário single-tenant atual.
- **Meta:** Inalterado nesta etapa; pode ser migrado para `_process_incoming` em fase seguinte.

---

## 8. LIMITES DESTA ETAPA

**Ainda não implementado (próximas fases)**

- Meta webhook não chama `_process_incoming_whatsapp_message`; não usa resolução por `to_e164` (ex.: `metadata.display_phone_number`).
- Catálogo não lê de `agent.settings["catalog_config"]`; continua com mapeamento fixo no código.
- Branding dinâmico, login central, subdomínios, feature flags, tenant_features, tenant_actions.
- Frontend não foi alterado (exceto se necessário por compatibilidade de tipos).
- Regras de casamento e outros fluxos específicos continuam globais.

---

## 9. PRÓXIMO PASSO RECOMENDADO

- **Refatorar Meta webhook** para usar `_process_incoming_whatsapp_message` com `to_e164` de `value.metadata.display_phone_number` (e tratar mídia no formato Meta se necessário).
- **Migrar catálogo** para `agent.settings["catalog_config"]` com fallback para o mapeamento atual.
- **Fase 3:** Login central, redirect por tenant, branding dinâmico, feature flags e customizações por tenant (módulos, ações, etc.).
