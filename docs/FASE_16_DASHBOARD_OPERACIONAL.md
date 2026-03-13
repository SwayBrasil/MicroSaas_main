# Fase 16 — Dashboard operacional (admin global + tenant)

## 1. RESUMO EXECUTIVO

Foi implementado um **dashboard operacional** em duas visões:

- **Dashboard global (`GET /dashboard/platform`):** Apenas `platform_admin`. Totais (tenants, ativos, usuários, agentes, threads, contatos), contagem por status de billing (active, trialing, past_due, canceled, blocked), número de tenants com alertas warning/critical, convites (pendentes, expirados, aceitos nos últimos 7 dias), atividade recente (últimos 20 AuditLog) e lista de “tenants que precisam de atenção” (billing bloqueado, alerta critical ou muitos convites expirados).
- **Dashboard do tenant (`GET /dashboard/tenant`):** Usuário autenticado; dados sempre do `user.tenant_id` (não aceita `tenant_id` por query). Retorna tenant, plan, billing, billing_state, usage, usage_vs_limits, usage_alerts, usuários (total, ativos, inativos, convites pendentes), agentes, threads (total e do mês), contatos, atividade recente do tenant (20) e notificações (10).

**Frontend:**  
- **Tenant:** Página `/dashboard` (FeatureGuard `stats`) com seção “Visão do workspace” no topo: cards (plano, billing, usuários, agentes, contatos, threads/mês), uso vs limites com destaque warning/critical, banners de grace/blocked, convites pendentes, atividade recente e notificações.  
- **Global:** Página `/admin/dashboard` (PlatformAdminGuard): cards globais, resumo de billing, convites, tenants que precisam de atenção e atividade recente.  
- **Navegação:** Em Perfil, para `platform_admin` foi adicionado o link “Dashboard da plataforma” para `/admin/dashboard`. Rota `/dashboard` disponível em `main.tsx` com FeatureGuard `stats`.

---

## 2. ARQUIVOS ALTERADOS

| Arquivo | Alteração |
|--------|-----------|
| `api/app/routers/dashboard.py` | **Novo** — GET /dashboard/platform, GET /dashboard/tenant |
| `api/app/schemas.py` | Schemas PlatformDashboardTotals, PlatformDashboardBilling, PlatformDashboardUsageAlerts, PlatformDashboardInvites, DashboardRecentActivityItem, TopAttentionTenantItem, PlatformDashboardOut, TenantDashboardTenant, TenantDashboardUsers/Agents/Threads/Contacts, TenantDashboardOut |
| `api/app/main.py` | Inclusão do router `dashboard_router` |
| `frontend/src/lib/api.ts` | Tipos e funções getTenantDashboard(), getPlatformDashboard() |
| `frontend/src/api.ts` | getTenantDashboard(), tipo TenantDashboardData (axios) |
| `frontend/src/pages/Dashboard.tsx` | Estado e carga de getTenantDashboard(); seção “Visão do workspace” (cards, uso, banners, convites, atividade, notificações) |
| `frontend/src/pages/AdminDashboard.tsx` | **Novo** — Página dashboard global |
| `frontend/src/main.tsx` | Rota /dashboard (FeatureGuard stats), rota /admin/dashboard (PlatformAdminGuard), import Dashboard e AdminDashboardPage |
| `frontend/src/pages/Profile.tsx` | Link “Dashboard da plataforma” para /admin/dashboard |
| `api/tests/test_dashboard_fase16.py` | **Novo** — Testes de agregação e payload tenant/sem tenant |
| `docs/FASE_16_DASHBOARD_OPERACIONAL.md` | **Novo** — Este documento |

---

## 3. BACKEND

- **Endpoints**
  - `GET /dashboard/platform`: `require_platform_admin`. Resposta: totals, billing, usage_alerts, invites, recent_activity, top_attention_tenants.
  - `GET /dashboard/tenant`: `get_current_user`; usa apenas `user.tenant_id` (não recebe tenant_id na URL/query). Resposta: tenant, plan, billing, billing_state, usage, usage_vs_limits, usage_alerts, users, agents, threads, contacts, recent_activity, notifications.

- **Métricas globais**
  - Totais: contagem de Tenant (total, active por status), User, Agent, Thread, Contact.
  - Billing: contagem de TenantBilling por billing_status (active, trialing, past_due, canceled); “blocked” = quantidade de tenants com `get_tenant_billing_state(..., tenant_id)["should_block"] == True`.
  - Alertas: para cada tenant, `get_tenant_usage_alerts(db, tenant_id)`; warning_tenants = tenants com pelo menos um alerta warning; critical_tenants = idem critical.
  - Convites: pendentes (não aceitos, não expirados, não cancelados), expirados (não aceitos, expirados, não cancelados), accepted_recent (accepted_at nos últimos 7 dias).
  - Recent activity: últimos 20 AuditLog, ordenação desc.
  - Top attention: lista de tenants com billing bloqueado, ou com alerta critical, ou com ≥ 3 convites expirados; campo `problem`: billing_blocked | critical_alert | expired_invites.

- **Métricas tenant**
  - Reuso de `get_tenant_usage`, `get_tenant_usage_vs_limits`, `get_tenant_usage_alerts`, `get_tenant_billing_state`, `get_active_plan_for_tenant`.
  - Contagem de usuários (total, ativos por is_active, pendentes de convite), agentes, threads (total via query, mês via usage), contatos via usage.
  - Atividade: AuditLog filtrado por tenant_id, últimos 20.
  - Notificações: InternalNotification por tenant_id, últimas 10.

---

## 4. FRONTEND

- **Páginas**
  - **Dashboard tenant (`/dashboard`):** Existente; adicionada no topo a seção “Visão do workspace” que chama `getTenantDashboard()` (api.ts). Exibe cards (plano, billing, usuários, agentes, contatos, threads/mês), uso vs limites com cores por nível (warning/critical), banners de grace e blocked, convites pendentes, lista de atividade recente e notificações. Só aparece quando há `tenant` no payload.
  - **Dashboard global (`/admin/dashboard`):** Nova página; chama `getPlatformDashboard()` (lib/api). Exibe totais, resumo de billing, alertas de uso, convites, tabela “Tenants que precisam de atenção” (com link para o tenant) e lista de atividade recente.

- **Guards e navegação**
  - `/dashboard`: ProtectedRoute + FeatureGuard `stats` (fallback /chat).
  - `/admin/dashboard`: ProtectedRoute + PlatformAdminGuard.
  - Em Perfil, para usuário platform_admin: link “Dashboard da plataforma” → `/admin/dashboard`.
  - Rota `/dashboard` registrada em `main.tsx` para acesso ao dashboard do tenant.

---

## 5. SEGURANÇA

- **Dashboard global:** Acesso somente com `require_platform_admin`; nenhum dado de outro tenant é exposto além de agregações e lista de “atenção”.
- **Dashboard tenant:** Não recebe `tenant_id` por query/path; usa exclusivamente `user.tenant_id` do usuário autenticado, evitando vazamento entre tenants.

---

## 6. TESTES

- **Arquivo:** `api/tests/test_dashboard_fase16.py`
- **Cobertura:** Verificação de que as agregações globais (contagens) existem; tenant sem tenant_id retorna payload com tenant=null; tenant com dados retorna payload coerente (tenant, users, agents, threads, contacts).

---

## 7. COMPATIBILIDADE

- Nenhum endpoint existente foi alterado ou removido.
- Novas rotas e novos dados opcionais no frontend; tenant sem dados ou sem feature `stats` continua com comportamento anterior (dashboard vazio ou redirecionamento).
- Helpers já existentes (get_tenant_usage, get_tenant_billing_state, etc.) foram reutilizados sem alteração de assinatura.

---

## 8. LIMITES DA ETAPA

- Sem gráficos complexos, BI externo, cache distribuído, websockets ou exportação.
- Top attention usa regra fixa (blocked, critical, ≥3 convites expirados); não há filtros avançados nem métricas financeiras detalhadas.
- Dashboard do tenant depende da feature `stats` para exibir a página; a seção “Visão do workspace” depende de o backend retornar tenant (usuário com tenant_id).

---

## 9. PRÓXIMO PASSO RECOMENDADO

- Opcional: cache de curta duração para agregações do dashboard global (ex.: 1–5 min) para reduzir carga em muitos tenants.
- Evoluir “tenants que precisam de atenção” com mais critérios ou priorização.
- Adicionar filtros por período na atividade recente ou métricas por intervalo (ex.: últimos 7/30 dias).
- Preparar base para analytics e BI (agregações por dia, exportação CSV, etc.).
