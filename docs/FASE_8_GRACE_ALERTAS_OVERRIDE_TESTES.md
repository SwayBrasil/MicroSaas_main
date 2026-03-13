# Fase 8 — Grace period, alertas de uso, override admin e testes

## 1. RESUMO EXECUTIVO

Foi implementada a camada de **resiliência operacional e visibilidade comercial** da SWAY:

- **Grace period:** Em `past_due`, o tenant continua utilizável até `grace_until` (configurável via `BILLING_GRACE_DAYS`, padrão 7 dias). O webhook Stripe preenche `grace_until` ao receber `past_due` e limpa ao voltar para `active`/`trialing` ou ao `canceled`.
- **Override admin:** O admin pode forçar o estado de billing do tenant via `PATCH /admin/tenants/{id}/billing/override` com `force_active`, `force_blocked` ou `null` (remover). O motivo é opcional. O helper `get_tenant_billing_state` considera o override com prioridade máxima.
- **Alertas de uso:** Novo helper `get_tenant_usage_alerts(db, tenant_id)` retorna por categoria (agents, internal_users, threads_month, messages_month, contacts) o nível (`ok` / `warning` / `critical`), percentual e mensagem. Regra: &lt;80% ok, ≥80% e &lt;100% warning, ≥100% critical.
- **Testes:** Criado `api/tests/test_billing.py` com casos para billing state (active, trialing, inactive, incomplete, past_due com grace válido/expirado, canceled, override force_active/force_blocked), `check_billing_not_blocked` e usage alerts (ok, warning, critical).

---

## 2. ARQUIVOS ALTERADOS

| Arquivo | Alteração |
|--------|-----------|
| `api/app/models.py` | `TenantBilling`: +`grace_until`, `billing_override_status`, `billing_override_reason` |
| `api/app/main.py` | `_fix_tenant_billing_columns()` e chamada no startup |
| `api/app/schemas.py` | `BillingOut` com grace/override; `BillingOverrideUpdate` |
| `api/app/plans.py` | `get_tenant_usage_alerts()` |
| `api/app/routers/billing.py` | `BILLING_GRACE_DAYS`, `_billing_out` dict com grace/override, `sync_tenant_plan_from_stripe` atualiza `grace_until`, `get_tenant_billing_state` com override e grace, `/billing/me` com `usage_alerts` |
| `api/app/routers/admin_tenants.py` | `GET .../billing-state` com `usage_alerts`, grace_until e override no billing; `PATCH .../billing/override` |
| `frontend/src/lib/api.ts` | Tipos `BillingInfo`, `BillingState`, `UsageAlert`, `BillingMeResponse`, `TenantBillingStateResponse`; `updateTenantBillingOverride()` |
| `frontend/src/pages/Billing.tsx` | Banner graça, banner bloqueio, seção uso vs limite com alertas visuais (ok/warning/critical) |
| `frontend/src/pages/AdminTenantDetail.tsx` | Uso de `getTenantBillingState`, seção “Billing override” (select + motivo + salvar), exibição de `grace_until` e `usage_alerts` |
| `api/tests/test_billing.py` | **Novo** — testes de billing state, override, `check_billing_not_blocked`, usage alerts |

---

## 3. BILLING STATE

### Novos campos / modelagem

- **`TenantBilling.grace_until`** (datetime, nullable): fim do período de graça quando o status é `past_due`.
- **`TenantBilling.billing_override_status`** (string, nullable): `force_active` ou `force_blocked`.
- **`TenantBilling.billing_override_reason`** (string, nullable): motivo do override (ex.: “Liberação manual”).

Migração: `_fix_tenant_billing_columns(db)` no startup adiciona as colunas se não existirem (PostgreSQL: `IF NOT EXISTS`; SQLite: try/except em duplicata).

### Regras do helper `get_tenant_billing_state`

1. **Override tem prioridade:**  
   - `force_active` → `is_active=True`, `should_block=False`, `reason` = override_reason ou "Billing override: active".  
   - `force_blocked` → `is_active=False`, `should_block=True`, `reason` = override_reason ou "Billing override: blocked".
2. **Sem override:**  
   - `active` / `trialing` → ativo, sem bloqueio.  
   - `past_due`: se existir `grace_until` e `now < grace_until` → `is_grace=True`, `should_block=False`; senão → `should_block=True`.  
   - `canceled` → `should_block=True`.  
   - `inactive` / `incomplete` → não bloqueia por padrão.

O retorno inclui ainda `grace_until`, `override_status`, `override_reason` para a API/frontend.

---

## 4. GRACE PERIOD

- **Quando é criado:** No webhook Stripe, quando a subscription fica com status `past_due`. Se `grace_until` estiver vazio ou já expirado, é definido como `now + BILLING_GRACE_DAYS` (constante/config, padrão 7).
- **Quando expira:** Quando a data atual ≥ `grace_until`. A partir daí `get_tenant_billing_state` retorna `should_block=True` para `past_due`.
- **Quando é limpo:** Quando o status volta para `active` ou `trialing`, ou quando vira `canceled`; em ambos os casos o webhook chama `sync_tenant_plan_from_stripe` e zera `grace_until`.

---

## 5. ALERTAS DE USO

- **Helper:** `get_tenant_usage_alerts(db, tenant_id)` em `app/plans.py`. Usa `get_tenant_usage_vs_limits` e aplica a regra por categoria.
- **Regra:**  
  - percent &lt; 80 → `level: "ok"`, `message: null`.  
  - 80 ≤ percent &lt; 100 → `level: "warning"`, mensagem tipo “Uso acima de 80% do limite de …”.  
  - percent ≥ 100 → `level: "critical"`, mensagem tipo “Limite de … excedido”.

Categorias: agents, internal_users, threads_month, messages_month, contacts.

---

## 6. ENDPOINTS ADMIN

- **`PATCH /admin/tenants/{tenant_id}/billing/override`**  
  Body: `{ "override_status": "force_active" | "force_blocked" | null, "reason": "opcional" }`.  
  Cria ou atualiza o registro `TenantBilling` do tenant e persiste `billing_override_status` e `billing_override_reason`. Resposta inclui `billing_state` atualizado.

- **`GET /admin/tenants/{tenant_id}/billing-state`** (enriquecido)  
  Passa a retornar também: `usage_alerts`; no objeto `billing`, `grace_until`, `billing_override_status`, `billing_override_reason`; e em `billing_state` já estavam `grace_until`, `override_status`, `override_reason`.

---

## 7. FRONTEND

- **Página `/billing`:**  
  - Banner amarelo quando `billing_state.is_grace` (período de graça até DD/MM).  
  - Banner vermelho quando `billing_state.should_block` (“Sua assinatura está bloqueada”).  
  - Na seção “Uso vs limite”, cada linha mostra o estado visual (fundo) e mensagem de alerta quando `level` é warning ou critical (a partir de `usage_alerts`).

- **Admin tenant (`/admin/tenants/:id`):**  
  - Seção “Billing override”: estado atual (override e motivo), select (Sem override / Liberado / Bloqueado), campo motivo e botão “Salvar override”.  
  - Exibição de `grace_until` quando existir e de `usage_alerts` na área de plano e billing.

---

## 8. TESTES

- **Arquivo:** `api/tests/test_billing.py`.  
  Rodar: `cd api && pytest tests/test_billing.py -v` (com ambiente com pytest instalado).

Cobertura:

- **Billing state:** active, trialing, inactive, incomplete; past_due com grace válido e com grace expirado; canceled; override force_active e force_blocked; tenant inexistente/sem billing.
- **`check_billing_not_blocked`:** levanta 402 quando bloqueado; não levanta quando ativo, sem billing ou com override force_active.
- **Usage alerts:** ok (0% contatos), warning (≥80% contatos), critical (≥100% contatos), com plano e limites configurados.

---

## 9. COMPATIBILIDADE

- Sem Stripe configurado: fluxo de billing e webhook não é usado; sem `TenantBilling` o estado continua “inactive” e não bloqueia.
- Sem registro `TenantBilling`: `get_tenant_billing_state` retorna estado padrão inativo sem bloqueio; override e grace não se aplicam.
- Sem override: a lógica permanece a de status Stripe + grace.
- Enforcement (402, bloqueio no webhook) só muda onde há grace ou override, conforme a política centralizada em `get_tenant_billing_state`.
- Frontend trata todos os campos novos como opcionais; tenants antigos seguem operando.

---

## 10. LIMITES DESTA ETAPA

- Período de graça único (dias fixos); não há múltiplos ciclos ou regras por plano.
- Alertas apenas na API e na UI; não há envio de e-mail/WhatsApp.
- Override admin é manual; não há tela de “histórico” de overrides.
- Testes não cobrem o endpoint HTTP `require_active_subscription` (apenas `check_billing_not_blocked` e helpers de estado).

---

## 11. PRÓXIMO PASSO RECOMENDADO

- Notificações (e-mail ou in-app) quando uso entrar em warning/critical.  
- Histórico de alterações de billing/override para auditoria.  
- Opcional: período de graça configurável por plano (ex.: campo em `Plan` ou em configuração do tenant).
