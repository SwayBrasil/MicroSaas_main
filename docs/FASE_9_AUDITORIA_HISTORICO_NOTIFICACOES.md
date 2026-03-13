# Fase 9 — Auditoria, histórico operacional e notificações internas

## 1. RESUMO EXECUTIVO

Foi implementada a camada de **auditoria e visibilidade operacional** da SWAY:

- **Auditoria:** Modelo `AuditLog` e helper `log_audit_event` em `app/audit.py`. Eventos registrados em alteração de features do tenant, troca de plano, override de billing, criação de agente, atualização de plano/features/limits, webhook Stripe (checkout e subscription created/updated/deleted) e quando o inbound cai em billing bloqueado. API admin: `GET /admin/audit` (filtros opcionais) e `GET /admin/tenants/{tenant_id}/audit`.
- **Notificações internas:** Modelo `InternalNotification` e helper `create_internal_notification` em `app/notifications.py`, com deduplicação por (tenant_id, title, level) no mesmo dia. Notificações criadas para uso em warning/critical (em `/billing/me`), billing bloqueado (no webhook inbound) e override de billing (info). Endpoints: `GET /notifications/me` e `PATCH /notifications/{id}/read`. Frontend: item “Notificações” no header, página `/notifications` com lista e marcar como lida; páginas admin de auditoria em `/admin/audit` e `/admin/tenants/:id/audit`.

---

## 2. ARQUIVOS ALTERADOS

| Arquivo | Alteração |
|--------|-----------|
| `api/app/models.py` | `AuditLog`, `InternalNotification` |
| `api/app/audit.py` | **Novo** — `log_audit_event` |
| `api/app/notifications.py` | **Novo** — `create_internal_notification` (com dedupe) |
| `api/app/schemas.py` | `AuditLogOut`, `InternalNotificationOut` |
| `api/app/routers/admin_audit.py` | **Novo** — `GET /admin/audit` |
| `api/app/routers/admin_tenants.py` | Audit + notif em features/plan/override/agent; `GET /{tenant_id}/audit` |
| `api/app/routers/admin_plans.py` | Audit em update_plan, update_plan_features, update_plan_limits |
| `api/app/routers/billing.py` | Audit em webhook Stripe; notificações em billing_me (usage warning/critical) |
| `api/app/routers/notifications.py` | **Novo** — `GET /notifications/me`, `PATCH /notifications/{id}/read` |
| `api/app/main.py` | Registro dos routers audit e notifications; audit + notif no billing bloqueado (inbound) |
| `frontend/src/lib/api.ts` | Tipos e funções: audit (getAuditList, getTenantAudit), notifications (getNotificationsMe, markNotificationRead) |
| `frontend/src/components/AppHeader.tsx` | Link “Notificações” (desktop e mobile) |
| `frontend/src/pages/Notifications.tsx` | **Novo** — lista e marcar como lida |
| `frontend/src/pages/AdminAudit.tsx` | **Novo** — lista geral de auditoria |
| `frontend/src/pages/AdminTenantAudit.tsx` | **Novo** — auditoria do tenant |
| `frontend/src/main.tsx` | Rotas `/notifications`, `/admin/audit`, `/admin/tenants/:id/audit` |
| `frontend/src/pages/Profile.tsx` | Link “Auditoria” (admin) |
| `frontend/src/pages/AdminTenantDetail.tsx` | Link “Auditoria” do tenant |
| `api/tests/test_audit_notifications.py` | **Novo** — testes de audit e notificações (criação, filtro, dedupe) |

---

## 3. MODELAGEM

### AuditLog

- **Tabela:** `audit_logs`
- **Campos:** `id`, `tenant_id` (nullable), `user_id` (nullable), `action` (string, index), `resource_type` (string, index), `resource_id` (string nullable), `message` (text nullable), `payload` (JSON nullable), `created_at` (index).
- **Uso:** Registrar ações administrativas e operacionais de forma centralizada, sem alterar o fluxo principal em caso de falha.

### InternalNotification

- **Tabela:** `internal_notifications`
- **Campos:** `id`, `tenant_id` (nullable), `level` (info | warning | critical), `title`, `message`, `read` (boolean), `created_at`.
- **Uso:** Alertas operacionais exibidos no frontend; deduplicação por (tenant_id, title, level) no mesmo dia para evitar spam.

---

## 4. HELPERS

### log_audit_event(db, action, resource_type, resource_id=None, tenant_id=None, user_id=None, message=None, payload=None)

- Insere um registro em `AuditLog`. Em caso de exceção, faz log e rollback e **não propaga** o erro, para não quebrar o fluxo principal.

### create_internal_notification(db, tenant_id, level, title, message, dedupe_same_day=True)

- Cria registro em `InternalNotification`. Se `dedupe_same_day=True`, não cria outra com mesmo `tenant_id`, `title` e `level` no mesmo dia (UTC). Retorna o registro criado ou `None` (falha ou duplicata).

---

## 5. PONTOS AUDITADOS

| Onde | Action |
|------|--------|
| Admin: PATCH tenant features | `tenant_features_updated` |
| Admin: PATCH tenant plan | `tenant_plan_updated` |
| Admin: PATCH tenant billing override | `tenant_billing_override_updated` |
| Admin: POST tenant agent | `agent_created` |
| Admin: PATCH plan | `plan_updated` |
| Admin: PATCH plan features | `plan_features_updated` |
| Admin: PATCH plan limits | `plan_limits_updated` |
| Webhook Stripe: checkout.session.completed | `stripe_checkout_completed` |
| Webhook Stripe: subscription created/updated/deleted | `stripe_subscription_created` / `stripe_subscription_updated` / `stripe_subscription_deleted` |
| Inbound: resposta por billing bloqueado | `tenant_billing_blocked_inbound` |

---

## 6. API

### Auditoria (admin)

- **GET /admin/audit** — Lista eventos com query opcionais: `tenant_id`, `action`, `resource_type`, `limit`. Ordenação: `created_at` DESC. Acesso: `INBOX_OWNER_EMAIL`.
- **GET /admin/tenants/{tenant_id}/audit** — Mesmo formato, apenas do tenant. Acesso: admin.

### Notificações

- **GET /notifications/me** — Notificações do tenant do usuário autenticado, ordenadas por `created_at` DESC, limitadas (ex.: 20).
- **PATCH /notifications/{id}/read** — Marca como lida. Apenas se a notificação pertencer ao tenant do usuário (403 caso contrário).

---

## 7. FRONTEND

- **Header:** Link “Notificações” (desktop e menu mobile) para `/notifications`.
- **Página /notifications:** Lista de notificações com nível (info/warning/critical), título, mensagem, data e botão “Marcar lida” para não lidas.
- **Admin:** Em Perfil, link “Auditoria” para `/admin/audit`. Página `/admin/audit` com tabela (data, action, resource_type, mensagem, payload). Em detalhe do tenant, link “Auditoria” para `/admin/tenants/:id/audit`; página `AdminTenantAudit` com a mesma tabela apenas do tenant.

---

## 8. TESTES

- **test_audit_notifications.py:**  
  - `log_audit_event`: criação de evento com tenant/user; criação sem tenant/user.  
  - Filtro por tenant: dois tenants, dois eventos, filtro por `tenant_id` retorna apenas um.  
  - `create_internal_notification`: criação com level/title/message.  
  - Dedupe: duas chamadas no mesmo dia com mesmo (tenant_id, title, level) → apenas um registro.  
  - Títulos diferentes: duas notificações criadas.

---

## 9. COMPATIBILIDADE

- Sem auditoria anterior: nenhum ponto do código dependia de `AuditLog`; novos eventos passam a ser registrados. Falha em `log_audit_event` não derruba o fluxo (try/except + rollback).
- Sem notificações: frontend trata lista vazia; endpoints retornam array vazio. Novos modelos são criados por `Base.metadata.create_all` no startup.
- Admin e notificações continuam restritos a admin (email) e tenant do usuário; “mark read” só no próprio tenant.

---

## 10. LIMITES DESTA ETAPA

- Sem envio de e-mail ou WhatsApp; sem WebSocket para notificações em tempo real.
- Sem exportação de auditoria nem integração com SIEM/observabilidade externa.
- Sem permissões por role além do admin por e-mail.
- Filtros de auditoria são apenas por tenant_id, action e resource_type (sem intervalo de datas na API).

---

## 11. PRÓXIMO PASSO RECOMENDADO

- Filtro de auditoria por data (from/to) e paginação.
- Notificações em tempo real (WebSocket ou polling) e/ou envio por e-mail para níveis critical.
- Exportação de auditoria (CSV/JSON) para admin.
