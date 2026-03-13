# Fase 14 — Revogação de sessão, endurecimento de JWT e bloqueio efetivo de usuário inativo

## 1. RESUMO EXECUTIVO

Foi implementada a **revogação lógica de sessão** e o **bloqueio imediato** de usuários inativos em requests autenticadas:

- **session_invalid_before em User:** Campo datetime nullable. Quando preenchido, qualquer token cujo `iat` (issued at) seja anterior a esse instante é rejeitado em `get_current_user` com **401** "Session expired, please sign in again".
- **get_current_user endurecido:** Após validar token e existência do usuário: (1) se `user.is_active` for False → **403** "User account is disabled"; (2) se `user.session_invalid_before` existir e o token não tiver `iat` ou `iat` for anterior a esse instante → **401** "Session expired, please sign in again". Toda request autenticada passa por essa verificação.
- **Helper invalidate_user_sessions(db, user):** Atribui `user.session_invalid_before = now()` (sem commit). Usado ao desativar usuário, ao alterar role do usuário alvo e no logout.
- **POST /auth/logout:** Autenticado. Chama `invalidate_user_sessions` para o usuário atual, faz commit e registra auditoria `user_logged_out`. Resposta `{ "success": true }`.
- **Frontend:** Em respostas 401 ou 403 em chamadas que enviaram Bearer token, o client remove o token local e redireciona para `/#/login`. Logout chama `POST /auth/logout` e em seguida limpa estado e redireciona para login (mesmo se a chamada falhar).

---

## 2. ARQUIVOS ALTERADOS

| Arquivo | Alteração |
|--------|-----------|
| `api/app/models.py` | Campo `session_invalid_before` (DateTime, nullable) em User |
| `api/app/main.py` | Migração `_fix_user_session_invalid_before`; import `invalidate_user_sessions`; endpoint `POST /auth/logout` |
| `api/app/auth.py` | `create_token` com `iat` em UTC; `_ensure_utc`; `invalidate_user_sessions(db, user)`; em `get_current_user` checagem de `is_active` e de `session_invalid_before` vs `iat` |
| `api/app/routers/admin_tenants.py` | Import `invalidate_user_sessions`; em deactivate e em update role: chamada a `invalidate_user_sessions` antes do commit; auditoria `user_sessions_invalidated` |
| `frontend/src/lib/api.ts` | `handleSessionInvalid(res, init)`; uso em `http()`; `logoutRequest()` |
| `frontend/src/auth.tsx` | Import `logoutRequest`; em `logout` chamada a `logoutRequest().catch(...)` antes de limpar estado e navegar |
| `api/tests/test_session_revocation_fase14.py` | **Novo** — testes de iat no token, invalidate_user_sessions, e lógica iat vs session_invalid_before |
| `docs/FASE_14_REVOGACAO_SESSAO_JWT_BLOQUEIO_INATIVO.md` | **Novo** — este documento |

---

## 3. MODELAGEM

- **session_invalid_before (User)**
  - **Tipo:** DateTime, nullable.
  - **Significado:** Se não nulo, tokens emitidos antes desse instante (comparação com `iat` do JWT) são considerados inválidos e rejeitados com 401.
  - **Migração:** `_fix_user_session_invalid_before` no startup: adiciona a coluna se não existir (PostgreSQL: `TIMESTAMP WITH TIME ZONE`; SQLite: `DATETIME`). Não preenche valor para usuários existentes (permanecem null = sem invalidação extra).

---

## 4. AUTH

- **JWT:** `create_token` passa a usar `datetime.now(timezone.utc)` para `iat` e `exp`, garantindo `iat` sempre presente e em UTC. Payload: `sub`, `exp`, `iat`, e opcionalmente `tenant_id`.
- **get_current_user:** Ordem das validações: (1) decode do token e existência do usuário; (2) `user.is_active` false → 403 "User account is disabled"; (3) se `user.session_invalid_before` não for null: ausência de `iat` no payload → 401 "Session expired, please sign in again"; `iat` como timestamp numérico convertido para datetime UTC; se `iat` &lt; `session_invalid_before` (em UTC) → 401 "Session expired, please sign in again".
- **Token sem iat:** Se `session_invalid_before` estiver preenchido e o token não tiver `iat`, a request é rejeitada com 401. Se `session_invalid_before` for null, tokens antigos sem `iat` continuam aceitos (comportamento compatível).

---

## 5. INVALIDAÇÃO DE SESSÃO

- **Helper:** `invalidate_user_sessions(db, user)` em `auth.py`. Atribui `user.session_invalid_before = datetime.now(timezone.utc)`. Não faz commit; o chamador deve persistir.
- **Onde foi aplicado:**
  1. **Desativar usuário:** Em `PATCH /admin/tenants/{tenant_id}/users/{user_id}/deactivate`, após `target.is_active = False`, chama `invalidate_user_sessions(db, target)` e em seguida commit. Auditoria `user_sessions_invalidated` com reason "deactivation".
  2. **Alteração de role:** Em `PATCH /admin/tenants/{tenant_id}/users/{user_id}/role`, após `target.role = payload.role`, chama `invalidate_user_sessions(db, target)` e em seguida commit. Auditoria `user_sessions_invalidated` com reason "role_change".
  3. **Logout:** Em `POST /auth/logout`, chama `invalidate_user_sessions(db, user)` para o usuário atual, commit e auditoria `user_logged_out`.
- **Reativar usuário:** Não altera `session_invalid_before`; o usuário precisa fazer login de novo.
- **Aceite de convite:** Não invalida sessões (conta nova).

---

## 6. LOGOUT

- **Backend:** `POST /auth/logout` exige autenticação (`get_current_user`). Invoca `invalidate_user_sessions(db, user)`, `db.commit()` e `log_audit_event(..., action="user_logged_out", ...)`. Resposta: `{ "success": true }`. O token usado na própria requisição de logout fica invalidado a partir do próximo uso.
- **Frontend:** A função `logout` do auth chama `logoutRequest().catch(() => {})`, remove o token do localStorage, zera user/tenant/features/role e navega para `/login`. Mesmo que a chamada ao backend falhe (ex.: 401), o estado local é limpo e o usuário é redirecionado.

---

## 7. AUDITORIA

- **user_sessions_invalidated:** Registrado ao invalidar sessões por desativação (em deactivate_tenant_user) e por alteração de role (em update_tenant_user_role). Inclui tenant_id, user_id de quem executou, resource_type="user", resource_id do alvo, message e payload (target_user_id, reason: "deactivation" ou "role_change").
- **user_logged_out:** Registrado em `POST /auth/logout`. Inclui tenant_id, user_id, resource_type="user", resource_id do usuário que fez logout.
- **user_request_blocked_inactive** e **user_request_blocked_session_invalid:** Não implementados para evitar volume alto de logs em toda request bloqueada; a política pode ser revisitada (ex.: amostragem ou só em contexto admin).

---

## 8. TESTES

- **api/tests/test_session_revocation_fase14.py**
  - Token criado contém `iat`.
  - `invalidate_user_sessions` preenche `session_invalid_before`.
  - Token com `iat` anterior a `session_invalid_before` é logicamente inválido (comparação de datas).
  - Usuário ativo: token decodificável e `sub` correto.

Testes com TestClient (get_current_user retornando 403 para inativo e 401 para token com iat anterior a session_invalid_before, e logout alterando session_invalid_before) podem ser adicionados em fase posterior.

---

## 9. COMPATIBILIDADE

- Usuários existentes continuam com `session_invalid_before` null; tokens antigos continuam aceitos até expirar por `exp` ou até que ocorra invalidação (desativação, mudança de role ou logout).
- Login e emissão de token seguem iguais; apenas foi padronizado `iat` em UTC.
- Desativação passa a bloquear de imediato as requests autenticadas (403) e a invalidar tokens (session_invalid_before), evitando uso residual do mesmo token.
- Frontend: tratamento de 401/403 só em requests que enviam Authorization; login com credenciais erradas (401) não remove token. Logout continua acionável pelo usuário e agora invalida no backend.

---

## 10. LIMITES DA ETAPA

- Não implementado: refresh token, blacklist em Redis, rotação avançada de JWT, SSO, revogação por dispositivo, lista de sessões por navegador, logout global com UI de sessões. Auditoria de cada request bloqueada (inativo/sessão inválida) não foi feita para evitar ruído.
- Revogação é “global” por usuário: um logout ou desativação invalida todos os tokens daquele usuário (emitidos antes do instante de invalidação).

---

## 11. PRÓXIMO PASSO RECOMENDADO

- Testes E2E com TestClient para 403 em usuário inativo, 401 em token com iat anterior a session_invalid_before, e para o fluxo de logout (session_invalid_before atualizado).
- Opcional: auditoria amostrada ou contextual para user_request_blocked_inactive / user_request_blocked_session_invalid.
- Futuro: refresh token, lista de sessões ativas por usuário e revogação por dispositivo/sessão.
