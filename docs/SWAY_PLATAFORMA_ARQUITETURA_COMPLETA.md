# Plataforma SWAY — Arquitetura Completa e Plano de Migração

Documento técnico para transformar o projeto atual em **plataforma real da SWAY**, multi-tenant e white-label, com base universal compartilhada e customizações por cliente.

---

# PARTE 1 — DIAGNÓSTICO DO PROJETO ATUAL

## 1. Arquitetura atual do projeto

### Backend

| Aspecto | Estado atual |
|--------|----------------|
| **Framework** | FastAPI (Python), Uvicorn |
| **Arquivo principal** | `api/app/main.py` (~3200+ linhas): rotas de auth, threads, messages, webhooks (Twilio, Meta, Z-API), WooCommerce, debug, recursos estáticos |
| **Routers** | `takeover` (prefix `/threads`), `tasks` (prefix `/tasks`), `crm` (prefix `/contacts`) montados em `main.py`. `profile.py` existe mas **não está incluído** |
| **Serviços** | `llm_service.py` (OpenAI + prompt de arquivo/env), `zapi_batcher.py`, `media_processor.py`, `wc_data.py` (WooCommerce JSON) |
| **Provedores WhatsApp** | `api/app/providers/__init__.py`: um provider ativo por processo (`WHATSAPP_PROVIDER` = zapi \| twilio) |

### Frontend

| Aspecto | Estado atual |
|--------|----------------|
| **Stack** | React 18, Vite 5, TypeScript, React Router 6 (HashRouter) |
| **Entrada** | `frontend/src/main.tsx`: Router → AuthProvider → AppShell (AppHeader + Routes) |
| **API** | `frontend/src/lib/api.ts`: `BASE_URL = import.meta.env.VITE_API_BASE_URL \|\| "http://localhost:8000"`; token em `localStorage`; header `Authorization: Bearer <token>` |
| **Rotas** | `/login` (pública), `/`, `/chat`, `/contacts`, `/contacts/:threadId`, `/kanban`, `/tasks`, `/profile`; todas protegidas exceto login |

### Autenticação

| Onde | Comportamento |
|------|----------------|
| **Backend** `api/app/auth.py` | JWT com `JWT_SECRET`, `JWT_EXPIRES_MINUTES`; `create_token(user_id)` coloca só `sub` e `exp`; `get_current_user` decodifica e carrega `User` por `sub`; **não há `tenant_id` no token** |
| **Login** | `POST /auth/login` (email, password) → `LoginResponse(token=...)`; sem tenant na resposta |
| **Frontend** `frontend/src/auth.tsx` | `loginRequest` → guarda token em `localStorage`; `getMe()` para preencher `user`; redireciona para `/chat` após login; **não há noção de tenant nem redirecionamento por cliente** |

### Banco

| Aspecto | Estado atual |
|--------|----------------|
| **Engine** | PostgreSQL (prod) ou SQLite (`sqlite:///./dev.db`), `api/app/db.py` |
| **Modelos** `api/app/models.py` | `User`, `Thread`, `Message`, `Contact`, `ContactTag`, `ContactNote`, `ContactReminder`; **sem Tenant, sem Agent** |
| **Thread** | `user_id` (FK users), `external_user_phone`, `human_takeover`, `meta` (JSON), etc. |
| **Isolamento** | Apenas por `user_id`; a API **não filtra** threads por usuário na listagem (retorna todas) |

### Webhooks

- **Twilio:** `POST /webhooks/twilio` → normaliza `From`, chama `_process_incoming_whatsapp_message`.
- **Meta:** `GET/POST /webhooks/meta` → POST processa mensagem e chama a mesma função.
- **Z-API:** `POST /webhooks/zapi` → batcher; no flush chama `_zapi_flush_callback` → `_process_incoming_whatsapp_message`.
- Em todos: **owner** = `User` com `email == os.getenv("INBOX_OWNER_EMAIL", "Admin")` (criado se não existir). **Nenhum identificador de tenant no payload.**

### Threads e mensagens

- Thread: criada/buscada por `(owner.id, external_user_phone)` em `_process_incoming_whatsapp_message`.
- `GET /threads` em `main.py` (linhas ~1072–1085): **retorna todas as threads** (`db.query(Thread).order_by(Thread.id.desc()).all()`), sem filtro por `user_id` nem tenant.
- Mensagens: salvas em `Message` com `thread_id`; histórico usado em `run_llm`.

### Chat

- Frontend: página `Chat.tsx`; lista threads e mensagens via `listThreads()`, `getMessages(threadId)`; envio por `sendMessage`; SSE opcional para tempo real.
- Backend: resposta da LLM em `_process_incoming_whatsapp_message`; envio via `whatsapp_send_text`/`send_media` (provider).

### Takeover

- `api/app/routers/takeover.py`: `POST /threads/{thread_id}/takeover` (ativa/desativa), `POST /threads/{thread_id}/human-reply` (envia mensagem humana). Usa `get_current_user`; **não verifica se o thread pertence ao tenant do user** (hoje não existe tenant).

### Catálogo

- Em `main.py` (~1718–1830): após resposta da LLM, regex `[ENVIAR_CATALOGO: agendas_femininas|...|velas_aromatizadores]`; dicionário fixo `catalog_files` com nomes de PDF/imagem; path fixo `Path(__file__).parent / "resources" / "catalogos"`.

### Prompt

- `api/app/services/llm_service.py`: instruções de `AGENT_INSTRUCTIONS` (env) ou `AGENT_INSTRUCTIONS_FILE` (default `"/app/app/agent_instructions.txt"`); carregadas **uma vez** no import do módulo (`AGENT_INSTRUCTIONS = _load_agent_instructions()`); `run_llm(message, thread_history, takeover)` usa esse texto global.

### Métricas

- `GET /stats` em `main.py`: conta threads totais; **não há métricas por tenant, por agente, nem uso de LLM/tokens**.

### Branding

- Frontend: título "SWAY", favicon, logo em `index.html` e componentes; **tudo estático**, sem API de branding.

### Deploy

- Um deploy = um cliente (um .env, um número WhatsApp, um owner, um prompt). Infra: Docker Compose (db, api, frontend), Caddy com host exemplo `thatamimos.swaybrasil.com`.

---

## 2. Acoplamentos atuais (lista exata)

### Hardcodes de cliente

| Arquivo | Linhas (aprox.) | Conteúdo |
|---------|------------------|----------|
| `api/app/main.py` | 59–64 | `WELCOME_MESSAGE_FIRST_DAY` com "Thata Mimos Personalizados" |
| `api/app/main.py` | 1324, 2008, 2789 | `owner_email = os.getenv("INBOX_OWNER_EMAIL", "Admin")`; owner único em 3 fluxos (Twilio, Meta, Z-API) |
| `api/app/agent_instructions.txt` | 1–320 | Identidade e regras 100% Thata Mimos |
| `api/app/services/wc_data.py` | 11–18 | `arejano_wc_data.json` (outro cliente no nome do arquivo) |

### Hardcodes de branding

| Arquivo | Conteúdo |
|---------|----------|
| `frontend/index.html` | `<title>SWAY · Atendimento com IAs Verticais</title>`, og:title, favicon `/img/sway_logo.jpeg` |
| `frontend/src/components/AppHeader.tsx` | Texto "Sway" no header |
| `frontend/src/pages/Login.tsx` | Textos e título Sway |
| `frontend/src/styles.css` | Classes `.why-sway-*`, "Paleta (Sway Brasil)" |

### Hardcodes de prompt

| Arquivo | Conteúdo |
|---------|----------|
| `api/app/agent_instructions.txt` | Prompt completo Thata Mimos |
| `api/app/services/llm_service.py` | 38–39: `DEFAULT_PROMPT_FILE = "/app/app/agent_instructions.txt"`; 68: `AGENT_INSTRUCTIONS = _load_agent_instructions()` (global) |

### Hardcodes de catálogo

| Arquivo | Linhas | Conteúdo |
|---------|--------|----------|
| `api/app/main.py` | 1721 | Regex `[ENVIAR_CATALOGO\s*:\s*(agendas_femininas|...|velas_aromatizadores)]` |
| `api/app/main.py` | 1746–1755 | `catalog_files = {"agendas_femininas": {...}, "velas_aromatizadores": {...}}` com nomes fixos de arquivos |
| `api/app/main.py` | 1785, 2390 | `resources_dir = Path(__file__).parent / "resources" / "catalogos"` |

### Hardcodes de domínio

| Arquivo | Conteúdo |
|---------|----------|
| `infra/Caddyfile.example` | `thatamimos.swaybrasil.com` |
| `frontend/vite.config.ts` | Exemplo `graficaarejano.swaybrasil.com` |

### Hardcodes de regras de negócio

| Arquivo | Linhas | Conteúdo |
|---------|--------|----------|
| `api/app/main.py` | 1466–1467, 1633 | Mensagem fixa "Fazemos sim convites de casamento..." e `_user_mentions_wedding(content)` |
| `api/app/main.py` | 2197–2336 | `_BLOCKLIST_SET`, `_NO_AUTOMATION_SET` globais; `_load_blocklist()`, `_load_no_automation()` de env |

### Uso de owner único

- **Onde:** `_process_incoming_whatsapp_message` (~1324), fluxo Meta (~2008), fluxo Z-API fromMe (~2789). Sempre: `User` com `email == INBOX_OWNER_EMAIL`; todas as threads ficam desse user.

### Uso de env global

- **Variáveis que definem “um cliente” por deploy:** `INBOX_OWNER_EMAIL`, `WHATSAPP_BLOCKLIST_E164`, `WHATSAPP_NO_AUTOMATION_E164`, `AGENT_INSTRUCTIONS_FILE`, `AGENT_INSTRUCTIONS`, `PUBLIC_BASE_URL`, `WHATSAPP_PROVIDER`, Twilio/Z-API/Meta (um número/instância por deploy).

### O que impede multi-tenant real

1. Não existe entidade Tenant nem Agent no banco.
2. Webhooks não recebem tenant; owner é único por env.
3. Prompt, welcome, blocklist e catálogos são globais (arquivo/env ou variáveis em memória).
4. `GET /threads` e `GET /contacts` retornam todos os registros, sem filtro por tenant/user.
5. JWT não carrega `tenant_id`; frontend não sabe para qual cliente redirecionar.
6. Um processo = um número WhatsApp; não há mapeamento número → tenant.

---

## 3. Gargalos atuais

### Técnicos

- Um número WhatsApp por processo; N clientes = N deploys ou lógica de roteamento por número não implementada.
- Prompt e blocklist carregados no startup/global; não há cache por tenant.
- Listagem de threads/contacts sem filtro: risco de vazamento quando houver mais de um “cliente” no mesmo BD.

### Produto

- Não dá para liberar/ocultar features por cliente (CRM, catálogo, takeover, etc.) sem alterar código ou env.
- Não dá para ter ações/automações específicas por cliente sem hardcode.

### Manutenção

- Qualquer mudança de regra ou texto exige redeploy ou edição manual no servidor.
- Dois clientes = dois conjuntos de .env e possivelmente dois deploys.

### Segurança

- Sem tenant_id nas queries; um bug pode expor dados de um cliente a outro.
- Credenciais e listas sensíveis no .env por deploy.

### Deploy

- Novo cliente = novo ambiente, novo domínio, novo certificado; custo e tempo altos.

### Escalabilidade

- Blocklist em memória não escala para muitos números; reinício perde estado se não houver persistência.

### Acoplamento

- Código e assets (prompt, catálogos) acoplados a um cliente (Thata Mimos, arejano); novo cliente exige duplicação ou refactor.

### UX

- Login único não redireciona para o “ambiente do cliente”; não há experiência white-label (subdomínio + branding por cliente).

---

# PARTE 2 — ARQUITETURA ALVO DA SWAY

## 4. Arquitetura alvo ideal da SWAY

A plataforma deve ser **uma base universal** com **personalização por cliente (tenant)** e **por agente**, sem clonar projeto.

### Diagrama textual (visão geral)

```
                    ┌─────────────────────────────────────────────────────────┐
                    │                  swaybrasil.com (portal)                  │
                    │  /login  →  auth  →  descobre tenant  →  redirect         │
                    └─────────────────────────────────────────────────────────┘
                                                          │
         ┌────────────────────────────────────────────────┼────────────────────────────────────────────────┐
         │                                                │                                                │
         ▼                                                ▼                                                ▼
┌─────────────────┐                          ┌─────────────────┐                          ┌─────────────────┐
│ thatamimos.      │                          │ cliente2.       │                          │ app.            │
│ swaybrasil.com  │                          │ swaybrasil.com  │                          │ swaybrasil.com  │
│ (white-label)   │                          │ (white-label)   │                          │ (genérico)      │
│ branding A      │                          │ branding B      │                          │ branding SWAY   │
└────────┬────────┘                          └────────┬────────┘                          └────────┬────────┘
         │                                             │                                                │
         └─────────────────────────────────────────────┼────────────────────────────────────────────┘
                                                       │
                                                       ▼
                    ┌─────────────────────────────────────────────────────────┐
                    │              API SWAY (backend único)                     │
                    │  - JWT com tenant_id (ou resolvido por Host)              │
                    │  - Todas as rotas filtram por tenant_id                   │
                    │  - Webhooks: número/instância → agent → tenant_id         │
                    └─────────────────────────────────────────────────────────┘
                                                       │
                                                       ▼
                    ┌─────────────────────────────────────────────────────────┐
                    │              PostgreSQL (um banco)                        │
                    │  tenants | agents | users | threads | messages | ...     │
                    │  tenant_features | tenant_branding | agent_configs       │
                    └─────────────────────────────────────────────────────────┘
```

### Componentes alvo

| Componente | Responsabilidade |
|------------|-------------------|
| **Base universal** | Backend único (FastAPI), frontend único (React), design system SWAY, login central, painel admin, métricas globais, evoluções de produto que valem para todos |
| **Por tenant** | Branding, domínio/subdomínio, features habilitadas, configurações, billing/plano, usuários internos, agentes |
| **Por agente** | Número/instância WhatsApp, prompt, welcome, blocklist, no-automation, catálogos, regras específicas, integrações (ex.: WooCommerce) |
| **Módulos opcionais** | CRM, Tasks, Kanban, Catálogo, Takeover, WooCommerce, etc.; habilitados por tenant via feature flags |

---

## 5. Estratégia recomendada para o frontend

**Recomendação: um frontend único compartilhado, com branding dinâmico e feature flags.**

| Opção | Recomendação | Motivo |
|-------|----------------|--------|
| Um frontend único | **Sim** | Uma base de código; atualizações e design system únicos; menos custo de manutenção. |
| Vários frontends por cliente | **Não** | Duplicação e divergência; só faria sentido para um cliente com produto totalmente diferente. |
| Branding dinâmico | **Sim** | Título, logo, favicon, cores e nome vêm de API (`/me` ou `GET /tenant/settings`); aplicados no bootstrap da app. |
| Feature flags | **Sim** | Backend retorna `tenant.features` (ex.: `{ crm: true, catalog: true }`); front esconde/mostra rotas e módulos. |
| Subdomínio por cliente | **Sim** | `thatamimos.swaybrasil.com`, `cliente2.swaybrasil.com`; mesmo build; tenant resolvido por Host no backend ou no front para chamar API correta. |
| Path por cliente | Alternativa | `swaybrasil.com/app/thatamimos`; funciona, mas subdomínio é mais claro para white-label e cookies. |

**Conclusão:** Um único frontend, servido em subdomínios (ou path), que ao carregar chama a API (com base URL derivada do Host ou config), obtém branding e features do tenant (via JWT ou Host) e aplica tema + rotas habilitadas.

---

## 6. Estratégia recomendada para o backend

**Recomendação: um backend único multi-tenant, com configuração dinâmica por tenant/agente e suporte a “plugins” por tenant.**

| Opção | Recomendação | Motivo |
|-------|----------------|--------|
| Um backend multi-tenant | **Sim** | Uma codebase; isolamento por tenant_id em todas as queries; webhooks resolvem tenant por número/instância. |
| Vários backends por cliente | **Não** | Custo e manutenção altos; só em cenário de compliance extremo. |
| Configuração dinâmica por tenant | **Sim** | Prompt, welcome, blocklist, catálogos, features em BD (ou storage por tenant); sem redeploy para mudar. |
| Módulos/plugins por cliente | **Sim (estrutura)** | Tabelas `tenant_actions` ou `agent_rules` com tipo + config (JSON); motor de regras executa “ações” configuráveis; ações customizadas por cliente sem alterar código core. |
| Feature flags por tenant | **Sim** | `tenant_features` ou `tenant.settings.features`; backend e front consultam para habilitar/desabilitar módulos. |
| Integrações por tenant | **Sim** | `tenant_integrations` ou `agent_integrations` (tipo: woocommerce, webhook, etc.; credenciais/config em BD criptografado ou secret manager). |

**Conclusão:** Um único backend; toda configuração (incl. ações customizadas e integrações) por tenant/agente no banco; webhooks mapeiam número/instância → agent → tenant e usam essa config.

---

# PARTE 3 — LOGIN CENTRAL E REDIRECIONAMENTO

## 7. Solução para login centralizado

### Fluxo proposto

```
1. Usuário acessa https://swaybrasil.com/login (ou app.swaybrasil.com/login)
2. Frontend (página de login) envia POST /auth/login { email, password } para API (api.swaybrasil.com ou mesmo domínio com path /api)
3. Backend valida credenciais, carrega User (com tenant_id), gera JWT com: sub=user_id, tenant_id=..., tenant_slug=..., redirect_url=... (opcional)
4. Backend responde { token, user: { id, email, tenant_id, tenant_slug, tenant_name, branding?, features? } }
5. Frontend guarda token (localStorage ou cookie httpOnly se mesmo domínio pai)
6. Frontend redireciona para: https://{tenant_slug}.swaybrasil.com/#/chat (ou swaybrasil.com/app/{tenant_slug}/#/chat)
7. No subdomínio do cliente, a app carrega; nas próximas requisições envia Authorization: Bearer <token>; API valida JWT e usa tenant_id do token para filtrar dados
```

### Onde o login acontece

- **URL única:** `https://swaybrasil.com/login` (ou `app.swaybrasil.com/login`). Um único HTML/JS para todos os tenants; não é necessário um login por subdomínio.

### Onde a sessão fica

- **Opção A (recomendada para simplicidade):** JWT em `localStorage` no frontend; a cada request o front envia `Authorization: Bearer <token>`. O token contém `tenant_id` e `tenant_slug`; o redirect após login leva ao subdomínio do tenant; no subdomínio o mesmo token é usado (localStorage é por origem; ao redirecionar para `thatamimos.swaybrasil.com` o localStorage é outro — então é preciso **passar o token no redirect**).
- **Problema:** localStorage não é compartilhado entre subdomínios. Então:
  - **Opção B:** Login sempre em um único domínio (ex.: `app.swaybrasil.com`); após login, redirecionar para `app.swaybrasil.com/#/app/thatamimos/chat` (path por tenant). Assim o token fica no mesmo domínio e não há problema de cookie/localStorage entre subdomínios.
  - **Opção C:** Usar **cookie com domain=.swaybrasil.com** para o token (ou refresh token); assim todos os subdomínios compartilham o cookie. Backend seta `Set-Cookie: token=...; Domain=.swaybrasil.com; Path=/; HttpOnly; Secure`. Frontend no subdomínio já recebe o cookie nas próximas chamadas à API.

**Recomendação:** Para **subdomínios** (thatamimos.swaybrasil.com), usar **cookie com Domain=.swaybrasil.com** para persistir sessão entre login (swaybrasil.com ou app.swaybrasil.com) e o subdomínio do cliente. Para **path** (swaybrasil.com/app/thatamimos), localStorage no mesmo domínio já basta.

### Validação do token

- Backend: middleware ou dependency `get_current_user` decodifica JWT, carrega User, valida `tenant_id` se presente; em toda rota protegida usa-se `user.tenant_id` para filtrar. Não é necessário validar “Host” em toda request se o tenant vier no token (o token foi emitido no login com o tenant do user).

### Descoberta do tenant

- No login: backend busca `User` por email; `User` tem `tenant_id`; carrega `Tenant` (slug, name, branding, features); devolve no response para o front montar redirect e aplicar branding.

### Redirecionamento

- Frontend recebe `tenant_slug` (e opcionalmente `redirect_path`) na resposta do login; redireciona para:
  - **Subdomínio:** `window.location.href = "https://" + tenant_slug + ".swaybrasil.com/#/chat"` (e pode passar token como query param one-time para o subdomínio gravar no localStorage, ou confiar em cookie).
  - **Path:** `window.location.href = "/#/app/" + tenant_slug + "/chat"` (mesmo domínio, token já está no localStorage).

### Cookies entre subdomínios

- Para sessão compartilhada entre `swaybrasil.com` e `thatamimos.swaybrasil.com`: cookie com `Domain=.swaybrasil.com`. Login em `app.swaybrasil.com` seta o cookie; ao redirecionar para `thatamimos.swaybrasil.com`, o browser envia o cookie nas requisições para `api.swaybrasil.com` (se a API estiver em api.swaybrasil.com e o cookie for para esse domínio). **Recomendação:** API em `api.swaybrasil.com`; cookie `Domain=.swaybrasil.com`; assim tanto o login quanto qualquer subdomínio enviam o cookie à API.

### Modelo de autenticação recomendado

- **JWT (access token)** com claims: `sub` (user_id), `tenant_id`, `tenant_slug`, `exp`, `iat`. Guardado em **cookie httpOnly** `Domain=.swaybrasil.com` para funcionar em todos os subdomínios, ou em localStorage se usar apenas path por tenant.
- **Refresh token (opcional):** para renovar access token sem pedir senha de novo; pode ser opcional na Fase 1.
- **SSO interno:** não obrigatório no início; um único login (email/senha) que já resolve o tenant e redireciona é suficiente.

### Conversa com o frontend atual

- **Mudanças no front:** (1) Tela de login pode continuar em `/login` mas a **URL da aplicação** deve ser a central (swaybrasil.com/login) ou a do tenant (tenant.swaybrasil.com); (2) após login, em vez de `navigate("/chat")`, usar `window.location.href = redirect_url` (subdomínio ou path do tenant); (3) resposta do login deve incluir `tenant_slug`, `redirect_url` ou `tenant_host` para o front montar o redirect; (4) se usar cookie, o front não precisa ler token do localStorage para enviar (o browser envia o cookie); (5) `getMe()` (ou equivalente) deve retornar `tenant` com branding e features para aplicar no layout.

---

## 8. Estrutura ideal de URLs

| Estrutura | Exemplo | Prós | Contras |
|-----------|---------|------|--------|
| **Login central + subdomínio por tenant** | swaybrasil.com/login → thatamimos.swaybrasil.com/#/chat | White-label claro; cada cliente “vê” seu domínio | Cookie deve ser .swaybrasil.com; DNS wildcard |
| **Login central + path por tenant** | swaybrasil.com/login → swaybrasil.com/app/thatamimos/#/chat | Mesmo domínio; sem problema de cookie; um certificado | URL menos “white-label” |
| **app.swaybrasil.com** | app.swaybrasil.com/login, app.swaybrasil.com/thatamimos/chat | Separação portal vs app | Subdomínio extra |
| **Só path** | swaybrasil.com/login, swaybrasil.com/app/tenant_slug/... | Simples; fácil de implementar primeiro | Menos “white-label” |

**Recomendação para o seu caso:**

- **Fase 1–2:** Usar **path por tenant:** `https://swaybrasil.com/login` e após login `https://swaybrasil.com/app/{tenant_slug}/#/chat`. Mesmo domínio, token em localStorage, sem complexidade de cookie entre subdomínios.
- **Fase 3 (white-label):** Introduzir **subdomínio por tenant:** `https://thatamimos.swaybrasil.com`; login continua em `https://swaybrasil.com/login` (ou app.swaybrasil.com); após login, redirect para `https://thatamimos.swaybrasil.com/#/chat` com token passado por query param (one-time) para o subdomínio gravar em localStorage, **ou** usar cookie `Domain=.swaybrasil.com` para a API.

**Estrutura final sugerida:**

- **Portal / login:** `https://swaybrasil.com` (site institucional), `https://app.swaybrasil.com/login` (ou swaybrasil.com/login).
- **API:** `https://api.swaybrasil.com` (ou api. dentro do mesmo domínio).
- **App por tenant (path):** `https://app.swaybrasil.com/app/{tenant_slug}/#/chat` (e demais rotas).
- **App por tenant (subdomínio):** `https://{tenant_slug}.swaybrasil.com/#/chat`.

---

# PARTE 4 — MODELAGEM DE DADOS / BANCO DE DADOS

## 9. Modelagem robusta para a plataforma

A modelagem deve suportar: tenants, branding, users, permissões, agentes, configurações, números WhatsApp, contatos, threads, mensagens, takeover, eventos, métricas, uso de LLM, logs, auditoria, features por tenant, ações customizadas, integrações, catálogos, prompts, automações, páginas/módulos, billing.

### Visão por camada

- **Universal (plataforma):** não “por tenant” — ex.: tabela de planos (billing), lista de features disponíveis no produto, logs de auditoria da própria plataforma (admin).
- **Por tenant:** tenants, tenant_branding, tenant_features, tenant_settings, tenant_integrations, tenant_actions (configuração de ações customizadas), users (user.tenant_id), billing/plano do tenant.
- **Por agente:** agents, agent_configs (ou settings em JSON), prompt/welcome/blocklist por agente, catálogos por agente, integrações por agente (ex.: WooCommerce por agente).
- **Por conversa:** threads (tenant_id, agent_id), messages, eventos de mensagem, status, uso de LLM por mensagem; contatos vinculados a thread (logo por tenant/agent).

---

## 10. Foco na modelagem de conversas

### Isolamento

- **Por tenant:** `threads.tenant_id` (FK); toda listagem e busca de threads filtram por `tenant_id` (do JWT ou do agent resolvido no webhook).
- **Por agente:** `threads.agent_id` (FK); um agente pertence a um tenant; conversas são “do agente” (número WhatsApp que atende); permite métricas e config por agente.

### Contatos

- **Contact** já existe; manter `thread_id` (1–1 com thread); isolamento por thread → tenant. Opcional: `tenant_id` redundante em Contact para queries diretas por tenant sem join.

### Mensagens

- **Message:** `thread_id`, `role` (user | assistant | system), `content`, `is_human` (takeover), `external_id` (dedup), mídia (media_url, media_type, etc.). Adicionar: `source` (enum: 'inbound' | 'outbound' | 'llm' | 'human' | 'system' | 'tool') para clareza; opcionalmente `provider` (zapi | twilio | meta) e `provider_message_id`; `tokens_input`, `tokens_output` (uso LLM) para métricas.

### Mensagens da LLM vs humanas vs ferramentas

- **LLM:** `role=assistant`, `is_human=False`; pode ter `source='llm'`.
- **Humanas:** `role=assistant`, `is_human=True`; `source='human'`.
- **Ferramentas:** hoje não há mensagens “tool” persistidas; se no futuro houver, `role='tool'` ou `source='tool'`.

### Mídia e falhas

- **Mídia:** já em `Message` (media_url, media_type, media_filename, media_mime_type). Manter; opcionalmente tabela `media_assets` (tenant_id, url, type) para controle.
- **Falhas:** tabela `message_events` ou `delivery_events` (message_id, event: 'sent' | 'delivered' | 'failed', provider, payload, created_at) ou registrar em `thread_events` com tipo `message_failed`.

### Takeover

- **Thread:** `human_takeover`, `human_takeover_until`, `last_human_message_at`, `last_user_message_at` já existem; manter. Eventos de “takeover started” / “takeover ended” podem ir em `thread_events` (thread_id, event_type, user_id, created_at).

### Status e origem

- **Status:** `thread_events` com event_type incluindo status (ex.: 'opened', 'closed', 'takeover_started'). Ou coluna `thread.status` (open | closed | takeover).
- **Origem:** `thread.origin` já existe (string); pode ser 'zapi' | 'twilio' | 'meta' | 'manual'; opcionalmente `thread.provider` para consistência.

### Custo/uso de tokens

- Tabela **`llm_usage`** (ou `message_llm_usage`): id, message_id (FK, nullable), thread_id, tenant_id, agent_id, model, tokens_input, tokens_output, cost_cents (opcional), created_at. Preenchida ao processar resposta da LLM.

### Eventos importantes do fluxo

- Tabela **`thread_events`**: id, thread_id, event_type (enum ou string: 'created', 'first_message', 'takeover_started', 'takeover_ended', 'message_sent', 'catalog_sent', etc.), payload (JSON), user_id (nullable), created_at. Índices: (thread_id, created_at), (tenant_id, created_at).

---

## 11. Tabelas recomendadas

### Core multi-tenant

| Tabela | Responsabilidade | Campos principais | Relacionamentos |
|--------|-------------------|-------------------|------------------|
| **tenants** | Cliente/organização | id, slug (unique), name, status, settings (JSONB), created_at, updated_at | 1–N agents, users, threads |
| **agents** | Inbox/agente (número WhatsApp, config) | id, tenant_id (FK), name, slug, whatsapp_provider (zapi\|twilio\|meta), whatsapp_phone_e164, zapi_instance_id (nullable), owner_user_id (FK nullable), prompt_source, prompt_text (ou path), welcome_message, settings (JSONB: blocklist, no_automation, catalog_config, etc.), created_at | N–1 tenant; 1–N threads |
| **users** | Usuário interno da plataforma | id, tenant_id (FK), email, password_hash, name, role (admin\|member), created_at | N–1 tenant; threads (owner legado) |
| **tenant_branding** | Branding por tenant | id, tenant_id (FK), logo_url, favicon_url, primary_color, title, company_name, custom_css (nullable) | N–1 tenant |
| **tenant_features** | Features habilitadas por tenant | id, tenant_id (FK), feature_key (crm, catalog, takeover, woocommerce, ...), enabled (bool) | N–1 tenant |
| **tenant_settings** | Configurações gerais do tenant | id, tenant_id (FK), key, value (JSONB) | N–1 tenant |

### Conversas

| Tabela | Responsabilidade | Campos principais | Relacionamentos |
|--------|-------------------|-------------------|------------------|
| **threads** | Conversa com um contato | id, tenant_id (FK), agent_id (FK), user_id (FK, owner/inbox owner), external_thread_id, title, external_user_phone, origin, provider, human_takeover, human_takeover_until, last_human_message_at, last_user_message_at, lead_level, lead_score, meta (JSONB), status, created_at | N–1 tenant, agent, user; 1–N messages, 1–1 contact |
| **messages** | Mensagem na conversa | id, thread_id (FK), role, content, is_human, source (inbound\|outbound\|llm\|human\|tool), external_id, provider, provider_message_id, media_url, media_type, media_filename, media_mime_type, created_at | N–1 thread |
| **contacts** | Contato final (CRM) | id, thread_id (FK unique), tenant_id (FK, redundante), user_id (FK), name, email, phone, company, total_orders, total_spent, average_ticket, most_bought_products, last_interaction_at, created_at, updated_at | N–1 thread, tenant |
| **thread_events** | Eventos do fluxo (takeover, status, etc.) | id, thread_id (FK), event_type, payload (JSONB), user_id (nullable), created_at | N–1 thread |
| **llm_usage** | Uso de tokens por mensagem/thread | id, message_id (FK nullable), thread_id (FK), tenant_id (FK), agent_id (FK), model, tokens_input, tokens_output, cost_cents (nullable), created_at | N–1 message, thread, tenant, agent |

### CRM (já existentes, garantir tenant)

| Tabela | Alteração |
|--------|-----------|
| contact_tags | contact → thread → tenant; sem coluna tenant_id se filtrar por contact.thread.tenant_id |
| contact_notes | idem |
| contact_reminders | idem |

### Configurações e extensões

| Tabela | Responsabilidade | Campos principais |
|--------|-------------------|-------------------|
| **agent_configs** | Config por agente (ou usar agents.settings) | id, agent_id (FK), key, value (JSONB) — ou tudo em agents.settings |
| **tenant_integrations** | Integrações por tenant (WooCommerce, etc.) | id, tenant_id (FK), integration_type, config (JSONB criptografado ou ref), enabled, created_at |
| **tenant_actions** | Ações customizadas por tenant (regras, webhooks) | id, tenant_id (FK), action_key, name, trigger_type, config (JSONB), enabled, created_at |
| **tenant_catalogs** | Catálogos por tenant/agente | id, tenant_id (FK), agent_id (FK nullable), slug, pdf_filename, image_filename, storage_path, created_at |

### Billing e auditoria

| Tabela | Responsabilidade | Campos principais |
|--------|-------------------|-------------------|
| **tenant_plans** (ou em tenant_settings) | Plano/limites do tenant | tenant_id, plan_key, limits (JSONB), period_start, period_end |
| **usage_logs** | Histórico de uso (mensagens, LLM, etc.) | id, tenant_id, period, metrics (JSONB), created_at |
| **audit_logs** | Auditoria de ações (quem fez o quê) | id, tenant_id (nullable), user_id (nullable), action, resource_type, resource_id, payload (JSONB), ip, created_at |

### Índices principais

- **threads:** (tenant_id, created_at), (tenant_id, external_user_phone), (agent_id, external_user_phone), (user_id).
- **messages:** (thread_id, created_at).
- **thread_events:** (thread_id, created_at), (tenant_id, created_at).
- **llm_usage:** (tenant_id, created_at), (agent_id, created_at).
- **contacts:** (tenant_id), (thread_id).

---

## 12. Diferenciação universal vs por tenant vs por agente vs por usuário/thread/mensagem

| Escopo | O que é | Exemplos |
|--------|---------|----------|
| **Universal** | Vale para toda a plataforma | Design system, lista de features disponíveis no produto, planos de preço, rotas da aplicação, lógica de login central |
| **Por tenant** | Config e dados do cliente | Branding, features habilitadas, configurações, integrações, ações customizadas, usuários internos, agentes, billing |
| **Por agente** | Config de um inbox/número | Prompt, welcome, blocklist, no-automation, catálogos, número WhatsApp, regras específicas do agente |
| **Por usuário** | Dado do usuário interno | Nome, email, permissões (role), preferências |
| **Por thread** | Dado da conversa | Mensagens, status, takeover, contato, eventos da thread |
| **Por mensagem** | Dado da mensagem | Conteúdo, mídia, origem, uso de LLM (tokens) |

---

# PARTE 5 — CUSTOMIZAÇÕES, FEATURES E AÇÕES POR CLIENTE

## 13. Arquitetura para features universais, opcionais e customizadas

- **Features universais:** sempre disponíveis (ex.: login, chat base, listagem de threads). Código único; não há “flag” para ligar/desligar.
- **Features opcionais por cliente:** módulos que podem estar on/off por tenant (CRM, Tasks, Kanban, Catálogo, Takeover, WooCommerce). Backend: tabela `tenant_features` (tenant_id, feature_key, enabled). Em toda rota que serve esse módulo, checar se o tenant tem a feature habilitada; senão, 403 ou esconder no front. Frontend: menu e rotas são montados a partir de `tenant.features` (vindo de `/me` ou `/tenant/settings`).
- **Ações customizadas por cliente:** regras do tipo “quando X, fazer Y” (ex.: quando mensagem contém “orcamento”, enviar webhook). Tabela `tenant_actions` (tenant_id, action_key, trigger_type, config JSON). Motor no backend (após processar mensagem ou em evento) percorre ações ativas do tenant e executa (webhook, atualizar campo, etc.). Não substitui o código core; apenas estende com comportamentos configuráveis.
- **Fluxos customizados:** podem ser “templates” de fluxo (ex.: fluxo de orçamento) configurados em JSON por tenant; o motor de agente ou um serviço interpreta o template. Fase mais avançada; na Fase 1–2 basta prompt + ações pontuais.

Implementação limpa:
- **Backend:** dependency `require_feature(feature_key)` que usa `current_tenant` e retorna 403 se a feature não estiver em `tenant_features`. Serviço `TenantActionsService.run_actions(tenant_id, event_type, payload)` que lê `tenant_actions` e executa.
- **Frontend:** contexto `TenantContext` com `features: Record<string, boolean>`; componente `FeatureGate({ feature, children })` que renderiza children só se feature true; rotas registradas condicionalmente com base em features.

---

## 14. Modelo de feature flags, módulos, ações e configurações

- **Feature flags por tenant:** tabela `tenant_features` (tenant_id, feature_key, enabled). feature_key: 'crm', 'catalog', 'takeover', 'kanban', 'tasks', 'woocommerce', 'custom_actions', etc.
- **Módulos por tenant:** mesmo conceito; “módulo” = conjunto de rotas e permissões; pode ser um subset de tenant_features (ex.: módulo “vendas” = catalog + crm).
- **Ações/plugins por tenant:** `tenant_actions` (id, tenant_id, action_key, name, trigger_type ['message_received', 'thread_created', 'catalog_sent', ...], config JSON, enabled). Backend chama após eventos relevantes.
- **Configurações por tenant:** `tenant_settings` (tenant_id, key, value JSONB) para chaves genéricas; ou tudo em `tenants.settings` JSONB.
- **Configurações por agente:** `agents.settings` JSONB (blocklist, no_automation, catalog_config, regras especiais) ou tabela `agent_configs` (agent_id, key, value).

---

## 15. Uso de tabelas dedicadas

| Tabela | Vale a pena? | Como |
|--------|----------------|------|
| **tenant_features** | **Sim** | (tenant_id, feature_key, enabled). Consulta rápida; listagem de “o que está ligado” por tenant. |
| **tenant_modules** | Opcional | Pode ser um subset de features (módulo = grupo de features); ou apenas convenção de naming (feature_key = 'module_crm'). |
| **tenant_integrations** | **Sim** | (tenant_id, integration_type, config, enabled). Para WooCommerce, webhooks externos, etc.; credenciais em config (criptografado). |
| **tenant_actions** | **Sim** | (tenant_id, action_key, trigger_type, config, enabled). Ações disparadas por eventos (message_received, etc.). |
| **agent_configs** | Ou em agents.settings | Se preferir normalizar: (agent_id, key, value). Senão, um JSONB em agents.settings cobre prompt_path, blocklist, catalog_config. |
| **tenant_branding** | **Sim** | (tenant_id, logo_url, favicon_url, primary_color, title, company_name). Um registro por tenant; ou JSONB em tenants.settings. |
| **tenant_settings** | **Sim** | (tenant_id, key, value) para chaves genéricas (timezone, language, etc.) ou tenants.settings JSONB. |

Recomendação: **tenant_features**, **tenant_integrations**, **tenant_actions**, **tenant_branding** como tabelas (ou campos dedicados em `tenants`); **agent_configs** podem ser só `agents.settings` JSONB no início.

---

# PARTE 6 — DESIGN, SITE, MÉTRICAS E CAMADA UNIVERSAL

## 16. Elementos universais da SWAY

- **Design system:** componentes (botões, inputs, cards, header, sidebar), tokens de cor (com override por tenant para primary), tipografia, espaçamentos.
- **Componentes base:** layout (AppShell), navegação, tabelas, formulários, modais; tudo no design system.
- **Login:** tela de login única (email/senha); lógica de redirect por tenant após sucesso.
- **Dashboard base:** estrutura de dashboard (grid, cards de resumo); conteúdo dos cards pode depender de features e métricas do tenant.
- **Chat base:** lista de threads, painel de mensagens, envio, indicador de typing, takeover (se feature ativa).
- **Métricas base:** estrutura de “métricas disponíveis” (mensagens, tempo de resposta, etc.); agregação por tenant/agent no backend.
- **Billing:** se houver, telas de plano/uso são da plataforma; dados por tenant.
- **Notificações:** componente de toasts/notificações; conteúdo vem da API.
- **Painel admin:** (para super-admin da SWAY) gestão de tenants, usuários globais; só para role platform_admin.
- **Navegação e layouts:** menu principal e estrutura de páginas são universais; itens de menu são filtrados por tenant_features.
- **Estrutura de páginas:** rotas base (/chat, /contacts, /tasks, etc.); rota só é acessível se a feature estiver habilitada (FeatureGate).

## 17. O que deve ser customizável por cliente

- **Logo, favicon, cores, título, company_name:** em tenant_branding (ou tenant.settings.branding).
- **Módulos disponíveis:** tenant_features; front mostra/esconde menus e rotas.
- **Cards e widgets no dashboard:** quais widgets mostrar pode vir de tenant_settings (ex.: dashboard_layout) ou por feature.
- **Textos:** labels e mensagens padrão podem ser sobrescritos por tenant (tenant_settings ou tenant_branding.custom_texts).
- **Comportamentos:** regras de agente (prompt, welcome, blocklist), ações customizadas (tenant_actions), integrações (tenant_integrations).
- **Menus:** ordem e visibilidade por feature; opcionalmente tenant_settings.menu_order.
- **Métricas especiais:** tenant pode ter métricas adicionais (campos em usage_logs ou tenant_settings.metrics_config).

## 18. Arquitetura de frontend recomendada

- **Design system universal:** pasta `src/design-system/` (ou `src/ui/`) com componentes base e temas; tema default SWAY; tema por tenant sobrescreve variáveis CSS (--primary-color, etc.) e assets (logo, favicon).
- **Branding dinâmico:** no bootstrap (após login ou na carga da página do tenant), chamar `GET /me` ou `GET /tenant/settings`; resposta inclui `tenant.branding`; aplicar em `document.title`, favicon, logo no header, `document.documentElement.style.setProperty('--primary-color', ...)`.
- **Widgets plugáveis:** dashboard composto por componentes “widget” (MessagesCount, AvgResponseTime, etc.); lista de widgets a exibir vem de config (features + tenant_settings.dashboard_widgets).
- **Rotas controladas por feature flags:** mapa feature_key → rotas; Router usa lista de rotas filtrada por tenant.features; ou `<Route element={<FeatureGate feature="crm"><Contacts /></FeatureGate>} />`.
- **Módulos carregados por config:** não obrigatório lazy-load por tenant; basta não registrar rota se feature desligada. Opcional: lazy import de páginas pesadas por feature.
- **Menus dinâmicos:** configuração de itens de menu (path, label, icon, feature_key); renderizar apenas itens cujo feature_key está true em tenant.features.

---

# PARTE 7 — MÉTRICAS E OBSERVABILIDADE

## 19. Métricas universais e por cliente

- **Número de mensagens:** contar por thread/tenant/agent em `messages`; agregar por dia/semana/mês (materialized view ou job).
- **Tempo de resposta:** diferença entre created_at da mensagem do usuário e da próxima mensagem assistant; médias por tenant/agent.
- **Taxa de takeover:** threads com human_takeover=true / total threads ativas; por tenant/agent.
- **Uso por agente:** mensagens, threads, uso de LLM por agent_id.
- **Uso por cliente:** idem por tenant_id.
- **Leads e conversões:** definir “lead” (ex.: thread com lead_level preenchido) e “conversão” (ex.: evento ou tag); contar por tenant.
- **Uso de catálogo:** eventos thread_events com event_type='catalog_sent' ou contagem em messages com metadata.
- **Uso de features:** contagem de ações por feature (ex.: quantas vezes o CRM foi aberto) se quiser; opcional.
- **Custo de LLM:** soma de llm_usage.cost_cents (ou tokens * preço) por tenant/agent/período.
- **Volume por canal:** threads.origin ou provider; contagem por tenant.
- **Uso por período:** agregações por dia/semana/mês em tabela `usage_logs` ou `tenant_metrics_daily`.

## 20. O que salvar, agregar, dashboard, log, evento, analytics

| Dado | Onde | Uso |
|------|------|-----|
| **Eventos brutos** | thread_events, llm_usage (por mensagem) | Log; replay; auditoria |
| **Agregados por dia/tenant** | usage_logs ou tenant_metrics_daily (tenant_id, date, messages_count, threads_count, llm_tokens, takeover_count, ...) | Dashboard; billing; relatórios |
| **Dashboard** | Queries em cima de usage_logs + threads + messages (resumos) | API retorna métricas para o front exibir |
| **Log** | audit_logs (ações de usuário); application logs (stdout) | Auditoria; debug |
| **Evento** | thread_events (takeover, catalog_sent, etc.) | Análise de fluxo; métricas derivadas |
| **Analytics** | Tabela de eventos ou materialized view; processamento assíncrono (job noturno) para agregar | Evitar consultas pesadas em tempo real |

Recomendação: **materialized view** ou **job assíncrono** que preenche `tenant_metrics_daily` (e opcionalmente `agent_metrics_daily`); dashboard lê essa tabela. Eventos brutos em `thread_events` e `llm_usage` para detalhe e recálculo.

---

# PARTE 8 — PLANO DE MIGRAÇÃO

## 21. Plano em fases

### Fase 1 — Ajustes mínimos inteligentes

**Objetivo:** Isolar dados por “owner” (user), permitir dois clientes no mesmo backend sem novo modelo de dados; reduzir riscos de vazamento; preparar terreno para tenant.

**Arquivos afetados:** `api/app/main.py` (list_threads, list_contacts, get_thread, get_contact, etc.), `api/app/routers/crm.py`, `api/app/routers/takeover.py`.

**Models/tabelas:** Nenhuma nova tabela. Garantir que todas as listagens e gets filtrem por `user_id` do usuário logado (threads: Thread.user_id == user.id; contacts: Contact.user_id == user.id ou via thread). Hoje list_threads não filtra; list_contacts não filtra.

**Endpoints:** GET /threads, GET /contacts, GET /threads/{id}, GET /contacts/{id}, PATCH/DELETE de thread/contact — todos devem verificar que o recurso pertence ao user (ou ao tenant do user, quando existir tenant).

**Frontend:** Nenhuma mudança obrigatória; continua um deploy; usuários diferentes veem apenas suas threads (quando backend filtrar).

**Riscos:** Nenhum se o filtro for aplicado corretamente; comentários no código dizem “compartilhadas”, então hoje pode haver mais de um user com threads no mesmo BD.

**Dependências:** Nenhuma.

**Ordem:** 1) Adicionar filtro user_id em list_threads; 2) Adicionar filtro em list_contacts (por user_id ou thread.user_id); 3) Em get_thread e get_contact, verificar ownership; 4) Idem em takeover e CRM (só acessar thread/contact do user).

---

### Fase 2 — Base multi-tenant correta

**Objetivo:** Introduzir tenants e agents; migrar dados existentes para um tenant “default” e um agent; webhooks resolvem agent por número/instância; prompt, welcome, blocklist e catálogos por agente; isolamento total por tenant_id.

**Arquivos afetados:** `api/app/models.py`, `api/app/schemas.py`, `api/app/db.py` (migrações), `api/app/main.py` (webhooks, _process_incoming_whatsapp_message, listagens), `api/app/auth.py` (token com tenant_id), `api/app/services/llm_service.py` (run_llm com agent_id), `api/app/routers/*`.

**Models/tabelas:** Novas: tenants, agents, tenant_branding, tenant_features. Alterações: users.tenant_id, threads.tenant_id, threads.agent_id; contacts.tenant_id (opcional). Migração: criar tenant default, agent default, associar users e threads existentes.

**Endpoints:** POST /auth/login retorna tenant_id, tenant_slug, branding, features. GET /threads (e demais) filtram por tenant_id. Novo: GET /tenant/settings ou dados em /me. Webhooks: resolver agent por número/instância (tabela agents com whatsapp_phone_e164 ou zapi_instance_id).

**Frontend:** Consumir tenant_id e tenant_slug no login; aplicar branding se vier na resposta; opcionalmente redirect por path (/app/{tenant_slug}).

**Riscos:** Migração de dados; downtime curto se necessário; validar que nenhuma rota esquece de filtrar por tenant_id.

**Dependências:** Fase 1 concluída.

**Ordem:** 1) Criar modelos Tenant, Agent e tabelas; 2) Migração de dados (tenant default, agent default, user.tenant_id, thread.tenant_id/agent_id); 3) Auth: incluir tenant no JWT e no response do login; 4) Dependency get_current_tenant; 5) Filtros por tenant_id em todas as rotas; 6) Webhooks: mapeamento número/instância → agent; 7) run_llm e config (prompt, welcome, blocklist, catálogos) por agente; 8) Frontend: branding e redirect.

---

### Fase 3 — Login central + branding + white-label

**Objetivo:** Login em URL central (swaybrasil.com/login ou app.swaybrasil.com/login); redirect para ambiente do tenant (path ou subdomínio); branding dinâmico; cookie opcional para subdomínios.

**Arquivos afetados:** Frontend: auth.tsx, Login.tsx, main.tsx (base URL por tenant ou Host), index.html (título dinâmico). Backend: CORS para todos os subdomínios; resposta de login com redirect_url; opcional: Set-Cookie com Domain=.swaybrasil.com.

**Models/tabelas:** Nenhuma nova; usar tenant_branding e tenant_slug.

**Endpoints:** Login já retorna tenant_slug; opcional: GET /tenant/settings?slug=... (público para branding antes de login, se necessário).

**Frontend:** Página de login única; após login, redirecionar para redirect_url (path ou subdomínio); no destino, aplicar branding da resposta ou GET /me; persistir token (localStorage ou cookie).

**Riscos:** Cookie domain e CORS; testar em todos os subdomínios.

**Dependências:** Fase 2.

**Ordem:** 1) Backend: login response com redirect_url e tenant_slug; 2) Frontend: redirect após login; 3) Base URL da API no front (por tenant ou config); 4) Branding dinâmico no load; 5) (Opcional) Cookie para subdomínios; 6) DNS e Caddy para subdomínios.

---

### Fase 4 — Módulos, ações customizadas e métricas avançadas

**Objetivo:** tenant_features ativas em produção; tenant_actions executadas nos eventos; métricas agregadas (tenant_metrics_daily, llm_usage); dashboard e relatórios por tenant/agent.

**Arquivos afetados:** Backend: middleware/dependency require_feature; TenantActionsService; job de agregação de métricas; endpoints de métricas. Frontend: FeatureGate; menus e rotas condicionais; dashboards de métricas.

**Models/tabelas:** tenant_actions, usage_logs ou tenant_metrics_daily; llm_usage preenchido ao chamar LLM.

**Endpoints:** GET /metrics (por tenant/agent/período); POST (interno) ou trigger para ações; checagem de feature em cada rota de módulo.

**Frontend:** Páginas de métricas; widgets condicionais por feature.

**Riscos:** Performance de agregações; garantir que ações customizadas não quebrem o fluxo (try/except, log).

**Dependências:** Fase 3.

**Ordem:** 1) tenant_features e require_feature em rotas de CRM, Tasks, etc.; 2) Front FeatureGate e menus; 3) llm_usage ao processar LLM; 4) thread_events em pontos chave; 5) Job de agregação e tenant_metrics_daily; 6) API de métricas e dashboard; 7) tenant_actions e motor de execução.

---

# PARTE 9 — ENTREGA FINAL

## 23. Resumo executivo

- **Diagnóstico:** Projeto single-tenant; owner único por env; prompt, welcome, blocklist e catálogos globais; listagens sem filtro por tenant/user; JWT sem tenant; um deploy = um cliente.
- **Arquitetura recomendada:** Backend único multi-tenant; frontend único com branding dinâmico e feature flags; login central com redirect por tenant (path ou subdomínio); configuração por tenant/agente no banco; tabelas tenants, agents, tenant_features, tenant_branding, tenant_actions, etc.; conversas com tenant_id e agent_id; métricas e auditoria por tenant.
- **Login central:** swaybrasil.com/login (ou app.swaybrasil.com/login); resposta com tenant_slug e redirect_url; redirect para path ou subdomínio do tenant; sessão em cookie (subdomínios) ou localStorage (path).
- **Frontend:** Um único build; branding e features da API; rotas e menus condicionais; design system universal.
- **Backend:** Um único app; todas as rotas filtram por tenant_id; webhooks mapeiam número/instância → agent → tenant; config (prompt, welcome, blocklist, catálogos) por agente/tenant no BD.
- **Banco:** tenants, agents, users (tenant_id), threads (tenant_id, agent_id), messages, contacts, thread_events, llm_usage, tenant_features, tenant_branding, tenant_actions, tenant_integrations, audit_logs, usage_logs.
- **Features/customizações:** tenant_features (on/off por módulo); tenant_actions (ações disparadas por evento); tenant_integrations; agent.settings (prompt, welcome, blocklist, catalog_config).
- **Plano de migração:** Fase 1 (filtro por user_id), Fase 2 (tenants/agents + isolamento + webhooks + config por agente), Fase 3 (login central + redirect + branding), Fase 4 (features + ações + métricas).
- **Refactors prioritários:** (1) Filtro por user_id em list_threads e list_contacts (Fase 1); (2) Modelos e migrações Tenant/Agent (Fase 2); (3) JWT e login com tenant e redirect (Fase 2–3); (4) Resolver agent no webhook e usar config do agente (Fase 2); (5) run_llm com agent_id e prompt por agente (Fase 2); (6) Branding dinâmico no front (Fase 3); (7) tenant_features e require_feature (Fase 4).
- **Riscos principais:** Vazamento de dados se algum endpoint deixar de filtrar por tenant; complexidade de cookie/subdomínio; migração de dados existentes.
- **O que implementar primeiro:** Fase 1 (filtros de listagem por user_id) e, em paralelo, desenho das tabelas e migrações da Fase 2; em seguida auth com tenant_id e resposta de login com redirect; depois webhooks e config por agente.

---

## 24 e 25

Resposta não genérica: todos os itens acima referenciam arquivos reais (`api/app/main.py`, `auth.py`, `models.py`, `frontend/src/auth.tsx`, `main.tsx`, etc.), linhas aproximadas e tabelas propostas. O plano de implementação inicial com primeiros passos concretos no código está no documento **SWAY_PLANO_IMPLEMENTACAO_INICIAL.md**.
