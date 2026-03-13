# app/audit.py
"""
Helper central de auditoria (Fase 9).
Não quebra o fluxo principal em caso de falha no log.
"""
import logging
from typing import Any, Optional, Union

from sqlalchemy.orm import Session

from app.models import AuditLog

logger = logging.getLogger(__name__)


def log_audit_event(
    db: Session,
    action: str,
    resource_type: str,
    resource_id: Optional[Union[str, int]] = None,
    tenant_id: Optional[int] = None,
    user_id: Optional[int] = None,
    message: Optional[str] = None,
    payload: Optional[dict] = None,
) -> None:
    """
    Registra um evento de auditoria. Falhas no log não propagam.
    """
    try:
        rid = str(resource_id) if resource_id is not None else None
        entry = AuditLog(
            tenant_id=tenant_id,
            user_id=user_id,
            action=(action or "")[:64],
            resource_type=(resource_type or "")[:64],
            resource_id=rid[:128] if rid else None,
            message=message,
            payload=payload,
        )
        db.add(entry)
        db.commit()
    except Exception as e:
        logger.warning("[AUDIT] Failed to log event action=%s: %s", action, e)
        try:
            db.rollback()
        except Exception:
            pass
