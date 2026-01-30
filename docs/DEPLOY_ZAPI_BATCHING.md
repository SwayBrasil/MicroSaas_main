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
2. Enviar **uma imagem** pelo WhatsApp para o número conectado à Z-API.
3. Verificar nos logs (`docker compose logs -f thatamimos-api`) que aparecem, na ordem:
   - `[WEBHOOK-ZAPI] INBOUND raw: ...`
   - `[WEBHOOK-ZAPI] from_me=False` (se for mensagem do usuário; se for do bot, `from_me=True` e "Ignoring fromMe event")
   - `[WEBHOOK-ZAPI] medias parsed: [...]`
   - Após ~15 s: `[ZAPI][BATCH] Flush para +55...`
   - `[WEBHOOK-ZAPI] media item 1: url=... type=image ...`
   - `[WEBHOOK-ZAPI] Processing media 1/1: image`
   - `[WEBHOOK-ZAPI] Contexto para LLM: ... chars, 1 mídia(s)`
   - `[WEBHOOK-ZAPI] Processing LLM for thread ...`
   - `[WEBHOOK-ZAPI] LLM reply generated ...`
   - `[WEBHOOK-ZAPI] Sending reply to ...` (ou fallback)

---

## Variáveis de ambiente (opcional)

No `.env` do servidor (ou infra):

- `ZAPI_BATCH_WINDOW_SECONDS=15` — janela de agrupamento (segundos).
- `ZAPI_DEDUP_TTL_SECONDS=600` — tempo para considerar evento duplicado (segundos).
- `ZAPI_CATALOG_TTL_SECONDS=600` — tempo para não reenviar o mesmo catálogo (segundos).

---

## Resumo

| Problema | Causa provável | Solução |
|----------|----------------|---------|
| Várias "Recebi sua mídia" e várias respostas | Servidor sem código de batching ou com vários workers | Deploy do código + reiniciar API com 1 worker |
| Logs não mostram "Evento enfileirado" / "Flush" | Código antigo ainda em execução | `git pull` e restart da API |
