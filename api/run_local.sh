#!/usr/bin/env bash
# Sobe a API SWAY localmente. Use: ./run_local.sh
# Requer: .venv ativado ou dependências instaladas; variáveis em .env ou ambiente.

cd "$(dirname "$0")"
if [ -f .env ]; then
  set -a
  source .env
  set +a
fi
export OPENAI_API_KEY="${OPENAI_API_KEY:-sk-dummy-local}"
export JWT_SECRET="${JWT_SECRET:-dev-secret}"
export DB_URL="${DB_URL:-sqlite:///./dev.db}"
exec python3 -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
