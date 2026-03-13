# Fase 15 — Gestão completa de convites + envio real de e-mail

## 1. RESUMO EXECUTIVO

Foi implementada a **gestão operacional de convites** e o **envio real de e-mail**:

- **Listagem:** `GET /admin/tenants/{tenant_id}/invites` retorna todos os convites do tenant com status calculado (pending, accepted, expired, cancelled).
- **Cancelamento:** `POST /admin/tenants/{tenant_id}/invites/{invite_id}/cancel` define `cancelled_at = now()`; apenas convites não aceitos e não cancelados podem ser cancelados.
- **Reenvio:** `POST /admin/tenants/{tenant_id}/invites/{invite_id}/resend` gera novo token, nova expiração (48h) e reenvia o e-mail; apenas convites não aceitos e não cancelados podem ser reenviados.
- **Envio real:** `send_user_invite_email` usa SMTP quando `SMTP_HOST`, `SMTP_USER` e `SMTP_PASSWORD` estão configurados; caso contrário mantém fallback em log/print. Assunto e corpo conforme especificação, com `tenant_name`.
- **Frontend:** Seção "Convites enviados" na página do tenant com tabela (E-mail, Papel, Status, Criado, Expira, Ações). Ações: pendente → Reenviar e Cancelar; expirado → Reenviar; aceito/cancelado → sem ação.
- **Segurança:** Convites aceitos não podem ser cancelados; cancelados não podem ser aceitos nem reenviados; validação de token em `GET/POST /auth/invite/*` considera `cancelled_at`. Limite `max_internal_users` continua respeitado no aceite.

---

## 2. ARQUIVOS ALTERADOS

| Arquivo | Alteração |
|--------|-----------|
| `api/app/models.py` | Campo `cancelled_at` (DateTime, nullable) em `TenantUserInvite` |
| `api/app/main.py` | Migração `_fix_invite_cancelled_at` e chamada no startup |
| `api/app/schemas.py` | Schema `InviteListItemOut` (id, email, role, created_at, expires_at, accepted_at, cancelled_at, status) |
| `api/app/invite_email.py` | SMTP real (env: SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_FROM); assinatura com `tenant_name`; assunto e corpo padronizados |
| `api/app/routers/invite_auth.py` | `_get_valid_invite` e `validate_invite` rejeitam convites com `cancelled_at` preenchido |
| `api/app/routers/admin_tenants.py` | Filtro `cancelled_at.is_(None)` na verificação de convite pendente duplicado; helper `_invite_status`; `GET /{tenant_id}/invites`; `POST /{tenant_id}/invites/{invite_id}/cancel`; `POST /{tenant_id}/invites/{invite_id}/resend`; chamada a `send_user_invite_email` com `tenant_name` na criação e no resend |
| `frontend/src/lib/api.ts` | Tipos `InviteListItem`; `getTenantInvites`, `cancelTenantInvite`, `resendTenantInvite` |
| `frontend/src/pages/AdminTenantDetail.tsx` | Estado `tenantInvites`, `inviteActionId`; efeito para carregar convites; `refetchInvites`, `handleCancelInvite`, `handleResendInvite`; seção "Convites enviados" com tabela e botões Reenviar/Cancelar; mensagem de sucesso do convite atualizada |
| `api/tests/test_invites_management_fase15.py` | **Novo** — testes de listagem, cancelamento, reenvio (token/expiração), convite aceito não cancelável |
| `docs/FASE_15_GESTAO_CONVITES_EMAIL_REAL.md` | **Novo** — este documento |

---

## 3. MODELAGEM

- **cancelled_at (TenantUserInvite)**  
  - **Tipo:** DateTime, nullable.  
  - **Significado:** Quando preenchido, o convite está cancelado; não pode ser aceito nem reenviado.  
  - **Migração:** `_fix_invite_cancelled_at` no startup: adiciona a coluna em `tenant_user_invites` se não existir (PostgreSQL: `TIMESTAMP WITH TIME ZONE`; SQLite: `DATETIME`). Não preenche valor para registros existentes.

---

## 4. LISTAGEM DE CONVITES

- **Endpoint:** `GET /admin/tenants/{tenant_id}/invites`  
- **Permissão:** `require_can_manage_tenant`  
- **Resposta:** Lista de objetos com `id`, `email`, `role`, `created_at`, `expires_at`, `accepted_at`, `cancelled_at` (ISO quando existir), e `status`.  
- **Status:**  
  - `accepted` se `accepted_at != null`  
  - `cancelled` se `cancelled_at != null`  
  - `expired` se `expires_at < now`  
  - `pending` caso contrário  
- Ordenação: `created_at` descendente.

---

## 5. CANCELAMENTO

- **Endpoint:** `POST /admin/tenants/{tenant_id}/invites/{invite_id}/cancel`  
- **Permissão:** `require_can_manage_tenant`  
- **Regras:** Convite deve pertencer ao tenant, não ter `accepted_at` e não ter `cancelled_at`.  
- **Persistência:** `cancelled_at = now()` (UTC).  
- **Auditoria:** `tenant_user_invite_cancelled` com payload (invite_id, email, tenant_id, cancelled_by).  
- **Resposta:** `{ "success": true, "message": "Invite cancelled" }`.

---

## 6. REENVIO

- **Endpoint:** `POST /admin/tenants/{tenant_id}/invites/{invite_id}/resend`  
- **Permissão:** `require_can_manage_tenant`  
- **Regras:** Convite deve pertencer ao tenant, não ter `accepted_at` e não ter `cancelled_at`.  
- **Atualizações:** `token = novo token seguro`, `expires_at = now + 48h`.  
- **E-mail:** Chamada a `send_user_invite_email(email, invite_link, tenant_name)`.  
- **Auditoria:** `tenant_user_invite_resent` com payload (invite_id, email, tenant_id).  
- **Resposta:** `{ "success": true, "expires_at": "<ISO>", "message": "Invite resent" }`.

---

## 7. ENVIO DE E-MAIL

- **Configuração (env):**  
  - `SMTP_HOST`, `SMTP_PORT` (default 587), `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` (fallback: `SMTP_USER`).  
- **Comportamento:** Se `SMTP_HOST`, `SMTP_USER` e `SMTP_PASSWORD` estiverem definidos, o envio é feito via SMTP (STARTTLS). Caso contrário, apenas log e print do link (desenvolvimento).  
- **Assunto:** `Você foi convidado para acessar {tenant_name} na SWAY`.  
- **Corpo:** Texto em português com saudação, menção ao workspace, link do convite, aviso de expiração em 48h e orientação para ignorar se não esperado.  
- **Assinatura da função:** `send_user_invite_email(email, invite_link, tenant_name="")`. Usada na criação do convite e no resend.

---

## 8. FRONTEND

- **API:**  
  - `getTenantInvites(tenantId)` → lista de `InviteListItem`.  
  - `cancelTenantInvite(tenantId, inviteId)`.  
  - `resendTenantInvite(tenantId, inviteId)`.  
- **Página Admin Tenant Detail:**  
  - Nova seção "Convites enviados" com tabela (E-mail, Papel, Status, Criado, Expira, Ações).  
  - Status exibido como Pendente / Aceito / Expirado / Cancelado.  
  - Ações: **pending** → Reenviar e Cancelar; **expired** → Reenviar; **accepted** e **cancelled** → sem botão.  
  - Após enviar novo convite, a lista de convites é atualizada.  
  - Mensagem de sucesso ao enviar convite atualizada para refletir envio real ou log.

---

## 9. SEGURANÇA

- Convites com `accepted_at` preenchido não podem ser cancelados (retorno 400).  
- Convites com `cancelled_at` preenchido não são considerados válidos em `_get_valid_invite` e em `validate_invite` (valid=false / 400 no accept).  
- Convites cancelados não podem ser reenviados (400).  
- Na criação de convite, só é considerado “pendente duplicado” quem tem `cancelled_at` null (evita bloquear novo convite para o mesmo e-mail após cancelamento).  
- Limite `max_internal_users` continua verificado na criação do convite e no aceite.

---

## 10. TESTES

- **Arquivo:** `api/tests/test_invites_management_fase15.py`  
- **Cobertura:**  
  - Listagem: dois convites (um pendente, um aceito).  
  - Cancelamento: definição de `cancelled_at`.  
  - Reenvio: atualização de `token` e `expires_at`.  
  - Convite aceito: presença de `accepted_at` (impede cancelamento na regra de negócio).

---

## 11. COMPATIBILIDADE

- Fluxos existentes mantidos: aceitar convite, criar usuário manual, login, desativação.  
- Convites antigos sem `cancelled_at` permanecem com status pending/expired/accepted conforme as regras atuais.  
- Validação de token e aceite passam a considerar `cancelled_at`; tokens de convites já cancelados deixam de ser aceitos.  
- Sem SMTP configurado, o comportamento de convite continua o mesmo (log/print), apenas com assinatura e conteúdo de e-mail padronizados.

---

## 12. PRÓXIMO PASSO

- Configurar SMTP em produção e testar envio real.  
- Opcional: e-mail HTML e templates (ex.: Jinja2) para convite.  
- Opcional: listar “convites pendentes” em destaque ou filtros por status na UI.  
- Manter auditoria e, se necessário, relatórios de convites (aceitos, expirados, cancelados) por tenant.
