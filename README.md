# SWAY · Plataforma de Atendimento Inteligente

**SWAY** é uma plataforma SaaS multi-tenant de atendimento inteligente que combina agentes de IA, automação de conversas e gestão operacional em um único sistema. Cada **workspace** (tenant) possui seu próprio branding, **agents**, usuários e convites, com roles **platform_admin**, **tenant_admin** e **member**.

---

## Principais recursos

- **Multi-tenant** — Isolamento completo por tenant; criação de workspaces via painel admin.
- **Agents** — Agentes de atendimento por workspace (WhatsApp Z-API, Twilio, Meta); ativação/desativação e configuração por tenant.
- **Integração WhatsApp** — Inbox omnichannel; webhooks e envio via provedores configuráveis.
- **Convites e gestão de usuários** — Convite por e-mail, aceite com definição de senha; papéis member e tenant_admin.
- **Tasks persistidas** — Tarefas por usuário e tenant; CRUD completo e persistência em banco.
- **CRM leve** — Contatos, tags, notas e lembretes associados a conversas.
- **Dashboard e analytics** — Métricas do workspace, primeiros passos, atividade recente e analytics por período.
- **Handover IA → humano** — Takeover manual e respostas humanas no chat.
- **Branding por workspace** — Nome, logo e cores por tenant; refletidos no header e na experiência do usuário.
- **Logs estruturados** — Formato padronizado (timestamp, level, tenant_id, user_id, message) para login, criação de tenant/agent/convite, tasks e erros.
- **Health e readiness** — Endpoints para liveness e verificação operacional (database, platform_admin, plans).
- **Segurança básica** — JWT, rate limiting em rotas sensíveis, headers de segurança e backup de banco.

---

## Arquitetura

```
api/           # Backend FastAPI
  app/
    routers/   # Auth, threads, CRM, tasks, admin (tenants, plans, audit), billing, dashboard, settings, analytics, invite
    services/  # LLM, media
    providers/ # Z-API, Twilio, Meta (WhatsApp)
    models/    # Tenant, User, Agent, Thread, Message, Task, Contact, Plan, Billing, etc.
frontend/      # React + Vite + TypeScript
  src/
    pages/     # Login, Chat, Dashboard, Contacts, Tasks, Settings, Admin (tenants, plans, audit), etc.
    components/# AppHeader, guards (Feature, PlatformAdmin, TenantDetail)
infra/         # Docker Compose, configs
scripts/       # backup_db.sh
docs/          # Documentação (rodar local, operar, arquitetura, roadmap)
```

Detalhes: **[docs/ARQUITETURA_SWAY.md](docs/ARQUITETURA_SWAY.md)**.

---

## Rodando localmente

Instalação, variáveis de ambiente, backend (uvicorn), frontend (Vite) e usuários de teste estão descritos em:

**[docs/RODAR_SWAY_LOCAL.md](docs/RODAR_SWAY_LOCAL.md)**

---

## Deploy em produção

Checklist de onboarding de cliente, deploy do backend e do frontend, logs, backup, health/readiness e segurança:

**[docs/OPERAR_SWAY.md](docs/OPERAR_SWAY.md)**

---

## URLs do sistema

| Ambiente | URL |
|----------|-----|
| **Frontend (dev)** | http://localhost:5173 |
| **Backend** | http://localhost:8000 |
| **Docs (OpenAPI)** | http://localhost:8000/docs |
| **Health** | http://localhost:8000/health |
| **Readiness** | http://localhost:8000/readiness |

---

## Usuários de desenvolvimento

| Papel | E-mail | Senha |
|-------|--------|--------|
| **Platform admin** | `admin@local.dev` | `Admin` |
| **Member** | Criado via **convite** (e-mail + senha definida no aceite). Em dev existe seed `member@local.dev` / `Member`. |

Credenciais antigas (ex.: `dev@local.com` / `123`) não são mais utilizadas.

---

## Segurança

- **Autenticação:** JWT; token em `Authorization: Bearer`; logout invalida sessão.
- **Rate limiting:** 5 requisições por minuto por IP em login, aceite de convite e criação de tenant/invites.
- **Headers:** `X-Frame-Options`, `X-Content-Type-Options`, `X-XSS-Protection`, `Referrer-Policy` aplicados pelo backend.
- **Logs:** Eventos estruturados (login, tenant, agent, convite, task, erros 500); sem dados sensíveis em mensagens.
- **Backup:** Script `scripts/backup_db.sh` para PostgreSQL; documentado em [docs/OPERAR_SWAY.md](docs/OPERAR_SWAY.md).
- **Produção:** `APP_ENV=production` desativa rotas `/debug/*` e habilita bootstrap opcional do primeiro platform_admin.

---

## Roadmap

Funcionalidades futuras (não implementadas) estão em:

**[docs/ROADMAP.md](docs/ROADMAP.md)**

Exemplos: novos canais (Instagram, Telegram), API pública, métricas avançadas, templates de mensagens, integrações externas. Itens já entregues (multi-tenant, agents, convites, tasks, dashboard, readiness, etc.) não constam do roadmap.

---

## Licença

Defina a licença desejada (ex.: MIT) em `LICENSE`.

---

## Suporte

Para dúvidas ou problemas, abra uma issue no repositório.
