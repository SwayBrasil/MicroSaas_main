# Análise completa da SWAY — Auditoria técnica e funcional

**Escopo:** Admin + User + Produto + Lacunas  
**Fonte:** Código real do repositório (backend + frontend)  
**Data:** Março 2025

---

## 1. RESUMO EXECUTIVO

A SWAY é uma plataforma SaaS multi-tenant em estágio **pré-produção / beta interno**. A base técnica é sólida: multi-tenant, roles (platform_admin, tenant_admin, member), feature flags, planos/limites, billing Stripe, convites por e-mail, auditoria, notificações, dashboards e fluxos de chat/CRM/takeover estão implementados e, na maior parte, isolados por tenant e protegidos por role. O que **falta** para ser “realmente funcional e vendável” é sobretudo: **consistência ponta a ponta** (ex.: branding /me vs TenantSettings), **persistência de Tasks** (hoje em memória), **unificação de fontes de dados** no frontend (api.ts vs lib/api.ts), **experiência clara para o member**, **observabilidade e operação** (logs, métricas, seeds de produção) e **fechamento de fluxos** (ex.: gestão de agents só via API admin, sem UI dedicada).

**Em uma frase:** a plataforma já entrega valor para admin e tenant_admin, com ressalvas; para o member a experiência existe mas está fragmentada; para produção faltam endurecimento operacional, consistência de dados e alguns fechamentos de fluxo.

---

## 2. INVENTÁRIO REAL DO SISTEMA

### 2.1 Backend

**Modelos (`api/app/models.py`):**

| Modelo | Uso |
|--------|-----|
| Tenant | Slug, name, status, settings (JSON). Relaciona users, agents, threads, features, plans, billing, settings. |
| TenantFeature | Feature flags por tenant (chat, crm, stats, tasks, kanban, etc.). |
| User | email, password_hash, tenant_id, role, is_active, session_invalid_before. |
| TenantUserInvite | Convite por e-mail: token, role, expires_at, accepted_at, cancelled_at. |
| Thread | Conversa: user_id, tenant_id, agent_id, human_takeover, lead_level/lead_score, meta (JSON). |
| Agent | Por tenant: nome, slug, whatsapp_*, prompt, welcome_message, settings. |
| Plan, PlanFeature, PlanLimit | Planos e limites (starter/pro/enterprise). |
| TenantPlan | Associação tenant → plano ativo (um ativo por tenant). |
| TenantLimitOverride | Override manual de limite por tenant. |
| TenantBilling | Stripe: customer_id, subscription_id, billing_status, grace_until, billing_override_*. |
| TenantSettings | Self-service: branding (brand_name, brand_logo_url, primary_color), SMTP, timezone, agent defaults. |
| AuditLog | action, resource_type, resource_id, tenant_id, user_id, message, payload. |
| InternalNotification | Por tenant: level, title, message, read. |
| Message | thread_id, role, content, is_human, media_*. |
| Contact, ContactTag, ContactNote, ContactReminder | CRM por thread (tags, notas, lembretes). |

**Não existe modelo Task:** tarefas estão em `routers/tasks.py` em memória (`_STORE` por user_id), perdidas no restart.

**Routers e prefixos:**

| Router | Prefixo | Observação |
|--------|---------|------------|
| takeover | `/threads` | takeover, human-reply (feature takeover). |
| tasks | `/tasks` | CRUD em memória; feature tasks. |
| crm | `/contacts` | CRUD contacts, tags, notes, reminders; feature crm; billing required em POST. |
| admin_tenants | `/admin/tenants` | Lista, detalhe, billing-state, override, audit, plan, features, users, invites, agents. |
| admin_plans | `/admin/plans` | Lista, detalhe, PATCH plan/features/limits. |
| billing | `/billing` | GET /me, checkout-session, portal-session. |
| admin_audit | `/admin/audit` | Lista global; GET /tenants/{id} por tenant. |
| notifications | `/notifications` | GET /me, PATCH /:id/read. |
| invite_auth | (nenhum) | GET/POST `/auth/invite/{token}` (público). |
| dashboard | `/dashboard` | GET /platform (platform_admin), GET /tenant (user). |
| tenant_settings | `/tenant` | GET/PATCH /settings, POST /settings/test-email (tenant_admin). |
| analytics | `/analytics` | GET /tenant (período; tenant do user). |

**Endpoints em `main.py` (fora dos routers):**

- `POST /auth/login`, `POST /auth/logout`
- `GET /me` (user, tenant, features, plan, limits, role, branding)
- `GET/POST/PATCH/DELETE /threads`, `GET/POST /threads/:id/messages`, `GET /threads/:id/stream`
- `GET /stats` (escopo tenant/user; feature stats)
- Webhooks: Meta, Twilio, Z-API, Stripe; proxy mídia; health/debug
- Seed/migrações via `GET /debug/seed` (e funções de fix)

**Helpers críticos:**

- **auth.py:** JWT, get_current_user, require_platform_admin, require_tenant_admin, require_can_manage_tenant, require_feature, invalidate_user_sessions.
- **plans.py:** get_active_plan_for_tenant, get_effective_tenant_features, get_effective_tenant_limits, get_tenant_usage, get_tenant_usage_vs_limits, get_tenant_usage_alerts, check_tenant_limit_* (agents, users, threads_month, messages_month, contacts).
- **audit.py:** log_audit_event (não propaga falha).
- **notifications.py:** create_internal_notification (dedupe mesmo dia).
- **invite_email.py:** send_user_invite_email (SMTP env ou log), send_email_with_config (SMTP do tenant).
- **analytics_tenant.py:** get_tenant_analytics (threads, messages, contacts, activity no período).
- **billing (routers/billing.py):** get_tenant_billing_state, check_billing_not_blocked, require_active_subscription, sync Stripe → TenantBilling/TenantPlan.

**Enforcement:**

- Limites: check_tenant_limit_* em criação de agent, user, invite, thread, message, contact.
- Billing: require_active_subscription em criação de thread, envio de mensagem e criação de contato; check_billing_not_blocked em ações admin relevantes.
- Feature: require_feature("chat"|"crm"|"stats"|"tasks"|"kanban"|"takeover") nos endpoints correspondentes.
- Role: require_platform_admin (admin global), require_can_manage_tenant (tenant ou platform).

**Seeds / startup:**

- `Base.metadata.create_all` no arranque.
- Migrações sob demanda (PostgreSQL): threads.meta, colunas de takeover, tenant_id/agent_id em users/threads/contacts.
- Seed via `/debug/seed`: tenant default, agents, planos (starter/pro/enterprise), TenantPlan, usuários (Admin, dev, member), TenantFeature. Invites e TenantSettings não são criados no seed; primeiro tenant vem do seed.

**Integrações:**

- Stripe: checkout, portal, webhook (subscription/customer events). Opcional (503 se não configurado).
- SMTP: env global para convites; tenant via TenantSettings para test-email e (se usado) convites com SMTP do tenant.
- Meta / Twilio / Z-API: webhooks em main.py para mensagens; envio via providers.

**Auditoria:** log_audit_event em login, logout, billing override, plan update, invites, criação de user, Stripe events, etc.

**Notificações:** create_internal_notification em billing/usage alerts e em override; listagem e marcar como lida em `/notifications/me`.

---

### 2.2 Frontend

**Páginas (`frontend/src/pages/`):**

| Página | Rota | Guard / condição |
|--------|------|-------------------|
| Login | `/login` | Pública |
| Invite | `/invite/:token` | Pública |
| Chat | `/chat` | ProtectedRoute |
| Contacts | `/contacts` | ProtectedRoute + FeatureGuard(crm) |
| ContactDetail | `/contacts/:threadId` | ProtectedRoute + FeatureGuard(crm) |
| Kanban | `/kanban` | ProtectedRoute + FeatureGuard(kanban) |
| Tasks | `/tasks` | ProtectedRoute + FeatureGuard(tasks) |
| Profile | `/profile` | ProtectedRoute |
| Billing | `/billing` | ProtectedRoute |
| Notifications | `/notifications` | ProtectedRoute |
| Dashboard | `/dashboard` | ProtectedRoute + FeatureGuard(stats) |
| Settings | `/settings` | ProtectedRoute (UI bloqueia se não tenant_admin) |
| Analytics | `/analytics` | ProtectedRoute + FeatureGuard(stats) |
| AdminDashboard | `/admin/dashboard` | ProtectedRoute + PlatformAdminGuard |
| AdminTenants | `/admin/tenants` | ProtectedRoute + PlatformAdminGuard |
| AdminTenantDetail | `/admin/tenants/:id` | ProtectedRoute + TenantDetailGuard |
| AdminTenantAudit | `/admin/tenants/:id/audit` | ProtectedRoute + TenantDetailGuard |
| AdminAudit | `/admin/audit` | ProtectedRoute + PlatformAdminGuard |
| AdminPlans | `/admin/plans` | ProtectedRoute + PlatformAdminGuard |
| AdminPlanDetail | `/admin/plans/:id` | ProtectedRoute + PlatformAdminGuard |

**Guards:**

- **ProtectedRoute:** exige token; redireciona para `/login` se não autenticado.
- **FeatureGuard(featureKey):** usa `useAuth().features[featureKey]`; redireciona para fallback (ex.: `/chat`) se feature desligada.
- **PlatformAdminGuard:** exige `role === "platform_admin"`.
- **TenantDetailGuard:** exige platform_admin **ou** (tenant_admin e `tenant.id === :id`).

**Componentes centrais:** AppHeader (menu por features + billing, notifications, profile), FeatureGuard, PlatformAdminGuard, TenantDetailGuard, Page, ChatLayout, etc.

**Menus (AppHeader):** Chat, Contatos, Kanban, Tarefas, Assinatura, Notificações, Minha conta — conforme features e sempre billing/notifications. Dashboard, Settings e Analytics **não** estão no header; acesso via Profile (links por role) ou URL direta.

**Dependências de feature flag (frontend):** stats → dashboard, analytics; crm → contacts; kanban → kanban; tasks → tasks; chat → exibição do link Chat (rota sempre acessível se autenticado).

**Duplicidade de API:** Existem `api.ts` (axios, `/stats`, listThreads, getTenantDashboard, etc.) e `lib/api.ts` (fetch, getMe, login, billing, admin, invites, settings, analytics). Dashboard e Profile usam `api.ts`; Login, Billing, Settings, Admin, Invites usam `lib/api.ts`. Fonte de verdade de rotas é `main.tsx`; `App.tsx` não é usado como roteador.

---

## 3. O QUE CADA PAPEL CONSEGUE FAZER

### 3.1 platform_admin

- **Gestão de tenants:** Listar tenants, abrir detalhe de qualquer tenant, ver billing-state (billing, usage, limits, alerts), alterar plano do tenant, aplicar billing override (force_active / force_blocked).
- **Gestão de planos:** Listar planos, editar plano (nome, etc.), PATCH features e limits por plano.
- **Gestão de features por tenant:** PATCH `/admin/tenants/{id}/features` (apenas platform_admin no código).
- **Gestão de usuários do tenant:** Ver lista, criar user (direct), criar convite, listar/cancelar/reenviar convites, desativar/reativar usuário, alterar role.
- **Agents:** POST criar agent no tenant (com limite max_agents e billing não bloqueado).
- **Dashboards:** Dashboard global (/admin/dashboard): totais, billing, alertas, convites, atividade recente, tenants que precisam de atenção.
- **Auditoria:** Listar audit global (com filtro tenant_id opcional) e audit por tenant.
- **Billing:** Ver dados de qualquer tenant; override de status. Checkout/portal são por tenant (feito pelo próprio tenant).
- **Limitações:** Nenhuma tela de “criação de tenant” (tenant vem do seed ou criação manual no banco). Gestão de agents é só criar; edição/remoção de agent não está mapeada em rotas admin no inventário (existe POST, não há PATCH/DELETE explícitos no router admin_tenants).

### 3.2 tenant_admin

- **Dashboard do tenant:** GET /dashboard/tenant (totais, billing_state, usage, usage_vs_limits, users, agents, threads, contacts, recent_activity, notifications). Acesso pela página Dashboard (feature stats) ou link no Profile.
- **Users do tenant:** Acessar “Este tenant” (/admin/tenants/:id) quando `tenant.id === :id` (TenantDetailGuard). Listar users, criar user direto, criar/cancelar/reenviar convites, desativar/reativar usuário, alterar role.
- **Configurações:** Settings (/settings): branding (brand_name, logo, cores), SMTP, timezone, language, notificações, defaults do agente. Testar e-mail. Backend: GET/PATCH /tenant/settings, POST /tenant/settings/test-email (require_tenant_admin).
- **Analytics:** Página Analytics (feature stats): métricas do tenant por período (threads, messages, contacts, activity).
- **Billing:** Ver e usar Billing (checkout/portal) como qualquer user do tenant; gestão de assinatura no Stripe.
- **Auditoria:** Ver audit do próprio tenant em /admin/tenants/:id/audit.
- **Limites:** Respeitados pelo backend (max_internal_users, max_agents, etc.); sem UI específica de “quota” além do que aparece no dashboard e na página de billing.
- **O que não consegue:** Alterar plano do tenant (só platform_admin), alterar features do tenant (PATCH features é require_platform_admin), billing override. Não há UI para gestão de agents (criar/editar/remover) no fluxo tenant_admin; apenas platform_admin pode criar agent via API.

### 3.3 member

- **Chat:** Listar e abrir threads do tenant, enviar mensagens, takeover (se feature takeover), ver lead level/score.
- **Contacts:** Se feature crm: listar contatos, abrir detalhe por thread, tags, notas, lembretes.
- **Kanban:** Se feature kanban: visão por lead level.
- **Tasks:** Se feature tasks: CRUD de tarefas (persistidas só em memória no backend).
- **Dashboard:** Se feature stats: mesma página Dashboard (threads, stats, tenant dashboard); getStats chama GET /stats (escopo tenant).
- **Analytics:** Se feature stats: página Analytics (dados do tenant).
- **Billing:** Ver página Billing (plano, uso, limites, checkout/portal).
- **Notifications:** Listar e marcar como lidas.
- **Profile:** Ver perfil e links (Configurações do tenant, Este tenant, Analytics) que só fazem sentido para tenant_admin; para member aparecem apenas links que não exigem tenant_admin (ex.: não vê Settings útil).
- **O que não consegue:** Acessar /admin/tenants (PlatformAdminGuard ou TenantDetailGuard para outro tenant), Settings (backend 403 e frontend mostra “Acesso restrito”), criar convites/users, alterar features/plano/billing override. Experiência do member é “usar chat/CRM/tasks/kanban e ver billing/notifications”; falta um fluxo claro “só para member” (ex.: onboarding ou home dedicada).

---

## 4. MATRIZ DE FUNCIONALIDADES

| Área | Existe? | Backend pronto? | Frontend pronto? | Funciona ponta a ponta? | Observações |
|------|---------|-----------------|------------------|--------------------------|-------------|
| Login | Sim | Sim | Sim | Sim | Redirect por tenant; bloqueio se inativo. |
| Logout | Sim | Sim | Sim | Sim | Invalida sessão (session_invalid_before). |
| Revogação de sessão | Sim | Sim | Parcial | Sim | Backend invalida tokens; frontend limpa token em 401/403 (lib/api). |
| Desativação de usuário | Sim | Sim | Sim | Sim | Deactivate/reactivate; login 403 se inativo. |
| Roles | Sim | Sim | Sim | Sim | platform_admin, tenant_admin, member; guards e Depends. |
| Tenants | Sim | Sim | Sim | Parcial | Listagem e detalhe; criação de tenant só seed/manual. |
| Plans | Sim | Sim | Sim | Sim | CRUD admin; associado a tenant via TenantPlan. |
| Billing | Sim | Sim | Sim | Sim | /billing/me, checkout, portal; Stripe opcional (503 se ausente). |
| Billing override | Sim | Sim | Sim | Sim | force_active / force_blocked por platform_admin. |
| Grace period | Sim | Sim | N/A | Sim | Lógico em get_tenant_billing_state; UI mostra estado. |
| Invites | Sim | Sim | Sim | Sim | Criar, listar, cancelar, reenviar; e-mail env ou TenantSettings. |
| Aceitar convite | Sim | Sim | Sim | Sim | Página Invite por token; cria user e retorna JWT. |
| Users do tenant | Sim | Sim | Sim | Sim | Lista, criar user, deactivate, reactivate, role. |
| Tenant settings | Sim | Sim | Sim | Parcial | Branding/SMTP no TenantSettings; /me usa tenant.settings (JSON) para branding — fontes distintas. |
| SMTP test | Sim | Sim | Sim | Sim | POST /tenant/settings/test-email. |
| Branding | Sim | Parcial | Sim | Parcial | Settings grava TenantSettings; /me lê tenant.settings['branding']; header usa tenant.branding do /me — pode não refletir Settings. |
| Dashboards | Sim | Sim | Sim | Sim | Platform e tenant; Dashboard usa getStats + getTenantDashboard. |
| Analytics | Sim | Sim | Sim | Sim | GET /analytics/tenant por período. |
| Notifications | Sim | Sim | Sim | Sim | Listagem e marcar lida; criação automática (billing/usage). |
| Audit | Sim | Sim | Sim | Sim | Global e por tenant; admin e tenant_admin (próprio tenant). |
| Feature flags | Sim | Sim | Sim | Sim | Plan + TenantFeature; override por platform_admin; frontend FeatureGuard. |
| Tasks | Sim | Parcial | Sim | Não | Backend em memória; perda no restart; não multi-tenant persistente. |
| Kanban | Sim | Sim | Sim | Sim | Threads por lead level; feature kanban. |
| CRM | Sim | Sim | Sim | Sim | Contacts, tags, notes, reminders; limite max_contacts. |
| Chat | Sim | Sim | Sim | Sim | Threads, messages, stream; require_active_subscription em criar thread e enviar mensagem. |
| Takeover | Sim | Sim | Sim | Sim | human_takeover, human-reply; feature takeover. |
| Billing page | Sim | Sim | Sim | Sim | Dados do tenant; checkout/portal. |
| Admin dashboard | Sim | Sim | Sim | Sim | Platform totals, alerts, attention tenants. |
| Platform dashboard | Sim | Sim | Sim | Sim | GET /dashboard/platform. |
| Tenant dashboard | Sim | Sim | Sim | Sim | GET /dashboard/tenant; usado na página Dashboard. |

---

## 5. ANÁLISE DE MATURIDADE

| Área | Classificação | Motivo |
|------|----------------|--------|-------|
| Auth | Maduro | Login/logout, JWT, roles, is_active, session_invalid_before, redirect. |
| Multi-tenant | Maduro | tenant_id em users, threads, contacts, agents; filtros consistentes nos routers. |
| Roles | Maduro | VALID_ROLES, require_*, TenantDetailGuard, platform vs tenant_admin. |
| Admin global | Usável com ressalvas | Falta criação de tenant por UI; gestão de agents só criar; resto operável. |
| Admin tenant | Usável com ressalvas | Dashboard, users, invites, settings, audit; agents só via API admin. |
| Member experience | Parcial | Chat/CRM/tasks/kanban funcionam; tasks não persistem; falta narrativa clara “só member”. |
| Billing | Maduro | Stripe opcional, grace, override, enforcement em thread/message/contact. |
| Invites | Maduro | Criar/aceitar/cancelar/reenviar; e-mail env ou tenant SMTP; limite max_internal_users. |
| Dashboards | Maduro | Platform e tenant com dados reais; alertas e atenção. |
| Analytics | Maduro | Período, threads/messages/contacts/activity; Fase 18. |
| Settings | Usável com ressalvas | TenantSettings completo; branding no /me ainda pode vir de tenant.settings (inconsistência). |
| Notificações | Maduro | Criação automática, listagem, marcar lida; dedupe. |
| Auditoria | Maduro | log_audit_event em pontos críticos; listagem global e por tenant. |
| Frontend geral | Usável com ressalvas | Rotas e guards corretos; duas bases de API (api.ts vs lib/api.ts); App.tsx morto. |
| Integração externa | Parcial | Stripe e SMTP configuráveis; WhatsApp (Meta/Twilio/Z-API) presente mas dependente de env. |
| Seed/dev bootstrap | Usável com ressalvas | Seed cria tenant, planos, users; sem fluxo “novo tenant” self-service; debug routes expostos. |

---

## 6. GAPS REAIS PARA FICAR FUNCIONAL

### 6.1 Gaps críticos

- **Tasks em memória:** Tarefas são perdidas no restart e não são multi-tenant em banco; para produção é necessário modelo Task e persistência.
- **Branding /me vs TenantSettings:** O que o usuário configura em Settings (brand_name, brand_logo_url, primary_color) não é necessariamente o que o /me devolve (tenant.settings['branding']). Unificar: /me deve usar TenantSettings para branding quando existir (ou migrar tenant.settings para TenantSettings).
- **Criação de tenant:** Não há fluxo self-service nem tela admin para “criar tenant”; primeiro tenant vem do seed. Para multi-tenant real é crítico ter criação (admin ou signup) e onboarding.

### 6.2 Gaps importantes

- **Gestão de agents:** Só “criar” agent via API admin; sem UI de listagem/edição/remoção para tenant_admin (e possivelmente para platform_admin).
- **Duplicidade de API no frontend:** Dois clientes (api.ts e lib/api.ts) e duas fontes de verdade (ex.: getMe vs getProfile); consolidar e usar um só (ex.: lib/api.ts) com tratamento de 401/403 consistente.
- **Member:** Falta uma “home” ou onboarding claro para member; hoje é um conjunto de páginas (chat, contacts, etc.) sem fio condutor explícito.
- **Rota profile/me no backend:** routers/profile.py (GET /me, /stats/usage, /activities) **não** está incluída em main.py; /me está em main.py. Se algo depender de /stats/usage ou /activities, esses endpoints não existem na app atual.

### 6.3 Gaps de UX

- **Dashboard/Settings/Analytics fora do menu:** Acesso só por Profile ou URL; member pode não descobrir Dashboard ou Analytics.
- **Mensagens de erro/feedback:** Nem todos os fluxos têm mensagens claras ou recuperação (ex.: Stripe 503, falha de convite).
- **Consistência visual e copy:** Melhorar labels e fluxos para “admin da plataforma” vs “admin do tenant” vs “membro”.

### 6.4 Gaps operacionais

- **Logs e observabilidade:** Logging básico existe; falta padrão estruturado, métricas (ex.: Prometheus) e rastreio (ex.: request_id).
- **Seeds de produção:** Seed atual é dev (Admin, dev, member); falta script ou fluxo para ambiente prod (sem usuários fixos, tenant inicial configurável).
- **Debug routes:** `/debug/seed`, `/debug/fix-*` expostos; em produção devem ser desativados ou protegidos.
- **Deploy e ambiente:** Documentação e receita de deploy (env, DB, Stripe, SMTP) para produção.

### 6.5 Gaps comerciais

- **Self-service completo:** Tenant_admin ainda depende de platform_admin para plano e features; para produto vendável pode ser desejável plano auto-atribuído no signup (com ou sem trial).
- **Onboarding do cliente:** Fluxo guiado pós-criação de tenant (primeiro login, configurar branding, primeiro agent, convites).
- **Governança de cobrança:** Stripe está integrado; falta definir política clara de trial, grace e comunicação (e-mails de cobrança, avisos de limite).
- **Valor claro para o member:** Comunicar no produto “o que o member ganha” (atendimento, CRM, tarefas) e simplificar o primeiro uso.

---

## 7. ANÁLISE DE SEGURANÇA E ISOLAMENTO

**O que está sólido:**

- **Isolamento por tenant:** Threads, messages, contacts, notifications, audit, analytics, dashboard tenant, billing, settings e invites são filtrados por `user.tenant_id` (ou tenant_id do path validado por require_can_manage_tenant). Não há listagem “global” de dados de outro tenant para member/tenant_admin.
- **Enforcement por role:** Rotas admin globais usam require_platform_admin; rotas de detalhe do tenant usam require_can_manage_tenant (platform ou tenant_admin do próprio tenant). Frontend usa PlatformAdminGuard e TenantDetailGuard.
- **Proteção de rotas sensíveis:** Billing override, PATCH plan, PATCH features são platform_admin; tenant_settings e dashboard/tenant são tenant_admin ou acima.
- **Desativação e revogação:** is_active e session_invalid_before; logout invalida sessão; login retorna 403 se inativo.
- **Convites:** Token único, expiração, cancelamento; aceitar verifica limite max_internal_users e e-mail não duplicado.
- **Billing e limites:** check_billing_not_blocked e check_tenant_limit_* são usados nos pontos de criação (thread, message, contact, user, invite, agent).

**O que está aceitável:**

- **Endpoints públicos:** Apenas login (POST), invite validate/accept e webhooks (Meta, Twilio, Z-API, Stripe). Webhooks devem validar assinatura/secret (Stripe e demais conforme código).
- **JWT:** iat usado para revogação; exp e secret configuráveis. Trocar JWT_SECRET em produção.

**O que merece atenção:**

- **Frontend só escondendo vs backend:** Todas as ações sensíveis verificadas no backend (role e tenant); o frontend esconde links por role/feature, o que é correto como UX, mas a segurança não depende disso.
- **Debug routes:** Remover ou proteger em produção para evitar execução acidental de seed/fix.
- **Tokens de convite:** Token em URL; garantir HTTPS e que o link não vaze (e-mail seguro).
- **TenantSettings smtp_password:** Não retornado em API; envio de teste usa credenciais em memória — adequado.

---

## 8. O QUE FALTA PARA ADMIN, TENANT_ADMIN E MEMBER

### 8.1 Admin (platform_admin)

- Criar tenant pela UI (ou fluxo signup) em vez de só seed/manual.
- Listar/editar/remover agents por tenant na UI (hoje só criar via API).
- Operar sem depender de rotas `/debug/*` para seed/fix.
- Ter visão clara de “próximos passos” (ex.: tenants sem plano, com billing past_due).

### 8.2 Tenant admin

- Gerenciar agents pela UI (criar/editar/remover) no contexto do próprio tenant.
- Ver e entender limites de uso (quota) em um só lugar, além do dashboard.
- Garantir que branding configurado em Settings apareça de fato no header e no /me (unificar com backend).

### 8.3 Member

- Uma “home” ou primeiro passo claro (ex.: “Suas conversas” ou “Atividade recente”) em vez de depender de descobrir Chat/Dashboard.
- Tasks que persistam (modelo e API em banco).
- Mensagens e fluxos que deixem claro o valor (ex.: “Aqui você atende clientes”, “Veja contatos e tarefas”).

---

## 9. PRIORIZAÇÃO DO QUE FALTA

### Prioridade 1 — Indispensável

| Item | Área | Impacto | Motivo |
|------|------|--------|--------|
| Unificar branding /me com TenantSettings | Settings / Auth | Evita confusão e “configuração que não aparece” | Hoje o header e título podem não refletir o que foi salvo em Settings. |
| Persistir Tasks em banco (modelo + API) | Tasks | Dados não se perdem no restart; multi-tenant | Tasks são parte do produto; em memória não é aceitável para produção. |
| Criação de tenant (admin ou signup) | Multi-tenant | Permite ter mais de um tenant sem tocar em banco | Sem isso, só o tenant do seed existe; produto não escala. |
| Remover ou proteger debug/seed em produção | Operação | Evita execução acidental e vazamento de lógica | Rotas de debug não devem estar abertas em prod. |

### Prioridade 2 — Necessária para operação boa

| Item | Área | Impacto | Motivo |
|------|------|--------|--------|
| Consolidar frontend API (api.ts vs lib/api.ts) | Frontend | Manutenção e comportamento único em 401/403 | Reduz bugs e duplicação; logout/redirect consistentes. |
| UI de gestão de agents (listar/editar para tenant ou platform) | Admin / Tenant | Operação sem depender de API direta | Fecha o ciclo “criar agent” e configurar. |
| Home/onboarding para member | UX | Member entende o valor e o primeiro passo | Melhora adoção e clareza do produto. |
| Seed/bootstrap de produção (sem users fixos) | Operação | Deploy limpo e repetível | Evita senhas e tenants de dev em prod. |

### Prioridade 3 — Evolução importante

| Item | Área | Impacto | Motivo |
|------|------|--------|--------|
| Dashboard/Settings/Analytics no menu (ou descoberta clara) | UX | Acesso mais óbvio para tenant_admin | Menos dependência do Profile. |
| Política e comunicação de billing (trial, grace, e-mails) | Comercial | Menos atrito e chargebacks | Governança e expectativa do cliente. |
| Métricas e logs estruturados | Operação | Diagnóstico e monitoramento | Facilita suporte e SLA. |
| Tenant_admin poder trocar plano (ou self-service de plano) | Comercial | Menos dependência do platform_admin | Produto mais self-service. |

---

## 10. AVALIAÇÃO FINAL

**A SWAY hoje está em qual estágio?**  
**Beta interno / pré-produção.** A arquitetura e os fluxos principais (auth, multi-tenant, roles, billing, invites, dashboards, chat, CRM, auditoria) estão implementados e coerentes com o código. Falta endurecimento operacional, consistência de dados (branding, tasks) e fechamento de alguns fluxos (criação de tenant, gestão de agents, experiência do member) para ser considerada “pronta para produção com monitoramento”.

Respostas diretas:

- **Ela já é funcional?** Sim, para uso interno e demonstração: admin e tenant_admin conseguem operar; member consegue usar chat, CRM, tarefas (voláteis), billing e notificações.
- **Ela já é vendável?** Parcialmente: falta self-service completo (criação de tenant, plano), onboarding e clareza de valor para o cliente final (member).
- **Ela já é operável?** Com ressalvas: um operador consegue gerenciar tenants e planos; depende de seed/manual para novos tenants e de cuidado com rotas de debug.
- **Ela já é segura o suficiente?** Sim para isolamento e roles; desde que JWT e secrets sejam configurados e debug routes desativados em produção.
- **Ela já está pronta para clientes reais?** Ainda não: tasks voláteis, branding inconsistente e ausência de fluxo de criação de tenant e onboarding são bloqueadores para “colocar cliente real” sem intervenção manual.
- **O que falta para ter confiança de vender como plataforma?** Resolver os itens de Prioridade 1 (branding, tasks persistidas, criação de tenant, debug em prod), fechar gestão de agents na UI e definir onboarding e política de billing; depois evoluir com Prioridade 2 e 3 (consolidar frontend, home do member, operação e self-service de plano).

---

*Documento gerado com base exclusiva no código do repositório (api/app e frontend/src). Nenhuma implementação foi feita; apenas análise e diagnóstico.*
