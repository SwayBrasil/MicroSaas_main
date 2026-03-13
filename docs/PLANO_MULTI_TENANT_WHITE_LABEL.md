# Plano Multi-Tenant / White-Label — Análise Técnica Completa

Este documento analisa o projeto atual e propõe a transformação em plataforma multi-tenant/white-label para atender múltiplos clientes no mesmo código-base, sem clonar o projeto por cliente.

---

## 1. Arquitetura atual do sistema

### 1.1 Backend

- **Stack:** FastAPI (Python), Uvicorn.
- **Entrada:** `api/app/main.py` — app único com rotas de auth, threads, mensagens, webhooks (Twilio, Meta, Z-API), WooCommerce, debug e recursos estáticos.
- **Routers incluídos:** `takeover`, `tasks`, `crm` (contacts/tags/notes/reminders). O router `profile` existe em `api/app/routers/profile.py` mas **não está montado** em `main.py`.
- **Serviços:** `llm_service.py` (OpenAI + prompt de arquivo/env), `zapi_batcher.py` (agrupamento/dedup), `media_processor.py` (áudio/imagem, B2/Twilio), `wc_data.py` (WooCommerce via JSON).
- **Provedores WhatsApp:** facade em `api/app/providers/__init__.py` — escolha por `WHATSAPP_PROVIDER` (zapi | twilio); um provider ativo por processo.

### 1.2 Frontend

- **Stack:** React 18, Vite 5, TypeScript, React Router 6, Axios/ fetch.
- **Entrada:** `frontend/src/main.tsx` (HashRouter, AuthProvider), `App.tsx` com rotas.
- **API:** `frontend/src/lib/api.ts` — `BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000"`; todas as chamadas usam esse base; auth via `Authorization: Bearer <token>` em `localStorage`.

### 1.3 Banco de dados

- **Engine:** PostgreSQL (produção via `DB_URL`) ou SQLite (`sqlite:///./dev.db`).
- **ORM:** SQLAlchemy 2; sessão em `api/app/db.py` (`get_db`, `SessionLocal`).
- **Modelos** (`api/app/models.py`): `User`, `Thread`, `Message`, `Contact`, `ContactTag`, `ContactNote`, `ContactReminder`. Não existe entidade "Tenant" nem "Agent"; threads pertencem a `User` (`thread.user_id`).

### 1.4 Autenticação

- **Backend** (`api/app/auth.py`): JWT com `JWT_SECRET` e `JWT_EXPIRES_MINUTES`; `create_token(user_id)`; `get_current_user(credentials, db)` decodifica e carrega `User` por `sub`.
- **Login:** `POST /auth/login` (email + password) → token; sem conceito de tenant ou organização.
- **Proteção:** endpoints protegidos usam `Depends(get_current_user)`; não há verificação de “este user pertence ao tenant X”.

### 1.5 Webhooks

- **Twilio:** `POST /webhooks/twilio` — form body, normaliza `From`, chama `_process_incoming_whatsapp_message(..., db)`.
- **Meta:** `GET/POST /webhooks/meta` — verificação com `META_VERIFY_TOKEN`; POST processa mensagens e chama a mesma lógica de processamento.
- **Z-API:** `POST /webhooks/zapi` (mensagens), `POST /webhooks/zapi/status` (status). Mensagens entram no batcher; no flush chama `_zapi_flush_callback` → `_process_incoming_whatsapp_message`.
- **WooCommerce:** `POST /webhooks/wc-update` — atualiza dados de catálogo (hoje um JSON global).

Em todos os webhooks WhatsApp, o “dono” da conversa é resolvido por **um único usuário**: o email em `INBOX_OWNER_EMAIL` (env). Não há identificador de tenant no payload.

### 1.6 Integrações

- **WhatsApp:** Z-API ou Twilio por env (`ZAPI_*`, `TWILIO_*`, `META_*`); uma instância/número por deploy.
- **WooCommerce:** `wc_data.py` lê um único arquivo JSON (`arejano_wc_data.json`); sem vínculo por tenant.
- **Recursos/catálogos:** `GET /resources/{filename:path}` serve de `api/app/resources/catalogos/`; nomes de arquivos fixos no código (ex.: `Catalogo agendas femininas.pdf`).

### 1.7 Fluxo das mensagens

1. Webhook recebe POST (Twilio/Meta/Z-API).
2. Normaliza número (E.164), aplica blocklist (`WHATSAPP_BLOCKLIST_E164`) e, se Z-API, pode agrupar no batcher.
3. Resolve **owner:** `User` com `email == INBOX_OWNER_EMAIL` (cria se não existir).
4. Busca/cria **Thread** por `(owner.id, external_user_phone)`.
5. Atualiza/cria **Contact**, salva **Message** (user), atualiza `last_user_message_at`.
6. Processa mídia (transcrição/visão), monta `full_content`.
7. Human takeover: se ativo (ou no-automation, ou regra “casamento”), não chama LLM; eventualmente envia mensagem fixa e retorna.
8. Primeira interação do dia: envia `WELCOME_MESSAGE_FIRST_DAY` (texto fixo em `main.py`) e retorna.
9. Histórico do thread → `run_llm(full_content, thread_history, takeover=False)`.
10. Resposta da LLM: detecta `[ENVIAR_CATALOGO:...]`, envia PDFs/imagens de `resources/catalogos/`, remove marcador e envia texto; senão envia só o texto via `whatsapp_send_text`/`send_media`.

### 1.8 Como o “agente” é identificado hoje

- Não existe entidade “Agent” no banco.
- O agente efetivo é: **um User (owner)** + **um número WhatsApp por deploy** (Twilio/Z-API/Meta no .env) + **um prompt** (`AGENT_INSTRUCTIONS_FILE` / `AGENT_INSTRUCTIONS`) + **um conjunto de recursos** (catálogos em `resources/catalogos/`) + **regras em código** (welcome, casamento, blocklist, no-automation).
- Ou seja: um deploy = um cliente; o “agente” é implícito (owner + env + arquivos).

### 1.9 Hardcodes de cliente, domínio, número, prompt, catálogo e regras

| Onde | O que |
|------|--------|
| `api/app/main.py` ~59–64 | `WELCOME_MESSAGE_FIRST_DAY` com texto "Thata Mimos Personalizados" |
| `api/app/main.py` ~1324, 2008, 2789 | `INBOX_OWNER_EMAIL` (env) → único User owner; repetido em 3 fluxos (Twilio, Meta, Z-API) |
| `api/app/main.py` ~1466–1467, 1633 | Mensagem fixa "Fazemos sim convites de casamento..." e regra `_user_mentions_wedding` |
| `api/app/main.py` ~1721, 1746–1755, 1785 | Padrão `[ENVIAR_CATALOGO:...]` e dicionário `catalog_files` com nomes fixos (agendas_femininas, velas_aromatizadores) e path `resources/catalogos` |
| `api/app/main.py` ~2197–2336 | Blocklist e no-automation: variáveis globais `_BLOCKLIST_SET`, `_NO_AUTOMATION_SET` carregadas de env (uma lista por deploy) |
| `api/app/agent_instructions.txt` | Prompt completo da "Thata Mimos Personalizados" (identidade, produtos, preços, endereço, regras de catálogo, PIX, etc.) |
| `api/app/services/llm_service.py` ~38–39, 68 | `DEFAULT_PROMPT_FILE = "/app/app/agent_instructions.txt"`; instruções carregadas uma vez no módulo |
| `api/app/services/wc_data.py` ~11–18 | Caminho fixo `arejano_wc_data.json` (nome "arejano" = outro cliente) |
| `infra/.env.example` | `WA_ROUTE_TO_EMAIL`, blocklist, etc. — um conjunto por deploy |
| `infra/Caddyfile.example` | `thatamimos.swaybrasil.com` |
| Frontend `index.html`, `AppHeader`, `Login` | Título "SWAY", logo, branding Sway |
| `frontend/vite.config.ts` | Exemplo `graficaarejano.swaybrasil.com` |

---

## 2. O que está acoplado à Thatamimos (e a outros clientes)

### 2.1 Nome / marca

- **Backend:** "Thata Mimos Personalizados" em `WELCOME_MESSAGE_FIRST_DAY` e em `agent_instructions.txt` (identidade, exemplos, boas-vindas).
- **Frontend:** "SWAY" em `index.html` (título, og:title, og:description), `AppHeader.tsx`, `Login.tsx`; favicon e meta em `index.html`.

### 2.2 Domínio

- **Infra:** `infra/Caddyfile.example` e `infra/README_CADDY.md`: `thatamimos.swaybrasil.com`.
- **Frontend:** `vite.config.ts` menciona `graficaarejano.swaybrasil.com` (exemplo de proxy).

### 2.3 Branding

- Frontend: título, favicon (`/img/sway_logo.jpeg`), theme-color, og:image, classes/estilos referenciando "Sway" / "why-sway" em `styles.css`.

### 2.4 Prompts

- `api/app/agent_instructions.txt`: 100% voltado à Thata Mimos (produtos, preços, endereço, regras de catálogo só agenda/planner e velas, PIX, casamento, etc.).

### 2.5 Links

- `PUBLIC_BASE_URL` usado para montar URLs de recursos (ex.: catálogos); não há link fixo “thatamimos” no código, mas o domínio é do deploy.

### 2.6 Números WhatsApp

- Um número por deploy via env (`TWILIO_WHATSAPP_FROM`, Z-API/Meta config). Blocklist e no-automation são listas globais no env.

### 2.7 Regras de catálogo

- Em `main.py`: regex `[ENVIAR_CATALOGO: agendas_femininas|...|velas_aromatizadores]` e dicionário com nomes de arquivos ("Catalogo agendas femininas.pdf", "Catálogo velas e aromatizadores.pdf", "modelos-de-pagina.jpeg"); path fixo `resources/catalogos`.

### 2.8 Planilhas / dados externos

- WooCommerce: arquivo único `arejano_wc_data.json` (nome de outro cliente); sem associação a tenant.

### 2.9 Configurações no .env

- `INBOX_OWNER_EMAIL`, `WHATSAPP_BLOCKLIST_E164`, `WHATSAPP_NO_AUTOMATION_E164`, `AGENT_INSTRUCTIONS_FILE`, `PUBLIC_BASE_URL`, e todas as chaves de um provedor WhatsApp (Z-API/Twilio/Meta): hoje um jogo de variáveis por deploy.

### 2.10 Validações específicas

- `_user_mentions_wedding(content)`: regra de negócio “convite de casamento” → takeover + mensagem fixa.
- Envio de catálogo só para agendas/planner ou velas/aromatizadores; nomes de arquivos e slugs fixos.

---

## 3. O que precisa ser alterado para multi-tenant

### 3.1 Mudanças obrigatórias no backend

- **Identificação do tenant em toda requisição (API):** middleware ou dependency que, a partir do JWT (ex.: `tenant_id` ou `user.tenant_id`), define o tenant atual e injeta em serviços/repositórios.
- **Identificação do tenant em webhooks WhatsApp:** não vem no payload. É necessário mapear **número de destino/origem** ou **instância Z-API / número Twilio/Meta** para um **tenant_id** (tabela de configuração por tenant, ex.: `tenant_whatsapp_config.phone_e164` ou `instance_id`).
- **Owner por tenant:** substituir o uso único de `INBOX_OWNER_EMAIL` por “owner (ou inbox) do tenant”; ex.: tenant tem um ou mais “agentes” ou “inboxes” com user_id e número WhatsApp.
- **Prompt por tenant/agente:** carregar instruções por tenant (ou por agent_id), não de um único arquivo/env global (ex.: campo em BD ou arquivo por tenant em storage).
- **Blocklist / no-automation por tenant:** armazenar por tenant (ou por agente), não em variáveis globais lidas do env.
- **Welcome message por tenant:** não hardcoded; configurável por tenant/agente (BD ou config).
- **Catálogos por tenant:** path ou bucket por tenant; nomes de arquivos/slugs configuráveis (ex.: tabela `tenant_catalog_files` ou config JSON por tenant).
- **WooCommerce / dados externos por tenant:** URL do WooCommerce, webhook secret, e arquivo JSON (se mantido) por tenant; `wc_data` deve receber `tenant_id` e usar config do tenant.
- **Listagem de threads:** hoje retorna todas (`list_threads` sem filtro por user); passar a filtrar por `tenant_id` (e, se múltiplos usuários por tenant, por permissão).
- **Takeover, CRM, Tasks:** garantir que todas as operações filtrem por tenant (e que Tasks, ao sair da memória, tenham `tenant_id`).

### 3.2 Mudanças obrigatórias no frontend

- **Base URL / tenant na URL:** se multi-tenant por subdomínio, `VITE_API_BASE_URL` pode ser por build ou dinâmico (ex.: `window.__TENANT__` ou subdomínio); se por path, ex.: `/app/{tenant_slug}`.
- **Login:** pode continuar email/senha; o backend retorna token com `tenant_id` (e roles) para o front saber em qual contexto está.
- **Branding dinâmico:** título, logo, favicon, cores carregados por API (ex.: `GET /tenant/settings` ou `/me` incluindo `tenant.branding`) ou por config injetada no build por tenant.
- **Dados exibidos:** threads/contacts já virão filtrados pelo backend por tenant; front só precisa não misturar contextos (ex.: não mostrar tenant A em sessão do tenant B).

### 3.3 Mudanças no banco de dados

- **Nova tabela `tenants`:** id, slug, name, settings (JSON: branding, timezone, etc.), created_at.
- **Nova tabela `agents` ou `inboxes`:** id, tenant_id, name, whatsapp_phone_e164 ou instance_id, user_id (owner), prompt_config (path ou text), welcome_message, settings (blocklist, no_automation, etc. em JSON ou tabelas relacionadas).
- **User:** adicionar `tenant_id` (FK para tenants); usuários passam a pertencer a um tenant (ou mais, se N–N).
- **Thread:** adicionar `tenant_id` (e opcionalmente `agent_id`) para isolamento e listagem.
- **Contact, Message:** isolamento por tenant via `thread.tenant_id` (ou redundar `tenant_id` em Contact se quiser).
- **Configurações por tenant:** blocklist, no-automation, catálogos (nomes de arquivo, slugs) em tabelas ou JSON por tenant/agent.
- **Índices:** (tenant_id, external_user_phone), (tenant_id, created_at), etc., para listagens e webhooks.

### 3.4 Infraestrutura / deploy

- **Um deploy ou vários:** com multi-tenant “shared”, um único backend e um único front (ou um front por white-label) servindo todos; variáveis globais (um número WhatsApp, um prompt) deixam de existir por deploy — tudo por tenant no BD.
- **Se manter “um deploy por cliente” temporariamente:** continuar usando .env por deploy e, no código, tratar “tenant” como um único registro (tenant_id fixo) até migrar para shared.
- **Domínios:** subdomínios (ex.: `cliente1.plataforma.com`) ou path (`plataforma.com/app/cliente1`); Caddy/Nginx e, se necessário, front com base URL por tenant.
- **Recursos estáticos (catálogos):** storage por tenant (S3/B2 prefix por tenant_id) ou diretórios por tenant no servidor; URLs servidas com tenant no path ou token.

### 3.5 Mudanças opcionais mas recomendadas

- **Feature flags por tenant:** tabela ou JSON `tenant.settings.features` (ex.: `{"crm": true, "woocommerce": true}`) e checagem no backend e no front.
- **Auditoria:** tabela de log de ações por tenant_id e user_id.
- **Rate limit por tenant:** para uso justo e proteção contra abuso.
- **Admin central:** painel para criar tenants, configurar agentes, blocklist, prompts (se não for só API).

---

## 4. Estratégia: clonar vs mesmo backend/frontend vs subdomínios vs config por tenant

### 4.1 Clonar o projeto por cliente

- **Prós:** Isolamento total; customização por cliente sem impacto nos outros; deploy simples (cada um seu .env).
- **Contras:** Duplicação de código; correções e features precisam ser replicadas; custo de manutenção alto; não escala bem para muitos clientes.
- **Recomendação:** Não usar como estratégia alvo; só aceitável como ponte para 1–2 clientes enquanto não existir multi-tenant.

### 4.2 Mesmo backend para todos os clientes

- **Prós:** Uma base de código; lógica única; dados e config por tenant no BD; escalável.
- **Contras:** Exige identificar tenant em toda requisição e em webhooks (mapeamento número/instância → tenant); cuidado com vazamento de dados entre tenants.
- **Recomendação:** **Sim** — objetivo da arquitetura alvo.

### 4.3 Mesmo frontend para todos os clientes

- **Prós:** Um build; branding e config carregados dinamicamente (API ou config por tenant).
- **Contras:** Se precisar de builds muito diferentes por cliente, pode haver complexidade (feature flags e temas cobrem a maioria dos casos).
- **Recomendação:** **Sim** — um frontend com branding e configuração dinâmicos por tenant.

### 4.4 Subdomínios por cliente

- **Prós:** URLs claras (`cliente1.seudominio.com`); cookie/domínio por cliente se necessário; fácil de explicar ao cliente.
- **Contras:** Wildcard DNS e TLS; no backend, tenant resolvido por Host header (subdomínio → tenant_slug).
- **Recomendação:** **Recomendado** para white-label (cada cliente com seu subdomínio); alternativa é path (`/app/cliente1`).

### 4.5 Configuração por tenant no banco

- **Prós:** Tudo (prompt, welcome, blocklist, catálogos, features) por tenant; sem re-deploy para novo cliente; fácil de escalar.
- **Contras:** Desenho do modelo de dados e migração; cuidado com cache (prompt, blocklist) por tenant.
- **Recomendação:** **Obrigatório** para multi-tenant real; é o coração da estratégia.

### 4.6 Conclusão da estratégia

- **Recomendação para este projeto:**  
  - **Um backend** servindo todos os clientes, com **tenant_id** em todas as entidades e fluxos.  
  - **Um frontend** com branding e config por tenant (API ou config injetada).  
  - **Identificação de tenant:** na API via JWT (user → tenant); em webhooks via mapeamento **número WhatsApp / instância → tenant** (tabela de config).  
  - **Subdomínios** por cliente quando quiser white-label (opcional no início).  
  - **Toda configuração** (prompt, welcome, blocklist, catálogos, WooCommerce) **por tenant no banco** (e eventualmente em storage para arquivos grandes).  
- **Não recomendar:** clonar repositório por cliente como solução definitiva.

---

## 5. Arquitetura alvo proposta

### 5.1 Modelo multi-tenant

- **Tenant:** organização/cliente (ex.: Thata Mimos, Gráfica Arejano). Cada tenant tem um ou mais “agentes” (inboxes) e usuários.
- **Agent (ou Inbox):** um número WhatsApp (ou instância Z-API) + prompt + welcome + blocklist + catálogos; pertence a um tenant; pode ter um user “owner” para notificações/dashboard.
- **User:** pertence a um (ou mais) tenant(s); JWT contém `tenant_id` (e opcionalmente `agent_id` ou role) para escopo das operações.
- **Thread / Message / Contact:** sempre associados a um tenant (e preferencialmente a um agent), para listagens e webhooks isolados.

### 5.2 Tabelas necessárias (resumo)

- **tenants:** id, slug, name, settings (JSON), created_at.
- **agents:** id, tenant_id, name, whatsapp_phone_e164 (ou provider + instance_id), owner_user_id, prompt_source (file/url/text), welcome_message, settings (blocklist, no_automation, catalog_config), created_at.
- **users:** id, tenant_id, email, password_hash, created_at (e opcionalmente role).
- **threads:** id, tenant_id, agent_id (nullable no início), user_id (owner legado ou inbox owner), external_thread_id, title, external_user_phone, human_takeover, ..., created_at.
- **messages, contacts:** sem mudança de estrutura além de garantir que a relação thread → tenant seja usada para filtrar; opcionalmente `tenant_id` em contacts para queries diretas.
- **tenant_settings ou agent_settings:** se não couber em JSON (ex.: blocklist grande) pode ser tabela key-value por tenant_id/agent_id.

### 5.3 Identificação do tenant em cada requisição (API)

- **Login:** retorna JWT com `sub=user_id` e `tenant_id=user.tenant_id` (e opcionalmente `agent_ids` ou role).
- **Middleware ou dependency:** lê JWT, carrega tenant (e user), injeta `tenant_id` (e `current_agent_id` se aplicável) nos handlers; todas as queries (threads, contacts, etc.) filtram por `tenant_id`.

### 5.4 Identificação do tenant em webhooks WhatsApp

- **Problema:** Twilio/Meta/Z-API não enviam “tenant_id”; enviam número de origem/destino e, no Z-API, instance.
- **Solução:** tabela de mapeamento, por exemplo `agents.whatsapp_phone_e164` (número do negócio) ou `agents.zapi_instance_id`. No webhook:
  - Twilio/Meta: usar “To” (número que recebeu) para buscar `agents` onde `whatsapp_phone_e164 = To` → `agent.tenant_id`.
  - Z-API: usar `instance_id` do payload (ou config) para buscar `agents` onde `zapi_instance_id = instance_id` → `agent.tenant_id`.
- Com `tenant_id` e `agent_id` resolvidos, o restante do fluxo usa blocklist, prompt, welcome e catálogos **desse agente/tenant**.

### 5.5 Isolamento de dados por cliente

- **Sempre filtrar por tenant_id:** em todas as queries de threads, contacts, messages (via thread), e em Tasks/CRM quando persistidos no BD.
- **Row-level:** não é obrigatório usar RLS do Postgres no início; basta garantir que nenhum SELECT/UPDATE/DELETE deixe de incluir `tenant_id` (ou join com thread.tenant_id) nas cláusulas WHERE.

### 5.6 Carregar prompts/configs dinâmicas

- **Prompt:** por agente (ou tenant): campo `prompt_source` = "file" | "url" | "inline"; se "inline", texto em `prompt_text`; se "file", path em storage por tenant (ex.: `tenants/{id}/prompt.txt`); se "url", buscar na hora (cache opcional). `llm_service.run_llm` passa a receber `agent_id` ou `tenant_id` e carrega instruções desse agente.
- **Welcome, blocklist, no_automation:** em `agents.settings` (JSON) ou em tabelas auxiliares; carregados ao processar webhook para o agente resolvido.

### 5.7 Feature flags por cliente

- **tenant.settings.features** ou **agents.settings.features:** ex.: `{"crm": true, "woocommerce": true, "takeover": true}`. No backend, antes de executar ação ou listar recurso, checar a flag; no front, esconder/mostrar menus ou rotas conforme resposta de `/me` ou `/tenant/settings`.

### 5.8 Branding por cliente

- **tenant.settings.branding:** JSON com `name`, `logo_url`, `favicon_url`, `primary_color`, `title`, etc. Endpoint `GET /tenant/settings` (ou dentro de `/me`) retorna isso; front aplica no título, favicon, header e tema. Alternativa: build-time config por tenant (um build por subdomínio) se preferir não buscar em toda carga.

---

## 6. Banco e modelos atuais vs alterações

### 6.1 O que já existe e ajuda

- **User:** id, email, password_hash — basta adicionar `tenant_id` (FK) e, se quiser, `role`.
- **Thread:** user_id, external_user_phone, human_takeover, meta, etc. — adicionar `tenant_id` (e opcionalmente `agent_id`); manter `user_id` como “owner” do inbox se fizer sentido.
- **Message, Contact:** ligados a Thread; isolamento por tenant via `thread.tenant_id`.
- **ContactTag, ContactNote, ContactReminder:** já vinculados a Contact → Thread; sem mudança de coluna se o isolamento for por thread.

### 6.2 O que falta

- Tabela **tenants**.
- Tabela **agents** (ou inboxes) com vínculo tenant, número/instância WhatsApp, prompt, welcome, settings.
- **User.tenant_id** (e índice).
- **Thread.tenant_id** (e opcionalmente **Thread.agent_id**); índices (tenant_id, external_user_phone), (tenant_id, created_at).
- Armazenar blocklist e no-automation por agente/tenant (não mais env global).
- Armazenar config de catálogos por agente (nomes de arquivo, slugs, paths ou URLs).

### 6.3 Schema novo / incremental (proposto)

```text
-- Novas tabelas
tenants (id, slug, name, settings JSONB, created_at)
agents (id, tenant_id FK, name, whatsapp_provider, whatsapp_phone_e164, zapi_instance_id, 
        owner_user_id FK, prompt_source, prompt_text, welcome_message, settings JSONB, created_at)

-- Alterações
users: ADD tenant_id FK REFERENCES tenants(id), ADD INDEX (tenant_id)
threads: ADD tenant_id FK REFERENCES tenants(id), ADD agent_id FK REFERENCES agents(id) NULLABLE, 
         ADD INDEX (tenant_id, external_user_phone), ADD INDEX (tenant_id, created_at)
-- messages e contacts sem nova coluna; filtro via thread.tenant_id
```

- **agents.settings** pode ter: `blocklist_e164` (array), `no_automation_e164` (array), `catalog_config` (array de {slug, pdf_file, image_file}), e flags (ex.: wedding_handoff).
- Relacionamentos: Tenant 1–N Agents, Tenant 1–N Users; Agent 1–N Threads (thread.agent_id); Thread 1–N Messages, Thread 1–1 Contact.

---

## 7. Fluxo WhatsApp e do agente — como adaptar para múltiplos clientes

### 7.1 Como a mensagem entra hoje

- Webhook recebe POST; normaliza número; aplica blocklist global; (Z-API) pode ir para o batcher; no flush ou direto chama `_process_incoming_whatsapp_message(provider_name, from_e164, body_text, medias, profile_name, db, logger)`.

### 7.2 Como o sistema decide quem responde

- Hoje: um único “owner” por deploy (`INBOX_OWNER_EMAIL`). Todas as threads são desse owner.
- Multi-tenant: ao receber o webhook, **primeiro** resolver (tenant_id, agent_id) pelo número/instância; depois buscar/criar thread com `tenant_id` e `agent_id`; blocklist, no-automation, welcome e prompt vêm do **agent** (ou tenant).

### 7.3 Onde o prompt é montado

- Hoje: `llm_service._load_agent_instructions()` no import do módulo (uma vez); `run_llm(message, thread_history, takeover)` usa esse texto global.
- Multi-tenant: `run_llm(..., agent_id=None)` (ou tenant_id); dentro do serviço, carregar instruções do agente (BD ou cache por agent_id); sem variável global.

### 7.4 Onde o catálogo é disparado

- Hoje: após a resposta da LLM, em `main.py`, regex no texto da resposta detecta `[ENVIAR_CATALOGO: ...]`; dicionário fixo mapeia slug → arquivos em `resources/catalogos/`.
- Multi-tenant: mesma lógica de regex (ou marcador configurável), mas o mapeamento slug → arquivos vem de `agent.settings.catalog_config` (ou tabela); path de arquivos por tenant (storage ou `resources/tenants/{tenant_id}/...`).

### 7.5 Onde acontece human takeover

- Hoje: `Thread.human_takeover`; em `_process_incoming_whatsapp_message` verifica e, se ativo (ou até expirar / auto-resume), não chama LLM; em `routers/takeover.py` o usuário logado ativa takeover e envia human-reply; front chama `POST /threads/{id}/takeover` e `POST /threads/{id}/human-reply`.
- Multi-tenant: mesma lógica; garantir que o thread pertence ao tenant do user (middleware/dependency já filtra por tenant_id); human-reply continua enviando pelo provider — que pode ser o do agent da thread (número WhatsApp do agent).

### 7.6 Como adaptar sem duplicar lógica

- **Centralizar “contexto do agente”:** ao entrar em `_process_incoming_whatsapp_message`, receber ou resolver (tenant_id, agent_id); carregar um objeto “AgentContext” (prompt, welcome, blocklist, no_automation, catalog_config, provider) e passar adiante. Toda a lógica (blocklist, welcome, LLM, catálogo) usa esse contexto em vez de globais e env.
- **Batcher Z-API:** se um processo atender vários números/instâncias, o batcher pode ser por (instance_id ou phone) para não misturar mensagens de agentes diferentes; no flush, resolver agent e então chamar `_process_incoming_whatsapp_message` com esse agent.

---

## 8. Frontend atual e o que mudar para múltiplos clientes

### 8.1 É genérico ou acoplado à marca?

- **Acoplado:** título "SWAY", favicon e og:image Sway, textos em Login e AppHeader com "Sway"; referências em `styles.css` a "Sway Brasil" e classes `.why-sway-*`. Não há hoje conceito de “tenant” ou “branding” carregado do servidor.

### 8.2 O que precisa mudar

- **Título, favicon, logo:** vir de API (ex.: `GET /me` com `tenant.branding` ou `GET /tenant/settings`) ou de config injetada no HTML (ex.: `window.__BRANDING__`); substituir literais "SWAY" por variáveis.
- **Cores/tema:** primary_color (e eventualmente tema claro/escuro) em tenant.settings; aplicar CSS variables no load.
- **Base URL:** se subdomínio, pode ser derivado de `window.location.hostname`; se path, usar config ou env por build.
- **Listagens:** backend já retornará apenas threads/contacts do tenant do user; front só precisa não enviar tenant_id em todas as chamadas (token já carrega tenant).

### 8.3 Vale a pena manter um frontend único?

- **Sim.** Um único front com branding e features dinâmicos reduz manutenção e permite evoluir a plataforma uma vez; exceção seria um cliente com necessidade de fluxos ou telas completamente diferentes (aí pode ser um “tema” ou módulo condicional).

### 8.4 Branding dinâmico por tenant

- No bootstrap da app (ex.: após login ou na carga da página pública): chamar `GET /me` ou `GET /tenant/settings`; resposta inclui `branding: { name, logo_url, favicon_url, title, primary_color }`; atualizar `document.title`, favicon link href, imagem do header e `document.documentElement.style.setProperty('--primary-color', ...)`. Fallback para valores padrão se não houver tenant (ex.: login ainda não feito).

---

## 9. Riscos de escalar do jeito atual

### 9.1 Técnicos

- **Um número WhatsApp por deploy:** para N clientes = N deploys, N cópias do código e do banco; qualquer bug ou melhoria exige N releases.
- **Prompt e config em arquivo/env:** alterar regra ou texto exige re-deploy ou edição manual no servidor.
- **Blocklist global em memória:** não escala para muitos números; reinício do processo perde estado se não houver persistência.
- **Listagem de threads sem filtro por tenant:** se no futuro houver mais de um “owner” no mesmo BD, dados vazam entre clientes.

### 9.2 Manutenção

- Múltiplos repositórios ou branches “por cliente” viram pesadelo de merge e consistência.
- Documentação e procedimentos (ex.: onboarding) diferentes por deploy.

### 9.3 Segurança

- Um .env com credenciais e blocklist por deploy aumenta superfície de vazamento; ideal é config por tenant no BD com permissões por papel.
- Sem tenant_id nas queries, um bug pode expor threads de um cliente a outro.

### 9.4 Deploy

- Cada novo cliente = novo ambiente, novo Caddy, novo certificado, novo pipeline; custo e tempo altos.

### 9.5 Custo

- Múltiplos servidores/containers; múltiplas bases de dados ou schemas; custo de infra e de horas de ops.

### 9.6 Acoplamento

- Código cheio de “Thata Mimos” e “arejano” e paths fixos; qualquer novo cliente exige alteração de código ou cópia de projeto.

---

## 10. Plano de migração em etapas

### Fase 1 — Menor esforço para vender para outro cliente rápido

**Objetivo:** Permitir um segundo cliente (ex.: outro nome, outro número, outro prompt) **sem** reestruturar todo o banco, usando sobretudo config por deploy (dois deploys) ou um único deploy com “tenant” implícito por número.

**Arquivos afetados:**

- `api/app/main.py`: em `_process_incoming_whatsapp_message` e nos três pontos que usam `INBOX_OWNER_EMAIL`, aceitar um mapeamento **número WhatsApp → (owner_email, prompt_key)** via env (ex.: `WHATSAPP_ROUTES=+5511999999999:owner1@x.com:prompt1,+5521888888888:owner2@y.com:prompt2`) ou um JSON em arquivo. Resolver owner e “config key” pelo número que recebeu a mensagem (Twilio “To”, Meta “recipient”, Z-API instância).
- `api/app/main.py`: `WELCOME_MESSAGE_FIRST_DAY` e blocklist: ler de config por “rota” (por número) — ex.: env `WELCOME_MSG_+5511999999999` ou um JSON com welcome/blocklist por número.
- `api/app/services/llm_service.py`: permitir passar “config key” ou path de prompt; carregar instruções por essa key (vários arquivos em disco, ex.: `prompts/prompt_tenant1.txt`) em vez de um único global.
- `api/app/main.py`: catálogos: mapeamento por config key (ex.: pasta `resources/catalogos_tenant1/` e `catalogos_tenant2/`; ou JSON que mapeia tenant_key → lista de arquivos).
- **Banco:** opcional na Fase 1: manter um único BD; threads continuam com `user_id`; o “owner” por número pode ser usuários diferentes (owner1, owner2) no mesmo BD; listagem de threads passa a filtrar por `user_id` do token (cada usuário vê só suas threads). Assim você já suporta 2 clientes com 2 usuários e 2 números no mesmo backend.

**Tabelas:** Nenhuma obrigatória na Fase 1 se usar dois deploys (um por cliente). Se um deploy com dois números: garantir que threads tenham user_id correto (owner por número) e que `list_threads` filtre por `user_id` (já existe no modelo; hoje o código **não** filtra — retorna todas). Então **mudança mínima:** em `list_threads` filtrar por `user.id`: `db.query(Thread).filter(Thread.user_id == user.id)`.

**Refactors:** Extrair “resolve owner e config por número” para uma função `get_inbox_config(phone_or_instance)` que retorna owner_user_id, prompt_path, welcome_message, blocklist, no_automation, catalog_config; usar em todos os webhooks e em `_process_incoming_whatsapp_message`.

**Riscos:** Config em env/arquivo pode ficar grande; não escala para dezenas de clientes; continua “um deploy” ou “dois deploys” com lógica duplicada se não fizer o refactor.

---

### Fase 2 — Estruturação correta

**Objetivo:** Introduzir tabelas `tenants` e `agents`; usuários e threads vinculados a tenant; webhooks resolvem tenant/agent por número/instância; prompt, welcome, blocklist e catálogos por agente no BD.

**Arquivos afetados:**

- `api/app/models.py`: adicionar `Tenant`, `Agent`; em `User` e `Thread` adicionar `tenant_id`; em `Thread` adicionar `agent_id` (opcional).
- `api/app/schemas.py`: schemas para Tenant, Agent; em LoginResponse ou MeOut incluir `tenant_id` (e branding se já existir).
- `api/app/main.py`: migrações (equivalentes às atuais `_fix_*`) para criar tabelas e colunas; seed: criar tenant e agent default a partir do atual owner e env, e migrar threads existentes para esse tenant/agent.
- `api/app/main.py` e routers: dependency `get_current_tenant` (a partir de `get_current_user`); em `list_threads`, `get_thread`, etc., filtrar por `tenant_id`; em `_process_incoming_whatsapp_message` resolver agent por número/instância e usar agent.tenant_id e agent_id.
- `api/app/services/llm_service.py`: `run_llm(..., agent_id=...)`; carregar prompt do Agent (campo texto ou path); cache por agent_id com TTL curto.
- `api/app/main.py`: blocklist e no_automation de `agent.settings` (ou tabela); welcome de `agent.welcome_message`; catálogos de `agent.settings.catalog_config` e path/bucket por tenant.
- `api/app/auth.py`: token com `tenant_id`; login pode restringir a um tenant por email (user.tenant_id).
- `api/app/db.py`: sem mudança de engine; multi-tenant no mesmo BD.

**Tabelas:** `tenants`, `agents`; `users.tenant_id`, `threads.tenant_id`, `threads.agent_id`; índices conforme seção 6.

**Refactors:** Extrair “AgentContext” (prompt, welcome, blocklist, catalog_config) e usar em todo o fluxo de mensagem; remover variáveis globais `_BLOCKLIST_SET`, `_NO_AUTOMATION_SET` e ler do agente; remover constante `WELCOME_MESSAGE_FIRST_DAY` e usar do agente.

**Riscos:** Migração de dados (threads e users existentes associados ao tenant/agent default); tempo de resposta do webhook pode subir um pouco ao buscar agent + config (mitigar com cache).

---

### Fase 3 — White-label escalável

**Objetivo:** Subdomínios (ou paths), branding dinâmico, feature flags, admin para criar tenants e agentes; múltiplos clientes no mesmo código e mesmo deploy.

**Arquivos afetados:**

- **Backend:** rota `GET /tenant/settings` (ou em `/me`) retornando branding e features; middleware opcional que lê Host header e resolve tenant por subdomínio (para login sem JWT, ex.: página pública); endpoints de admin para CRUD tenants e agents (protegidos por role).
- **Frontend:** bootstrap chama `/me` ou `/tenant/settings`; aplica título, favicon, logo, primary_color; esconde/mostra menus por feature flags; suporte a subdomínio (ex.: `window.__TENANT_SLUG__` ou derivado do hostname).
- **Infra:** Caddy com wildcard `*.seudominio.com`; opcionalmente build do front por tenant (variável de ambiente `VITE_TENANT_SLUG`) para pré-definir branding em tempo de build.
- **Storage:** catálogos e prompts grandes em S3/B2 com prefixo por tenant_id; URLs assinadas ou proxy no backend.

**Tabelas:** `tenant.settings` (branding, features); possivelmente `tenant_domains` (subdomínio → tenant_id) se usar vários domínios.

**Refactors:** Centralizar aplicação de branding no front (hook ou context); testes E2E com mais de um tenant.

**Riscos:** Complexidade de cache (branding, settings); subdomínios exigem DNS e TLS corretos.

---

## 11. Entregas finais

### 11.1 Diagnóstico do estado atual

- **Backend:** Um único “agente” implícito por deploy: owner por `INBOX_OWNER_EMAIL`, prompt e welcome em arquivo/env, blocklist e no-automation em variáveis globais, catálogos em path fixo e dicionário no código, WooCommerce em um JSON com nome de outro cliente (`arejano_wc_data.json`). Webhooks não recebem tenant; tudo single-tenant.
- **Frontend:** Branding Sway hardcoded; API base URL por env; listagem de threads não filtra por usuário (retorna todas).
- **Banco:** User, Thread, Message, Contact e CRM; sem Tenant nem Agent; isolamento apenas por user_id nas threads, mas a API não usa esse filtro na listagem.
- **Conclusão:** O sistema está preparado para **um cliente por deploy**; para multi-tenant é obrigatório introduzir tenant/agent, config por tenant/agent e isolamento rigoroso em todas as rotas e webhooks.

### 11.2 Arquitetura recomendada

- **Um backend** multi-tenant com tabelas `tenants` e `agents`; User e Thread com `tenant_id`; identificação de tenant na API via JWT; em webhooks via mapeamento número/instância WhatsApp → agent → tenant.
- **Um frontend** único com branding e features dinâmicos (API); opcionalmente subdomínios por cliente.
- **Configuração** (prompt, welcome, blocklist, catálogos, WooCommerce, features) **por tenant/agent no banco** (e arquivos em storage por tenant quando fizer sentido).

### 11.3 Lista de refactors prioritários

1. **Resolver agente/tenant no webhook:** função que, a partir do número/instância recebido, retorna (tenant_id, agent_id, AgentContext); usar em Twilio, Meta e Z-API antes de criar/buscar thread.
2. **Remover owner único:** substituir todas as leituras de `INBOX_OWNER_EMAIL` e criação de owner por “owner do agente resolvido” (agent.owner_user_id ou tenant).
3. **Prompt por agente:** `run_llm` receber agent_id (ou agent); carregar instruções do BD ou arquivo por tenant; remover carga global em `llm_service`.
4. **Welcome e blocklist por agente:** deixar de usar constante e env global; ler de agent.settings (ou tabelas) no processamento da mensagem.
5. **Catálogos por agente:** mapeamento slug → arquivos em config do agente; path ou URL por tenant (storage).
6. **Listagem de threads por tenant:** em `list_threads` (e onde mais listar) filtrar por `tenant_id` do user (e, se houver, por permissão por agent).
7. **Adicionar Tenant e Agent ao modelo e migrar dados:** criar tenants/agents, preencher user.tenant_id e thread.tenant_id/agent_id a partir do estado atual (um tenant “default”, um agent para o número atual).
8. **Frontend branding:** buscar branding em `/me` ou `/tenant/settings` e aplicar no título, favicon, logo e tema.

### 11.4 Melhor estratégia para vender o mesmo produto para outros clientes sem clonar

- **Não clonar o projeto.** Adotar **um único código-base** com multi-tenant desde o início (Fase 2) ou, no curto prazo, um refactor mínimo (Fase 1) com “config por número” e filtro de threads por user_id, permitindo dois clientes no mesmo backend com dois números e dois usuários.
- **Cadastrar cada novo cliente como tenant** (e um ou mais agentes com número WhatsApp, prompt, welcome, blocklist e catálogos próprios). O mesmo deploy serve todos; webhooks identificam o cliente pelo número/instância e aplicam a config correta.
- **Frontend único** com branding por tenant (e opcionalmente subdomínio por cliente) entrega white-label sem manter N cópias do front. Assim você escala vendendo o mesmo produto com configuração por cliente, sem clonar repositório nem deploy.

---

*Documento gerado com base na análise do código em `api/`, `frontend/` e `infra/` do repositório MicroSaas-thatamimos.*
