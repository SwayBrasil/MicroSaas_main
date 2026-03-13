# Fase 6 — Assinaturas reais, Stripe, sincronização de planos e uso por tenant (SWAY)

## 1. RESUMO EXECUTIVO

Foi implementada a **base de assinatura real com Stripe** na plataforma SWAY, sem alterar a arquitetura interna de planos e limites.

- **Stripe alimenta o estado do tenant:** o webhook Stripe atualiza `TenantBilling` e, a partir do `stripe_price_id`, o `TenantPlan` é sincronizado com o plano interno correspondente. A aplicação continua usando `Plan`, `TenantPlan`, `PlanFeature` e `PlanLimit` como fonte de features e limites.
- **Checkout e Portal:** o tenant logado pode criar uma sessão de Checkout (por `plan_key`) e uma sessão do Billing Portal para gerenciar a assinatura. Checkout e Portal só funcionam quando `STRIPE_SECRET_KEY` está configurado; plano sem `stripe_price_id` retorna erro claro no checkout.
- **Uso atual:** o helper `get_tenant_usage` expõe contagens (agentes, usuários, threads/mês, mensagens/mês, contatos) e é usado em `/billing/me` e no admin do tenant.
- **Compatibilidade:** sem Stripe configurado, a plataforma segue funcionando; `/billing/me` retorna plano/limits/usage com billing vazio ou inativo. O helper `is_tenant_billing_active` foi deixado pronto para uso futuro (ex.: `require_active_subscription`), sem bloquear o sistema nesta fase.

---

## 2. ARQUIVOS ALTERADOS

### Backend
- `api/app/models.py` — Modelo `TenantBilling` (tabela `tenant_billing`); em `Plan`, campos `stripe_product_id` e `stripe_price_id`; em `Tenant`, relação `billing`.
- `api/app/plans.py` — Função `get_tenant_usage(db, tenant_id)` retornando uso atual.
- `api/app/schemas.py` — `BillingOut`, `CheckoutSessionRequest`, `CheckoutSessionResponse`, `PortalSessionResponse`.
- `api/app/main.py` — Import de `TenantBilling`; registro do router `billing`; rota `POST /webhooks/stripe` (body bruto + assinatura); migração `_fix_plan_stripe_columns` para colunas Stripe em `plans`.
- `api/app/routers/billing.py` — **Novo.** Endpoints `GET /billing/me`, `POST /billing/checkout-session`, `POST /billing/portal-session`; funções `sync_tenant_plan_from_stripe`, `handle_stripe_webhook`, `is_tenant_billing_active`.
- `api/app/routers/admin_tenants.py` — `GET /admin/tenants/{tenant_id}/billing` (tenant, plano, billing, limits, usage); import de `TenantBilling` e `get_tenant_usage`.
- `api/requirements.txt` — Dependência `stripe>=11.0.0`.

### Frontend
- `frontend/src/lib/api.ts` — Tipos `BillingInfo`, `BillingMeResponse`, `TenantBillingAdminResponse`; funções `getBillingMe`, `createCheckoutSession`, `createPortalSession`, `getTenantBilling`.
- `frontend/src/pages/Billing.tsx` — **Novo.** Página “Minha assinatura” em `/billing`: plano atual, status de billing, período, uso, limites, botões “Upgrade para Pro/Enterprise” (checkout) e “Gerenciar assinatura” (portal).
- `frontend/src/pages/AdminTenantDetail.tsx` — Chamada a `getTenantBilling`; exibição de status Stripe, período e uso na seção “Plano e billing”.
- `frontend/src/components/AppHeader.tsx` — Link “Assinatura” (desktop e mobile) para `/billing`.
- `frontend/src/main.tsx` — Rota protegida `/billing` e import de `BillingPage`.

---

## 3. MODELAGEM

- **TenantBilling** (`tenant_billing`): id, tenant_id (unique), stripe_customer_id, stripe_subscription_id, stripe_price_id, billing_status, current_period_start, current_period_end, cancel_at_period_end, created_at, updated_at. Um registro por tenant; preenchido/atualizado pelo webhook Stripe e pelo fluxo de checkout (criação de customer).
- **Plan** (alterações): campos opcionais `stripe_product_id` e `stripe_price_id` para vincular ao produto/preço Stripe. Sem `stripe_price_id`, o checkout para esse plano retorna 400.

---

## 4. WEBHOOK E SINCRONIZAÇÃO

- **Eventos tratados:** `checkout.session.completed`, `customer.subscription.created`, `customer.subscription.updated`, `customer.subscription.deleted`.
- **Validação:** corpo bruto e header `Stripe-Signature` são validados com `STRIPE_WEBHOOK_SECRET`; falha retorna 400.
- **Resolução do tenant:** (1) metadata da sessão/assinatura (`tenant_id` ou `sway_tenant_id`); (2) fallback por `stripe_customer_id` em `TenantBilling`.
- **Resolução do plano:** por `stripe_price_id` em `Plan`. Se não houver plano com esse price, é logado e a sync ainda atualiza `TenantBilling`.
- **Sync:** `sync_tenant_plan_from_stripe` atualiza ou cria `TenantBilling` (status, período, cancel_at_period_end, subscription_id, price_id) e, quando há plano encontrado, atualiza ou cria `TenantPlan` (plan_id, status) para o tenant.

---

## 5. API DE BILLING

- **GET /billing/me** — Retorna para o tenant logado: `plan` (id, key, name, status), `billing` (stripe_customer_id, stripe_subscription_id, stripe_price_id, billing_status, current_period_start/end, cancel_at_period_end), `limits` (efetivos), `usage` (agents_count, internal_users_count, threads_month_count, messages_month_count, contacts_count). Sem tenant ou sem billing, billing vem inativo.
- **POST /billing/checkout-session** — Body: `{ "plan_key": "pro" }`. Valida plano e `stripe_price_id`; obtém ou cria Stripe Customer para o tenant; cria Checkout Session (subscription) e retorna `{ "url": "..." }`. 400 se plano inexistente ou sem price; 503 se Stripe não configurado.
- **POST /billing/portal-session** — Cria sessão do Billing Portal para o tenant. Retorna `{ "url": "..." }`. 400 se não houver customer (nenhum checkout concluído); 503 se Stripe não configurado.
- **POST /webhooks/stripe** — Recebe o webhook Stripe (body bruto); delega para `handle_stripe_webhook`; responde `{ "received": true }` em sucesso.

---

## 6. USAGE

- **get_tenant_usage(db, tenant_id)** em `plans.py`: retorna `agents_count`, `internal_users_count`, `threads_month_count`, `messages_month_count`, `contacts_count` usando as mesmas contagens já usadas nos checks de limite (por tenant e, para threads/mensagens, mês atual em UTC). Usado em `/billing/me` e em `GET /admin/tenants/{tenant_id}/billing`.

---

## 7. FRONTEND

- **Página /billing (“Minha assinatura”):** exibe plano atual, status de billing, período atual, uso atual, limites do plano; botões “Upgrade para Pro” e “Upgrade para Enterprise” (checkout) e “Gerenciar assinatura” (portal), quando houver customer. Link no header (desktop e mobile).
- **Admin — detalhe do tenant:** além de plano e limites, exibe status Stripe, período e uso (dados de `GET /admin/tenants/:id/billing`).

---

## 8. COMPATIBILIDADE

- **Stripe não configurado:** `STRIPE_SECRET_KEY` ausente → checkout e portal retornam 503; `/billing/me` e o resto da aplicação funcionam; billing aparece inativo.
- **Planos internos:** continuam sendo a fonte de features/limits; troca manual de plano no admin continua funcionando; seed e TenantPlan inalterados para quem não usa Stripe.
- **Tenant default:** continua com plano starter; pode ou não ter registro em TenantBilling (criado no primeiro checkout).
- **Plano sem stripe_price_id:** checkout para esse plano retorna 400 com mensagem clara; não quebra o sistema.

Variáveis de ambiente esperadas (opcionais para rodar sem Stripe): `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_SUCCESS_URL`, `STRIPE_CANCEL_URL`.

---

## 9. LIMITES DA ETAPA

- Cobrança por uso, invoices complexas no frontend, customer portal avançado, trials sofisticados e múltiplas assinaturas por tenant **não** foram implementados.
- `is_tenant_billing_active` está disponível para um futuro `require_active_subscription`; nenhuma rota bloqueia por billing inválido nesta fase.
- Override manual de status de billing no admin (PATCH status) não foi implementado.
- Tela de listagem de planos para upgrade usa opções fixas (Pro, Enterprise) no frontend; não há endpoint público de listagem de planos para o tenant.

---

## 10. PRÓXIMO PASSO RECOMENDADO

- Definir política de enforcement por `billing_status` (ex.: bloquear uso além do período em `past_due` ou `canceled`) e usar `is_tenant_billing_active` ou um dependency `require_active_subscription` onde fizer sentido.
- Preencher `stripe_product_id` e `stripe_price_id` nos planos (via admin ou seed) após criar produtos/preços no Stripe.
- Configurar o webhook no Stripe apontando para `POST /webhooks/stripe` e definir `STRIPE_WEBHOOK_SECRET`.
- (Opcional) Endpoint ou tela admin para editar status de billing do tenant (override manual) e listagem de planos com preço para o frontend de upgrade.
