# Auditoria Técnica Completa — MicroSaas Thata Mimos

**Data:** 2025-03-02  
**Escopo:** Código-fonte, infraestrutura, fluxos, custos e dependências.

---

========================================
## 1. VISÃO GERAL DA ARQUITETURA
========================================

### Tipo de aplicação
- **API REST** (FastAPI) que expõe endpoints para frontend, webhooks e admin.
- **Webhooks** para WhatsApp (Z-API, Twilio, Meta) e WooCommerce.
- **Worker em processo:** processamento de mensagens e mídia ocorre no mesmo processo da API (sem filas externas).
- **Cron opcional:** atualização de dados WooCommerce via script `collect_wc_data.py` (referenciado no docker-compose como serviço comentado; script não presente no repositório atual).

### Linguagem e framework
- **Backend:** Python 3.12, FastAPI 0.115.0, Uvicorn 0.30.6 (ASGI).
- **Frontend:** React 18, Vite 5, TypeScript.
- **Banco:** SQLAlchemy 2.x, PostgreSQL 16 (via Docker).

### Estrutura de pastas
```
MicroSaas-thatamimos/
├── api/                    # Backend FastAPI
│   ├── app/
│   │   ├── main.py         # App principal, rotas, webhooks, lógica WhatsApp/LLM
│   │   ├── db.py           # Engine e Session SQLAlchemy
│   │   ├── auth.py         # JWT, hash de senha
│   │   ├── models.py       # User, Thread, Message, Contact, etc.
│   │   ├── schemas.py      # Pydantic
│   │   ├── realtime.py     # WebSocket hub (ThreadHub)
│   │   ├── routers/       # takeover, tasks, crm
│   │   ├── providers/      # zapi, twilio, meta (WhatsApp)
│   │   ├── services/       # llm_service, media_processor, wc_data, zapi_batcher
│   │   └── resources/      # catalogos (PDFs, imagens servidos pela API)
│   ├── start.sh            # Espera Postgres, create_all, uvicorn
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/               # React + Vite
│   ├── src/
│   ├── package.json
│   └── Dockerfile
├── infra/
│   ├── docker-compose.yml  # db, api, frontend
│   ├── .env.example
│   └── SETUP.md
└── docs/
```

### Como o deploy é feito
- **Manual.** Não há CI/CD (sem GitHub Actions, GitLab CI, Jenkins).
- Passos: copiar `infra/.env.example` → `infra/.env`, configurar chaves (OpenAI, Z-API/Twilio/Meta, `PUBLIC_BASE_URL`), rodar:
  ```bash
  docker compose -f infra/docker-compose.yml up --build
  ```
- Para webhooks WhatsApp em produção: expor a API (ex.: ngrok, Caddy, reverse proxy) e apontar a URL do provedor para `POST /webhooks/zapi` ou `/webhooks/twilio` ou `/webhooks/meta`.

### Monolito ou microserviços
- **Monolito:** uma única aplicação FastAPI; frontend é SPA separada mas servida no mesmo “deploy” via Compose (dois containers).

### Uso de Docker
- **Sim.** Três serviços no `docker-compose.yml`:
  - **db:** `postgres:16`, porta 5432, volume `db_data`.
  - **api:** build a partir de `../api`, porta 8000, `./start.sh --reload`, volumes para hot-reload (`api/app`, `arejano_wc_data.json`, `collect_wc_data.py`).
  - **frontend:** build a partir de `../frontend`, porta 3000, `npm run dev` com watch.

### Uso de serverless
- **Não.** Nenhum uso de AWS Lambda, Google Cloud Functions, Azure Functions ou similares. Tudo roda em processos longos (uvicorn, Node).

---

========================================
## 2. INFRAESTRUTURA ATUAL (AWS OU OUTRA)
========================================

**Não há nenhuma infraestrutura AWS (nem outro cloud) definida no repositório.**

- Não existem arquivos Terraform (`*.tf`), CDK, Serverless Framework (`serverless*.yml`), SAM (`template.yaml`) ou scripts de provisionamento em cloud.
- Não há uso de `boto3` ou SDKs AWS no código.
- A única “infraestrutura” é a do **Docker Compose** em `infra/`:

| Componente   | Tecnologia        | Uso |
|-------------|-------------------|-----|
| Banco       | PostgreSQL 16     | Container `db`; dados em volume `db_data`. |
| API         | FastAPI/Uvicorn   | Container `api`; escuta na porta 8000. |
| Frontend    | React (Vite dev)  | Container `frontend`; porta 3000. |

Se o projeto for implantado em AWS (ou outro cloud) por conta própria, fora do repositório, essa auditoria não reflete essa configuração. **Dentro do código analisado: zero uso de EC2, Lambda, Step Functions, API Gateway, NAT Gateway, VPC customizada, RDS, S3, CloudWatch, SQS, SNS, EventBridge, ElastiCache ou OpenSearch.**

---

========================================
## 3. FLUXO DE EXECUÇÃO COMPLETO
========================================

### 3.1 Requisição HTTP genérica
```
Cliente (browser / WhatsApp / WooCommerce)
    → (opcional) Caddy/Ngrok/reverse proxy
    → Container API (porta 8000)
    → Uvicorn → FastAPI
    → Middleware CORS
    → Rota correspondente (auth, threads, webhooks, etc.)
    → get_db() injeta Session SQLAlchemy
    → Resposta JSON ou streaming
```
- Logs da aplicação: `logging.basicConfig(..., stream=sys.stdout)` — tudo em **stdout** do container (sem CloudWatch ou arquivo no código).

### 3.2 Fluxo: mensagem recebida via WhatsApp (Z-API)
```
Z-API (WhatsApp)
    → POST /webhooks/zapi (body JSON)
    → zapi_webhook()
        → Parse JSON, log inbound (truncado 3000 chars)
        → Ignora se fromMe+fromApi (mensagem do bot)
        → Se fromMe e !fromApi: trata como humano no celular → human_takeover, salva mensagem, broadcast WS, return
        → Ignora se mensagem de grupo (is_zapi_group_message)
        → parse_zapi_payload_to_event → (from_e164, body_text, medias, profile_name)
        → Blocklist → ignora se bloqueado
        → Dedup (zapi_event_fingerprint + is_duplicate_event) → ignora se duplicata
        → mark_event_processed
        → ZapiMessageBatcher.add_event(from_e164, body_text, medias, profile_name)
        → schedule_flush(phone) — timer 15s (ZAPI_BATCH_WINDOW_SECONDS)
    → return {"ok": True}

Após ~15s sem nova mensagem do mesmo número:
    → _run_flush(phone)
    → _zapi_flush_callback(from_e164, body_text, medias, profile_name)
        → SessionLocal() nova
        → _process_incoming_whatsapp_message("ZAPI", ...)
```

### 3.3 Fluxo: _process_incoming_whatsapp_message (comum Z-API / Twilio / Meta)
```
_process_incoming_whatsapp_message(provider_name, from_e164, body_text, medias, profile_name, db, logger)
    → Obter/criar User owner (INBOX_OWNER_EMAIL)
    → Buscar/criar Thread por external_user_phone (normalização E.164)
    → Atualizar/criar Contact
    → Se houver mídia:
        → Rate-limit "Recebi sua mídia" (1x a cada 10 min por número)
        → Para cada mídia: media_processor.process_media() [download → Whisper ou GPT-4 Vision]
        → Agrega media_context ao texto
    → Cria Message (role=user), commit, _broadcast(thread_id, message.created)
    → Se human_takeover: return skipped_llm
    → Se is_no_automation_number: human_takeover=true, cancel_flush batcher, return
    → Se _user_mentions_wedding: mensagem fixa casamento, human_takeover, return
    → Se _is_first_interaction_of_day: WELCOME_MESSAGE_FIRST_DAY, return
    → Busca histórico (messages) do thread
    → _broadcast(assistant.typing.start)
    → run_llm(full_content, thread_history) [OpenAI Chat Completions + function calling]
    → Detecta [ENVIAR_CATALOGO: ...] na resposta → rate-limit catálogo (Z-API) → envia PDF/imagem via provider
    → Remove marcador da resposta
    → whatsapp_send_text(reply) (provider ativo)
    → Cria Message (role=assistant), commit, _broadcast(message.created)
    → return {"status": "ok"}
```
- **Filas:** nenhuma fila externa. “Fila” é o buffer em memória do `ZapiMessageBatcher` (por número) e o timer de 15s.
- **Paralelismo:** cada request de webhook é tratada em concorrência pelo Uvicorn; o processamento pesado (LLM, mídia) usa `asyncio.to_thread` ou `asyncio.wait_for` no mesmo processo.
- **Retries:** OpenAI com `MAX_RETRIES` e backoff exponencial em `llm_service`; Z-API pode reenviar o mesmo evento (dedup evita processar duas vezes).

### 3.4 Fluxo: Twilio e Meta
- **Twilio:** `POST /webhooks/twilio` → parse Form/JSON → mesma lógica de normalização e chamada a `_process_incoming_whatsapp_message("TWILIO", ...)` **síncrona** (sem batcher).
- **Meta:** `GET /webhooks/meta` (verificação), `POST /webhooks/meta` → verificação de assinatura, parse, e também chama `_process_incoming_whatsapp_message` (sem batcher no código analisado).

### 3.5 Fluxo: chat pelo frontend (threads/mensagens)
```
Frontend (React)
    → GET /threads (JWT) → list_threads
    → GET /threads/{id}/messages → get_messages
    → POST /threads/{id}/messages → send_message
        → Cria Message user, run_llm(), cria Message assistant, _broadcast
    → WebSocket /ws/threads/{id} → hub.connect → recebe _broadcast (message.created, assistant.typing.start)
```
- **Streaming:** `GET /threads/{id}/stream` (SSE) existe para consumo opcional do histórico em stream.

### 3.6 Fluxo: recursos estáticos e mídia
- **Catálogos:** `GET /resources/{filename:path}` — serve arquivos de `api/app/resources/catalogos/` (PDFs, imagens).
- **Proxy de mídia:** `GET /media/proxy?url=...` — baixa URL externa e repassa (evitar CORS no frontend).

### 3.7 Fluxo: WooCommerce
- **POST /webhooks/wc-update:** dispara em background `subprocess.Popen(collect_wc_data.py)` (script não versionado no repo).
- **POST /admin/update-wc-data:** (autenticado) executa `collect_wc_data.py` com `subprocess.run` (timeout 300s) e retorna stdout/stderr.
- Dados WooCommerce: lidos do arquivo **arejano_wc_data.json** (montado no container); `wc_data.py` carrega em memória com cache.

### 3.8 Onde os logs são gravados
- **stdout** do processo Python (configuração em `main.py`: `logging.basicConfig(..., stream=sys.stdout)`). Em Docker, isso vai para o daemon do Docker / ferramenta de orquestração. Não há redirecionamento para arquivo ou serviço de log no código.

### 3.9 Onde arquivos são armazenados
- **Banco:** PostgreSQL (metadados de usuários, threads, mensagens, contatos).
- **Sistema de arquivos do container API:**
  - `api/app/resources/catalogos/` — PDFs e imagens de catálogos.
  - `arejano_wc_data.json` — snapshot WooCommerce (path em `wc_data.WC_DATA_FILE`).
- Nenhum S3, Blob Storage ou bucket no código.

---

========================================
## 4. PONTOS DE POSSÍVEL ALTO CUSTO
========================================

*(Os itens abaixo referem-se a custos de serviços externos e a padrões que podem gerar custo se a aplicação for escalada ou rodar em cloud.)*

### 4.1 OpenAI (principal custo variável)
- **Chat Completions:** uma chamada por “resposta” do assistente (por thread de conversa), com até 20 mensagens de histórico e function calling (várias chamadas em sequência por tool use). Modelo padrão: `gpt-4o-mini` (env: `OPENAI_MODEL`).
- **Whisper:** uma chamada por áudio recebido via WhatsApp em `media_processor.transcribe_audio`.
- **GPT-4 Vision (gpt-4o):** uma chamada por imagem/documento em `describe_image` / `process_document` (modelo fixo `gpt-4o` em `media_processor.py`).
- **Custo:** tokens de entrada/saída (Chat + Vision) + uso de Whisper por minuto. Volume alto de mídia (áudio/imagem) aumenta muito o custo (Vision e Whisper são mais caros que gpt-4o-mini).

### 4.2 Processamento de mídia no mesmo processo
- Download de mídia (Z-API/Twilio/Backblaze), Whisper e Vision rodam no processo da API. Múltiplas requisições de mídia simultâneas podem manter workers ocupados e aumentar latência; não há fila para limitar concorrência além do Uvicorn.

### 4.3 Retries e timeouts
- **OpenAI:** `MAX_RETRIES=3`, backoff exponencial. Em falhas transitórias, até 3 tentativas por “resposta” — mais tokens e mais custo.
- **Mídia:** timeout 25s por item; em falha não há retry automático no código, mas o usuário pode reenviar (e gerar nova chamada).

### 4.4 Logs
- Payload inbound Z-API logado até 3000 caracteres (`_INBOUND_LOG_MAX`). Em tráfego alto, volume de log em stdout pode crescer (custos de armazenamento/ingestão se esses logs forem enviados a um serviço pago).

### 4.5 Duplicidade e dedup
- Z-API: dedup por fingerprint (messageId/hash) com TTL 600s evita reprocessar o mesmo evento. Sem isso, retries do Z-API gerariam processamento e chamadas LLM duplicadas.

### 4.6 Batching Z-API
- Batching de 15s reduz número de respostas (e chamadas LLM) por usuário; sem batching, cada mensagem geraria uma resposta e um custo maior de API.

### 4.7 Se a aplicação for colocada em AWS (hipotético)
- **NAT Gateway:** se a API em rede privada acessar internet (OpenAI, Z-API, Twilio), NAT Gateway cobrado por hora e por GB processado.
- **Transferência entre AZs:** se DB e API estiverem em AZs diferentes, tráfego cobrado.
- **RDS/Lambda/API Gateway:** cobranças por uso (RDS por instância/hora, Lambda por invocação e GB-s, API Gateway por request). O projeto hoje não usa esses serviços.

---

========================================
## 5. DEPENDÊNCIAS EXTERNAS
========================================

| Serviço        | Uso |
|----------------|-----|
| **OpenAI API** | Chat Completions (gpt-4o-mini padrão), Whisper (transcrição de áudio), GPT-4 Vision (gpt-4o para imagem/documento). Chave em `OPENAI_API_KEY`. |
| **Z-API**      | Envio e recebimento de mensagens WhatsApp. Base URL `https://api.z-api.io/instances/{id}/token/{token}`. Credenciais: `ZAPI_INSTANCE_ID`, `ZAPI_TOKEN`, `ZAPI_CLIENT_TOKEN`. |
| **Twilio**     | Alternativa para WhatsApp (envio/recebimento). Variáveis: `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_FROM`. |
| **Meta (FB)**  | Opcional para WhatsApp Business API. Variáveis: `META_APP_ID`, `META_APP_SECRET`, `META_ACCESS_TOKEN`, `META_WABA_ID`, etc. |
| **Backblaze B2** | Mídia enviada pelo Z-API pode vir em URLs Backblaze B2. Opcional: `BACKBLAZE_B2_KEY_ID`, `BACKBLAZE_B2_APP_KEY` para download autenticado. |
| **WooCommerce** | Fonte dos dados de produtos (arejano_wc_data.json). O script `collect_wc_data.py` (não versionado) provavelmente chama a API WooCommerce para atualizar o JSON; webhook `POST /webhooks/wc-update` dispara esse script. |
| **PostgreSQL** | Banco de dados; no setup atual é o container `db` no Compose (não externo). |

Não há banco externo, storage externo (S3, etc.) ou serviço de IA diferente de OpenAI no código analisado.

---

========================================
## 6. VIABILIDADE DE MIGRAÇÃO
========================================

### Rodar em VPS simples
- **Sim.** A aplicação é um monolito stateless (exceto estado em PostgreSQL e arquivos locais). Basta: Docker + Compose (ou instalar Python/Node e Postgres na VPS) e expor a API (e opcionalmente o frontend) por um reverse proxy. Nenhuma dependência de serviços serverless ou de filas gerenciadas.

### Dependência de serverless
- **Nenhuma.** Tudo pode rodar em processos longos (uvicorn, npm run dev ou build + serve estático).

### Conversão para Docker Compose
- **Já é Docker Compose.** Pode ser usado em qualquer host (VPS, máquina local, VM em cloud) sem alteração. Para “produção” típica, trocar `npm run dev` por build do frontend e servir com nginx/Caddy no mesmo Compose ou em container separado.

### Rodar em Render, Fly.io, Hetzner
- **Render:** possível; definir serviço Web para a API (build do Dockerfile da API, comando start.sh) e serviço para o frontend (ou build estático servido pela API). Postgres pode ser o Render PostgreSQL ou externo.
- **Fly.io:** mesmo raciocínio; deploy do app como aplicação Fly; Postgres pode ser Fly Postgres ou externo.
- **Hetzner:** VPS ou CX; rodar Compose como hoje; ou usar Hetzner para VPS e manter arquitetura atual.

### O que precisaria ser reescrito
- **Nada crítico para migrar de “cloud” para VPS/Compose.** Se hoje estivesse em Lambda/Step Functions, seria outra história; como não está, a migração é basicamente redeploy em outro host.
- Ajustes possíveis:
  - Trocar `PUBLIC_BASE_URL` e configurar domínio/HTTPS no novo ambiente.
  - Se usar banco gerenciado (ex.: Render Postgres), alterar `DB_URL` no `.env`.
  - Garantir que `collect_wc_data.py` exista e tenha acesso à API WooCommerce (e ao sistema de arquivos onde `arejano_wc_data.json` é escrito), se o recurso de atualização WC for usado.

---

========================================
## 7. RESUMO EXECUTIVO
========================================

| Critério | Avaliação |
|----------|-----------|
| **Complexidade da arquitetura** | **Média.** Um monolito bem organizado (FastAPI + React), com webhooks, batching/dedup em memória, processamento de mídia e LLM no mesmo processo. Não há microserviços nem filas externas. |
| **Dependência da AWS** | **Nenhuma.** Nenhum recurso AWS no código ou em arquivos de infra no repositório. |
| **Custo provável** | **Dominado por OpenAI e provedor WhatsApp.** OpenAI: uso de gpt-4o-mini (chat), gpt-4o (vision), Whisper (áudio). Z-API/Twilio/Meta conforme plano. Infra atual é só Docker (custo de host/VPS ou zero se local). |
| **Grau de dificuldade para migração (1–10)** | **2.** A aplicação já é portável (Docker Compose). “Migração” = rodar o mesmo Compose em outro provedor ou VPS e configurar domínio e variáveis de ambiente. |
| **Recomendação** | **Otimizar custos de APIs externas (OpenAI, WhatsApp)** e manter a stack atual. Não há “otimização AWS” a fazer no código; se no futuro a aplicação for colocada em AWS, vale desenhar bem VPC, RDS e eventualmente separar workers de mídia/LLM se o volume justificar. |

---

*Fim do relatório de auditoria.*
