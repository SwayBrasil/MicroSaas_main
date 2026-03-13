# Fase 2a + 2b — Entrega: Base multi-tenant e auth com tenant

## 1. RESUMO EXECUTIVO

**O que foi implementado**
- Modelos **Tenant** e **Agent** no banco; colunas **tenant_id** em User e Thread, **agent_id** em Thread, **tenant_id** em Contact.
- Migração idempotente (`_fix_tenant_agent_columns`) que adiciona essas colunas em bases já existentes.
- Seed idempotente (`_ensure_default_tenant_and_agent`) que cria tenant default, agent default, associa o usuário principal (Admin / INBOX_OWNER_EMAIL) ao tenant, e preenche **tenant_id** e **agent_id** em threads e **tenant_id** em contacts.
- **JWT** passou a incluir `tenant_id` quando o usuário tiver tenant.
- **Login** retorna `tenant_id`, `tenant_slug`, `tenant_name` e `redirect_url` (opcional, hoje `None`).
- Dependency **get_current_tenant** em `auth.py` para obter o tenant do usuário logado (ou `None`).
- **GET /me** passou a retornar `tenant_id` e `tenant` (objeto com id, slug, name) quando o usuário tiver tenant.

**Base multi-tenant criada**
- Tabelas **tenants** e **agents** criadas por `Base.metadata.create_all`.
- Relacionamentos: Tenant → users, agents, threads; User → tenant; Agent → tenant, owner (User), threads; Thread → tenant, agent; Contact com tenant_id (redundante, útil para queries por tenant).

**Preparado para as próximas fases**
- Filtros podem passar a usar `tenant_id` em vez de (ou além de) `user_id`.
- Webhooks podem resolver agent por número/instância e usar `agent.tenant_id`.
- Login já expõe tenant para o frontend usar em redirect/branding quando for implementado.
- **get_current_tenant** já pode ser usado em rotas que precisem do tenant.

---

## 2. ARQUIVOS ALTERADOS

| Arquivo | Alterações |
|---------|------------|
| `api/app/models.py` | Novos modelos Tenant e Agent; User.tenant_id e relação tenant; Thread.tenant_id, agent_id e relações tenant/agent; modelo Agent; Contact.tenant_id. |
| `api/app/auth.py` | create_token(user_id, tenant_id=None); import de Tenant; get_current_tenant(user, db). |
| `api/app/schemas.py` | TenantOut; LoginResponse com tenant_id, tenant_slug, tenant_name, redirect_url (opcionais). |
| `api/app/main.py` | Imports de Tenant, Agent, TenantOut; _fix_tenant_agent_columns; _ensure_default_tenant_and_agent; chamadas no startup; login retorna tenant e chama create_token(u.id, tenant_id); MeOut com tenant_id e tenant; /me carrega tenant e retorna no payload. |

---

## 3. MODELOS E CAMPOS NOVOS

### Modelos novos

**Tenant**
- `id`, `slug` (unique), `name`, `status` (default "active"), `settings` (JSON), `created_at`, `updated_at`.
- Relacionamentos: `users`, `agents`, `threads`.

**Agent**
- `id`, `tenant_id` (FK), `name`, `slug`, `whatsapp_provider`, `whatsapp_phone_e164`, `zapi_instance_id`, `owner_user_id` (FK User), `prompt_source`, `prompt_text`, `welcome_message`, `settings` (JSON), `created_at`, `updated_at`.
- Relacionamentos: `tenant`, `owner` (User), `threads`.

### Campos novos em modelos existentes

- **User:** `tenant_id` (FK tenants, nullable, index).
- **Thread:** `tenant_id` (FK tenants, nullable, index), `agent_id` (FK agents, nullable, index).
- **Contact:** `tenant_id` (FK tenants, nullable, index).

### Relacionamentos novos

- **Tenant:** `users`, `agents`, `threads`.
- **User:** `tenant` (back_populates Tenant.users).
- **Agent:** `tenant`, `owner` (User), `threads`.
- **Thread:** `tenant`, `agent`.

---

## 4. MIGRAÇÃO / STARTUP

### Como tabelas e colunas são criadas

- **Tabelas novas (tenants, agents):** criadas por `Base.metadata.create_all(bind=engine)` ao subir a aplicação (modelos já estão em `models.py`).
- **Colunas novas em tabelas existentes:** por `_fix_tenant_agent_columns(db)`, que executa:
  - `ALTER TABLE users ADD COLUMN IF NOT EXISTS tenant_id INTEGER REFERENCES tenants(id);`
  - `ALTER TABLE threads ADD COLUMN IF NOT EXISTS tenant_id INTEGER REFERENCES tenants(id);`
  - `ALTER TABLE threads ADD COLUMN IF NOT EXISTS agent_id INTEGER REFERENCES agents(id);`
  - `ALTER TABLE contacts ADD COLUMN IF NOT EXISTS tenant_id INTEGER REFERENCES tenants(id);`
  - Idempotente: pode rodar várias vezes (IF NOT EXISTS).

### Como o tenant default é criado

- Em `_ensure_default_tenant_and_agent(db)`:
  - Busca tenant com `slug == "default"`.
  - Se não existir, cria `Tenant(slug="default", name="Default", status="active")`, commit e refresh.

### Como o agent default é criado

- Após garantir tenant default e usuário principal (Admin ou INBOX_OWNER_EMAIL):
  - Busca agent com `tenant_id == default_tenant.id`.
  - Se não existir, cria `Agent(tenant_id=..., name="Default Agent", slug="default", owner_user_id=owner_user.id, whatsapp_phone_e164=...)` (número vindo de env TWILIO_WHATSAPP_FROM ou ZAPI_INSTANCE_ID), commit e refresh.

### Como os dados antigos foram migrados

- **Usuário principal:** ao rodar o seed, `owner_user.tenant_id = default_tenant.id` (apenas se ainda for `None`).
- **Threads:** `Thread.tenant_id` e `Thread.agent_id` preenchidos com default tenant e default agent para todas as threads onde `tenant_id` era `None` (update em massa).
- **Contacts:** para cada contact com `tenant_id` NULL, obtém a thread; se a thread tiver `tenant_id`, preenche `contact.tenant_id = thread.tenant_id` e dá commit.

Ordem no startup: migrações existentes → `_fix_tenant_agent_columns` → seed do Admin → migração dev@local.com → `_ensure_default_tenant_and_agent` → `_fix_threads_meta`.

---

## 5. AUTH

### JWT

- **create_token(user_id, tenant_id=None):** payload inclui `sub`, `exp`, `iat` e, se `tenant_id` for passado, `tenant_id`.
- Decode e uso de token não mudam; quem consumir o token pode ler `tenant_id` para escopo por tenant.

### Resposta do login

- **LoginResponse:** `token`, `tenant_id` (opcional), `tenant_slug` (opcional), `tenant_name` (opcional), `redirect_url` (opcional; nesta fase sempre `None`).
- Login carrega o usuário, lê `user.tenant_id`, e se houver tenant carrega Tenant para preencher slug e name; chama `create_token(u.id, tenant_id)` e retorna todos os campos.

### get_current_tenant

- **get_current_tenant(user = Depends(get_current_user), db = Depends(get_db)) -> Optional[Tenant]:**
  - Se `user.tenant_id` for `None`, retorna `None`.
  - Senão, retorna `db.get(Tenant, user.tenant_id)` (pode ser `None` se o tenant tiver sido removido).
  - Pode ser usado em rotas que precisem do tenant (ex.: filtros por tenant_id na próxima fase).

---

## 6. COMPATIBILIDADE

- **Cenário atual (um “cliente”):** continua funcionando: ao subir, o seed cria tenant default e agent default, associa o usuário Admin (ou INBOX_OWNER_EMAIL) ao tenant e preenche threads/contacts. O mesmo usuário de antes segue logando; o JWT passa a ter `tenant_id`; o frontend continua usando só o token e não depende dos novos campos (são opcionais).
- **Contratos de API:** login e /me ganharam campos opcionais; clientes antigos que ignoram esses campos não quebram.
- **Validações atuais:** continuam por **user_id** (Fase 1a); não foi feita troca para filtro por tenant_id, então o isolamento permanece o mesmo e o risco de regressão é mínimo.
- **Webhooks / LLM / branding:** não foram alterados; continuam usando o fluxo atual (owner por env, etc.).

---

## 7. LIMITES DESTA ETAPA

**Não implementado (fica para as próximas fases):**

- Trocar filtros de listagem e ownership de **user_id** para **tenant_id** (ou user_id + tenant_id).
- Resolver agent no webhook por número/instância WhatsApp e usar config por agente (prompt, welcome, blocklist, catálogos).
- Alterar **llm_service** para carregar prompt/instruções por agente.
- Branding dinâmico, feature flags, tenant_features, tenant_actions.
- Login central com redirect (redirect_url continua `None`; frontend não redireciona por tenant).
- Subdomínios, tenant por Host, cookie compartilhado.
- Qualquer mudança no frontend além do que já consome (token e /me); novos campos são ignorados até a fase de redirect/branding.

---

## 8. PRÓXIMO PASSO RECOMENDADO

**Fase 2c (opcional antes de webhooks):** Trocar filtros de listagem e de ownership para **tenant_id**: em `list_threads`, `list_contacts`, `get_thread`, etc., filtrar por `Thread.tenant_id == user.tenant_id` (e manter ou não `user_id` conforme regra de negócio). Garantir que **get_current_tenant** seja usado onde for necessário e que nenhuma rota deixe de respeitar o tenant.

**Fase 2d (webhooks e config por agente):** Resolver **agent** no webhook (por número WhatsApp ou instância Z-API) e usar esse agent para:
- Obter tenant_id e agent_id ao criar/buscar thread.
- Carregar prompt, welcome_message, blocklist, no_automation e catálogos de **agent.settings** (ou de tabelas por agente), em vez de env/global.
- Chamar **run_llm** com instruções do agente.

Depois disso: login central com redirect real, branding dinâmico e feature flags (Fase 3).
