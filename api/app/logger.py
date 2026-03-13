# app/logger.py — Logs estruturados para produção
"""
Formato: timestamp level service [tenant_id=N] [user_id=N] message
Exemplo: 2026-03-14T10:22:31Z INFO api tenant_id=2 user_id=5 Agent created
"""
import logging
from datetime import datetime, timezone
from typing import Optional

SERVICE_NAME = "api"


def _ts() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parts(level: str, message: str, tenant_id: Optional[int] = None, user_id: Optional[int] = None) -> str:
    extra = []
    if tenant_id is not None:
        extra.append(f"tenant_id={tenant_id}")
    if user_id is not None:
        extra.append(f"user_id={user_id}")
    base = f"{_ts()} {level} {SERVICE_NAME}"
    if extra:
        base += " " + " ".join(extra)
    return f"{base} {message}"


def log_info(message: str, tenant_id: Optional[int] = None, user_id: Optional[int] = None) -> None:
    logging.getLogger("uvicorn.error").info(_parts("INFO", message, tenant_id, user_id))


def log_warning(message: str, tenant_id: Optional[int] = None, user_id: Optional[int] = None) -> None:
    logging.getLogger("uvicorn.error").warning(_parts("WARNING", message, tenant_id, user_id))


def log_error(message: str, tenant_id: Optional[int] = None, user_id: Optional[int] = None) -> None:
    logging.getLogger("uvicorn.error").error(_parts("ERROR", message, tenant_id, user_id))


def log_request(
    request_id: str,
    route: str,
    status_code: int,
    duration_ms: float,
    tenant_id: Optional[int] = None,
    user_id: Optional[int] = None,
) -> None:
    """Log estruturado de request para observabilidade (request_id, route, status, duration)."""
    parts = [f"request_id={request_id}", f"route={route}", f"status_code={status_code}", f"duration_ms={round(duration_ms, 2)}"]
    if tenant_id is not None:
        parts.append(f"tenant_id={tenant_id}")
    if user_id is not None:
        parts.append(f"user_id={user_id}")
    msg = " ".join(parts)
    logging.getLogger("uvicorn.error").info(_ts() + " REQUEST " + SERVICE_NAME + " " + msg)
