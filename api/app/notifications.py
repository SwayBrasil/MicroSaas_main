# app/notifications.py
"""
Notificações internas (Fase 9).
Política anti-spam: não criar duas iguais (tenant_id + title + level) no mesmo dia.
"""
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app.models import InternalNotification

logger = logging.getLogger(__name__)

VALID_LEVELS = frozenset({"info", "warning", "critical"})


def create_internal_notification(
    db: Session,
    tenant_id: Optional[int],
    level: str,
    title: str,
    message: str,
    dedupe_same_day: bool = True,
) -> Optional[InternalNotification]:
    """
    Cria uma notificação interna. Se dedupe_same_day=True (default),
    não cria outra com mesmo tenant_id + title + level no mesmo dia (UTC).
    Retorna o registro criado ou None se falhar ou for duplicata.
    """
    level = (level or "info").lower()
    if level not in VALID_LEVELS:
        level = "info"
    title = (title or "")[:255]
    message = message or ""

    if dedupe_same_day:
        start_of_day = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        q = db.query(InternalNotification).filter(
            InternalNotification.level == level,
            InternalNotification.title == title,
            InternalNotification.created_at >= start_of_day,
        )
        if tenant_id is not None:
            q = q.filter(InternalNotification.tenant_id == tenant_id)
        else:
            q = q.filter(InternalNotification.tenant_id.is_(None))
        if q.first():
            return None

    try:
        notif = InternalNotification(
            tenant_id=tenant_id,
            level=level,
            title=title,
            message=message,
            read=False,
        )
        db.add(notif)
        db.commit()
        db.refresh(notif)
        return notif
    except Exception as e:
        logger.warning("[NOTIF] Failed to create notification: %s", e)
        try:
            db.rollback()
        except Exception:
            pass
        return None
