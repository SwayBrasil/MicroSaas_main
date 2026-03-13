# Fase 7 — Enforcement por billing status, uso vs limite e admin de planos/Stripe (SWAY)

## 1. RESUMO EXECUTIVO

Foi implementada a **camada de enforcement por billing**, a **visão uso vs limite**, o **admin de planos (PATCH)** e o **endpoint de estado comercial do tenant**.

- **Política de billing centralizada:** `get_tenant_billing_state` retorna `status`, `is_active`, `is_grace`, `should_block`, `reason`. Ativo = `active` ou `trialing`; bloqueio = `past_due` ou `canceled`; `inactive`/`incomplete` não bloqueiam por padrão.
- **Dependency `require_active_subscription`:** obtém o tenant do usuário, consulta o billing state e retorna **402 Payment Required** quando `should_block`, com mensagem clara. Não aplicada em leitura nem em checkout.
- **Enforcement aplicado em:** envio de mensagem (`POST /threads/{id}/messages`), criação de thread (`POST /threads`), criação de contato (`POST /contacts`), criação de agente (admin `POST /admin/tenants/{id}/agents`). No webhook de mensagem inbound: quando billing está bloqueado, a mensagem do usuário é aceita e é enviada uma **resposta fixa de indisponibilidade** (opção B), sem chamar a LLM.
- **Uso vs limite:** helper `get_tenant_usage_vs_limits` retorna por categoria (agents, internal_users, threads_month, messages_month, contacts) os campos `used`, `limit`, `remaining` (≥ 0), `percent` (pode passar de 100 se uso > limite).
- **`/billing/me` enriquecido:** passa a incluir `usage_vs_limits` e `billing_state`.
- **Admin de planos:** `PATCH /admin/plans/{id}` (dados básicos + Stripe IDs), `PATCH /admin/plans/{id}/features`, `PATCH /admin/plans/{id}/limits`. Frontend: tela de detalhe do plano com edição de dados, features (switches) e limites (inputs numéricos), com botões de salvar por seção.
- **GET /admin/tenants/{id}/billing-state:** retorna billing, billing_state, usage, usage_vs_limits, plan e limits para o admin.

---

## 2. ARQUIVOS ALTERADOS

### Backend
- `api/app/plans.py` — `get_tenant_usage_vs_limits(db, tenant_id)`; mapeamento usage_key → limit_key e chaves de saída (agents, internal_users, etc.).
- `api/app/routers/billing.py` — `get_tenant_billing_state`, `check_billing_not_blocked`, `require_active_subscription` (dependency); `/billing/me` com `usage_vs_limits` e `billing_state`.
- `api/app/routers/admin_tenants.py` — `GET /admin/tenants/{id}/billing-state`; em `create_tenant_agent` chamada a `check_billing_not_blocked`; imports de `get_tenant_billing_state` e `get_tenant_usage_vs_limits`.
- `api/app/routers/admin_plans.py` — `PATCH /admin/plans/{id}`, `PATCH /admin/plans/{id}/features`, `PATCH /admin/plans/{id}/limits`; GET do plano incluindo `stripe_product_id` e `stripe_price_id`; uso de `PlanUpdate`, `PlanFeaturesUpdate`, `PlanLimitsUpdate` e validação de chaves.
- `api/app/main.py` — Import de `require_active_subscription`; aplicação em `create_thread` e `send_message`; no webhook de mensagem inbound, checagem de `get_tenant_billing_state` e envio de mensagem fixa de indisponibilidade quando `should_block`.
- `api/app/routers/crm.py` — `require_active_subscription` em `create_contact`.
- `api/app/schemas.py` — `PlanUpdate`, `PlanFeaturesUpdate`, `PlanLimitsUpdate`.

### Frontend
- `frontend/src/lib/api.ts` — Tipos `BillingState`, `UsageVsLimit`; `BillingMeResponse` com `usage_vs_limits` e `billing_state`; `updatePlan`, `updatePlanFeatures`, `updatePlanLimits`; `PlanDetail` com `stripe_product_id` e `stripe_price_id`; `TenantBillingStateResponse` e `getTenantBillingState`.
- `frontend/src/pages/Billing.tsx` — Seção “Estado da assinatura” (status, ativo/bloqueado, reason); seção “Uso vs limite” com usado/limite/restante/percentual por categoria.
- `frontend/src/pages/AdminPlanDetail.tsx` — Formulário de edição: dados básicos (nome, descrição, status, Stripe IDs) e “Salvar dados”; features com switches e “Salvar features”; limites com inputs numéricos e “Salvar limites”.

---

## 3. ENFORCEMENT DE BILLING

- **Helpers:**  
  - `is_tenant_billing_active(db, tenant_id)` — já existia; retorna True para `active` ou `trialing`.  
  - `get_tenant_billing_state(db, tenant_id)` — retorna `{ status, is_active, is_grace, should_block, reason }`.  
  - `check_billing_not_blocked(db, tenant_id)` — levanta `HTTPException(402, reason)` quando `should_block`.  
  - `require_active_subscription` — dependency que usa `get_current_user` e `get_db`, chama `check_billing_not_blocked(db, user.tenant_id)`. Se `tenant_id` for None, não bloqueia (compatibilidade).

- **Política:**  
  - **Ativo:** `active`, `trialing` → `is_active True`, `should_block False`.  
  - **Não ativo, sem bloqueio por padrão:** `inactive`, `incomplete` → `should_block False`.  
  - **Bloqueio:** `past_due`, `canceled` → `should_block True`, `reason` preenchido.

- **Onde foi aplicada:**  
  - `POST /threads` (criar thread).  
  - `POST /threads/{id}/messages` (enviar mensagem).  
  - `POST /contacts` (criar contato).  
  - `POST /admin/tenants/{id}/agents` (criar agente; via `check_billing_not_blocked`).  
  - Webhook de mensagem inbound: não bloqueia a entrada; persiste a mensagem do usuário; se `should_block`, envia mensagem fixa de indisponibilidade e não chama a LLM (opção B).

- **Status HTTP 402:** Escolhido **402 Payment Required** para falhas por assinatura/billing, por ser o código semântico para “pagamento/assinatura necessário” e distinguível de 403 (proibido por permissão). Mensagem: “Subscription inactive or past due…” ou “Payment past due…”, conforme o estado.

---

## 4. USAGE VS LIMITS

- **Helper:** `get_tenant_usage_vs_limits(db, tenant_id)` em `plans.py`.  
- **Cálculo:** Para cada par (usage_key, limit_key) — agents, internal_users, threads_month, messages_month, contacts — lê `used` de `get_tenant_usage` e `limit` de `get_effective_tenant_limits`; `remaining = max(0, limit - used)`; `percent = round(100 * used / limit, 1)` se `limit > 0`, senão 0. O `percent` pode ser maior que 100 quando uso excede o limite.  
- **Saída:** Dicionário com chaves `agents`, `internal_users`, `threads_month`, `messages_month`, `contacts`; cada valor é `{ used, limit, remaining, percent }` (tipos numéricos).

---

## 5. /BILLING/ME

- **Payload atual:** `plan`, `billing`, `limits`, `usage` (mantidos).  
- **Novos campos:**  
  - `usage_vs_limits` — resultado de `get_tenant_usage_vs_limits`.  
  - `billing_state` — resultado de `get_tenant_billing_state` (`status`, `is_active`, `is_grace`, `should_block`, `reason`).

---

## 6. ADMIN DE PLANOS

- **PATCH /admin/plans/{plan_id}:** body com `name`, `description`, `status`, `stripe_product_id`, `stripe_price_id` (todos opcionais). Não altera `key`. Retorna o plano atualizado com features e limits.  
- **PATCH /admin/plans/{plan_id}/features:** body `{ "features": { "chat": true, ... } }`. Chaves inválidas → 400. Cria ou atualiza `PlanFeature`.  
- **PATCH /admin/plans/{plan_id}/limits:** body `{ "limits": { "max_agents": 3, ... } }`. Chaves inválidas → 400. Cria ou atualiza `PlanLimit`.  
- **Frontend:** Em `/admin/plans/:id`, formulário em três blocos: (1) dados básicos + Stripe IDs e “Salvar dados”; (2) features com switches e “Salvar features”; (3) limites com inputs numéricos e “Salvar limites”. Cada bloco chama o endpoint correspondente.

---

## 7. COMPATIBILIDADE

- Sem Stripe configurado: continua sem `TenantBilling` ou com status `inactive`; `get_tenant_billing_state` retorna `inactive` e `should_block False`, então nenhum enforcement por billing bloqueia.  
- Tenants sem registro em `TenantBilling`: tratados como `inactive`, sem bloqueio.  
- Leitura (GET threads, mensagens, contatos, etc.) e admin (listar tenants, ver plano, etc.) não usam `require_active_subscription`; apenas criação/envio nos pontos listados.  
- Checkout (`POST /billing/checkout-session`) não exige assinatura ativa.  
- Frontend: `usage_vs_limits` e `billing_state` opcionais na resposta; telas tratam ausência sem quebrar.

---

## 8. LIMITES DA ETAPA

- Cobrança por uso, invoices complexas, trial avançado, cupons, múltiplas assinaturas, downgrade automático destrutivo e Stripe Customer Portal customizado **não** foram implementados.  
- `is_grace` está no estado mas não é usado na política (reservado para grace period futuro).  
- Override manual de billing status pelo admin (ex.: PATCH para forçar ativo) não foi implementado.  
- Listagem pública de planos para o tenant (para upgrade) continua usando opções fixas (Pro, Enterprise) no frontend.

---

## 9. PRÓXIMO PASSO RECOMENDADO

- Definir período de graça para `past_due` (ex.: `is_grace` por alguns dias antes de `should_block`) e refletir em `get_tenant_billing_state`.  
- (Opcional) Endpoint ou tela admin para override de billing status do tenant.  
- Testes automatizados para `get_tenant_billing_state`, `require_active_subscription` (402 quando bloqueado) e `get_tenant_usage_vs_limits`.  
- Alertas ou notificações no frontend quando o uso se aproximar do limite (ex.: percent > 80).
