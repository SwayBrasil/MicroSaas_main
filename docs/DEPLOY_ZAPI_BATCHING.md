# Deploy do Batching Z-API (responder bloco inteiro)

## O que o batching faz

- **Antes (sem batching):** cada imagem/áudio/mensagem dispara o webhook → a IA responde **uma vez por mídia** → o cliente recebe várias "Recebi sua mídia" e várias respostas.
- **Depois (com batching):** o webhook só **enfileira** o evento e retorna 200. Após **15 segundos sem nova mensagem** do mesmo número, o sistema processa **tudo junto** (todos os textos + todas as mídias) e envia **uma** "Recebi sua mídia" e **uma** resposta da IA.

Ou seja: várias coisas juntas = **um bloco**, **uma resposta**.

---

## Checklist de deploy (servidor Ubuntu)

1. **Garantir que o código com batching está no servidor**
   ```bash
   cd ~/MicroSaas-thatamimos   # ou o caminho do projeto no servidor
   git fetch origin
   git log origin/main -1 --oneline
   ```
   O último commit deve incluir o batching (ex.: "feat(zapi): batch messages with 15s debounce" ou commits que adicionam `api/app/services/zapi_batcher.py` e o webhook que usa `batcher.add_event`).

2. **Atualizar o código**
   ```bash
   git pull origin main
   ```

3. **Reiniciar a API**
   - Se usar systemd: `sudo systemctl restart <nome-do-serviço-api>`
   - Se usar Docker: `docker-compose restart api` (ou o nome do serviço)
   - Se rodar uvicorn direto: matar o processo e subir de novo.

4. **Usar 1 worker (importante)**
   O batching usa memória por processo. Se houver **vários workers** (ex.: `uvicorn ... --workers 4`), cada um tem seu próprio buffer e o mesmo cliente pode cair em workers diferentes → várias respostas.
   - **Recomendado:** rodar com **1 worker** (ex.: `uvicorn app.main:app --host 0.0.0.0 --port 8000` sem `--workers`).
   - Se precisar de mais de 1 worker no futuro, será necessário buffer compartilhado (ex.: Redis).

5. **Conferir nos logs**
   Após o deploy, quando alguém mandar várias mídias:
   - Você deve ver: `[WEBHOOK-ZAPI] Evento enfileirado para +55... (batch 15s)` (várias vezes, uma por evento).
   - Depois de ~15 s: `[ZAPI][BATCH] Flush para +55...: N texto(s), M mídia(s) — respondendo UMA vez`.
   - Se aparecer direto "Processing message..." sem "Evento enfileirado", o servidor ainda está com o código antigo.

---

## Teste após correção (IA não respondia a imagem)

1. Rebuild e subir a API:
   ```bash
   cd ~/microsaas-infra
   docker compose build --no-cache thatamimos-api
   docker compose up -d thatamimos-api
   ```
   Ou, se o serviço se chama `api`:
   ```bash
   docker compose build --no-cache api
   docker compose up -d api
   ```

2. Enviar **uma imagem** pelo WhatsApp para o número conectado à Z-API.

3. Logs filtrados (provar o caminho completo):
   ```bash
   docker compose logs -f --tail=200 thatamimos-api | egrep -i "ZAPI\]\[BATCH\]|PROC\]|Contexto para LLM|Media start|timeout|fallback|Sending reply"
   ```
   Ou com nome do serviço `api`:
   ```bash
   docker compose logs -f --tail=200 api | egrep -i "ZAPI\]\[BATCH\]|PROC\]|Contexto para LLM|Media start|timeout|fallback|Sending reply"
   ```

4. Verificar nos logs que aparecem, na ordem (mídia-only não pode mais encerrar em 6ms sem processar):
   - `[WEBHOOK-ZAPI] INBOUND raw: ...`
   - `[WEBHOOK-ZAPI] from_me=False` (mensagem do usuário; se do bot: `from_me=True` e "Ignoring fromMe event")
   - `[WEBHOOK-ZAPI] medias parsed: [...]`
   - Após ~15 s: `[ZAPI][BATCH] Flush para +55...`
   - `[ZAPI][BATCH] Callback start: to=... text_len=0 medias=1` (mídia-only)
   - **`[PROC] Enter _process_incoming_whatsapp_message: to=... text_len=0 medias=1`** — prova que o processamento foi chamado
   - `[WEBHOOK-ZAPI] Media start 1/1 type=image ...`
   - `[WEBHOOK-ZAPI] Media done 1/1 success=... elapsed_ms=...` (ou `Media timeout` se URL travar)
   - `[WEBHOOK-ZAPI] Contexto para LLM: ... chars, 1 mídia(s)`
   - `[LLM] start thread=... model=... text_len=... medias=...`
   - `[WEBHOOK-ZAPI] Processing LLM for thread ...`
   - (httpx POST chat/completions 200 OK)
   - `[LLM] done thread=... reply_len=...`
   - `[WEBHOOK-ZAPI] LLM reply generated ...` (ou `Reply vazio — enviando fallback`)
   - `[SEND] start to=... reply_len=...`
   - `[WEBHOOK-ZAPI] Sending reply to ...`
   - `[ZAPI][BOT] → ...` (print do provider)
   - `[SEND] done to=...`
   - `[ZAPI][BATCH] Callback processed ok`
   - `[ZAPI][BATCH] Callback end: to=... elapsed_ms=...`

   **Critério de sucesso:** (1) Nunca deve acontecer `Callback end elapsed_ms<50` com `medias>0` sem aparecer `[PROC] Enter...`. (2) Nunca deve acontecer `Callback end` antes de `[LLM] done` e `[SEND] done` — se acontecer, o fluxo pós-LLM está retornando antes do envio (takeover, return precoce ou await faltando).

---

## Variáveis de ambiente (opcional)

No `.env` do servidor (ou infra):

- `ZAPI_BATCH_WINDOW_SECONDS=15` — janela de agrupamento (segundos).
- `ZAPI_DEDUP_TTL_SECONDS=600` — tempo para considerar evento duplicado (segundos).
- `ZAPI_CATALOG_TTL_SECONDS=600` — tempo para não reenviar o mesmo catálogo (segundos).

---

## Timeouts e fallback (correção "IA não responde após imagem")

- **Bloco inteiro:** 45 s. Se o processamento (mídia + LLM) passar de 45 s, o callback envia fallback e encerra.
- **Por mídia:** 25 s. Se download/análise de uma mídia travar, essa mídia entra no contexto como "timeout ao processar" e o fluxo segue.
- **Reply vazio:** Se a LLM retornar vazio, é enviado fallback ("Analisei suas imagens...") com log `[WEBHOOK-ZAPI] Reply vazio — enviando fallback`.
- **Exceção:** Qualquer exceção no callback resulta em envio de fallback com log "Sending fallback (exception)".

## Rollback rápido

Se precisar voltar à versão anterior:
```bash
git log -1 --oneline   # anotar o commit atual
git checkout <commit-anterior>
docker compose build --no-cache thatamimos-api && docker compose up -d thatamimos-api
```

## Resumo

| Problema | Causa provável | Solução |
|----------|----------------|---------|
| Várias "Recebi sua mídia" e várias respostas | Servidor sem código de batching ou com vários workers | Deploy do código + reiniciar API com 1 worker |
| Logs não mostram "Evento enfileirado" / "Flush" | Código antigo ainda em execução | `git pull` e restart da API |
| Flush acontece mas não aparece Contexto/LLM/Sending reply | Download ou análise de mídia travando sem timeout | Timeout 25s por mídia + 45s no bloco + fallback (já aplicado) |
| from_me aparece None quando é false | Uso de `payload.get("fromMe") or ...` (falsy) | Parse por chave `"fromMe" in payload` (já aplicado) |
| Callback end em 6ms com medias=1 (mídia-only não responde) | Return precoce quando text_len=0 (callback ou fluxo pulando processamento) | Early-return só se `not has_text and not has_media`; log `[PROC] Enter` para provar entrada no processamento |
| OpenAI 200 OK mas não aparece Sending reply / [ZAPI][BOT] | Callback end antes do httpx = fire-and-forget ou return antes do envio | Logs `[LLM] start/done` e `[SEND] start/done`; `await run_llm` + `await to_thread(whatsapp_send_text)`; timeout 30s LLM + 15s send; nunca `Callback end` antes de `[SEND] done` |
