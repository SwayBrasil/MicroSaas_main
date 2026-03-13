# api/tests/conftest.py
import os
import sys
from pathlib import Path

# Garante que o pacote app está no path ao rodar pytest a partir de api/
api_root = Path(__file__).resolve().parent.parent
if str(api_root) not in sys.path:
    sys.path.insert(0, str(api_root))

# Evita OpenAIError ao importar app.main/llm_service nos testes (client instanciado no load)
os.environ.setdefault("OPENAI_API_KEY", "sk-test-dummy-for-pytest")

# Garante que todos os modelos (Agent, Task, etc.) estejam registrados em Base.metadata
# para que create_all(engine) crie todas as tabelas nos testes que usam in-memory SQLite.
import app.models  # noqa: F401
