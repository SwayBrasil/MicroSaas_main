# 🚀 Guia de Setup - Z-API

## ⚠️ Problemas Identificados

1. **Docker não está rodando** - Inicie o Docker Desktop
2. **Variáveis de ambiente não configuradas** - Arquivo `.env` precisa ser criado/configurado

---

## 📋 Passo a Passo

### 1. Iniciar Docker Desktop

- Abra o **Docker Desktop** no Mac
- Aguarde até o ícone na barra de menu ficar **verde** (Docker rodando)

### 2. Criar/Configurar arquivo `.env`

No diretório `/Users/macos/MicroSaas-thatamimos/infra/`, crie ou edite o arquivo `.env`:

```bash
cd /Users/macos/MicroSaas-thatamimos/infra
nano .env  # ou use seu editor preferido
```

Cole o seguinte conteúdo (substitua os valores):

```env
# ============================================
# Configuração WhatsApp Provider
# ============================================
WHATSAPP_PROVIDER=zapi

# ============================================
# Z-API (Provider Padrão)
# ============================================
ZAPI_INSTANCE_ID=3ED6101B426EA36E4CE0F6E58E7954B7
ZAPI_TOKEN=830736EF07D46C95A11A1CC9
ZAPI_CLIENT_TOKEN=F02dba2a2c83a45c9a15dfeb7d825ca0bS

# ============================================
# Configurações Gerais
# ============================================
APP_NAME=SWAY
PUBLIC_BASE_URL=http://localhost:8000
VITE_API_BASE_URL=http://localhost:8000

# ============================================
# OpenAI (OBRIGATÓRIO - SUBSTITUA!)
# ============================================
OPENAI_API_KEY=sk-SUA_CHAVE_AQUI
OPENAI_MODEL=gpt-4o-mini
AGENT_INSTRUCTIONS_FILE=/app/app/agent_instructions.txt

# ============================================
# Autenticação
# ============================================
JWT_SECRET=um_segredo_longo_e_aleatorio_aqui_mude_em_producao

# ============================================
# Inbox Owner
# ============================================
INBOX_OWNER_EMAIL=Admin

# ============================================
# CORS
# ============================================
CORS_ALLOW_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
```

**⚠️ IMPORTANTE:** Substitua `sk-SUA_CHAVE_AQUI` pela sua chave real da OpenAI!

### 3. Verificar configuração (opcional)

Execute o script de verificação:

```bash
cd /Users/macos/MicroSaas-thatamimos/infra
./check-env.sh
```

### 4. Subir os serviços

```bash
cd /Users/macos/MicroSaas-thatamimos/infra
docker-compose up --build
```

Isso vai:
- ✅ Construir as imagens
- ✅ Subir PostgreSQL (porta 5432)
- ✅ Subir API FastAPI (porta 8000)
- ✅ Subir Frontend React (porta 3000)

### 5. Acessar a aplicação

Após os serviços subirem:

- **Frontend:** http://localhost:3000
- **API Docs:** http://localhost:8000/docs
- **Health Check:** http://localhost:8000/health

### 6. Ver logs

```bash
# Todos os serviços
docker-compose logs -f

# Apenas API
docker-compose logs -f api

# Apenas Frontend
docker-compose logs -f frontend
```

### 7. Parar os serviços

```bash
docker-compose down
```

---

## 🔧 Troubleshooting

### Erro: "Cannot connect to the Docker daemon"
**Solução:** Inicie o Docker Desktop

### Erro: "Variable is not set"
**Solução:** Verifique se o arquivo `.env` existe e tem todas as variáveis

### Erro: "unable to get image"
**Solução:** Docker não está rodando ou há problema de conexão

### API não inicia
**Solução:** Verifique se `OPENAI_API_KEY` está configurada corretamente no `.env`

---

## ✅ Checklist

Antes de rodar, verifique:

- [ ] Docker Desktop está rodando (ícone verde)
- [ ] Arquivo `.env` existe em `infra/.env`
- [ ] `ZAPI_INSTANCE_ID` configurado
- [ ] `ZAPI_TOKEN` configurado
- [ ] `ZAPI_CLIENT_TOKEN` configurado
- [ ] `OPENAI_API_KEY` configurado (obrigatório!)
- [ ] `WHATSAPP_PROVIDER=zapi` configurado

---

## 📞 Próximos Passos

Após subir os serviços:

1. **Testar API:** Acesse http://localhost:8000/docs
2. **Testar Frontend:** Acesse http://localhost:3000
3. **Login padrão:** `Admin` / `Admin` (ou conforme configurado)
4. **Configurar Webhook Z-API:** Apontar para `POST http://seu-dominio/webhooks/zapi`
