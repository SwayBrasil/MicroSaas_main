# Checagem final — Prontidão para produção: Human Takeover + Auto-Resume (Z-API)

**Data:** 2025-03-10  
**Escopo:** Deploy, migração, validação manual, rollback e observabilidade.

---

## A. Status de prontidão para produção

**Pronto.**

- Models, migração no startup, envs em `.env.example`, logs e compatibilidade com PostgreSQL estão corretos.
- Colunas novas são criadas pela migração idempotente no startup; ambiente existente não depende de ajustes manuais.
- Nenhum problema real de produção que exija alteração de código foi encontrado.

---

## B. Problemas reais encontrados

**Nenhum** que impeça o deploy.

- **Env não numérica:** Se `HUMAN_TAKEOVER_LOCK_MINUTES` ou `HUMAN_AUTO_RESUME_USER_WAIT_MINUTES` forem não numéricas (ex.: string vazia ou texto), `int(...)` no carregamento do módulo pode gerar exceção e o app não sobe. Mitigação: validar no checklist que as variáveis estão numéricas ou omitidas (usa default). Não justifica mudar código por padrão; é erro de configuração.

---

## C. Checklist de deploy

### Antes do deploy

- [ ] **Backup do banco** (recomendado): snapshot ou dump do PostgreSQL antes do deploy.
- [ ] **Envs:** Conferir em produção (ou deixar usar default):
  - `HUMAN_TAKEOVER_LOCK_MINUTES` — número ou omitido (default 45).
  - `HUMAN_AUTO_RESUME_USER_WAIT_MINUTES` — número ou omitido (default 15).
- [ ] **Banco:** Confirmar que é **PostgreSQL** (migração usa `ADD COLUMN IF NOT EXISTS` e `TIMESTAMP WITH TIME ZONE`; SQLite em produção não é suportado por essa migração).
- [ ] **Testes:** Rodar `cd api && pytest tests/test_takeover_auto_resume.py tests/test_zapi_batcher.py -v` (e demais testes do projeto, se houver).

### Durante o deploy

- [ ] Subir a aplicação (build/imagem atualizado com o código da feature).
- [ ] **Startup:** Verificar nos logs que não houve exceção no `@app.on_event("startup")` (incluindo `seed_user_and_migrate` e `_fix_threads_takeover_columns`).
- [ ] **Migração:** Se possível, confirmar no banco que as colunas existem:  
  `SELECT column_name FROM information_schema.columns WHERE table_name = 'threads' AND column_name IN ('human_takeover_until', 'last_human_message_at', 'last_user_message_at');`  
  Deve retornar as três linhas.

### Depois do deploy

- [ ] Executar o **plano de validação manual** (seção D).
- [ ] Monitorar logs nas primeiras interações (takeover, bloqueio, auto-resume) para confirmar mensagens esperadas.

---

## D. Plano de validação manual pós-deploy

Cenários a testar no ambiente real (WhatsApp/Z-API e, se aplicável, painel/API).

| # | Cenário | O que fazer | Logs esperados | Banco esperado | WhatsApp esperado |
|---|--------|-------------|----------------|----------------|-------------------|
| 1 | Mensagem normal do cliente | Cliente envia uma mensagem de texto. | `[WEBHOOK-ZAPI] Evento enfileirado`, depois `[ZAPI][BATCH] Flush`, `[LLM] start/done`, `[SEND] done`. | Thread com `last_user_message_at` preenchido; sem `human_takeover` ou com takeover inativo. | Resposta da IA. |
| 2 | Humano responde pelo celular | Dono do WhatsApp responde manualmente pelo celular para o mesmo número. | `[WEBHOOK-ZAPI] from_me=... fromApi=...`, `Takeover acionado por humano — thread=... phone=... human_takeover_until=...`. | Thread: `human_takeover=true`, `last_human_message_at` e `human_takeover_until` preenchidos. | Mensagem do humano entregue; nada da IA nesse evento. |
| 3 | IA para de responder | Após o passo 2, cliente manda outra mensagem. | `[WEBHOOK-ZAPI] Evento enfileirado`, depois `Takeover ativo — bloqueando resposta — thread=... phone=...`. | Thread continua com `human_takeover=true`. | Cliente **não** recebe resposta automática da IA. |
| 4 | Usuário fala antes do prazo | Dentro do lock (ex.: antes de 45 min), cliente manda mensagem de novo. | Igual ao 3: `Takeover ativo — bloqueando resposta`. | `human_takeover` e `human_takeover_until` inalterados. | Sem resposta da IA. |
| 5 | IA volta após expiração do lock | Após `HUMAN_TAKEOVER_LOCK_MINUTES` (ex.: 45 min), cliente manda mensagem. | `Auto-resume por expiração do lock — thread=... phone=...`, depois `[LLM] start/done`, `[SEND] done`. | Thread: `human_takeover=false`, `human_takeover_until=null`. | Resposta da IA. |
| 6 | IA volta por “usuário esperando” | Humano assumiu; cliente falou de novo e ficou sem resposta humana por ≥ `HUMAN_AUTO_RESUME_USER_WAIT_MINUTES` (ex.: 15 min). Cliente manda outra mensagem. | `Auto-resume por usuário esperando — thread=... phone=...`, depois `[LLM] start/done`, `[SEND] done`. | Thread: `human_takeover=false`, `human_takeover_until=null`. | Resposta da IA. |
| 7 | Takeover via API | POST `/threads/{id}/takeover` com `{"active": true}` (token válido). | Nenhum log específico no webhook; endpoint retorna `{"ok": true, "human_takeover": true}`. | Thread: `human_takeover=true`, `human_takeover_until` preenchido. | Comportamento igual ao 3/4 até expirar ou auto-resume. |
| 8 | Router human-reply | POST `/threads/{id}/human-reply` com `{"content": "..."}` (token válido). | Resposta enviada; batcher cancelado para aquele número. | Thread: `human_takeover=true`, `last_human_message_at` e `human_takeover_until` atualizados. | Cliente recebe a mensagem do atendente. |
| 9 | Restart com takeover ativo | Com uma thread em takeover (passo 2), reiniciar a aplicação. | Startup normal; migração sem erro. | Thread continua com `human_takeover=true` e timestamps; estado vem do banco. | Próxima mensagem do cliente ainda bloqueada até expiração/auto-resume. |
| 10 | Webhook duplicado | Reenviar o mesmo payload do webhook (mesmo messageId) para o mesmo evento. | `[ZAPI][DUP] Ignorado fingerprint=...` ou equivalente no fluxo fromMe. | Sem nova mensagem duplicada; estado da thread inalterado. | Sem efeito duplicado no WhatsApp. |

---

## E. Plano de rollback

### Rollback só de código (recomendado primeiro)

- Fazer deploy da versão anterior da aplicação (sem a feature de takeover/auto-resume).
- **Banco:** Não é obrigatório reverter. As colunas `human_takeover_until`, `last_human_message_at`, `last_user_message_at` podem permanecer; o código antigo simplesmente não as usa e não as altera.
- **Comportamento:** O código antigo continua usando apenas `human_takeover` (boolean). Threads que já estiverem com `human_takeover=true` continuarão bloqueando a IA; as novas colunas ficam órfãs até um eventual re-deploy da feature.

### Rollback de banco (só se realmente necessário)

- Não é necessário remover as colunas para voltar a rodar código antigo.
- Se por política for obrigatório remover:
  - Fazer backup antes.
  - `ALTER TABLE threads DROP COLUMN IF EXISTS human_takeover_until;` (e idem para `last_human_message_at`, `last_user_message_at`).
- Risco: se depois você re-deployar a feature, a migração recria as colunas; threads perdem apenas os valores que estavam nessas colunas (lock e últimos timestamps).

### Desativar a feature temporariamente sem rollback de código

- **Não há** flag de configuração (env) para “desligar” só o takeover/auto-resume. Opções:
  1. **Rollback de código** para a versão anterior (acima).
  2. **Ajuste mínimo no código:** ler uma env (ex.: `HUMAN_TAKEOVER_ENABLED=false`) no início do branch fromMe do webhook e no bloco de auto-resume do processador e, se false, não setar takeover / não aplicar auto-resume. Isso seria a única alteração mínima para “kill switch”; não foi implementado e não é obrigatório para o primeiro deploy.

### Mitigar risco sem apagar dados

- Manter backup do banco antes do deploy.
- Manter possibilidade de rollback de código em um clique (imagem/versão anterior).
- As colunas novas não quebram leitura/escrita do código antigo; o pior caso é deixar de usar a feature e seguir com `human_takeover` apenas.

---

## F. Riscos residuais

1. **Env não numérica:** Valores não numéricos em `HUMAN_TAKEOVER_LOCK_MINUTES` ou `HUMAN_AUTO_RESUME_USER_WAIT_MINUTES` fazem o app falhar ao carregar. Mitigação: checklist e documentação (usar número ou omitir).
2. **Migração só PostgreSQL:** Em ambiente com SQLite (ex.: algum dev), o startup pode falhar na migração (sintaxe PG). Produção com PostgreSQL não é afetada.
3. **Datetime naive/aware:** Em drivers ou ambientes atípicos, comparação de timestamps pode ser incorreta. Com PostgreSQL e TIMESTAMPTZ o risco é baixo.
4. **Batcher/dedup em memória:** Com múltiplas instâncias, cancelamento do batcher e dedup são por processo; estado de takeover está no banco e é compartilhado. Comportamento esperado e já documentado.
5. **Restart durante processamento:** Se a app cair depois do flush e antes de responder, a mensagem do usuário já foi persistida e o batcher já foi consumido; após restart, não há retry automático para aquele evento. Comportamento atual do sistema, não introduzido por esta feature.

---

## Observabilidade mínima

Os logs atuais são **suficientes** para produção:

- **Takeover acionado:** `[WEBHOOK-ZAPI] Takeover acionado por humano — thread=%s phone=%s human_takeover_until=%s`
- **Takeover bloqueando:** `[WEBHOOK-%s] Takeover ativo — bloqueando resposta — thread=%s phone=%s`
- **Auto-resume por expiração:** `[WEBHOOK-%s] Auto-resume por expiração do lock — thread=%s phone=%s`
- **Auto-resume por usuário esperando:** `[WEBHOOK-%s] Auto-resume por usuário esperando — thread=%s phone=%s`

Em todos os casos aparecem **thread** e **phone**, permitindo rastrear conversa e número. Não é necessário adicionar mais logs para o primeiro deploy; se depois surgir necessidade (ex.: métricas ou dashboard), pode-se acrescentar apenas o mínimo (ex.: um log estruturado ou contador por evento).

---

*Documento de prontidão para produção. Nenhuma alteração de código foi feita.*
