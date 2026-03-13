# Fase 13 — Convite de usuário por e-mail + onboarding automático

## 1. RESUMO EXECUTIVO

Foi implementado o **sistema de convite por e-mail** com token seguro e onboarding automático:

- **Modelo TenantUserInvite:** Registro de convite (tenant_id, email, role, token único, created_by_user_id, created_at, expires_at, accepted_at). O usuário **não** é criado ao enviar o convite; só nasce ao aceitar (definir senha).
- **Criação de convite:** `POST /admin/tenants/{tenant_id}/invites` (body: email, role). Exige `require_can_manage_tenant`. Validações: tenant existe, e-mail válido, role em {member, tenant_admin}, e-mail não é de usuário existente, não há convite pendente para o mesmo e-mail no tenant, limite `max_internal_users` respeitado. Token gerado com `secrets.token_urlsafe(32)`, expiração 48h. Função `send_user_invite_email(email, link)` por enquanto apenas log/print. Auditoria: `tenant_user_invited`.
- **Validação de token:** `GET /auth/invite/{token}` (público). Retorna tenant_name, email, role, expires_at, valid (true se token existe, não aceito e não expirado).
- **Aceitar convite:** `POST /auth/invite/{token}/accept` (body: password). Público. Regras: token válido (não aceito, não expirado), senha obrigatória, limite `max_internal_users` respeitado. Cria User (email, password_hash, tenant_id, role, is_active=True), define `accepted_at` no convite, auditoria `tenant_user_invite_accepted`, retorna JWT para login imediato.
- **Frontend:** Página `/invite/:token` que valida o token, exibe tenant e e-mail, formulário de senha e botão "Criar conta e entrar"; após sucesso grava token e redireciona para `/chat`. Na tela de detalhe do tenant (`/admin/tenants/:id`), seção "Convidar por e-mail" com e-mail, papel e botão "Enviar convite".

---

## 2. ARQUIVOS ALTERADOS

| Arquivo | Alteração |
|--------|-----------|
| `api/app/models.py` | Modelo `TenantUserInvite` |
| `api/app/main.py` | Import `TenantUserInvite`; inclusão do router `invite_auth` |
| `api/app/schemas.py` | `InviteCreateBody`, `InviteValidateOut`, `InviteAcceptBody` |
| `api/app/invite_email.py` | **Novo** — `send_user_invite_email(email, invite_link)` (placeholder) |
| `api/app/routers/admin_tenants.py` | `POST /{tenant_id}/invites` (criar convite, enviar link, auditoria) |
| `api/app/routers/invite_auth.py` | **Novo** — `GET /auth/invite/{token}`, `POST /auth/invite/{token}/accept` |
| `frontend/src/lib/api.ts` | `getInviteByToken`, `acceptInvite`, `createTenantInvite` |
| `frontend/src/pages/Invite.tsx` | **Novo** — página de aceitar convite (validar, senha, criar conta, redirect) |
| `frontend/src/pages/AdminTenantDetail.tsx` | Seção "Convidar por e-mail" + `handleSendInvite` |
| `frontend/src/main.tsx` | Rota `/invite/:token` |
| `api/tests/test_invites_fase13.py` | **Novo** — testes de modelo de convite (criação, expirado, aceito) |

---

## 3. MODELAGEM

- **TenantUserInvite**
  - **Tabela:** `tenant_user_invites`
  - **Campos:** id (PK), tenant_id (FK tenants), email (string, index), role (string), token (string, unique, index), created_by_user_id (FK users, nullable), created_at, expires_at, accepted_at (nullable).
  - **Regras:** email normalizado (lower + trim) na criação; role em {member, tenant_admin}; token único; accepted_at null até o aceite.
  - **Uso:** Um registro por convite; o usuário só é criado ao aceitar (POST accept). Token usado uma vez; expira em 48h (configurável por `INVITE_EXPIRE_HOURS`).

---

## 4. CRIAÇÃO DE CONVITE

- **Endpoint:** `POST /admin/tenants/{tenant_id}/invites`
- **Body:** `InviteCreateBody`: email, role (default "member").
- **Permissão:** `require_can_manage_tenant`.
- **Validações:** (1) tenant existe; (2) e-mail não vazio e contém @; (3) role em {member, tenant_admin}; (4) e-mail não pertence a usuário existente; (5) não existe convite pendente (mesmo e-mail, mesmo tenant, accepted_at null, expires_at > now); (6) `check_tenant_limit_internal_users` (não permitir convite quando já no limite).
- **Persistência:** Inserção de `TenantUserInvite` com token = `secrets.token_urlsafe(32)`, expires_at = now + 48h.
- **E-mail:** `send_user_invite_email(email, invite_link)`; link = `{PUBLIC_BASE_URL}/#/invite/{token}`. Por enquanto a função só registra o link (log/print).
- **Resposta:** invite_id, email, role, expires_at, message.
- **Auditoria:** `tenant_user_invited` com payload (email, role, tenant_id, created_by).

---

## 5. ACEITAÇÃO DE CONVITE

- **Endpoint:** `POST /auth/invite/{token}/accept`
- **Body:** `InviteAcceptBody`: password.
- **Público:** Não exige autenticação.
- **Validações:** (1) token existe, accepted_at null, expires_at > now; (2) senha não vazia; (3) `check_tenant_limit_internal_users`; (4) e-mail ainda não é de usuário existente.
- **Persistência:** Criação de `User` (email, password_hash, tenant_id, role, is_active=True); atualização do convite com `accepted_at = now`.
- **Resposta:** token (JWT), user_id, tenant_id para login imediato.
- **Auditoria:** `tenant_user_invite_accepted` com payload (email, role, tenant_id, invite_id).

---

## 6. FRONTEND

- **Página /invite/:token:** Carrega `GET /auth/invite/{token}`. Se valid=false, exibe "Convite inválido ou expirado" e link para login. Se valid=true, exibe nome do tenant, e-mail e role, campo de senha e botão "Criar conta e entrar". No submit chama `POST /auth/invite/{token}/accept`; em sucesso grava o token em localStorage e redireciona para `/chat` (com reload para atualizar o auth).
- **Admin tenant detail:** Na seção "Usuários do tenant", bloco "Convidar por e-mail" com input de e-mail, select de papel (member, tenant_admin) e botão "Enviar convite". Sucesso exibe mensagem; erro exibido na área de erro da página.

---

## 7. SEGURANÇA

- Token gerado com `secrets.token_urlsafe(32)`, único e não previsível.
- Token usado uma vez: ao aceitar, `accepted_at` é preenchido; validação e accept exigem accepted_at null.
- Expiração: 48h; validação e accept exigem expires_at > now.
- E-mail normalizado (trim + lower) na criação do convite e na criação do usuário.
- Limite `max_internal_users` verificado na criação do convite e no accept.
- Auditoria em criação de convite e aceite.
- Endpoints de convite (GET/POST) são públicos; aceite exige senha e só cria usuário se o convite for válido.

---

## 8. AUDITORIA

- **tenant_user_invited:** Ao criar convite (POST invites). Inclui tenant_id, user_id do quem convidou, resource_type="invite", resource_id, message e payload (email, role, tenant_id, created_by).
- **tenant_user_invite_accepted:** Ao aceitar convite (POST accept). Inclui tenant_id, resource_type="user", resource_id do novo usuário, message e payload (email, role, tenant_id, invite_id).

---

## 9. TESTES

- **api/tests/test_invites_fase13.py**
  - Criação de registro de convite com token e expiração.
  - Convite com expires_at no passado.
  - Convite com accepted_at preenchido (já usado).

Testes de integração (POST invites com auth, GET validate, POST accept com criação de usuário, token expirado/reutilizado, limite de usuários) podem ser ampliados com TestClient e overrides de get_db.

---

## 10. COMPATIBILIDADE

- Criação manual de usuário (POST /admin/tenants/{id}/users), login, desativação, roles e demais fluxos permanecem iguais.
- Convite é um fluxo adicional; usuários existentes e limites continuam sendo aplicados (max_internal_users na criação do convite e no accept).
- Frontend: nova rota e nova seção no admin; rotas e páginas antigas inalteradas.

---

## 11. LIMITES

- Envio real de e-mail: `send_user_invite_email` apenas registra o link (log/print); integração SMTP ou provedor de e-mail fica para fase futura.
- Listagem de convites pendentes (ex.: GET /admin/tenants/{id}/invites) não implementada.
- Reenvio de convite ou cancelamento de convite não implementado.
- Confirmação de senha (campo "repetir senha") no frontend opcional e não implementada nesta fase.

---

## 12. PRÓXIMO PASSO

- Integrar envio real de e-mail (SMTP ou API) em `send_user_invite_email`.
- Endpoint e UI para listar convites pendentes e opcionalmente cancelar/reenviar.
- Fase 14 — Revogação de sessão + segurança JWT (invalidar tokens ao desativar usuário, etc.).
