# Auditoria técnica: fluxo de mensagens e preparação para Human Takeover + Auto-Resume

**Objetivo:** Diagnóstico fiel do estado atual do fluxo WhatsApp/Z-API, batcher, threads e resposta da IA, sem implementar nada. Base para futura feature Human Takeover + Auto-Resume.

**Data:** 2025-03-10

---

## A. Resumo executivo

### Como o sistema funciona hoje (alto nível)

1. **Entrada:** A Z-API envia eventos para `POST /webhooks/zapi`. O payload é JSON bruto; não há modelo Pydantic.
2. **Classificação:** O webhook diferencia:
   - `fromMe=true` + `fromApi=true` → mensagem enviada pelo bot via API → **ignorada** (já persistida no envio).
   - `fromMe=true` + `fromApi=false` → **humano pelo celular** → não entra no batcher; thread é resolvida/criada, `human_takeover=True`, batcher cancelado para o número, mensagem salva como `Message(role="assistant", is_human=True)` e retorno imediato.
   - Mensagem de grupo → **ignorada** (antes de qualquer processamento).
   - Mensagem de cliente (inbound, não fromMe) → **dedup** (fingerprint), **blocklist**, depois **enfileirada no batcher** por número E.164.
3. **Batcher:** Mensagens do mesmo número são acumuladas em buffer por **15 segundos** (janela deslizante). Após 15s de inatividade, um único flush chama o processador com texto agregado (`"\n".join(texts)`) e lista de mídias.
4. **Processador:** `_process_incoming_whatsapp_message` resolve/cria thread por dono (Admin) + `external_user_phone`, persiste mensagem do usuário, processa mídia (transcrição/descrição), monta histórico e chama a LLM. Resposta é persistida e enviada via `whatsapp_send_text(..., "BOT")`.
5. **Takeover atual:** Já existe `Thread.human_takeover`. Se ativado (pelo webhook quando humano responde pelo celular, ou pela API `/threads/{id}/takeover` ou `/threads/{id}/human-reply`), a IA não responde (skip antes da LLM e revalidação antes do envio). O batcher é cancelado para o número quando takeover é detectado (fromMe + !fromApi) ou quando humano responde pela API.

**Pontos centrais:** Webhook em `main.py` → dedup/blocklist/group check → batcher por telefone (15s) → `_process_incoming_whatsapp_message` → LLM → persistência + envio Z-API. Takeover já interrompe IA e limpa buffer; **não existe** auto-resume (retorno automático da IA após tempo ou inatividade).

---

## B. Mapeamento técnico detalhado

### 1. Estrutura geral do projeto

| Aspecto | Detalhe |
|--------|---------|
| **Stack** | Python 3.12, FastAPI, Uvicorn (ASGI), SQLAlchemy 2.x, PostgreSQL |
| **Ponto de entrada** | `api/app/main.py`: `app = FastAPI(...)`, `Base.metadata.create_all(bind=engine)` (linha 83) |
| **Organização** | `api/app/`: `main.py` (rotas, webhooks, lógica WhatsApp/LLM), `models.py`, `db.py`, `auth.py`, `schemas.py`, `realtime.py`; `routers/` (takeover, tasks, crm, profile); `providers/` (zapi, twilio, meta); `services/` (llm_service, media_processor, wc_data, zapi_batcher) |
| **Models** | `api/app/models.py`: User, Thread, Message, Contact, ContactTag, ContactNote, ContactReminder |
| **Webhook Z-API** | `api/app/main.py`: `POST /webhooks/zapi` → `zapi_webhook` (~2658) |
| **Batcher** | `api/app/services/zapi_batcher.py`: classe `ZapiMessageBatcher`, funções de dedup e `parse_zapi_payload_to_event` |
| **Processador** | `api/app/main.py`: `_process_incoming_whatsapp_message` (1278–1915) |
| **Envio** | `api/app/providers/__init__.py`: `send_text`, `send_media` → provider ativo (zapi/twilio); Z-API em `api/app/providers/zapi.py` |
| **Testes** | `api/tests/`: `conftest.py`, `test_zapi_batcher.py` (dedup, parse, batcher, rate-limit catálogo) |

---

### 2. Fluxo completo de entrada de mensagem WhatsApp (Z-API)

| # | Etapa | Arquivo / Função | Descrição |
|---|--------|-------------------|-----------|
| 1 | Webhook recebe POST | `main.py` → `zapi_webhook` (2658) | `body_bytes = await req.body()`, `payload = json.loads(body_bytes.decode('utf-8'))`. Sem Pydantic. |
| 2 | Log inbound | `main.py` 2674–2678 | Log truncado do payload e das chaves. |
| 3 | Extração from_me / fromApi | `main.py` 2680–2706 | `from_me` de `payload`, `payload["data"]`, `payload["message"]`, `payload["key"]`; `from_api = payload.get("fromApi", payload.get("from_api", False))`. |
| 4 | Ignora bot (fromMe+fromApi) | `main.py` 2708–2711 | Retorno `{"status": "ok", "ignored": "fromMe_fromApi"}`. |
| 5 | Tratamento fromMe + !fromApi (humano celular) | `main.py` 2714–2823 | `parse_zapi_payload_to_event`, dedup, normalização `_normalize_phone`, resolução/criação de thread, `t.human_takeover = True`, `get_batcher().cancel_flush_and_clear(client_e164)`, persistência `Message(role="assistant", is_human=True)`, broadcast, retorno. |
| 6 | Ignora grupos | `main.py` 2825–2841 | `is_zapi_group_message(payload)` → retorno `ignored: "group"`. |
| 7 | Parse para evento | `main.py` 2843–2856 | `parse_zapi_payload_to_event(payload)` → `(from_e164, body_text, medias, profile_name)` ou `None` (sem conteúdo). |
| 8 | Normalização telefone | `main.py` 2816, 2819 | `_normalize_phone(from_e164)` (2115: remove `whatsapp:`, espaços, garante `+`, DDI 55 se necessário). |
| 9 | Blocklist | `main.py` 2862–2865 | `is_blocked_number(from_e164)` → retorno `ignored: "blocked_number"`. |
| 10 | Deduplicação | `main.py` 2867–2873 | `zapi_event_fingerprint(payload)` → `is_duplicate_event(fp)` / `mark_event_processed(fp)`. TTL dedup: 600s (env `ZAPI_DEDUP_TTL_SECONDS`). |
| 11 | Entrada no batcher | `main.py` 2874–2877 | `_get_zapi_batcher()` → `batcher.add_event(from_e164, body_text, medias, profile_name)`. Retorno `{"ok": True}`. |
| 12 | Flush (timer) | `zapi_batcher.py` | Cada `add_event` chama `schedule_flush(phone)`: cancela timer anterior, agenda `asyncio.sleep(ZAPI_BATCH_WINDOW_SECONDS)` (15s) e depois `_run_flush(phone)`. |
| 13 | Callback de flush | `main.py` 2585–2610 | `_zapi_flush_callback(from_e164, body_text, medias, profile_name)`: abre `SessionLocal()`, chama `_process_incoming_whatsapp_message("ZAPI", from_e164, body_text, medias, profile_name, db, _logger)` com timeout 45s. |
| 14 | Processador | `main.py` 1278–1915 | `_process_incoming_whatsapp_message`: owner, thread, contato, mídia, histórico, guard clauses (takeover, no_automation, wedding, first interaction), LLM, catálogo, persistência resposta, envio. |
| 15 | Envio ao WhatsApp | `main.py` 1896–1912 | `asyncio.to_thread(whatsapp_send_text, phone_to_send, reply, "BOT")` com timeout 15s; em falha, envia mensagem de fallback. |

---

### 3. Webhook Z-API – detalhes

- **Endpoint:** `POST /webhooks/zapi` (`main.py` 2657).
- **Status:** `POST /webhooks/zapi/status` (2651) → `{"ok": True}` (callbacks de status Z-API).

**Campos do payload usados:**

| Campo / caminho | Uso |
|-----------------|-----|
| `fromMe`, `isFromMe`, `from_me` (e em `data`, `message`, `key`) | Ignorar evento do bot; detectar humano pelo celular. |
| `fromApi`, `from_api` | Distinguir envio pela API (bot) vs manual (humano). |
| `phone`, `phoneNumber`, `from`, `key.remoteJid` | Número do contato; normalizado para E.164. |
| `text.message`, `text.body`, `message.text`, `body`, `messageText` | Texto da mensagem. |
| `senderName`, `chatName`, `pushName`, `name` | `profile_name`. |
| `audio`, `image`, `imageMessage`, `photo`, `document`, `documentMessage` | URLs de mídia e metadados. |
| `messageId`, `zaapId`, `id`, `key.id` | Fingerprint/dedup e `external_id` da mensagem. |

**Diferenciação atual:**

- **Mensagem do usuário (cliente):** `fromMe` falso ou ausente → entra no batcher (após blocklist e dedup).
- **Mensagem enviada pela API (bot):** `fromMe=true` e `fromApi=true` → ignorada.
- **Mensagem enviada manualmente pelo celular (dono):** `fromMe=true` e `fromApi=false` → takeover: thread atualizada, batcher cancelado, mensagem salva como humana, sem batcher.

**Grupos:** `is_zapi_group_message(payload)` em `providers/zapi.py` (isGroup, groupId, remoteJid/@g.us, etc.) → mensagens de grupo ignoradas.

**Normalização do número:** `_normalize_phone` em `main.py` (2115): remove `whatsapp:`, espaços, hífens, parênteses; se não começa com `+`, adiciona `+55` se for só dígitos sem DDI.

**Identificação da thread:** Por dono (`INBOX_OWNER_EMAIL`, default "Admin") e `Thread.external_user_phone == from_e164`; se não achar, busca em todas as threads do dono com normalização; se ainda não achar, em todas as threads; se não existir, cria nova thread.

---

### 4. Modelo de dados de conversa/thread

**Arquivo:** `api/app/models.py`.

**Thread:**

- `id`, `external_thread_id`, `title`, `user_id`, `created_at`
- **`human_takeover`** (Boolean, default False)
- `external_user_phone` (String 64) — identificador do contato (E.164)
- `origin`, `lead_level`, `lead_score`, `meta` (JSON)

**Criação:** Em `_process_incoming_whatsapp_message` (1374–1384) e no branch fromMe humano do webhook (2718–2767): `Thread(user_id=owner.id, title=..., external_user_phone=from_e164, meta={...})`.

**Recuperação:** Query por `user_id == owner.id` e `external_user_phone == from_e164`; fallback com normalização em todas as threads do dono; depois em todas as threads; atualização de `user_id`/`external_user_phone` se necessário.

**Relacionamentos:** Thread → User (many-to-one), Thread → Message (one-to-many), Thread → Contact (one-to-one via `thread_id`).

**Suporte a takeover:** `human_takeover` já existe. Para Auto-Resume no futuro: não existe campo de “última atividade humana” nem “retomar automação em”. Poderia usar `meta` (ex.: `meta["takeover_resume_at"]` ou `meta["last_human_at"]`) ou novas colunas.

---

### 5. Fluxo do batcher

- **Classe/arquivo:** `ZapiMessageBatcher` em `api/app/services/zapi_batcher.py` (linha 168).
- **Chave de agrupamento:** `phone_e164.strip()` (E.164 por número).
- **Estrutura:** `_buffers: dict[str, BatchBuffer]`, `_timers: dict[str, asyncio.Task | None]`, `_locks: dict[str, asyncio.Lock]` (um lock por telefone).
- **Acumulação:** `add_event(phone_e164, body_text, medias, profile_name)`: cria/atualiza `BatchBuffer` (lista de textos, lista de `MediaItem`, `profile_name`, `last_updated`); chama `schedule_flush(phone)`.
- **Janela:** `ZAPI_BATCH_WINDOW_SECONDS` (env, default 15). Cada `add_event` **cancela** o timer anterior e agenda novo (janela deslizante).
- **Flush:** `_run_flush(phone)`: adquire lock do telefone, remove buffer, monta `body_text = "\n".join(buf.texts)` e lista de dicts de mídia, chama `process_callback(phone, body_text, medias, profile_name)` **fora** do lock.
- **Cancelar e limpar:** `cancel_flush_and_clear(phone)` (273): cancela timer, remove buffer, log. Idempotente.
- **Concorrência:** Lock por telefone em `_run_flush`; lock global para criar locks em `_lock_for`.
- **Conteúdo:** Texto e mídia (audio, image, document); `parse_zapi_payload_to_event` retorna texto + lista de mídias.
- **Callback real:** `_zapi_flush_callback` em `main.py` 2585 → `_process_incoming_whatsapp_message(..., medias, ...)`.

**Risco para takeover futuro:** Se o humano responder pelo celular depois que a mensagem já entrou no buffer mas antes do flush, o webhook fromMe já chama `cancel_flush_and_clear`, então o bloco agregado é descartado e a IA não processa. Comportamento atual já alinhado ao takeover.

---

### 6. Processamento principal da mensagem

**Função:** `_process_incoming_whatsapp_message` em `main.py` (1278–1915).

**Assinatura:**  
`async def _process_incoming_whatsapp_message(provider_name, from_e164, body_text, medias, profile_name, db, logger) -> dict`

**Ordem aproximada:**

1. Dono: `INBOX_OWNER_EMAIL` (default "Admin"); cria User se não existir.
2. Busca thread: por `external_user_phone == from_e164`; fallback com normalização; criação se não existir.
3. Metadata e atualização de título/meta da thread; criação/atualização de `Contact`.
4. Mídia: rate-limit da mensagem “Recebi sua mídia” (10 min por número); `media_processor.process_media` por item (timeout 25s); montagem de `media_context`.
5. `full_content = body_text + media_context`.
6. Persistência: `Message(thread_id, role="user", content=full_content, ...)`; broadcast `message.created`.
7. **Guard: human_takeover** → return `skipped_llm: True`.
8. **Guard: is_no_automation_number** → `human_takeover=True`, cancel batcher, return.
9. **Guard: _user_mentions_wedding** → mensagem fixa, takeover, cancel batcher, return.
10. **Guard: _is_first_interaction_of_day** → WELCOME_MESSAGE_FIRST_DAY, persistência e broadcast, return.
11. Histórico: `hist = [{"role", "content"} for m in Message.query(thread_id).order_by(id)]`.
12. LLM: `run_llm(full_content, thread_history=hist, takeover=False)` com timeout 30s; fallback em timeout/erro.
13. Catálogo: regex `[ENVIAR_CATALOGO: ...]`, envio de PDF/imagem, rate-limit por (phone, catalog_key) 10 min.
14. **Revalidação takeover:** `db.refresh(t)`; se `human_takeover` → envia só aviso “Um atendente está assumindo...”, return.
15. Persistência resposta: `Message(thread_id, role="assistant", content=reply)` (sem `is_human` → False).
16. Broadcast `message.created`.
17. Envio: `whatsapp_send_text(phone_to_send, reply, "BOT")` em `asyncio.to_thread` com timeout 15s; fallback em erro.

**Retornos:** `{"status": "ok"}`, ou com `skipped_llm: True` e opcionalmente `reason`: no_automation, wedding_human, welcome_first_day, takeover_activated_during_processing.

---

### 7. Estado atual sobre “human takeover”

| Onde | O que existe |
|------|----------------|
| **Model** | `Thread.human_takeover` (Boolean, default False) em `models.py` 33. |
| **Webhook Z-API** | `fromMe` + `!fromApi` → resolve/cria thread, `t.human_takeover = True`, `cancel_flush_and_clear`, salva `Message(role="assistant", is_human=True)`, broadcast, retorno. |
| **API** | `routers/takeover.py`: `POST /threads/{id}/takeover` (body `active: bool`) e `POST /threads/{id}/human-reply` (body `content`): salva mensagem humana, `human_takeover=True`, envia via provider, `get_batcher().cancel_flush_and_clear(phone)`. |
| **Processador** | Antes da LLM: se `human_takeover` → skip. Depois da LLM, antes de enviar: `db.refresh(t)`; se `human_takeover` → envia apenas aviso de takeover e return. |
| **No-automation** | `WHATSAPP_NO_AUTOMATION_E164`: números que entram direto em “só humano”; no processador seta `human_takeover=True` e cancela batcher. |
| **Blocklist** | `WHATSAPP_BLOCKLIST_E164`: webhook retorna sem processar. |

**Não existe:** Auto-resume (retomar IA após X tempo ou “cliente esperando X min”), campo de timestamp “última mensagem humana” ou “retomar em”, nem pausa temporária configurável por thread.

---

### 8. Persistência de mensagens e histórico

- **Recebidas:** Em `_process_incoming_whatsapp_message`: `Message(thread_id, role="user", content=full_content, media_* opcionais)` (1531–1542). No webhook fromMe humano: `Message(role="assistant", content=..., is_human=True, ...)` (2793–2804).
- **Enviadas pela IA:** `Message(thread_id, role="assistant", content=reply)` (1850) — `is_human` não setado → False. Casos especiais (boas-vindas, casamento): `is_human=False` explícito.
- **Enviadas pelo humano (API):** `human-reply` em `takeover.py`: `Message(role="assistant", content=body.content, is_human=True)`.
- **Enviadas pelo humano (celular):** Entram pelo webhook fromMe e são salvas como `Message(role="assistant", is_human=True)`.

**Histórico para LLM:**  
`hist = [{"role": m.role, "content": m.content} for m in db.query(Message).filter(Message.thread_id == t.id).order_by(Message.id.asc()).all()]` (1636–1638). Não há filtro por direção; todas as mensagens da thread entram. Não há campo explícito `direction` (inbound/outbound); a distinção é `role` (user/assistant) + `is_human` para assistant.

**Thread:** Não há timestamps específicos para “última mensagem” ou “última humana” no model; seria possível usar `Message.created_at` na query ou adicionar campos na thread para auto-resume.

---

### 9. Envio de mensagens

- **Facade:** `api/app/providers/__init__.py`: `send_text(to_e164, body, sender)`, `send_media(to_e164, media_url, media_type, sender)`. `sender` é "BOT" ou "HUMANO" (só log no Z-API).
- **Z-API:** `api/app/providers/zapi.py`: `send_text` (280): POST `{BASE_URL}/send-text`, JSON `{phone, message}`, chunking por 1600 chars, delay 0.5s entre chunks; `send_media` (366): `send-image` ou `send-document/{extension}`, header `Client-Token`.
- **Identificação “enviada pela API”:** Na Z-API isso é implícito (tudo que a API envia vem com `fromApi=true` no webhook quando o próprio número recebe). O código não marca mensagens enviadas com um flag “from_api” no DB; o envio sempre usa `whatsapp_send_text(..., "BOT")` ou "HUMANO" apenas para log.
- **Retries:** Z-API não tem retry; primeira falha em `send_text` propaga. LLM tem retries em `llm_service` (`_call_openai_with_retries`).
- **Logs/erro:** Z-API: `print` com prefixos `[ZAPI][BOT]` / `[ZAPI][HUMANO]`; em erro, detalhe da resposta e `RuntimeError`. Processador: `[SEND] start/done/failed`, timeout 15s e mensagem de fallback.

---

### 10. Logs e observabilidade

- **Webhook:** `[WEBHOOK-ZAPI]` (POST recebido, tamanho body, INBOUND raw/keys, from_me/fromApi, medias parseadas, blocked/dup/group/no_content, evento enfileirado, fromMe humano).
- **Batcher:** `[ZAPI][BATCH]` (Flush para X; Callback start/end; cancel_flush_and_clear; early-return sem texto/mídia; erro/timeout).
- **Processador:** `[PROC] Enter _process_incoming_whatsapp_message: to=, text_len=, medias=`; `[WEBHOOK-{provider}]` (thread, media, context length, LLM, catálogo, Sending reply, fallback); `[LLM] start/done`; `[SEND] start/done/failed`.
- **Por número/thread:** Parcial: logs incluem `to=`/`from_e164` e `thread=%s`. Não há trace-id único nem logger estruturado JSON; formato é `%(asctime)s | %(levelname)-8s | %(name)s | %(message)s`.

Para validar takeover/auto-resume no futuro: já dá para correlacionar por número e thread; seria útil logar explicitamente “takeover ativado” / “auto-resume agendado” quando a feature existir.

---

### 11. Migração de banco / inicialização

- **Criação inicial:** `Base.metadata.create_all(bind=engine)` em `main.py` (83).
- **Sem Alembic:** alterações são feitas por funções `_fix_*` em `main.py` (243–375 e seguintes), com SQL raw PostgreSQL (`DO $$`, `information_schema`).
- **Startup:** `@app.on_event("startup")` (708): `_load_blocklist()`, `_load_no_automation()`, depois em sessão: `_fix_threads_meta`, `_fix_messages_is_human`, `_fix_messages_media_columns`, `_fix_messages_external_id`, `_fix_contacts_table`, `_update_existing_contacts`, seed Admin, migração dev@local.com → Admin.
- **Self-healing:** As `_fix_*` são idempotentes (IF NOT EXISTS / checagem de coluna). Endpoints manuais: `/debug/fix-threads-meta`, `/debug/fix-contacts-table`, etc.
- **Novos campos (ex.: auto-resume):** Seguir o padrão: nova função `_fix_*` que verifica `information_schema` e faz `ALTER TABLE threads ADD COLUMN IF NOT EXISTS ...`, e chamá-la no startup; ou usar `Thread.meta` (JSON) para não alterar DDL.

---

### 12. Testes atuais

- **Framework:** pytest; async com `@pytest.mark.asyncio`.
- **Arquivo:** `api/tests/test_zapi_batcher.py`: fingerprint, dedup (`is_duplicate_event`/`mark_event_processed`), `parse_zapi_payload_to_event`, `ZapiMessageBatcher` (agregação no flush, reset do schedule), rate-limit de catálogo, dedup de retry de imagem.
- **Não coberto:** Webhook `zapi_webhook`, `_process_incoming_whatsapp_message`, CRUD de threads, chamadas HTTP à Z-API.
- **Onde colocar testes de takeover:** Novos testes em `test_zapi_batcher.py` ou novo arquivo (ex.: `test_takeover.py`) para: fromMe+!fromApi seta takeover e cancela batcher; processador retorna skip quando `human_takeover`; revalidação antes do envio; (futuro) auto-resume.

---

## C. Fluxo ponta a ponta (sequencial)

1. Z-API envia POST para `/webhooks/zapi` com payload JSON.
2. `zapi_webhook`: lê body, parse JSON; log inbound.
3. Extrai `from_me` e `fromApi`.
4. Se `from_me` e `fromApi`: return ignored (bot).
5. Se `from_me` e não `fromApi`: parse evento, dedup, normaliza telefone, resolve/cria thread, `human_takeover=True`, cancel batcher, salva mensagem humana, broadcast, return.
6. Se grupo: return ignored.
7. `parse_zapi_payload_to_event`: sem conteúdo → return ignored.
8. Normaliza telefone; blocklist → return ignored.
9. Fingerprint + dedup → se duplicata return; senão `mark_event_processed`.
10. `batcher.add_event(from_e164, body_text, medias, profile_name)`; return ok.
11. Após 15s sem novo evento para esse número: `_run_flush(phone)`.
12. `_zapi_flush_callback`: SessionLocal, `_process_incoming_whatsapp_message("ZAPI", ...)` (timeout 45s).
13. Processador: owner, thread (busca/cria), contato, processa mídia, monta full_content, persiste Message user, broadcast.
14. Se human_takeover → return skip.
15. Se no_automation → takeover, cancel batcher, return.
16. Se wedding → msg fixa, takeover, return.
17. Se first interaction of day → welcome, return.
18. Histórico; run_llm; catálogo se marcador; revalida takeover → se ativo, envia aviso e return.
19. Persiste Message assistant; broadcast.
20. `whatsapp_send_text(phone_to_send, reply, "BOT")` (timeout 15s); em falha, fallback.
21. Return ok.

---

## D. Tabela de componentes críticos

| Componente | Arquivo | Responsabilidade | Impacto na futura implementação Human Takeover + Auto-Resume |
|------------|---------|------------------|---------------------------------------------------------------|
| Webhook Z-API | `main.py` (zapi_webhook) | Receber payload, fromMe/fromApi, grupo, dedup, blocklist, fromMe humano (takeover + cancel batcher), enfileirar no batcher | Já detecta humano pelo celular e ativa takeover; ponto certo para eventual “última mensagem humana” (timestamp). |
| Batcher | `zapi_batcher.py` (ZapiMessageBatcher) | Agrupar por telefone, 15s, cancel/clear | Já cancelado no takeover; auto-resume não precisa mudar batcher, só voltar a aceitar eventos. |
| Flush callback | `main.py` (_zapi_flush_callback) | Chamar processador após flush | Sem mudança direta; processador que decidirá “responder ou não” conforme takeover/auto-resume. |
| Processador | `main.py` (_process_incoming_whatsapp_message) | Thread, contato, mídia, guards, LLM, persistência, envio | Incluir lógica de “auto-resume”: se human_takeover mas passou tempo ou “cliente esperando X min”, resetar takeover (e opcionalmente só para próxima resposta). |
| Thread (model) | `models.py` (Thread) | human_takeover, external_user_phone, meta | human_takeover já existe; auto-resume pode usar `meta` (ex. last_human_at, resume_at) ou colunas novas. |
| Message (model) | `models.py` (Message) | role, is_human, content, created_at | Histórico já inclui mensagens humanas; possível usar created_at da última Message com is_human para “última atividade humana”. |
| Takeover API | `routers/takeover.py` | POST takeover, human-reply, cancel batcher | Ponto para “desativar takeover” (retomar IA) ou endpoint “agendar auto-resume”. |
| Envio | `providers/__init__.py`, `zapi.py` | send_text, send_media | Sem impacto; continua enviando com sender BOT/HUMANO. |
| Migrações | `main.py` (_fix_*), startup | Colunas threads/messages/contacts | Adicionar _fix para novos campos de auto-resume ou usar meta. |

---

## E. Avaliação de aderência para a futura feature

**O que já existe e ajuda:**

- Detecção de “humano pelo celular” (fromMe + !fromApi) e ativação de takeover no webhook.
- `Thread.human_takeover` persistido; processador e revalidação antes do envio evitam resposta da IA durante takeover.
- `cancel_flush_and_clear` evita que mensagens já no buffer gerem resposta após takeover.
- Histórico e `Message.is_human` permitem saber quem falou; `created_at` permite inferir “última atividade humana” para regras de auto-resume.
- API de takeover e human-reply já centralizam “quem está no comando”.

**O que falta:**

- **Auto-resume:** Nenhum timer nem job que, após X tempo ou “cliente sem resposta por Y min”, desative `human_takeover` (ou sete flag “pode retomar”).
- **Persistência de tempo:** Nenhum campo “última mensagem humana” ou “retomar automação em”; pode usar `meta` ou colunas novas.
- **Configuração:** Tempo para auto-resume (e eventualmente “espera do cliente” em minutos) não existe; pode ser env ou por thread/meta.

**Riscos / cuidados:**

- **Race:** Takeover ativado durante processamento já é tratado (refresh + revalidação antes do envio). Ao implementar auto-resume, definir se o reset é imediato ou só na próxima mensagem do cliente.
- **Múltiplas instâncias:** Dedup e batcher são em memória; com vários workers, considerar onde guardar estado de “auto-resume agendado” (ex.: DB ou fila).
- **Mensagens do humano após auto-resume:** Regra clara: nova mensagem do humano pelo celular (fromMe + !fromApi) deve setar takeover de novo e, se houver timer de resume, cancelá-lo.

**Onde encaixar a implementação:**

1. **Webhook:** Manter fromMe+!fromApi; opcionalmente persistir em thread (ou meta) `last_human_message_at` para regras de auto-resume.
2. **Thread:** Usar `meta` (ex. `resume_automation_at`, `last_human_at`) ou novas colunas; migração via `_fix_*` no startup.
3. **Processador:** No início, após resolver thread: se `human_takeover` mas “passou tempo” ou “cliente esperando X min” (ex.: última mensagem user há > Y min), setar `human_takeover=False` (e limpar meta de resume).
4. **Auto-resume por tempo:** Job periódico ou scheduler que, para threads com takeover e `last_human_at` (ou último Message is_human) há mais de X minutos, seta `human_takeover=False`; ou lógica “no próximo evento do cliente” no processador.
5. **API:** Opcional: `POST /threads/{id}/takeover` com body estendido (ex. `resume_in_minutes`) ou endpoint “retomar automação agora”.

---

## F. Pontos a confirmar antes da implementação

1. **Payload Z-API:** Confirmar com documentação/ambiente real se os nomes dos campos são exatamente `fromMe` e `fromApi` (e se vêm no primeiro nível ou só em `data`/`message`/`key`), para não quebrar em outras versões da Z-API.
2. **Grupos:** Se no futuro houver suporte a grupos, o fluxo atual ignora tudo; confirmar se isso é definitivo.
3. **Twilio/Meta:** Takeover e batcher hoje são usados principalmente no fluxo Z-API; confirmar se Twilio/Meta também devem ter “human reply” (ex.: algum campo equivalente a fromMe/fromApi) e se o mesmo `human_takeover` deve valer para todos os provedores.
4. **Telefone do “dono”:** O sistema trata “humano pelo celular” pelo fromMe; confirmar que o número que recebe o webhook é sempre o mesmo número “dono” da conta WhatsApp (não um número de “atendente” diferente).
5. **Sessão DB no flush:** `_zapi_flush_callback` abre uma `SessionLocal()` e não a recebe por parâmetro; confirmar que não há vazamento de sessão em exceção (try/finally com close).
6. **Limite de histórico LLM:** `OPENAI_MAX_HISTORY` (default 20) pode cortar mensagens antigas; para auto-resume, a “última mensagem humana” pode estar fora da janela; confirmar se para regras de “cliente esperando X min” basta a última mensagem do user (created_at) ou se precisa de algo no histórico.
7. **Múltiplas instâncias:** Se houver mais de um worker, o batcher e o dedup são por processo; confirmar se em produção existe apenas uma instância que recebe webhook ou se será necessário fila/Redis para dedup e estado de takeover entre instâncias.

---

*Fim do relatório. Nenhuma alteração de código foi feita; apenas documentação do estado atual.*
