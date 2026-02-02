# Análise e Proposta: IA + Humano como Uma Única Entidade de Atendimento

**Objetivo:** Garantir que IA e atendente humano (Thalita) sejam tratados como UMA ÚNICA ENTIDADE, com cliente sempre do outro lado.

---

## 1. MAPEAMENTO DO FLUXO ATUAL

### 1.1 Onde chegam os webhooks Z-API

- **Arquivo:** `api/app/main.py` — função `zapi_webhook` (POST `/webhooks/zapi`)
- **Linhas aproximadas:** 2455–2575

### 1.2 Identificação de from, to, phone, wa_id

| Campo | Origem | Uso atual |
|-------|--------|-----------|
| `phone` | `payload.phone` ou `phoneNumber` ou `from` ou `key.remoteJid` | Identifica o **cliente** em conversas 1:1 |
| `from_me` | `payload.fromMe` / `isFromMe` (vários caminhos) | Se `true` → evento é **ignorado** (linha 2511) |
| `connectedPhone` | Z-API envia no payload | Número do WhatsApp conectado (negócio) |

**Normalização:** `_normalize_phone()` em `main.py` (~linha 1992).

### 1.3 Classificação atual de mensagens

| Origem | role | is_human | Observação |
|--------|------|----------|------------|
| Cliente (WhatsApp → webhook) | `user` | false | Sempre `user` |
| IA (resposta gerada) | `assistant` | false | Padrão |
| Humano via frontend (human-reply) | `assistant` | **true** | Salvo em `takeover.py` |

### 1.4 Diferenciação Cliente / IA / Humano (estado atual)

| Entidade | Como é identificada hoje |
|----------|---------------------------|
| **Cliente** | Mensagens com `from_me=false` → `phone` = número do cliente |
| **IA** | Respostas geradas por `run_llm` e salvas como `role=assistant`, `is_human=false` |
| **Humano (Thalita)** | Apenas quando usa o **frontend** (human-reply). Mensagens enviadas pelo **celular conectado** são **ignoradas** (`from_me=true` → return) |

**Conclusão crítica:** Não existe hoje tratamento de mensagens que a dona do sistema envia pelo WhatsApp (celular). Essas entram como `from_me=true` e são descartadas.

---

## 2. FLUXO DE DECISÃO ATUAL

### 2.1 Onde a IA decide responder

1. Webhook recebe evento (from_me=false) → `batcher.add_event()`
2. Após 15s sem nova mensagem → `_zapi_flush_callback` → `_process_incoming_whatsapp_message`
3. Dentro de `_process_incoming_whatsapp_message`:
   - **~1502:** `if human_takeover: return` (skip LLM)
   - **~1727:** Antes de enviar: revalida `human_takeover` (evita race)

### 2.2 Flags existentes

| Flag | Onde | Tipo | Uso |
|------|------|------|-----|
| `human_takeover` | `Thread.human_takeover` | Boolean | Ativa manualmente no frontend; quando true, IA não responde |
| `is_human` | `Message.is_human` | Boolean | Marca mensagens enviadas por humano |
| `bot_enabled` | **Não existe** | — | — |

### 2.3 Onde o estado é salvo

- `Thread.human_takeover` → banco (`threads`)
- `Message.is_human` → banco (`messages`)
- Batcher: em memória (`ZapiMessageBatcher`) — buffers e timers por `phone`

### 2.4 Quando o humano assume

- Usuário clica em "Assumir conversa" no frontend → `POST /threads/{id}/takeover` → `human_takeover=true`
- Usuário envia mensagem pelo frontend → `POST /threads/{id}/human-reply` → salva `Message` com `is_human=true` e envia via API

**Problema:** Se Thalita responder diretamente pelo celular, o sistema não:
- registra a mensagem
- ativa `human_takeover`
- cancela o batcher (IA ainda pode responder após 15s)

---

## 3. RENDERIZAÇÃO NO FRONTEND

### 3.1 Lado da mensagem (direita / esquerda)

- **Arquivo:** `frontend/src/pages/Chat.tsx` (Bubble) e `frontend/src/styles.css`
- **Regra:**
  - `role === "user"` → `.bubble.user` → `margin-left: auto` → **direita**
  - `role === "assistant"` → `.bubble.assistant` → `margin-right: auto` → **esquerda**

### 3.2 Dependência de role / sender / from_me / is_bot

- **Decisão:** `isUser = m.role === "user"` (linha 443)
- **Label:** `assistantLabel = is_human ? "Assistente (Humano)" : "Assistente"`
- **Problema:** `MessageRead` e `get_messages` **não retornam `is_human`** — o frontend só vê isso em updates otimistas ou broadcast.

### 3.3 Broadcast de novas mensagens

- `_broadcast(thread_id, {"type": "message.created", "message": {...}})`
- O payload de `message.created` **não inclui `is_human`** para assistant.

---

## 4. Z-API: Mensagens Enviadas pelo Negócio

Da documentação Z-API:

- `fromMe`: indica se a mensagem partiu do número conectado.
- `fromApi`: indica se foi enviada via API (pela nossa aplicação).
- Com **notifySentByMe** habilitado, o webhook recebe também mensagens enviadas pelo dono.

**Regra proposta:**
- `from_me=false` → cliente → fluxo atual (batcher → LLM se não takeover).
- `from_me=true` e `fromApi=true` → bot enviou via API → ignorar (já temos no histórico).
- `from_me=true` e `fromApi=false` (ou ausente) → **humano escreveu pelo celular** → tratar como mensagem humana.

---

## 5. MODELO PROPOSTO DE MENSAGENS

| Origem | role | is_human | source (opcional) |
|--------|------|----------|-------------------|
| Cliente | `user` | false | — |
| IA | `assistant` | false | `ai` |
| Humano (Thalita) | `assistant` | true | `human` |

- Cliente → sempre à **direita**.
- IA e Humano → sempre à **esquerda** (ambos `role=assistant`).
- Badge opcional: "IA" ou "Atendente" com base em `is_human`.

---

## 6. REGRA Z-API PARA MENSAGENS DO DONO

### 6.1 Identificação

- Mensagem veio do WhatsApp da dona se: `from_me=true` **e** `fromApi=false` (ou não presente).
- `phone` no payload = número do **cliente** (destinatário da mensagem).

### 6.2 Configuração do número

- O número do negócio é o da instância Z-API (`connectedPhone` no payload).
- Não é necessário configurar número extra em env; o `from_me` já indica “enviada por nós”.

### 6.3 O que habilitar no Z-API

- Ativar **notifySentByMe** via API:
  - `PUT https://api.z-api.io/instances/{id}/token/{token}/update-notify-sent-by-me`
  - Body: `{"notifySentByMe": true}`

---

## 7. REGRA DE BLOQUEIO DA IA

Assim que o humano enviar **qualquer** mensagem (frontend ou celular):

1. Definir `human_takeover = True` na thread.
2. Cancelar timer e buffer do batcher para aquele `phone`.
3. Não disparar LLM nem envio automático.

**Onde entra no código:**

- **Frontend human-reply:** já chama takeover e salva mensagem; falta garantir que o batcher seja cancelado.
- **Webhook from_me (humano):** novo fluxo que deve:
  - Cancelar batcher
  - Definir `human_takeover = True`
  - Salvar mensagem como `assistant` + `is_human=True`
  - Broadcast para o frontend
  - Retornar sem chamar batcher/LLM

---

## 8. AJUSTES DE UI

1. Mensagens com `role=assistant` vão sempre para o **mesmo lado** (já é o caso).
2. Badge visual: "IA" ou "Atendente" conforme `is_human`.
3. Nunca decidir lado com base em nome ou número — apenas `role`.

---

## 9. ARQUIVOS E ALTERAÇÕES NECESSÁRIAS

| Arquivo | Alteração |
|---------|-----------|
| `api/app/main.py` | Tratar `from_me=true` + `fromApi=false` como humano; cancelar batcher; salvar mensagem e broadcast com `is_human`. |
| `api/app/main.py` | Incluir `is_human` em `MessageRead` / serialização e em `message.created` no broadcast. |
| `api/app/main.py` | Garantir que `get_messages` retorne `is_human`. |
| `api/app/services/zapi_batcher.py` | Expor `cancel_flush_and_clear(phone)` para cancelar timer e limpar buffer. |
| `api/app/schemas.py` | Adicionar `is_human: Optional[bool]` em `MessageRead`. |
| `api/app/routers/takeover.py` | Ao human_reply, chamar `cancel_flush_and_clear(phone)` no batcher (se disponível). |
| `frontend/src/pages/Chat.tsx` | Usar `is_human` vindo da API (já preparado com label). |
| `infra/.env.example` | Documentar `ZAPI_NOTIFY_SENT_BY_ME=true` (opcional). |

---

## 10. IMPLEMENTAÇÃO EM PARTES

### Parte 1: Batcher — cancelar flush

- Arquivo: `api/app/services/zapi_batcher.py`
- Nova função: `cancel_flush_and_clear(phone: str)` → cancela timer, remove buffer.

### Parte 2: Webhook — tratar from_me como humano

- Arquivo: `api/app/main.py`
- Antes do `if from_me: return`:
  - Se `from_me` e não `fromApi`: tratar como mensagem humana (buscar thread, salvar, broadcast, cancelar batcher, `human_takeover=True`, return).
  - Se `from_me` e `fromApi`: return (evitar duplicata).

### Parte 3: API — expor `is_human`

- `schemas.py`: adicionar `is_human` em `MessageRead`.
- `get_messages`: incluir `is_human`.
- `_broadcast` para `message.created`: incluir `is_human` quando `role=assistant`.

### Parte 4: Takeover — cancelar batcher

- Em `human_reply`, após salvar e enviar, chamar `batcher.cancel_flush_and_clear(phone)`.

### Parte 5: Frontend

- Garantir que mensagens vindas da API e do broadcast usem `is_human` para o label "Assistente (Humano)".

### Parte 6: Z-API

- Habilitar **notifySentByMe** no painel Z-API (Webhooks → "Notificar enviadas por mim") ou via API `update-notify-sent-by-me`.

---

## RESUMO DE ESTADOS

| Situação | Ação |
|----------|------|
| Cliente manda mensagem | Batcher → depois de 15s → LLM (se não takeover) |
| Humano manda pelo frontend | human_reply → salva, envia, cancela batcher, takeover já ativo |
| Humano manda pelo celular | Webhook from_me + !fromApi → salva como humano, takeover=true, cancela batcher, broadcast |
| Bot manda via API | Já salvo antes do envio; from_me+fromApi → ignorar no webhook |
| Takeover ativo | Qualquer mensagem do cliente → skip LLM |
