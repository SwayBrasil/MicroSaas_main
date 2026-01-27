# ✅ Verificar Configuração do Ngrok

## Porta Correta
A API está rodando na porta **8000** (conforme `docker-compose.yml`).

## Como Verificar

### 1. Verificar qual porta o ngrok está usando

No terminal onde o ngrok está rodando, você deve ter iniciado com:
```bash
ngrok http 8000
```

Se você iniciou com outra porta (ex: `ngrok http 3000`), está errado!

### 2. Verificar no Dashboard do Ngrok

Acesse: **http://127.0.0.1:4040**

Lá você verá:
- **Forwarding**: `https://terrier-eternal-distinctly.ngrok-free.app -> http://localhost:8000`

Se mostrar `-> http://localhost:3000` ou outra porta, está errado!

### 3. Testar se a API está acessível via ngrok

```bash
curl https://terrier-eternal-distinctly.ngrok-free.app/health
```

Deve retornar:
```json
{"status":"ok"}
```

### 4. Testar o endpoint de debug do webhook

```bash
curl https://terrier-eternal-distinctly.ngrok-free.app/debug/zapi-webhook-test
```

Deve retornar informações sobre a configuração do Z-API.

## ⚠️ Se a Porta Estiver Errada

1. **Pare o ngrok** (Ctrl+C no terminal onde está rodando)

2. **Inicie novamente com a porta correta:**
   ```bash
   ngrok http 8000
   ```

3. **Copie a nova URL** (se mudar) e atualize:
   - No arquivo `.env`: `PUBLIC_BASE_URL=https://nova-url.ngrok-free.app`
   - No painel da Z-API: configure o webhook para `https://nova-url.ngrok-free.app/webhooks/zapi`

## 🔗 URL do Webhook para Z-API

Com base na sua URL atual do ngrok, configure no painel da Z-API:

```
POST https://terrier-eternal-distinctly.ngrok-free.app/webhooks/zapi
```

## ✅ Checklist

- [ ] Ngrok rodando com `ngrok http 8000`
- [ ] Dashboard do ngrok mostra `-> http://localhost:8000`
- [ ] `curl https://terrier-eternal-distinctly.ngrok-free.app/health` retorna `{"status":"ok"}`
- [ ] Webhook configurado no painel Z-API: `https://terrier-eternal-distinctly.ngrok-free.app/webhooks/zapi`
- [ ] `PUBLIC_BASE_URL` no `.env` está com a URL do ngrok
