# Fase 12 — Desativação e reativação segura de usuários + bloqueio de login

## 1. RESUMO EXECUTIVO

Foi implementado o **ciclo de vida de usuários** com desativação reversível e bloqueio de login para contas desativadas:

- **Campo `is_active` em User:** Boolean, default `True`, não nulo. Migração idempotente adiciona a coluna e define usuários existentes como ativos.
- **Bloqueio de login:** Após validar credenciais no `POST /auth/login`, se `user.is_active` for `False`, a resposta é **403** com a mensagem `"User account is disabled"`. Usuários sem o atributo (compatibilidade) são tratados como ativos.
- **Desativar:** `PATCH /admin/tenants/{tenant_id}/users/{user_id}/deactivate`. Exige `require_can_manage_tenant`. Regras: não desativar a si mesmo (400), não desativar o último `platform_admin` (400), usuário deve existir e pertencer ao tenant. Idempotente se já desativado. Auditoria: `tenant_user_deactivated`.
- **Reativar:** `PATCH /admin/tenants/{tenant_id}/users/{user_id}/reactivate`. Mesma permissão e validação de tenant/usuário. Idempotente se já ativo. Auditoria: `tenant_user_reactivated`.
- **Frontend:** Na seção "Usuários do tenant" em `/admin/tenants/:id`: exibição de status (Active/Inactive), botão "Deactivate" para ativos e "Reactivate" para inativos, sem ação para o próprio usuário e com loading durante a requisição.

---

## 2. ARQUIVOS ALTERADOS

| Arquivo | Alteração |
|--------|-----------|
| `api/app/models.py` | Campo `is_active` (Boolean, default True, nullable=False) em `User` |
| `api/app/main.py` | Migração `_fix_user_is_active`; no login, checagem de `is_active` antes de emitir token |
| `api/app/schemas.py` | `TenantUserOut` com `is_active: bool = True` |
| `api/app/routers/admin_tenants.py` | `PATCH .../deactivate` e `PATCH .../reactivate`; listagem e respostas incluindo `is_active`; auditoria dos dois eventos |
| `frontend/src/lib/api.ts` | `TenantUserOut.is_active`; `deactivateTenantUser`, `reactivateTenantUser` |
| `frontend/src/pages/AdminTenantDetail.tsx` | Uso de `useAuth` para id do usuário atual; estado `togglingUserId`; handlers e botões Deactivate/Reactivate; exibição do status Active/Inactive |
| `api/tests/test_user_deactivation_fase12.py` | **Novo** — testes de `is_active` default, fluxo desativar/reativar, condição de bloqueio de login e compatibilidade |

---

## 3. MODELAGEM

- **Campo `is_active` em User**
  - **Tipo:** `Boolean`, `default=True`, `nullable=False`.
  - **Significado:** `True` = usuário ativo (pode logar e ser usado normalmente); `False` = usuário desativado (login bloqueado, não deve ser usado em fluxos novos).
  - **Migração:** `_fix_user_is_active` no startup: em PostgreSQL adiciona `is_active BOOLEAN NOT NULL DEFAULT TRUE` (se não existir); em SQLite adiciona a coluna com default e faz `UPDATE users SET is_active = 1 WHERE is_active IS NULL`. Usuários existentes ficam ativos. Nenhum usuário é removido do banco.

---

## 4. BLOQUEIO DE LOGIN

- **Onde:** No handler `POST /auth/login` em `api/app/main.py`, logo após validar e-mail e senha (`verify_password`).
- **Lógica:** Se `getattr(u, "is_active", True) is False`, é levantado `HTTPException(403, "User account is disabled")`. Não é retornado token. A mensagem é genérica para não vazar informação.
- **Compatibilidade:** Se o modelo não tiver o atributo `is_active` (ex.: antes da migração), `getattr(u, "is_active", True)` resulta em `True`, então o login continua permitido.

---

## 5. DESATIVAÇÃO

- **Endpoint:** `PATCH /admin/tenants/{tenant_id}/users/{user_id}/deactivate`
- **Permissão:** `require_can_manage_tenant` (platform_admin para qualquer tenant; tenant_admin apenas para o próprio).
- **Validações:**
  1. Tenant existe (404 se não).
  2. Usuário alvo existe (404 se não).
  3. Usuário pertence ao tenant (404 se não).
  4. **Auto-desativação:** Se `current_user.id == target.id`, responde **400** com `"Cannot deactivate your own account"`.
  5. **Último platform_admin:** Se o alvo tem role efetivo `platform_admin` e `count_platform_admins(db) <= 1`, responde **400** com `"Cannot deactivate the last platform_admin"`.
  6. **Idempotência:** Se o usuário já está com `is_active == False`, retorna 200 e o `TenantUserOut` atual, sem alterar dados.
- **Persistência:** `target.is_active = False` e `db.commit()`.
- **Resposta:** `TenantUserOut` com `is_active=False`.
- **Auditoria:** `tenant_user_deactivated` com payload contendo `target_user_id`, `email`, `role`, `tenant_id`, `performed_by`.

---

## 6. REATIVAÇÃO

- **Endpoint:** `PATCH /admin/tenants/{tenant_id}/users/{user_id}/reactivate`
- **Permissão:** `require_can_manage_tenant`.
- **Validações:** Tenant e usuário existem; usuário pertence ao tenant. **Idempotência:** Se o usuário já está com `is_active == True`, retorna 200 e o `TenantUserOut` atual.
- **Persistência:** `target.is_active = True` e `db.commit()`.
- **Resposta:** `TenantUserOut` com `is_active=True`.
- **Auditoria:** `tenant_user_reactivated` com payload contendo `target_user_id`, `email`, `tenant_id`, `performed_by`.

---

## 7. FRONTEND

- **Tela:** `/admin/tenants/:id` (AdminTenantDetail), seção "Usuários do tenant".
- **Listagem:** Cada linha mostra **Email**, **Role**, **Status** (Active ou Inactive) e o select de role já existente.
- **Status:** Exibido como "Active" (cor primária) ou "Inactive" (cor neutra).
- **Ações:** Para cada usuário que **não** seja o logado (`currentUser.id !== u.id`): se **ativo**, botão "Deactivate"; se **inativo**, botão "Reactivate". Para o próprio usuário não é exibido botão de desativar/reativar.
- **Loading:** Durante a requisição de desativar ou reativar, o botão correspondente fica desabilitado e com texto "..." (`togglingUserId`).
- **API:** `deactivateTenantUser(tenantId, userId)` e `reactivateTenantUser(tenantId, userId)` em `frontend/src/lib/api.ts`, chamando os PATCH e retornando `TenantUserOut`. A lista local é atualizada com o usuário retornado.

---

## 8. AUDITORIA

- **tenant_user_deactivated:** Ao desativar um usuário (quando ainda estava ativo). Inclui `tenant_id`, `user_id` de quem executou, `resource_type="user"`, `resource_id` do alvo, `message` e `payload` com `target_user_id`, `email`, `role`, `tenant_id`, `performed_by`.
- **tenant_user_reactivated:** Ao reativar um usuário (quando ainda estava inativo). Inclui `tenant_id`, `user_id` de quem executou, `resource_type="user"`, `resource_id` do alvo, `message` e `payload` com `target_user_id`, `email`, `tenant_id`, `performed_by`.

---

## 9. TESTES

- **api/tests/test_user_deactivation_fase12.py**
  - **is_active default:** Novo usuário criado pelo modelo tem `is_active=True`.
  - **Fluxo desativar/reativar:** Alterar `is_active` para False e depois para True e verificar no modelo.
  - **count_platform_admins:** Usuário com role platform_admin continua sendo contado mesmo com `is_active=False` (a regra de “último platform_admin” considera apenas o role efetivo).
  - **Condição de bloqueio de login:** Objeto com `is_active=False` satisfaz a condição usada no login para retornar 403.
  - **Condição de login permitido:** Objeto com `is_active=True` não bloqueia.
  - **Compatibilidade:** Objeto sem atributo `is_active` é tratado como ativo (`getattr(..., True)`).

Testes E2E com TestClient (login retornando 403 para usuário inativo, deactivate bloqueando self e último platform_admin) podem ser adicionados em fase posterior.

---

## 10. COMPATIBILIDADE

- **Usuários existentes:** A migração define `is_active=True` para todos. Nenhum usuário perde acesso.
- **Login:** Lógica existente preservada; apenas uma verificação extra após a senha. Clientes que não enviam o novo campo não são impactados.
- **Histórico:** Nenhuma exclusão de usuário; threads, mensagens e auditoria continuam referenciando o mesmo usuário.
- **APIs:** `GET .../users` e respostas de create/role passam a incluir `is_active` (default `True` no schema); clientes antigos que ignoram o campo continuam funcionando.
- **Frontend:** Novos campos e botões só aparecem na tela de detalhe do tenant; usuário atual é identificado pelo auth existente.

---

## 11. LIMITES

- **Exclusão física:** Não há endpoint para deletar usuário do banco; apenas desativação.
- **Filtro por ativos:** A listagem `GET .../users` retorna todos os usuários do tenant (ativos e inativos); filtro por `is_active` pode ser adicionado depois se necessário.
- **Sessões já emitidas:** Usuário desativado pode continuar usando um token já emitido até expirar; revogação de token não foi implementada nesta fase.
- **Testes E2E:** Cobertura de login bloqueado e de regras de deactivate (self, último admin) via TestClient fica para fase futura.

---

## 12. PRÓXIMO PASSO

- **Revogação de sessão:** Invalidar tokens de usuários desativados (ex.: blacklist de JWT ou checagem de `is_active` em `get_current_user`).
- **Filtro na listagem:** Parâmetro opcional `?is_active=true|false` em `GET /admin/tenants/{tenant_id}/users`.
- **Testes E2E:** Cobrar login 403 para inativo e PATCH deactivate (self e último platform_admin) com TestClient.
