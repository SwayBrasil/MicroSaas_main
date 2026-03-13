# app/routers/notifications.py
"""
Notificações internas (Fase 9). Respeita tenant do usuário autenticado.
"""
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import desc

from app.db import get_db
from app.models import InternalNotification, User
from app.auth import get_current_user
from app.schemas import InternalNotificationOut

router = APIRouter(prefix="/notifications", tags=["notifications"])

DEFAULT_LIMIT = 20


@router.get("/me", response_model=List[InternalNotificationOut])
def list_my_notifications(
    limit: int = DEFAULT_LIMIT,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Notificações do tenant do usuário. Ordenado por created_at DESC."""
    tenant_id = getattr(user, "tenant_id", None)
    q = db.query(InternalNotification).filter(InternalNotification.tenant_id == tenant_id)
    rows = q.order_by(desc(InternalNotification.created_at)).limit(min(limit, 100)).all()
    return [InternalNotificationOut.model_validate(r) for r in rows]


@router.patch("/{notification_id}/read")
def mark_notification_read(
    notification_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Marca notificação como lida. Apenas do próprio tenant."""
    tenant_id = getattr(user, "tenant_id", None)
    notif = db.query(InternalNotification).filter(InternalNotification.id == notification_id).first()
    if not notif:
        raise HTTPException(404, "Notification not found")
    if notif.tenant_id != tenant_id:
        raise HTTPException(403, "Forbidden")
    notif.read = True
    db.commit()
    return {"success": True, "id": notification_id}
