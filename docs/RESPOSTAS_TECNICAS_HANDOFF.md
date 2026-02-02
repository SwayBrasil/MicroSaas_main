# Respostas técnicas - Handoff IA + Humano

## 1. Campo identificador único da mensagem Z-API

**Path exato (prioridade):**
- `payload.get("messageId")` 
- `payload.get("zaapId")` 
- `payload.get("id")`
- `payload.get("key", {}).get("id")` (se `key` for dict)

**Código de referência:** `api/app/services/zapi_batcher.py` linhas 36-45 e 308-312.

**Estabilidade para deduplicação:** Sim. O `zapi_event_fingerprint` usa esses IDs primeiro; fallback é sha256 de campos estáveis. O dedup está em `_processed_events` com TTL.

---

## 2. Número do cliente destino em fromMe=true

**Path exato:** `payload.get("phone")` ou `payload.get("phoneNumber")` ou `payload.get("from")` ou `key.remoteJid`.

Quando `fromMe=true`, o remetente é o negócio; `phone` representa o **outro participante** da conversa (o cliente).

**Normalização:** `_normalize_phone()` em `api/app/main.py` linha ~1992:
- Remove `whatsapp:`, `@s.whatsapp.net`, `@c.us`
- Garante prefixo `+` e DDI 55 quando aplicável

---

## 3. Resolução da thread

**Função:** `_process_incoming_whatsapp_message` em `api/app/main.py` (linhas 1269-1324).

**Critérios:**
- `(Thread.user_id == owner.id) AND (Thread.external_user_phone == from_e164)`
- `owner` = `User` com email `INBOX_OWNER_EMAIL` (env) ou "Admin"
- Fallback: busca em todas as threads normalizando `external_user_phone` com `_normalize_phone()`

**Ou seja:** Resolução por `(tenant = user_id/owner) + (phone = external_user_phone)`.

---

## 4. external_id em messages

**Situação atual:** Não existe. A tabela `messages` não tem coluna `external_id`.

**Implementação sem quebrar dados existentes:**
- Adicionar coluna `external_id VARCHAR(255) NULL` via migração idempotente (padrão de `_fix_messages_is_human`)
- Usar apenas para mensagens novas vindas da Z-API (humano via celular) para dedup futuro

---

## 5. Acesso ao ZapiMessageBatcher

**main.py:** Usa `_get_zapi_batcher()` (linha 2566) — singleton em `main.py`.

**takeover.py:** Não importa o batcher hoje. Importar de `main` causaria ciclo (main → routers → takeover → main).

**Solução:** Registrar o batcher em `zapi_batcher.py`:
- `register_batcher(b)` — chamado por main após criar
- `get_batcher()` — retorna instância ou None
- `takeover` importa `get_batcher` de `zapi_batcher` (sem ciclo)

---

## 6. Tenant / customer no webhook

**Identificação:** Por `INBOX_OWNER_EMAIL` (env). Não usa `instanceId`, token nem `connectedPhone` do payload.

**Código:** `api/app/main.py` linhas 1262-1267:
```python
owner_email = os.getenv("INBOX_OWNER_EMAIL", "Admin")
owner = db.query(User).filter(User.email == owner_email).first()
```
Threads são filtradas por `Thread.user_id == owner.id`.

---

## Configuração Z-API obrigatória

Para receber mensagens enviadas pelo celular (humano), ativar **notifySentByMe**:
- Painel Z-API: Webhooks → "Notificar enviadas por mim"
- Ou via API: `PUT .../update-notify-sent-by-me` com `{"notifySentByMe": true}`
