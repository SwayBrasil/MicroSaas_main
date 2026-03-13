# app/routers/admin_audit.py
"""
API administrativa de auditoria (Fase 9).
Acesso restrito a admin (INBOX_OWNER_EMAIL).
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import desc

from app.db import get_db
from app.models import AuditLog, Tenant, User
from app.auth import get_current_user, require_platform_admin
from app.schemas import AuditLogOut

router = APIRouter(prefix="/admin/audit", tags=["admin"])


@router.get("", response_model=List[AuditLogOut])
def list_audit(
    tenant_id: Optional[int] = Query(None),
    action: Optional[str] = Query(None),
    resource_type: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(require_platform_admin),
):
    """Lista eventos de auditoria. Ordenado por created_at DESC."""
    q = db.query(AuditLog)
    if tenant_id is not None:
        q = q.filter(AuditLog.tenant_id == tenant_id)
    if action:
        q = q.filter(AuditLog.action == action)
    if resource_type:
        q = q.filter(AuditLog.resource_type == resource_type)
    rows = q.order_by(desc(AuditLog.created_at)).limit(limit).all()
    return [AuditLogOut.model_validate(r) for r in rows]


@router.get("/tenants/{tenant_id}", response_model=List[AuditLogOut])
def list_tenant_audit(
    tenant_id: int,
    action: Optional[str] = Query(None),
    resource_type: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(require_platform_admin),
):
    """Auditoria apenas do tenant indicado."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        from fastapi import HTTPException
        raise HTTPException(404, "Tenant not found")
    q = db.query(AuditLog).filter(AuditLog.tenant_id == tenant_id)
    if action:
        q = q.filter(AuditLog.action == action)
    if resource_type:
        q = q.filter(AuditLog.resource_type == resource_type)
    rows = q.order_by(desc(AuditLog.created_at)).limit(limit).all()
    return [AuditLogOut.model_validate(r) for r in rows]
