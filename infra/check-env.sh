#!/bin/bash

echo "🔍 Verificando configuração..."
echo ""

# Verifica se .env existe
if [ ! -f .env ]; then
    echo "❌ Arquivo .env NÃO existe!"
    echo "📝 Criando arquivo .env a partir do template..."
    echo ""
    cat > .env << 'EOF'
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
# OpenAI (OBRIGATÓRIO)
# ============================================
OPENAI_API_KEY=sk-REPLACE_WITH_YOUR_KEY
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
EOF
    echo "✅ Arquivo .env criado!"
    echo "⚠️  IMPORTANTE: Edite o arquivo .env e configure:"
    echo "   - OPENAI_API_KEY (obrigatório)"
    echo "   - PUBLIC_BASE_URL (se usar webhooks externos)"
    echo ""
else
    echo "✅ Arquivo .env existe"
fi

# Verifica variáveis obrigatórias
echo "🔍 Verificando variáveis obrigatórias..."
echo ""

source .env 2>/dev/null || true

MISSING_VARS=()

if [ -z "$ZAPI_INSTANCE_ID" ]; then
    MISSING_VARS+=("ZAPI_INSTANCE_ID")
fi

if [ -z "$ZAPI_TOKEN" ]; then
    MISSING_VARS+=("ZAPI_TOKEN")
fi

if [ -z "$ZAPI_CLIENT_TOKEN" ]; then
    MISSING_VARS+=("ZAPI_CLIENT_TOKEN")
fi

if [ -z "$OPENAI_API_KEY" ] || [ "$OPENAI_API_KEY" = "sk-REPLACE_WITH_YOUR_KEY" ]; then
    MISSING_VARS+=("OPENAI_API_KEY")
fi

if [ ${#MISSING_VARS[@]} -gt 0 ]; then
    echo "❌ Variáveis faltando ou não configuradas:"
    for var in "${MISSING_VARS[@]}"; do
        echo "   - $var"
    done
    echo ""
    echo "📝 Edite o arquivo .env e configure essas variáveis"
    exit 1
else
    echo "✅ Todas as variáveis obrigatórias estão configuradas!"
fi

# Verifica Docker
echo ""
echo "🔍 Verificando Docker..."
if docker ps > /dev/null 2>&1; then
    echo "✅ Docker está rodando"
else
    echo "❌ Docker NÃO está rodando"
    echo "   → Abra o Docker Desktop e aguarde até ficar verde"
    exit 1
fi

echo ""
echo "✅ Tudo pronto! Você pode rodar: docker-compose up --build"
