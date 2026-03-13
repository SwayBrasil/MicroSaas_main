# Fase 5 — Planos, billing lógico e limites por tenant (SWAY)

## 1. RESUMO EXECUTIVO

Foi implementada a **base de planos e limites** da plataforma SWAY, sem integração com Stripe ou cobrança real. O sistema passou a:

- **Cadastrar planos** (starter, pro, enterprise) com features e limites por plano.
- **Associar cada tenant a um plano** via `TenantPlan` (um plano ativo por tenant).
- **Derivar features e limites efetivos** do plano, com possibilidade de override manual por tenant (`TenantFeature` para features, `TenantLimitOverride` para limites).
- **Expor plano e limites no `/me`** para o frontend.
- **Aplicar enforcement** em criação de contato, thread, mensagem e agente.

**Features efetivas:** prioridade 1 = override manual (`TenantFeature`), 2 = feature do plano (`PlanFeature`), 3 = default global.  
**Limites efetivos:** prioridade 1 = override manual (`TenantLimitOverride`), 2 = limites do plano (`PlanLimit`), 3 = default global.

`TenantFeature` continua existindo e funcionando: o admin pode editar features por tenant no painel; a resolução efetiva aplica primeiro o plano e depois o override manual por cima.

---

## 2. ARQUIVOS ALTERADOS

### Backend
- `api/app/models.py` — Novos modelos: `Plan`, `PlanFeature`, `PlanLimit`, `TenantPlan`, `TenantLimitOverride`; relações em `Tenant`.
- `api/app/plans.py` — **Novo.** Helpers de resolução e de enforcement (contagens + `check_tenant_limit_*`).
- `api/app/schemas.py` — `PlanOut`, `TenantPlanUpdate`.
- `api/app/main.py` — Seeds `_ensure_default_plans`, `_ensure_default_tenant_plan`; `/me` com `plan` e `limits` e features efetivas; enforcement em `create_thread`, `send_message`, webhook (nova thread, nova mensagem, novo contato); import e registro do router `admin_plans`.
- `api/app/auth.py` — `require_feature` e `check_feature` passam a usar `get_effective_tenant_features` (plano + override).
- `api/app/routers/admin_tenants.py` — `GET/PATCH /admin/tenants/{id}/plan`, `POST /admin/tenants/{id}/agents` (com checagem `max_agents`); uso de features/limits efetivos no detalhe do tenant.
- `api/app/routers/admin_plans.py` — **Novo.** `GET /admin/plans`, `GET /admin/plans/{plan_id}`.

### Frontend
- `frontend/src/lib/api.ts` — Tipos `PlanMe`, `PlanListItem`, `PlanDetail`, `TenantPlanResponse`; `MeResponse` com `plan` e `limits`; funções `getPlans`, `getPlan`, `getTenantPlan`, `updateTenantPlan`.
- `frontend/src/pages/AdminPlans.tsx` — **Novo.** Lista de planos.
- `frontend/src/pages/AdminPlanDetail.tsx` — **Novo.** Detalhe do plano (features e limits).
- `frontend/src/pages/AdminTenantDetail.tsx` — Seção plano: plano atual, limites, select para trocar plano, botão “Salvar plano”.
- `frontend/src/pages/Profile.tsx` — Link “Planos” ao lado de “Administrar tenants”.
- `frontend/src/main.tsx` — Rotas `/admin/plans` e `/admin/plans/:id`.

---

## 3. MODELAGEM

- **Plan** — `plans`: id, key (unique), name, description, status, created_at, updated_at.
- **PlanFeature** — `plan_features`: id, plan_id, feature_key, enabled, created_at, updated_at; `UNIQUE(plan_id, feature_key)`.
- **PlanLimit** — `plan_limits`: id, plan_id, limit_key, limit_value (integer), created_at, updated_at; `UNIQUE(plan_id, limit_key)`.
- **TenantPlan** — `tenant_plans`: id, tenant_id (unique), plan_id, status, started_at, ends_at, created_at, updated_at. Um registro por tenant; ao trocar de plano, o mesmo registro é atualizado (`plan_id`, `status=active`).
- **TenantLimitOverride** — `tenant_limit_overrides`: id, tenant_id, limit_key, limit_value, created_at, updated_at; `UNIQUE(tenant_id, limit_key)`. Override manual do limite do plano.

---

## 4. SEEDS

- **`_ensure_default_plans(db)`** — Cria os planos `starter`, `pro`, `enterprise` (se não existirem), com respectivos `PlanFeature` e `PlanLimit` conforme especificação da fase. Idempotente.
- **`_ensure_default_tenant_plan(db)`** — Para cada tenant sem registro em `TenantPlan`, associa ao plano `starter`. Idempotente. Executado após `_ensure_default_plans` no startup.

---

## 5. RESOLUÇÃO DE FEATURES/LIMITES

- **`get_active_plan_for_tenant(db, tenant_id)`** — Retorna o `Plan` ativo do tenant (via `TenantPlan` com `status=active`).
- **`get_plan_features(db, plan_id)`** — Mapa `feature_key -> bool` do plano (default global preenchido com os valores do plano).
- **`get_plan_limits(db, plan_id)`** — Mapa `limit_key -> int` do plano.
- **`get_effective_tenant_features(db, tenant_id)`** — Default global → aplica plan_features → aplica tenant_features (override). Usado em `/me` e em `require_feature`/`check_feature`.
- **`get_effective_tenant_limits(db, tenant_id)`** — Default global → aplica plan_limits → aplica tenant_limit_overrides. Usado em `/me` e nos checks de enforcement.

Helpers de enforcement (levantam 403 com mensagem “Plan limit exceeded: …”):

- `check_tenant_limit_contacts`, `check_tenant_limit_agents`, `check_tenant_limit_internal_users`, `check_tenant_limit_threads_month`, `check_tenant_limit_messages_month`.

---

## 6. /ME

O payload do `/me` passou a incluir:

- **`plan`** (opcional): `{ id, key, name, status }` do plano ativo do tenant.
- **`limits`**: mapa de limites efetivos (ex.: `max_agents`, `max_internal_users`, `max_threads_month`, `max_messages_month`, `max_contacts`).
- **`features`**: features **efetivas** (resolução plano + override manual), não apenas o mapa manual do tenant.

Mantidos: `tenant`, `branding`, e demais campos já existentes.

---

## 7. ENFORCEMENT

- **Criação de contato (CRM)** — `POST /contacts`: antes de criar, `check_tenant_limit_contacts(db, tenant_id)`; contato criado com `tenant_id` da thread.
- **Criação de thread** — `POST /threads`: `check_tenant_limit_threads_month(db, tenant_id)`.
- **Envio de mensagem (API)** — `POST /threads/{id}/messages`: `check_tenant_limit_messages_month(db, tenant_id)`.
- **Webhook (nova thread)** — Em `_process_incoming_whatsapp_message`, ao criar nova thread: `check_tenant_limit_threads_month(db, tenant.id)`.
- **Webhook (nova mensagem)** — Antes de persistir a mensagem do usuário: `check_tenant_limit_messages_month(db, tenant.id)`.
- **Webhook (novo contato)** — Ao criar contato no webhook: `check_tenant_limit_contacts(db, tenant.id)`.
- **Criação de agente** — `POST /admin/tenants/{tenant_id}/agents`: `check_tenant_limit_agents(db, tenant_id)`. Não havia endpoint de criação de agente; foi criado este endpoint admin.
- **Usuários internos** — Helper `check_tenant_limit_internal_users(db, tenant_id)` disponível em `plans.py` para uso em futuro endpoint de criação de usuário do tenant.

Em todos os casos, se o tenant não tiver `tenant_id` (legado), o enforcement não é aplicado (evita quebra).

---

## 8. API ADMIN

- **GET /admin/plans** — Lista todos os planos (id, key, name, status, description). Acesso: admin (`INBOX_OWNER_EMAIL`).
- **GET /admin/plans/{plan_id}** — Detalhe do plano com `features` e `limits`. Acesso: admin.
- **GET /admin/tenants/{tenant_id}/plan** — Plano atual do tenant, limites efetivos e (opcionalmente) features efetivas. Acesso: admin.
- **PATCH /admin/tenants/{tenant_id}/plan** — Body: `{ "plan_key": "pro" }`. Atualiza o plano do tenant (ou cria `TenantPlan` se não existir). Resposta com plano e limites efetivos. Acesso: admin.
- **POST /admin/tenants/{tenant_id}/agents** — Body: `{ "name": "...", "slug": "..." }`. Cria agente do tenant respeitando `max_agents`. Acesso: admin.

---

## 9. FRONTEND ADMIN

- **Lista de planos** (`/admin/plans`) — Nome, key e status de cada plano; link para detalhe.
- **Detalhe do plano** (`/admin/plans/:id`) — Exibe limites e features do plano.
- **Detalhe do tenant** (`/admin/tenants/:id`) — Nova seção “Plano”: plano atual, lista de limites efetivos, select para escolher outro plano, botão “Salvar plano”. Mantida a edição de features (override manual) e demais dados do tenant.
- **Profile** — Link “Planos” ao lado de “Administrar tenants (admin)” para acesso rápido ao admin de planos.

---

## 10. COMPATIBILIDADE

- Tenant default e tenants existentes recebem plano `starter` no seed; nenhum dado é removido.
- `require_feature` e `check_feature` continuam em uso; agora consideram features **efetivas** (plano + override), então um plano sem uma feature continua resultando em 403 se a rota exigir essa feature.
- `TenantFeature` continua sendo a camada de override manual; o painel admin de tenants continua editando essas flags.
- O `/me` continua compatível: `plan` e `limits` são opcionais; o frontend não quebra se vierem nulos.
- Rotas e frontend existentes não foram removidos nem alterados de forma incompatível.

---

## 11. LIMITES DA ETAPA

- **Stripe / cobrança real** — Não implementado; apenas billing lógico.
- **TenantLimitOverride na UI** — Estrutura no backend e em `get_effective_tenant_limits`; não há tela admin para editar overrides de limites (apenas plano e features).
- **Criação de usuário interno** — Apenas o helper `check_tenant_limit_internal_users` está pronto; não há endpoint de “convidar usuário” ou “criar usuário do tenant” nesta fase.
- **Contagem mensal** — `max_threads_month` e `max_messages_month` usam o mês atual em UTC; não há histórico de uso por mês nem relatório de consumo.

---

## 12. PRÓXIMO PASSO RECOMENDADO

- Integrar **Stripe** (ou outro gateway) para assinaturas por plano e cobrança real.
- Adicionar **tela admin** para editar `TenantLimitOverride` (opcional).
- Implementar **endpoint de criação/convite de usuário** do tenant usando `check_tenant_limit_internal_users`.
- Expor **uso atual vs. limite** (ex.: “contatos: 120/500”) no `/me` ou em endpoint de uso, para o frontend exibir barras de consumo.
