# API SWAY

## Versão do Python

Use **Python 3.12 ou 3.13**. Python 3.14 não é suportado pelas dependências atuais (`psycopg2-binary`, `pydantic-core`).

No macOS, se o `python3` padrão for 3.14:

```bash
brew install python@3.12
```

## Ambiente e testes

```bash
cd api
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pytest tests/ -v --tb=short
```

Se você já tiver Python 3.12 ou 3.13 como `python3`, basta:

```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt && pytest tests/ -v
```

## Rodar a API localmente

Variáveis mínimas (ou use `api/.env`; veja `.env.example`):

- `OPENAI_API_KEY` (obrigatório para o app subir; pode ser `sk-dummy-local` para dev sem chat)
- `JWT_SECRET` (ex.: `dev-secret`)
- `DB_URL` (opcional; default: `sqlite:///./dev.db`)

```bash
cd api
source .venv/bin/activate
export OPENAI_API_KEY=sk-dummy-local JWT_SECRET=dev-secret
python3 -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Ou: `./run_local.sh` (carrega `api/.env` se existir).

**Login local:** após o primeiro startup, o seed cria o usuário **admin@local.dev** com senha **Admin** (role platform_admin). Use esse e-mail no login (o schema exige e-mail válido).

Guia completo: [Rodar SWAY localmente](../docs/RODAR_SWAY_LOCAL.md).
