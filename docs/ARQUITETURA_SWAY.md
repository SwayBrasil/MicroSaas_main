# Arquitetura da SWAY

Visão técnica do backend, frontend e infraestrutura.

---

## Backend

### Stack

- **FastAPI** — API REST; rotas protegidas por dependências (auth, role, feature).
- **SQLAlchemy** — ORM; modelos para Tenant, User, Agent, Thread, Message, Task, Contact, Plan, TenantPlan, TenantBilling, TenantSettings, TenantUserInvite, AuditLog, etc.
- **JWT** — Autenticação; token com `sub` (user_id), `tenant_id`, exp; invalidação de sessão via `session_invalid_before`.
- **Pydantic** — Schemas de entrada/saída e validação.

### Estrutura `api/app/`

| Camada | Descrição |
|--------|-----------|
| **routers/** | Endpoints por domínio: auth (login, invite), threads/messages, CRM (contacts), tasks, takeover, admin (tenants, plans, audit), billing, dashboard, tenant_settings, analytics, notifications. |
| **services/** | LLM (OpenAI), processamento de mídia. |
| **providers/** | Integração WhatsApp: Z-API, Twilio, Meta; envio de texto e mídia. |
| **models/** | Definição dos modelos SQLAlchemy (tabelas). |
| **auth.py** | JWT (criação/verificação), hash de senha, get_current_user, require_platform_admin, require_can_manage_tenant, require_feature. |
| **plans.py** | Planos, limites, features por tenant; checagem de uso vs limites. |
| **audit.py** | log_audit_event para eventos críticos. |
| **logger.py** | Logs estruturados (timestamp, level, service, tenant_id, user_id, message). |

### Middleware

- **CORS** — Origens permitidas (localhost 5173/3000 etc.).
- **Rate limit** — 5 req/min por IP em login, aceite de convite, criação de tenant/invites.
- **Security headers** — X-Frame-Options, X-Content-Type-Options, X-XSS-Protection, Referrer-Policy.

### Fluxos principais

- **Login:** `POST /auth/login` → validação de usuário/senha e `is_active` → JWT → log estruturado.
- **Tenant:** Criação via `POST /admin/tenants` (platform_admin); gera Tenant, TenantPlan, TenantFeature, TenantSettings e opcionalmente primeiro tenant_admin.
- **Agent:** CRUD em `/admin/tenants/{id}/agents`; apenas ativos são usados em webhooks e novas conversas.
- **Convite:** Criação em `/admin/tenants/{id}/invites`; aceite em `POST /auth/invite/{token}/accept` (público); cria User e marca invite como aceito.
- **Tasks:** CRUD em `/tasks`; escopo por user_id e tenant_id; persistência em banco.

---

## Frontend

### Stack

- **React** — UI; componentes funcionais e hooks.
- **Vite** — Build e dev server (porta 5173).
- **React Router** — HashRouter; rotas em `#/login`, `#/dashboard`, `#/admin/tenants`, etc.
- **TypeScript** — Tipagem; API client em `lib/api.ts`.

### Estrutura `frontend/src/`

| Área | Descrição |
|------|-----------|
| **pages/** | Login, Invite (aceitar convite), Chat, Dashboard, Contacts, ContactDetail, Tasks, Kanban, Profile, Settings, Billing, Notifications, Analytics, Admin (Dashboard, Tenants, TenantDetail, Plans, PlanDetail, Audit, TenantAudit). |
| **components/** | AppHeader (menu por features/role), FeatureGuard, PlatformAdminGuard, TenantDetailGuard. |
| **lib/api.ts** | Fonte única de chamadas HTTP (fetch + authHeaders); getMe, login, tenants, agents, invites, tasks, settings, dashboard, etc. |
| **auth.tsx** | AuthProvider, useAuth (user, tenant, features, role, login, logout, refreshMe); aplica branding (title, favicon, primary color) a partir de `/me`. |
| **ProtectedRoute** | Redireciona para `/login` se não autenticado. |

### Guards

- **ProtectedRoute** — Exige token; redireciona para `/login` se não autenticado.
- **FeatureGuard(featureKey)** — Exige feature ativa para o tenant; fallback (ex.: `/chat`) se desligada.
- **PlatformAdminGuard** — Acesso apenas para `platform_admin`; senão redireciona para `/dashboard`.
- **TenantDetailGuard** — Acesso para `platform_admin` ou `tenant_admin` do próprio tenant (`tenant.id === :id`).

### Erros

- `window.onerror` e `window.onunhandledrejection` registram erros no console com prefixo `[SWAY FRONTEND ERROR]`.

---

## Infraestrutura

- **Docker Compose** — Definido em `infra/docker-compose.yml`; orquestra API, frontend e PostgreSQL quando usado.
- **PostgreSQL** — Banco recomendado em produção; variável `DB_URL`. Em desenvolvimento pode-se usar SQLite (`sqlite:///./dev.db`).
- **Scripts** — `scripts/backup_db.sh` para backup do PostgreSQL (`pg_dump`).

---

## Terminologia

| Termo | Significado |
|-------|-------------|
| **tenant** | Workspace/organização; isolamento de dados. |
| **agent** | Agente de atendimento (WhatsApp, etc.) vinculado a um tenant. |
| **workspace** | Sinônimo de tenant no contexto de uso (ex.: “workspace pronto”). |
| **invite** | Convite por e-mail para ingressar em um tenant (member ou tenant_admin). |
| **member** | Usuário com role member; acessa chat, tasks, dashboard, etc., sem gestão do tenant. |
