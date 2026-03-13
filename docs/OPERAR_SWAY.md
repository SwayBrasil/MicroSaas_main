# Operar a SWAY em produção

Checklist para onboarding de cliente e operação do SaaS. Para rodar localmente, veja [RODAR_SWAY_LOCAL.md](RODAR_SWAY_LOCAL.md).

---

## Pré-requisitos

- Banco PostgreSQL (ou SQLite em dev)
- Pelo menos um **platform_admin** (bootstrap ou seed)
- Planos cadastrados no sistema

---

## Deploy do backend

```bash
cd api
source .venv/bin/activate
pip install -r requirements.txt
export APP_ENV=production
export JWT_SECRET="<segredo-forte>"
export DB_URL="postgresql://user:pass@host:5432/sway"
# Outras variáveis: OPENAI_API_KEY, STRIPE_*, SMTP, CORS_ALLOW_ORIGINS, etc.
uvicorn app.main:app --workers 4 --host 0.0.0.0 --port 8000
```

Use variáveis de ambiente ou arquivo `.env` (nunca comitar segredos). Em produção, `APP_ENV=production` desativa rotas `/debug/*`.

---

## Deploy do frontend

```bash
cd frontend
npm install
npm run build
```

Sirva os arquivos de `frontend/dist` com Nginx, Caddy ou outro servidor HTTP. Configure a URL da API via `VITE_API_BASE_URL` no build (ex.: `VITE_API_BASE_URL=https://api.seudominio.com npm run build`). Para testar o build localmente: `npm run preview`.

---

## Checklist: onboarding de novo cliente

Siga na ordem. Como **platform_admin** (ex.: `admin@local.dev` / `Admin`):

### 1️⃣ Criar tenant

- Acesse **Admin → Tenants** (ou `/#/admin/tenants`).
- Clique em **Criar tenant**.
- Preencha: **Nome**, **Slug** (único), **Plano** (ex.: Starter).
- Opcional: e-mail e senha do primeiro **tenant_admin**.
- Confirme: tenant aparece na lista.

### 2️⃣ Configurar branding

- Entre no tenant (clique no tenant criado) ou, se já estiver como tenant_admin desse tenant, vá em **Configurações** (`/#/settings`).
- Em **Branding**: Nome da marca, URL do logo, Cor primária (ex.: `#4f46e5`).
- Salve. O header e o título da página passam a refletir o branding.

### 3️⃣ Criar agent

- No **detalhe do tenant** (`/#/admin/tenants/{id}`), seção **Agents do tenant**.
- Clique em **Criar agent**.
- Preencha: Nome, Provider (zapi, meta, twilio), Número WhatsApp (E.164).
- Salve. O agent deve aparecer como **Ativo**.

### 4️⃣ Configurar SMTP

- Em **Configurações** (`/#/settings`), seção **SMTP**.
- Host, Porta, Usuário, Senha, From; marque **SMTP habilitado**.
- Use **Testar envio de e-mail** para validar.

### 5️⃣ Enviar convite

- No detalhe do tenant, seção **Usuários e convites**.
- E-mail do convidado e **Papel** (member ou tenant_admin).
- Clique em **Enviar convite**. O convite aparece com status **Pendente**; o link é enviado por e-mail (se SMTP configurado).

### 6️⃣ Aceitar convite

- O convidado abre o link recebido por e-mail (ex.: `https://seu-dominio/#/invite/TOKEN`).
- Define a **senha** e clica em **Criar conta e entrar**.
- O usuário é criado e já entra no workspace (dashboard ou chat, conforme feature `stats`).

### 7️⃣ Validar dashboard

- Com o novo usuário (member ou tenant_admin), acesse **Início** / **Dashboard**.
- Confira resumo, primeiros passos e atividade.

### 8️⃣ Validar workspace pronto

- No detalhe do tenant, confira o card **Prontidão go-live**.
- Quando **branding**, **agent ativo**, **SMTP**, **usuário extra**, **convite enviado** e **atividade** estiverem ok, o sistema exibe **Workspace pronto para operação**.

---

## Endpoints operacionais

| Endpoint        | Uso                                      |
|----------------|------------------------------------------|
| `GET /health`  | Liveness: retorna `{"ok": true}`.        |
| `GET /readiness` | Readiness: database, platform_admin, plans, etc. Retorna `ok: false` se algo crítico falhar. |

---

## Logs e erros

- **Backend:** logs estruturados no formato `timestamp level service [tenant_id=N] [user_id=N] message` (login, criação de tenant/agent/convite, aceite de convite, criação de task, erros 500).
- **Frontend:** erros não tratados são registrados no console com o prefixo `[SWAY FRONTEND ERROR]` (`window.onerror` e `window.onunhandledrejection`).

---

## Backup

- **PostgreSQL:** use `./scripts/backup_db.sh` ou `pg_dump sway > backup_YYYYMMDD.sql`.
- Documentado no README principal.

---

## Segurança

- Headers de segurança aplicados: `X-Frame-Options`, `X-Content-Type-Options`, `X-XSS-Protection`, `Referrer-Policy`.
- Rate limit: 5 requisições por minuto por IP em `POST /auth/login`, aceite de convite e criação de tenant/invites.
- Em produção: `APP_ENV=production`; rotas `/debug/*` retornam 404.
