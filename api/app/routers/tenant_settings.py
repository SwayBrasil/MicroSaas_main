"""
Configuração self-service do tenant (Fase 17): branding, SMTP, preferências, agente.
Uso do tenant (agents/users vs limites) para UI e alertas. Só tenant_admin (ou platform_admin) pode alterar. Sempre usa user.tenant_id.
"""
import logging
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel

from app.db import get_db
from app.models import Tenant, TenantSettings, User
from app.auth import get_current_user, require_tenant_admin
from app.plans import get_tenant_usage, get_effective_tenant_limits
from app.schemas import TenantSettingsOut, TenantSettingsUpdate

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/tenant", tags=["tenant-settings"])


class TenantUsageOut(BaseModel):
    """Resposta GET /tenant/usage: uso atual vs limites do plano (agents e usuários)."""
    agents_used: int
    agents_limit: int
    users_used: int
    users_limit: int


def _get_or_create_settings(db: Session, tenant_id: int) -> TenantSettings:
    row = db.query(TenantSettings).filter(TenantSettings.tenant_id == tenant_id).first()
    if row:
        return row
    row = TenantSettings(tenant_id=tenant_id)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _settings_to_out(s: TenantSettings) -> Dict[str, Any]:
    """Serializa TenantSettings para resposta, sem smtp_password."""
    return {
        "id": s.id,
        "tenant_id": s.tenant_id,
        "created_at": s.created_at,
        "updated_at": s.updated_at,
        "brand_name": s.brand_name,
        "brand_logo_url": s.brand_logo_url,
        "primary_color": s.primary_color,
        "secondary_color": s.secondary_color,
        "smtp_host": s.smtp_host,
        "smtp_port": s.smtp_port,
        "smtp_user": s.smtp_user,
        "smtp_from": s.smtp_from,
        "smtp_enabled": bool(s.smtp_enabled) if s.smtp_enabled is not None else False,
        "timezone": s.timezone,
        "language": s.language,
        "notifications_enabled": bool(s.notifications_enabled) if s.notifications_enabled is not None else True,
        "default_agent_prompt": s.default_agent_prompt,
        "agent_response_style": s.agent_response_style,
        "agent_temperature": s.agent_temperature,
    }


@router.get("/usage", response_model=TenantUsageOut)
def tenant_usage(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Uso do tenant: agents e usuários (usados e limite do plano). Para exibir na UI e alertas de limite."""
    tenant_id = getattr(user, "tenant_id", None)
    if not tenant_id:
        return TenantUsageOut(agents_used=0, agents_limit=0, users_used=0, users_limit=0)
    usage = get_tenant_usage(db, tenant_id)
    limits = get_effective_tenant_limits(db, tenant_id)
    return TenantUsageOut(
        agents_used=usage.get("agents_count", 0),
        agents_limit=limits.get("max_agents", 0),
        users_used=usage.get("internal_users_count", 0),
        users_limit=limits.get("max_internal_users", 0),
    )


@router.get("/settings", response_model=TenantSettingsOut)
def get_tenant_settings(
    db: Session = Depends(get_db),
    user: User = Depends(require_tenant_admin),
):
    """Retorna configurações do tenant do usuário. Cria registro se não existir. Nunca retorna smtp_password."""
    tenant_id = getattr(user, "tenant_id", None)
    if not tenant_id:
        raise HTTPException(403, "Tenant required")
    settings = _get_or_create_settings(db, tenant_id)
    return TenantSettingsOut(**_settings_to_out(settings))


@router.patch("/settings", response_model=TenantSettingsOut)
def update_tenant_settings(
    payload: TenantSettingsUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_tenant_admin),
):
    """Atualiza apenas os campos enviados. Nunca retorna smtp_password."""
    tenant_id = getattr(user, "tenant_id", None)
    if not tenant_id:
        raise HTTPException(403, "Tenant required")
    settings = _get_or_create_settings(db, tenant_id)
    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        if hasattr(settings, key):
            setattr(settings, key, value)
    db.commit()
    db.refresh(settings)
    return TenantSettingsOut(**_settings_to_out(settings))


@router.post("/settings/test-email")
def test_tenant_email(
    db: Session = Depends(get_db),
    user: User = Depends(require_tenant_admin),
):
    """Envia e-mail de teste usando SMTP configurado nas configurações do tenant."""
    tenant_id = getattr(user, "tenant_id", None)
    if not tenant_id:
        raise HTTPException(403, "Tenant required")
    settings = _get_or_create_settings(db, tenant_id)
    if not settings.smtp_enabled or not settings.smtp_host or not settings.smtp_user or not getattr(settings, "smtp_password", None):
        return {"success": False, "error": "SMTP not configured or enabled. Set smtp_host, smtp_user, smtp_password and smtp_enabled."}
    to_email = user.email or ""
    if not to_email or "@" not in to_email:
        return {"success": False, "error": "User email not set or invalid."}
    try:
        from app.invite_email import send_email_with_config
        send_email_with_config(
            host=settings.smtp_host,
            port=settings.smtp_port or 587,
            user=settings.smtp_user,
            password=settings.smtp_password,
            from_addr=settings.smtp_from or settings.smtp_user,
            to_email=to_email,
            subject="[SWAY] Teste de configuração SMTP",
            body="Este é um e-mail de teste. Sua configuração SMTP está funcionando.",
        )
        return {"success": True}
    except Exception as e:
        logger.warning("Test email failed: %s", e)
        return {"success": False, "error": str(e)}
