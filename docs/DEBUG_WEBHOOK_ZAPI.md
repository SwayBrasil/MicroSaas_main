# 🔍 Debug Webhook Z-API - Não está respondendo

## ✅ Checklist Rápido

### 1. Verificar se o container está rodando
```bash
cd /Users/macos/MicroSaas-thatamimos/infra
docker-compose ps
```

### 2. Reiniciar o container para aplicar mudanças
```bash
cd /Users/macos/MicroSaas-thatamimos/infra
docker-compose restart api
```

### 3. Verificar se o webhook está acessível
Acesse no navegador:
```
http://localhost:8000/debug/zapi-webhook-test
```

Isso mostra:
- Se o provider Z-API está configurado
- A URL do webhook que deve ser configurada no painel Z-API

### 4. Verificar logs em tempo real
```bash
cd /Users/macos/MicroSaas-thatamimos/infra
docker-compose logs -f api
```

Ou apenas logs do webhook:
```bash
docker-compose logs -f api 2>&1 | grep -i "WEBHOOK-ZAPI"
```

### 5. Testar envio de mensagem
1. Envie uma mensagem no WhatsApp para o número conectado à Z-API
2. Observe os logs - deve aparecer `[WEBHOOK-ZAPI] ========== Received POST request ==========`
3. Se não aparecer nada, o webhook não está configurado no painel Z-API

## 🔧 Problemas Comuns

### ❌ Webhook não recebe requisições
**Sintoma:** Nenhum log `[WEBHOOK-ZAPI]` aparece quando você envia mensagem

**Solução:**
1. Acesse o painel da Z-API
2. Vá em "Webhooks" ou "Configurações"
3. Configure o webhook para: `http://seu-dominio/webhooks/zapi`
   - Se estiver local: use ngrok: `https://seu-ngrok.ngrok-free.app/webhooks/zapi`
   - Se estiver em produção: `https://seu-dominio.com/webhooks/zapi`

### ❌ Erro "No phone number"
**Sintoma:** Log mostra `[WEBHOOK-ZAPI] ❌ No phone number found in payload`

**Solução:**
- O formato do payload da Z-API pode ser diferente
- Verifique os logs completos para ver o payload recebido
- O código agora suporta múltiplos formatos, mas pode precisar de ajuste

### ❌ Erro ao processar mensagem
**Sintoma:** Log mostra erro durante `_process_incoming_whatsapp_message`

**Solução:**
- Verifique se as colunas de mídia existem no banco:
  ```bash
  curl http://localhost:8000/debug/fix-messages-media
  ```
- Verifique se o OPENAI_API_KEY está configurado no `.env`

## 📋 Formato Esperado do Payload Z-API

O webhook espera receber JSON com uma das seguintes estruturas:

### Formato 1 (Recomendado):
```json
{
  "phone": "5544999999999",
  "text": {
    "message": "Olá, como vai?"
  },
  "senderName": "João Silva",
  "fromMe": false
}
```

### Formato 2 (Alternativo):
```json
{
  "phoneNumber": "5544999999999",
  "body": "Olá, como vai?",
  "pushName": "João Silva",
  "fromMe": false
}
```

### Formato 3 (Com key):
```json
{
  "key": {
    "remoteJid": "5544999999999@s.whatsapp.net"
  },
  "message": {
    "text": {
      "message": "Olá, como vai?"
    }
  },
  "pushName": "João Silva",
  "fromMe": false
}
```

## 🧪 Teste Manual do Webhook

Você pode testar manualmente com curl:

```bash
curl -X POST http://localhost:8000/webhooks/zapi \
  -H "Content-Type: application/json" \
  -d '{
    "phone": "5544999999999",
    "text": {"message": "Teste"},
    "senderName": "Teste",
    "fromMe": false
  }'
```

Se funcionar, você verá os logs no container.

## 📞 Próximos Passos

1. **Reinicie o container** para aplicar as mudanças
2. **Verifique o endpoint de teste** (`/debug/zapi-webhook-test`)
3. **Configure o webhook no painel Z-API** com a URL mostrada
4. **Envie uma mensagem de teste** e observe os logs
5. **Compartilhe os logs** se ainda não funcionar
