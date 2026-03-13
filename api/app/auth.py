import os
import jwt
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, HTTPException, Path
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session
from .db import get_db
from .models import User, Tenant
from .plans import get_effective_tenant_features
from passlib.hash import pbkdf2_sha256

# Fase 10: roles
VALID_ROLES = frozenset(("platform_admin", "tenant_admin", "member"))


def get_user_role(user: User) -> str:
    """Retorna o role efetivo do usuário. Fallback: member. INBOX_OWNER_EMAIL => platform_admin (compat)."""
    r = getattr(user, "role", None) or ""
    if r in VALID_ROLES:
        return r
    owner_email = os.getenv("INBOX_OWNER_EMAIL", "Admin")
    if getattr(user, "email", None) == owner_email:
        return "platform_admin"
    return "member"


def count_platform_admins(db: Session) -> int:
    """Conta usuários com role efetivo platform_admin (inclui fallback INBOX_OWNER_EMAIL). Fase 11."""
    n = 0
    for u in db.query(User).all():
        if get_user_role(u) == "platform_admin":
            n += 1
    return n


JWT_SECRET = os.getenv("JWT_SECRET", "trocar")
JWT_EXPIRES_MINUTES = int(os.getenv("JWT_EXPIRES_MINUTES", "1440"))

def hash_password(p: str) -> str:
    return pbkdf2_sha256.hash(p)

def verify_password(p: str, hashed: str) -> bool:
    try:
        return pbkdf2_sha256.verify(p, hashed)
    except Exception:
        return False

def create_token(user_id: int, tenant_id: Optional[int] = None) -> str:
    """JWT com sub, exp, iat (obrigatório para revogação Fase 14)."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "exp": now + timedelta(minutes=JWT_EXPIRES_MINUTES),
        "iat": now,
    }
    if tenant_id is not None:
        payload["tenant_id"] = tenant_id
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")

auth_scheme = HTTPBearer()

def decode_token(token: str) -> dict:
    """Decode JWT token - can be imported by main.py"""
    return jwt.decode(token, JWT_SECRET, algorithms=["HS256"])

def _ensure_utc(dt: datetime) -> datetime:
    """Garante datetime com timezone UTC para comparação."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def invalidate_user_sessions(db: Session, user: User) -> None:
    """Invalida todas as sessões do usuário (Fase 14). Tokens emitidos antes de now são rejeitados. Não faz commit."""
    now = datetime.now(timezone.utc)
    user.session_invalid_before = now


def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(auth_scheme),
    db: Session = Depends(get_db),
) -> User:
    token = creds.credentials
    try:
        data = decode_token(token)
        uid = data.get("sub")
    except Exception:
        raise HTTPException(401, "Invalid token")

    user = db.get(User, uid)
    if not user:
        raise HTTPException(401, "User not found")

    if getattr(user, "is_active", True) is False:
        raise HTTPException(403, "User account is disabled")

    invalid_before = getattr(user, "session_invalid_before", None)
    if invalid_before is not None:
        iat = data.get("iat")
        if iat is None:
            raise HTTPException(401, "Session expired, please sign in again")
        try:
            iat_dt = datetime.fromtimestamp(iat, tz=timezone.utc) if isinstance(iat, (int, float)) else None
        except (TypeError, ValueError, OSError):
            iat_dt = None
        if iat_dt is None:
            raise HTTPException(401, "Session expired, please sign in again")
        invalid_before_utc = _ensure_utc(invalid_before)
        if iat_dt < invalid_before_utc:
            raise HTTPException(401, "Session expired, please sign in again")

    return user


def require_platform_admin(user: User = Depends(get_current_user)) -> User:
    """Apenas platform_admin. 403 caso contrário. Compatível com INBOX_OWNER_EMAIL antes da migração."""
    if get_user_role(user) != "platform_admin":
        raise HTTPException(403, "Forbidden: platform admin required")
    return user


def require_tenant_admin(user: User = Depends(get_current_user)) -> User:
    """platform_admin ou tenant_admin. 403 para member."""
    role = get_user_role(user)
    if role not in ("platform_admin", "tenant_admin"):
        raise HTTPException(403, "Forbidden: tenant admin or platform admin required")
    return user


def require_can_manage_tenant(
    user: User = Depends(get_current_user),
    tenant_id: int = Path(..., description="Tenant ID from path"),
) -> User:
    """platform_admin pode qualquer tenant; tenant_admin apenas o próprio. 403 caso contrário."""
    role = get_user_role(user)
    if role == "platform_admin":
        return user
    if role == "tenant_admin" and getattr(user, "tenant_id", None) == tenant_id:
        return user
    raise HTTPException(403, "Forbidden: you cannot manage this tenant")


def get_current_tenant(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Optional[Tenant]:
    """Retorna o tenant do usuário logado, ou None se o usuário não tiver tenant_id."""
    if user.tenant_id is None:
        return None
    tenant = db.get(Tenant, user.tenant_id)
    return tenant


def require_feature(feature_key: str):
    """
    Dependency que exige que a feature efetiva esteja habilitada (plano + override manual).
    Resolução: default -> plan -> tenant_features. Retorna 403 com feature_not_enabled se desabilitada.
    """
    def _dependency(
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ):
        tenant_id = getattr(user, "tenant_id", None)
        effective = get_effective_tenant_features(db, tenant_id)
        if effective.get(feature_key, True):
            return True
        raise HTTPException(
            status_code=403,
            detail={"error": "feature_not_enabled", "feature": feature_key},
        )
    return _dependency


def check_feature(user: User, db: Session, feature_key: str) -> None:
    """
    Verifica se a feature efetiva está habilitada (plano + override). Levanta 403 com feature_not_enabled se desabilitada.
    """
    tenant_id = getattr(user, "tenant_id", None)
    effective = get_effective_tenant_features(db, tenant_id)
    if not effective.get(feature_key, True):
        raise HTTPException(
            status_code=403,
            detail={"error": "feature_not_enabled", "feature": feature_key},
        )
