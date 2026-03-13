"""
Endpoints públicos de convite (Fase 13): validar token e aceitar convite.
"""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Tenant, User, TenantUserInvite
from app.schemas import InviteValidateOut, InviteAcceptBody
from app.auth import hash_password, create_token
from app.plans import check_tenant_limit_internal_users
from app.audit import log_audit_event

router = APIRouter(tags=["auth-invite"])


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Comparação segura: datetime naive do DB (ex.: SQLite) é tratado como UTC."""
    if not dt:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _get_valid_invite(db: Session, token: str) -> TenantUserInvite | None:
    """Retorna o convite se token existir, não aceito, não cancelado e não expirado."""
    invite = db.query(TenantUserInvite).filter(TenantUserInvite.token == token).first()
    if not invite:
        return None
    if invite.accepted_at is not None:
        return None
    if getattr(invite, "cancelled_at", None) is not None:
        return None
    now = datetime.now(timezone.utc)
    exp_utc = _as_utc(invite.expires_at)
    if not exp_utc or exp_utc <= now:
        return None
    return invite


@router.get("/auth/invite/{token}", response_model=InviteValidateOut)
def validate_invite(token: str, db: Session = Depends(get_db)):
    """Valida token de convite. Público. Retorna tenant_name, email, role, expires_at, valid."""
    invite = db.query(TenantUserInvite).filter(TenantUserInvite.token == token).first()
    now = datetime.now(timezone.utc)
    cancelled = getattr(invite, "cancelled_at", None) if invite else None
    exp_utc = _as_utc(invite.expires_at) if invite and invite.expires_at else None
    valid = (
        invite is not None
        and invite.accepted_at is None
        and cancelled is None
        and exp_utc is not None
        and exp_utc > now
    )
    tenant_name = ""
    email = (invite.email or "") if invite else ""
    role = (invite.role or "member") if invite else "member"
    expires_at = invite.expires_at.isoformat() if invite and invite.expires_at else ""
    if invite and invite.tenant_id:
        tenant = db.get(Tenant, invite.tenant_id)
        if tenant:
            tenant_name = tenant.name or ""
    return InviteValidateOut(
        tenant_name=tenant_name,
        email=email,
        role=role,
        expires_at=expires_at,
        valid=valid,
    )


@router.post("/auth/invite/{token}/accept")
def accept_invite(token: str, payload: InviteAcceptBody, db: Session = Depends(get_db)):
    """Aceita convite: cria usuário, define senha, marca convite como aceito. Retorna token JWT."""
    invite = _get_valid_invite(db, token)
    if not invite:
        raise HTTPException(400, "Invalid, expired or already used invite")
    if not (payload.password or "").strip():
        raise HTTPException(400, "Password is required")
    check_tenant_limit_internal_users(db, invite.tenant_id)
    email = invite.email.strip().lower()
    existing = db.query(User).filter(User.email == email).first()
    if existing:
        raise HTTPException(400, "Email already registered")
    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        tenant_id=invite.tenant_id,
        role=invite.role,
        is_active=True,
    )
    db.add(user)
    invite.accepted_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)
    from app.logger import log_info
    log_info("Invite accepted", tenant_id=invite.tenant_id, user_id=user.id)
    log_audit_event(
        db,
        action="tenant_user_invite_accepted",
        resource_type="user",
        resource_id=user.id,
        tenant_id=invite.tenant_id,
        user_id=None,
        message=f"Convite aceito: {email} criado no tenant",
        payload={"email": email, "role": invite.role, "tenant_id": invite.tenant_id, "invite_id": invite.id},
    )
    jwt_token = create_token(user.id, user.tenant_id)
    return {"token": jwt_token, "user_id": user.id, "tenant_id": user.tenant_id}
