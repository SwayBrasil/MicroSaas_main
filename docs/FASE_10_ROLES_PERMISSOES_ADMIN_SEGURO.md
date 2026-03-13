# Fase 10 — Roles, permissões por tenant e administração segura

## 1. RESUMO EXECUTIVO

Foi implementada a base de **papéis e permissões** da plataforma SWAY:

- **Roles:** Cada usuário tem um papel explícito: `platform_admin`, `tenant_admin` ou `member`. O campo `role` foi adicionado ao modelo `User` (nullable para compatibilidade). A migração de seed atribui `platform_admin` ao usuário com e-mail `INBOX_OWNER_EMAIL`, `tenant_admin` aos usuários existentes com tenant e `member` aos demais. O fallback para usuários sem role (ou role inválido) é `member`; o usuário com e-mail igual a `INBOX_OWNER_EMAIL` é tratado como `platform_admin` mesmo antes da migração.
- **Permissões:** Helpers centralizados em `auth.py`: `require_platform_admin` (apenas platform_admin), `require_tenant_admin` (platform_admin ou tenant_admin), `require_can_manage_tenant` (platform_admin para qualquer tenant; tenant_admin apenas para o próprio tenant). As rotas administrativas globais (lista de tenants, auditoria global, planos, override de billing, troca de plano) usam `require_platform_admin`. As rotas que operam sobre um tenant específico (criar agente, listar/atualizar usuários do tenant) usam `require_can_manage_tenant`, permitindo que o tenant_admin gerencie o próprio tenant.
- **Frontend:** O auth context passa a expor `role`, `is_platform_admin` e `is_tenant_admin`. Hooks `useRole()`, `useIsPlatformAdmin()` e `useIsTenantAdmin()`. Links de admin (Auditoria, Admin tenants, Planos) só aparecem para platform_admin; tenant_admin vê "Gerenciar meu tenant". Guards: `PlatformAdminGuard` nas rotas `/admin/tenants`, `/admin/plans`, `/admin/audit`; `TenantDetailGuard` em `/admin/tenants/:id` e `/admin/tenants/:id/audit`, permitindo tenant_admin no próprio tenant.
- **Usuários do tenant:** Endpoints `GET /admin/tenants/{tenant_id}/users` e `PATCH /admin/tenants/{tenant_id}/users/{user_id}/role`. Regras: tenant_admin não pode definir role `platform_admin`; apenas usuários do mesmo tenant podem ser alterados. Auditoria `user_role_updated` ao alterar role.

---

## 2. ARQUIVOS ALTERADOS

| Arquivo | Alteração |
|--------|-----------|
| `api/app/models.py` | Coluna `role` em `User` |
| `api/app/auth.py` | `VALID_ROLES`, `get_user_role`, `require_platform_admin`, `require_tenant_admin`, `require_can_manage_tenant` |
| `api/app/main.py` | Migração `_fix_user_role`; `/me` com `role`, `is_platform_admin`, `is_tenant_admin`; import `get_user_role` |
| `api/app/schemas.py` | `TenantUserOut`, `UserRoleUpdate` |
| `api/app/routers/admin_tenants.py` | Troca de `_require_admin` por `require_platform_admin` / `require_can_manage_tenant`; `GET /{tenant_id}/users`, `PATCH /{tenant_id}/users/{user_id}/role`; auditoria em update role |
| `api/app/routers/admin_plans.py` | Troca de `_require_admin` por `require_platform_admin` |
| `api/app/routers/admin_audit.py` | Troca de `_require_admin` por `require_platform_admin`; remoção de `import os` |
| `frontend/src/lib/api.ts` | `MeResponse` com `role`, `is_platform_admin`, `is_tenant_admin`; `TenantUserOut`, `getTenantUsers`, `updateTenantUserRole` |
| `frontend/src/auth.tsx` | Estado e contexto com `role`, `is_platform_admin`, `is_tenant_admin`; hooks `useRole`, `useIsPlatformAdmin`, `useIsTenantAdmin` |
| `frontend/src/components/PlatformAdminGuard.tsx` | **Novo** — redireciona se não for platform_admin |
| `frontend/src/components/TenantDetailGuard.tsx` | **Novo** — permite platform_admin ou tenant_admin no próprio tenant |
| `frontend/src/pages/Profile.tsx` | Links admin condicionais (platform_admin vs tenant_admin); "Gerenciar meu tenant" para tenant_admin |
| `frontend/src/pages/AdminTenantDetail.tsx` | Seção "Usuários do tenant" (lista + alterar role); Plano/Billing override só para platform_admin |
| `frontend/src/main.tsx` | `PlatformAdminGuard` em rotas admin globais; `TenantDetailGuard` em tenant detail e tenant audit |
| `api/tests/test_roles_permissions.py` | **Novo** — testes de `get_user_role` e fallback INBOX_OWNER_EMAIL |

---

## 3. MODELAGEM

### Campo `role` em User

- **Tipo:** `String(32)`, nullable, indexado.
- **Valores:** `platform_admin`, `tenant_admin`, `member`.
- **Migração:** `_fix_user_role` no startup: adiciona a coluna se não existir (PostgreSQL `ADD COLUMN IF NOT EXISTS`; SQLite try/except). Em seguida, para cada usuário com `role IS NULL`: se `email == INBOX_OWNER_EMAIL` → `platform_admin`; se `tenant_id IS NOT NULL` → `tenant_admin`; caso contrário → `member`. Default mais seguro para novos usuários (quando houver cadastro) é `member`; usuários antigos com tenant ficam `tenant_admin` para não perder acesso administrativo ao tenant.

---

## 4. HELPERS DE PERMISSÃO

- **`get_user_role(user)`**  
  Retorna o role efetivo. Se `user.role` estiver em `VALID_ROLES`, usa esse valor; se o e-mail for `INBOX_OWNER_EMAIL`, retorna `platform_admin` (compatibilidade antes da migração); senão retorna `member`.

- **`require_platform_admin`**  
  Dependency: só permite acesso se `get_user_role(user) == "platform_admin"`. Caso contrário, 403.

- **`require_tenant_admin`**  
  Dependency: permite se o role for `platform_admin` ou `tenant_admin`. Útil para rotas que podem ser usadas por admin do tenant (ex.: futura gestão de branding/features do próprio tenant).

- **`require_can_manage_tenant`**  
  Dependency: recebe `tenant_id` do path. Permite se o usuário for `platform_admin` ou se for `tenant_admin` e `user.tenant_id == tenant_id`. Caso contrário, 403.

---

## 5. ROTAS PROTEGIDAS

| Rota | Permissão |
|------|------------|
| `GET/POST /admin/tenants` (lista/criação) | `require_platform_admin` |
| `GET /admin/tenants/{id}` | `require_can_manage_tenant` (platform_admin ou tenant_admin do próprio tenant; plano/override só exibidos no frontend para platform_admin) |
| `GET /admin/tenants/{id}/billing-state`, `GET /admin/tenants/{id}/billing`, `GET /admin/tenants/{id}/plan` | `require_platform_admin` |
| `PATCH /admin/tenants/{id}/plan`, `PATCH /admin/tenants/{id}/features`, `PATCH /admin/tenants/{id}/billing/override` | `require_platform_admin` |
| `GET /admin/tenants/{id}/audit` | `require_can_manage_tenant` (platform_admin ou tenant_admin do próprio tenant) |
| `POST /admin/tenants/{id}/agents` | `require_can_manage_tenant` (platform_admin ou tenant_admin do próprio tenant) |
| `GET /admin/tenants/{id}/users` | `require_can_manage_tenant` |
| `PATCH /admin/tenants/{id}/users/{user_id}/role` | `require_can_manage_tenant`; regra adicional: tenant_admin não pode definir `platform_admin` |
| `GET /admin/audit`, `GET /admin/audit/tenants/{id}` | `require_platform_admin` |
| `GET/PATCH /admin/plans`, `PATCH /admin/plans/{id}`, features/limits | `require_platform_admin` |

---

## 6. /ME E FRONTEND

- **`/me`**  
  Inclui `role` (string), `is_platform_admin` (boolean) e `is_tenant_admin` (boolean), derivados de `get_user_role(user)`.

- **Auth context**  
  Armazena `role`, `is_platform_admin` e `is_tenant_admin` (calculados a partir de `role`). Hooks: `useRole()`, `useIsPlatformAdmin()`, `useIsTenantAdmin()`.

- **Guards**  
  - `PlatformAdminGuard`: usado em `/admin/tenants`, `/admin/plans`, `/admin/audit` (e rotas filhas como `/admin/plans/:id`). Redireciona para `/chat` se não for platform_admin.  
  - `TenantDetailGuard`: usado em `/admin/tenants/:id` e `/admin/tenants/:id/audit`. Permite platform_admin ou tenant_admin quando `params.id === tenant.id`; caso contrário, redireciona para `/chat`.

- **Menus condicionais (Profile)**  
  - **platform_admin:** "Administrar tenants (admin)", "Planos", "Auditoria", e, se tiver tenant, "Gerenciar meu tenant".  
  - **tenant_admin (com tenant):** apenas "Gerenciar meu tenant".  
  - **member:** nenhum link de admin.

---

## 7. USUÁRIOS DO TENANT

- **`GET /admin/tenants/{tenant_id}/users`**  
  Lista usuários com `tenant_id` igual ao do path. Resposta: lista de `TenantUserOut` (id, email, tenant_id, role, created_at). Exige `require_can_manage_tenant`.

- **`PATCH /admin/tenants/{tenant_id}/users/{user_id}/role`**  
  Body: `{ "role": "member" | "tenant_admin" | "platform_admin" }`. Regras: (1) usuário alvo deve pertencer ao tenant; (2) se o usuário atual for tenant_admin, não pode definir `role` como `platform_admin` (403). Após atualizar, dispara auditoria `user_role_updated`. Criação de usuário interno do tenant (POST) fica para fase seguinte.

---

## 8. AUDITORIA

- **`user_role_updated`**  
  Registrado em `log_audit_event` ao alterar o role de um usuário em `PATCH .../users/{user_id}/role`. Payload inclui `user_id`, `old_role`, `new_role`; `tenant_id` e `user_id` do quem alterou.

---

## 9. TESTES

- **`api/tests/test_roles_permissions.py`**  
  - `get_user_role` para `platform_admin`, `tenant_admin`, `member`, `role` null (fallback `member`), `role` inválido (fallback `member`).  
  - Fallback por e-mail: usuário com `email == INBOX_OWNER_EMAIL` e `role is None` retorna `platform_admin`.  
  - `VALID_ROLES` contém exatamente os três valores.  
  - Testes de integração das dependencies (require_platform_admin, require_can_manage_tenant) e do PATCH de role podem ser ampliados com TestClient em fase posterior.

---

## 10. COMPATIBILIDADE

1. **INBOX_OWNER_EMAIL**  
   O usuário com esse e-mail continua sendo tratado como `platform_admin` em `get_user_role` e em `require_platform_admin`, mesmo sem a coluna `role` preenchida (ex.: antes da migração rodar).

2. **Usuários antigos**  
   A migração preenche `role` para todos os usuários com `role IS NULL`: owner → `platform_admin`, usuários com tenant → `tenant_admin`, demais → `member`. Nenhum usuário fica sem acesso por falta de role.

3. **Sem role explícita**  
   Fallback é `member`, exceto para o e-mail do owner, que é considerado `platform_admin`. Segurança não depende do frontend; todas as restrições estão no backend.

4. **Frontend**  
   Novos campos em `MeResponse` são opcionais; clientes antigos continuam funcionando. Menus e guards só exibem/bloqueiam com base nos novos campos quando disponíveis.

---

## 11. LIMITES DESTA ETAPA

- Não há proteção contra o downgrade do último `platform_admin` (pode ser adicionado em fase posterior).
- Criação de usuário interno do tenant (POST com email/senha/role) não foi implementada; apenas listagem e alteração de role.
- Grupos, ACL por recurso, múltiplos papéis por usuário, permissões customizadas por tenant e SSO ficam fora do escopo.
- Auditoria de "tenant_user_listed" não foi exigida e não foi implementada.

---

## 12. PRÓXIMO PASSO RECOMENDADO

- Implementar **criação de usuário interno do tenant** (POST), respeitando limite `max_internal_users` e escopo do tenant.
- Opcional: impedir que o último `platform_admin` seja rebaixado (contagem por `role == 'platform_admin'` e bloqueio no PATCH).
- Expandir testes com TestClient para rotas admin (403 para member/tenant_admin quando aplicável) e para PATCH de role (tenant_admin não pode definir platform_admin).
