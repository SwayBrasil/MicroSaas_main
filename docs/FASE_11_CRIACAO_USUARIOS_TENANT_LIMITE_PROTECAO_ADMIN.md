# Fase 11 — Criação de usuários internos do tenant, limite e proteção do último platform_admin

## 1. RESUMO EXECUTIVO

Foi implementada a **criação de usuários internos do tenant** e a **proteção contra o rebaixamento do último platform_admin**:

- **POST /admin/tenants/{tenant_id}/users:** Cria usuário com e-mail, senha e role (`member` ou `tenant_admin`). Não é possível criar `platform_admin` por este endpoint. Regras de permissão: `platform_admin` pode criar em qualquer tenant; `tenant_admin` apenas no próprio. Validações: tenant existe, e-mail único, role em `{member, tenant_admin}`, respeito ao limite `max_internal_users` via `check_tenant_limit_internal_users`. Senha é armazenada com o mesmo hash do projeto (`hash_password`). Resposta: `TenantUserOut` (sem senha). Auditoria: `tenant_user_created`.
- **Proteção do último platform_admin:** No **PATCH** `/admin/tenants/{tenant_id}/users/{user_id}/role`, se o usuário alvo tem role efetivo `platform_admin` e o novo role não é `platform_admin`, o backend conta quantos usuários têm role efetivo `platform_admin` (incluindo fallback por `INBOX_OWNER_EMAIL`). Se houver apenas 1, a operação é bloqueada com **400** e mensagem `"Cannot downgrade the last platform_admin"`. É registrado o evento de auditoria `platform_admin_downgrade_blocked`.
- **Frontend:** Na tela `/admin/tenants/:id`, na seção "Usuários do tenant", foi adicionado formulário (e-mail, senha, papel com opções `member` e `tenant_admin`), botão "Criar usuário", feedback de loading/sucesso/erro e atualização da lista após criação com sucesso.

---

## 2. ARQUIVOS ALTERADOS

| Arquivo | Alteração |
|--------|-----------|
| `api/app/schemas.py` | `TenantUserCreate` (email, password, role) |
| `api/app/auth.py` | `count_platform_admins(db)` para contagem efetiva de platform_admin |
| `api/app/routers/admin_tenants.py` | `POST /{tenant_id}/users` (create), import `check_tenant_limit_internal_users`, `hash_password`, `count_platform_admins`; proteção último platform_admin no PATCH role; auditoria `tenant_user_created` e `platform_admin_downgrade_blocked` |
| `frontend/src/lib/api.ts` | `TenantUserCreatePayload`, `createTenantUser(tenantId, payload)` |
| `frontend/src/pages/AdminTenantDetail.tsx` | Estado e formulário de criação (email, senha, role), `handleCreateUser`, chamada a `createTenantUser` e atualização da lista |
| `api/tests/test_tenant_users_fase11.py` | **Novo** — testes para `count_platform_admins` (0, 1, 2, fallback INBOX_OWNER, misto) e `check_tenant_limit_internal_users` (403 quando no limite) |

---

## 3. BACKEND

### Endpoint de criação

- **POST /admin/tenants/{tenant_id}/users**
- **Body:** `TenantUserCreate`: `email` (string), `password` (string), `role` (string, default `"member"`).
- **Permissão:** `require_can_manage_tenant` (platform_admin para qualquer tenant; tenant_admin apenas para o próprio).
- **Validações:**
  1. Tenant existe (404 se não).
  2. `role` em `ALLOWED_CREATE_ROLES` (`tenant_admin`, `member`). 400 se inválido (incluindo `platform_admin`).
  3. E-mail normalizado (strip + lower); não pode estar em uso (400 "Email already in use").
  4. E-mail e senha obrigatórios (400 se vazios).
  5. `check_tenant_limit_internal_users(db, tenant_id)` antes de inserir (403 "Plan limit exceeded: max_internal_users" se já no limite).
- **Persistência:** `User` com `email`, `password_hash=hash_password(password)`, `tenant_id`, `role`. Sem retorno de `password_hash`.
- **Resposta:** `TenantUserOut` (id, email, tenant_id, role, created_at).

### Enforcement de max_internal_users

- Uso do helper existente `check_tenant_limit_internal_users(db, tenant_id)` em `app/plans.py`, que obtém o limite efetivo do tenant (plano + override) e compara com `_count_internal_users_for_tenant`. Se `count >= max`, levanta `HTTPException(403, "Plan limit exceeded: max_internal_users")`. A chamada é feita **antes** de criar o usuário, garantindo que o novo usuário não ultrapasse o limite.

### Regras de role

- No create: apenas `member` e `tenant_admin` são aceitos; `platform_admin` não pode ser definido por este endpoint.
- No PATCH de role: mantidas as regras da Fase 10 (tenant_admin não pode definir `platform_admin`; platform_admin e tenant_admin só alteram dentro do escopo permitido). Adicionada a regra: se o alvo é efetivamente `platform_admin` e o novo role não é `platform_admin`, e existir apenas 1 platform_admin efetivo, a operação é bloqueada.

---

## 4. PROTEÇÃO DO ÚLTIMO PLATFORM_ADMIN

- **Onde:** No handler do **PATCH** `/admin/tenants/{tenant_id}/users/{user_id}/role`, após validar tenant, usuário alvo e que o alvo pertence ao tenant.
- **Lógica:**  
  1. `old_role = get_user_role(target)`.  
  2. Se `old_role == "platform_admin"` e `payload.role != "platform_admin"`:  
     - `n = count_platform_admins(db)`.  
     - Se `n <= 1`: registra auditoria `platform_admin_downgrade_blocked` e levanta `HTTPException(400, "Cannot downgrade the last platform_admin")`.  
  3. Caso contrário, segue com a atualização do role e auditoria `user_role_updated`.
- **Contagem:** `count_platform_admins(db)` em `auth.py` percorre todos os usuários e conta os que têm `get_user_role(u) == "platform_admin"`, incluindo o fallback por `INBOX_OWNER_EMAIL` (usuário sem role mas com e-mail igual ao owner é considerado platform_admin). Assim, a contagem é por “role efetivo”, não só pela coluna `role`.

---

## 5. FRONTEND

- **Tela:** `/admin/tenants/:id` (AdminTenantDetail).
- **Seção:** "Usuários do tenant".
- **Formulário de criação:**  
  - Campo **E-mail** (input type email).  
  - Campo **Senha** (input type password).  
  - **Papel:** select com opções `member` e `tenant_admin` (nunca `platform_admin`).  
  - Botão **"Criar usuário"** (desabilitado durante o request).
- **Feedback:** loading ("Criando..."), mensagem de sucesso ("Usuário criado.") e erro exibido na área de erro geral da página.
- **Atualização da lista:** Após criação com sucesso, o usuário retornado é adicionado ao estado da lista (`setTenantUsers(prev => [...prev, user])`) e os campos do formulário são limpos (e-mail e senha).

---

## 6. AUDITORIA

- **tenant_user_created:** Ao criar usuário com POST `/admin/tenants/{tenant_id}/users`. Inclui `tenant_id`, `user_id` do quem criou, `resource_type="user"`, `resource_id` do novo usuário, `message` descritiva e `payload` com `user_id`, `email`, `role`.
- **user_role_updated:** Mantido ao alterar role no PATCH (já existia na Fase 10).
- **platform_admin_downgrade_blocked:** Quando a alteração de role é bloqueada por ser o último platform_admin. Inclui `tenant_id`, `user_id` do quem tentou, `resource_type="user"`, `resource_id` do alvo, `message` e `payload` com `user_id` do alvo e `requested_role`.

---

## 7. TESTES

- **api/tests/test_tenant_users_fase11.py**
  - **count_platform_admins:** 0 usuários → 0; 1 usuário com role platform_admin → 1; 2 usuários platform_admin → 2; 1 usuário com INBOX_OWNER_EMAIL e role null → 1 (fallback); 2 usuários (owner por email + outro por role) → 2.
  - **check_tenant_limit_internal_users:** Tenant com plano com `max_internal_users=1` e já 1 usuário no tenant → chamada a `check_tenant_limit_internal_users` levanta HTTPException 403 com detalhe contendo "max_internal_users".

Testes de integração (POST create com TestClient, PATCH bloqueando último admin) podem ser adicionados em fase posterior usando o app FastAPI e overrides de `get_db`/auth.

---

## 8. COMPATIBILIDADE

- Nenhuma alteração quebra usuários ou auth existentes.
- Criação de usuário é opt-in (novo endpoint e novo formulário); fluxos atuais seguem iguais.
- `INBOX_OWNER_EMAIL` continua efetivo em `get_user_role` e em `count_platform_admins`, mantendo o comportamento de “último platform_admin” mesmo quando o owner não tem a coluna `role` preenchida.
- Frontend: novos estados e chamada a `createTenantUser` só são usados na tela de detalhe do tenant; usuários que não acessam essa tela não são impactados.

---

## 9. LIMITES DESTA ETAPA

- Não implementado: convite por e-mail, reset de senha, confirmação por e-mail, múltiplos tenants por usuário, importação em massa, grupos/permissões avançadas, auto cadastro, login social, edição completa de perfil pelo admin, remoção/desativação de usuário (DELETE ou PATCH deactivate). Remoção/desativação pode ser tratada em fase futura com cuidado para não quebrar auth e referências.
- Testes cobrem principalmente helpers (`count_platform_admins`, `check_tenant_limit_internal_users`); testes E2E do POST e do PATCH com último admin podem ser ampliados depois.

---

## 10. PRÓXIMO PASSO RECOMENDADO

- Implementar **remoção ou desativação de usuário** (DELETE ou PATCH deactivate) com regras claras (ex.: não desativar a si mesmo, não desativar último platform_admin) e auditoria.
- Opcional: **testes E2E** com TestClient para POST create (sucesso, 400 por role/email, 403 por limite e por permissão) e para PATCH (400 ao rebaixar último platform_admin).
- Melhorar **UX do formulário** (ex.: confirmação de senha, indicador de força de senha, ou link para “esqueci senha” quando esse fluxo existir).
