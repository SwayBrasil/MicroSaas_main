# api/tests/conftest.py
import sys
from pathlib import Path

# Garante que o pacote app está no path ao rodar pytest a partir de api/
api_root = Path(__file__).resolve().parent.parent
if str(api_root) not in sys.path:
    sys.path.insert(0, str(api_root))
