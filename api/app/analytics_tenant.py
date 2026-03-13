"""
Analytics por período do tenant (Fase 18). Queries agregadas, sem N+1.
"""
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.models import Thread, Message, Contact, AuditLog


def get_tenant_analytics(
    db: Session,
    tenant_id: int,
    start: datetime,
    end: datetime,
) -> Dict[str, Any]:
    """
    Retorna métricas agregadas do tenant no período [start, end].
    Usa COUNT e filtros por data; não carrega registros completos.
    """
    # Threads: total do tenant, criados no período
    threads_total = db.query(Thread).filter(Thread.tenant_id == tenant_id).count()
    threads_in_period = (
        db.query(Thread)
        .filter(Thread.tenant_id == tenant_id, Thread.created_at >= start, Thread.created_at <= end)
        .count()
    )

    # Messages: total e no período (via join Thread)
    messages_total = (
        db.query(Message)
        .join(Thread, Thread.id == Message.thread_id)
        .filter(Thread.tenant_id == tenant_id)
        .count()
    )
    messages_in_period = (
        db.query(Message)
        .join(Thread, Thread.id == Message.thread_id)
        .filter(
            Thread.tenant_id == tenant_id,
            Message.created_at >= start,
            Message.created_at <= end,
        )
        .count()
    )

    # Contacts: total e criados no período
    contacts_total = db.query(Contact).filter(Contact.tenant_id == tenant_id).count()
    contacts_in_period = (
        db.query(Contact)
        .filter(
            Contact.tenant_id == tenant_id,
            Contact.created_at >= start,
            Contact.created_at <= end,
        )
        .count()
    )

    # Activity: contagem de AuditLog no período
    activity_count = (
        db.query(AuditLog)
        .filter(
            AuditLog.tenant_id == tenant_id,
            AuditLog.created_at >= start,
            AuditLog.created_at <= end,
        )
        .count()
    )
    activity_items = (
        db.query(AuditLog)
        .filter(
            AuditLog.tenant_id == tenant_id,
            AuditLog.created_at >= start,
            AuditLog.created_at <= end,
        )
        .order_by(AuditLog.created_at.desc())
        .limit(50)
        .all()
    )
    activity = [
        {
            "id": a.id,
            "action": a.action or "",
            "resource_type": a.resource_type or "",
            "message": a.message,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in activity_items
    ]

    return {
        "threads": {"total": threads_total, "created_in_period": threads_in_period},
        "messages": {"total": messages_total, "in_period": messages_in_period},
        "contacts": {"total": contacts_total, "created_in_period": contacts_in_period},
        "activity": {"count": activity_count, "items": activity},
    }
