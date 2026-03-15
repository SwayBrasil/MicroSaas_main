# Rodar a SWAY localmente

Guia de instalação e execução da plataforma SWAY no ambiente de desenvolvimento. Para visão geral do produto e arquitetura, veja o [README](../README.md) e [ARQUITETURA_SWAY.md](ARQUITETURA_SWAY.md).

---

## 1. Instalação

### Backend

```bash
cd api
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### Frontend

```bash
cd frontend
npm install
```

---

## 2. Variáveis de ambiente

### Backend (`api/.env` ou export)

| Variável | Obrigatória | Descrição |
|----------|-------------|-----------|
| `OPENAI_API_KEY` | Sim | Chave OpenAI. Para rodar sem chat real use ex.: `sk-dummy-local`. |
| `JWT_SECRET` | Recomendado | Segredo do JWT. Em local use ex.: `dev-secret`. |
| `DB_URL` | Não | Default: `sqlite:///./dev.db`. PostgreSQL: `postgresql://user:pass@localhost:5432/sway`. |
| `CORS_ALLOW_ORIGINS` | Não | Default inclui portas 3000 e 5173. |
| `DEV_LOGIN_EMAIL` | Não | E-mail do usuário de dev (default: `admin@local.dev`). |
| `DEV_LOGIN_PASSWORD` | Não | Senha do usuário de dev (default: `Admin`). |

Opcionais: `APP_NAME`, `INBOX_OWNER_EMAIL`, `STRIPE_*`, SMTP, WhatsApp (Z-API, Twilio, Meta). Exemplo completo: `api/.env.example`.

### Frontend

| Variável | Descrição |
|----------|-----------|
| `VITE_API_BASE_URL` | URL da API. Em dev default: `http://localhost:8000`. |

Opcional: criar `frontend/.env` com `VITE_API_BASE_URL=http://localhost:8000`.

---

## 3. Rodar backend

```bash
cd api
source .venv/bin/activate
export OPENAI_API_KEY="${OPENAI_API_KEY:-sk-dummy-local}"
export JWT_SECRET="${JWT_SECRET:-dev-secret}"
export DB_URL="${DB_URL:-sqlite:///./dev.db}"
python3 -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Ou, com `api/.env` configurado:

```bash
cd api
source .venv/bin/activate
./run_local.sh
```

API disponível em **http://localhost:8000** (ou http://127.0.0.1:8000).

---

## 4. Rodar frontend

```bash
cd frontend
npm run dev
```

Frontend em **http://localhost:5173**. A aplicação usa rotas em hash (ex.: `#/login`, `#/dashboard`). Acesse sempre pela porta 5173; o backend (8000) não serve as páginas do frontend.

---

## 5. URLs locais

| Recurso | URL |
|---------|-----|
| Frontend | http://localhost:5173 |
| Backend | http://localhost:8000 |
| Docs (OpenAPI) | http://localhost:8000/docs |
| Health | http://localhost:8000/health |
| Readiness | http://localhost:8000/readiness |

---

## 6. Usuários de teste

| Papel | E-mail | Senha |
|-------|--------|--------|
| **Platform admin** | `admin@local.dev` | `Admin` |
| **Member (seed dev)** | `member@local.dev` | `Member` |
| **Member (após convite)** | E-mail do convite | Senha definida no aceite |

O usuário `admin@local.dev` é criado no primeiro startup da API (bootstrap). Se o login retornar "Invalid credentials", confira: (1) apenas uma instância da API na porta 8000; (2) API iniciada após o seed; (3) uso de `admin@local.dev` e senha `Admin`.

---

## 7. Testes automatizados

```bash
cd api
source .venv/bin/activate
python3 -m pytest tests/ -v --tb=short
```

---

## 7.1 Dados de demonstração

Para popular o banco com tenants, usuários, conversas e métricas fictícias (ambiente de demo):

```bash
# Na raiz do projeto (com a API já iniciada ao menos uma vez, para criar planos e admin)
PYTHONPATH=api python3 api/scripts/seed_demo_data.py
```

O script remove dados existentes (exceto usuário **platform_admin**), cria 4 tenants (Aurora Moda, Clínica Vida+, AutoPrime, Demo), usuários, agents, conversas, mensagens, tasks, convites e audit log. Credenciais dos usuários de demo: **Demo123** (ex.: admin@auroramoda.com, admin@clinicavida.com, admin@autoprime.com, admin@demo.com).

A suíte inclui testes de auth, tenants, agents, convites, tasks, dashboard, billing, auditoria e outros fluxos críticos.

---

## 8. Docker (opcional)

Para subir com Docker Compose (API, frontend e PostgreSQL):

```bash
docker compose -f infra/docker-compose.yml up --build
```

Configure `infra/.env` conforme `infra/.env.example`. Para webhooks do WhatsApp é necessário expor a API (ex.: ngrok na porta 8000).

---

## 9. Limitações no ambiente local

- **Stripe:** Checkout e portal dependem de credenciais reais; sem elas os fluxos de pagamento não funcionam.
- **SMTP:** Envio real de e-mail (convites, test-email) depende de SMTP configurado; sem SMTP o fluxo pode usar fallback por log.
- **WhatsApp:** Webhooks e envio dependem de Z-API, Twilio ou Meta configurados.
- **Chat com IA:** Respostas dependem de `OPENAI_API_KEY` válida; com chave dummy a API sobe, mas chamadas ao modelo podem falhar.

---

## 10. Checklist manual

Use no navegador após subir backend e frontend (http://localhost:5173).

- **Auth:** Login com `admin@local.dev` / `Admin`; logout; redirecionamento em rotas protegidas sem token.
- **Dashboard:** Dashboard do tenant e (como platform_admin) dashboard global em Admin.
- **Usuários:** Listar/criar/alterar role/desativar usuários do tenant (conforme permissões).
- **Convites:** Criar convite; listar status (pending, accepted, etc.); reenviar/cancelar; abrir link de aceite (`#/invite/:token`).
- **Settings:** Configurações do tenant; branding (nome, logo, cores); SMTP; testar envio de e-mail.
- **Analytics:** Analytics do tenant; trocar período; cards e atividade.
- **Notificações / Auditoria:** Listar notificações; como platform_admin, auditoria global.
- **Billing:** Página de billing e uso (sem Stripe real pode exibir estado/uso sem quebrar).

Para validação visual detalhada de fluxos admin vs. usuário comum, veja `docs/VALIDACAO_VISUAL_FLUXOS.md` (se existir).

---

## 11. Troubleshooting

- **Login 401 "Invalid credentials":** Uma única instância da API na 8000; API iniciada após o seed; usuário `admin@local.dev` com senha `Admin`. Se o banco foi criado com seed antigo, reinicie a API ou ajuste o hash no banco.
- **404 em GET / ou GET /login:** Essas rotas não existem no backend. Use o **frontend** em http://localhost:5173 (rotas em hash: `#/login`, `#/chat`, etc.).
- **CORS / Preflight 400:** Backend deve ter `CORS_ALLOW_ORIGINS` incluindo `http://localhost:5173` e `http://127.0.0.1:5173` (já é o default).
- **Frontend não inicia (uv_interface_addresses):** Use `npx vite --host 127.0.0.1 --port 5173` no diretório `frontend`. O `vite.config.ts` já define `host: '127.0.0.1'` e `port: 5173`.
