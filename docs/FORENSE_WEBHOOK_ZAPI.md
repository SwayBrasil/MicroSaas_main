# Análise forense: por que os logs do handler `/webhooks/zapi` não apareciam

## Conclusão (causa raiz)

**O handler `/webhooks/zapi` está sendo executado.** O que não aparecia eram os **logs da aplicação** (`logger.info()` em `app.main`), porque o **logger da aplicação não estava configurado para nível INFO** no ambiente Uvicorn/Docker.

O `POST /webhooks/zapi 200 OK` que você vê vem do **Uvicorn** (logger de access), não do nosso código. O `[ZAPI][BOT] → ... 50 chars` vem de **print()** em `providers/zapi.py`, que sempre aparece no stdout do container.

---

## Evidências no código

### 1) Só existe um handler para `POST /webhooks/zapi`

- Busca por `@app.post("/webhooks/zapi")` e `router.post("/webhooks/zapi")`: **apenas uma rota**, em `main.py` por volta da linha 2328.
- Os routers incluídos usam prefixos `/threads`, `/tasks`, `/contacts`; nenhum define `/webhooks/zapi`.
- Não há rota duplicada nem override por router.

### 2) Quem emite `[ZAPI][BOT]`

- O log é emitido em **`api/app/providers/zapi.py`**, nas funções `send_text` e `send_media`, via **print()** (não via logging), por exemplo:
  - `print(f"\033[94m[ZAPI][BOT] → {phone_digits}... | {len(chunk)} chars\033[0m")`
- Quem chama `send_text` no fluxo Z-API é:
  1. `_process_incoming_whatsapp_message` (mensagem “Recebi sua mídia…” e resposta final)
  2. `_zapi_flush_callback` (fallback em caso de exceção)
- `_process_incoming_whatsapp_message` é chamada **apenas** pelo **callback de flush do batcher** (`_zapi_flush_callback`), e o batcher só é alimentado em **um lugar**: o handler `zapi_webhook` em `main.py`, com `batcher.add_event(...)`.

Portanto: ver `[ZAPI][BOT]` (50 chars = “Recebi sua mídia…”) implica que:

1. O handler HTTP foi chamado (para o evento que entrou no buffer).
2. O batcher fez flush após ~15 s.
3. O callback chamou `_process_incoming_whatsapp_message`, que enviou a mensagem via `whatsapp_send_text` → `zapi.send_text` → **print()**.

Ou seja: o fluxo HTTP → batcher → flush → envio está correto.

### 3) Por que os logs do handler não apareciam

- No handler usamos `logger = logging.getLogger(__name__)` (ou seja, logger `app.main`) e `logger.info(...)`.
- No Uvicorn, o `--log-level` afeta só os loggers do **Uvicorn** (uvicorn, uvicorn.error, uvicorn.access). O **root logger** do Python, por padrão, fica em **WARNING** e não tem handler configurado pela aplicação.
- Loggers como `app.main` propagam para o root. Com root em WARNING, mensagens em **INFO** são descartadas e **nunca aparecem**.
- Enquanto isso:
  - **POST /webhooks/zapi 200 OK** vem do logger de **access** do Uvicorn (configurado pelo Uvicorn).
  - **`[ZAPI][BOT]`** vem de **print()** no `zapi.py`, que vai direto para o stdout e sempre aparece no Docker.

Resumo: o handler rodava, mas os `logger.info()` da aplicação não apareciam por **configuração de logging** (root em WARNING), não por rota errada ou handler diferente.

### 4) Batcher e fluxo HTTP

- O batcher **só** recebe eventos via `batcher.add_event(...)` dentro do handler `zapi_webhook`.
- Não há outro ponto do código que chame `add_event` ou que alimente o batcher fora do `POST /webhooks/zapi`.
- O flush é agendado pelo próprio batcher (timer 15 s) e chama `_zapi_flush_callback` → `_process_incoming_whatsapp_message`. Não existe caminho que dispare esse envio “sem passar” pelo handler HTTP; o handler é quem coloca o evento no buffer.

---

## Correção aplicada

**Arquivo:** `api/app/main.py`  
**Alteração:** logo após os imports e antes da criação do app FastAPI, configurar o level do root logger para INFO:

```python
logging.getLogger().setLevel(logging.INFO)
```

Assim, os loggers da aplicação (incluindo `app.main`) que propagam para o root passam a emitir mensagens em INFO e os logs do handler passam a aparecer nos logs do container (stdout do Uvicorn/Docker).

---

## O que conferir após o deploy

Depois de fazer deploy da correção e enviar uma imagem pelo WhatsApp, você deve ver, na ordem:

1. `[WEBHOOK-ZAPI] ========== Received POST request ==========`
2. `[WEBHOOK-ZAPI] Raw body length: ...`
3. `[WEBHOOK-ZAPI] INBOUND raw: ...`
4. `[WEBHOOK-ZAPI] from_me=...`
5. (Após ~15 s) `[ZAPI][BATCH] Flush para ...`
6. `[WEBHOOK-ZAPI] media item 1: ...`
7. `[WEBHOOK-ZAPI] Processing media 1/N: ...`
8. `[WEBHOOK-ZAPI] Contexto para LLM: ...`
9. `[WEBHOOK-ZAPI] Processing LLM for thread ...`
10. `[WEBHOOK-ZAPI] LLM reply generated ...`
11. `[WEBHOOK-ZAPI] Sending reply to ...`

E continuar vendo o `[ZAPI][BOT]` do `print()` em `zapi.py`.

---

## Resumo em uma frase

O `POST /webhooks/zapi` está sendo atendido pelo handler correto em `main.py`; os logs não apareciam porque o logger da aplicação estava sujeito ao root em WARNING (Uvicorn não configura app loggers para INFO). Ajustar o level do root para INFO faz os logs do handler aparecerem sem alterar rota nem fluxo.
