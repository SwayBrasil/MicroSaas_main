# app/routers/admin_tenants.py
"""
API administrativa de tenants, features (Fase 4b) e plano (Fase 5).
Acesso restrito a usuário admin (INBOX_OWNER_EMAIL).
"""
import os
import secrets
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Any

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import desc

from pydantic import BaseModel

from app.db import get_db
from app.models import Tenant, TenantFeature, TenantPlan, TenantBilling, Plan, Agent, User, AuditLog, TenantUserInvite, TenantSettings, Thread, Contact, Message
from app.schemas import TenantAdminListItem, TenantAdminOut, TenantFeatureUpdate, TenantPlanUpdate, BillingOverrideUpdate, AuditLogOut, TenantAuditEntryOut, TenantUserOut, UserRoleUpdate, TenantUserCreate, InviteCreateBody, InviteListItemOut, TenantCreateBody, AgentOut, AgentUpdateBody, TenantSetupStatus, TenantGoLiveCheckOut
from app.invite_email import send_user_invite_email
from app.auth import get_current_user, require_platform_admin, require_can_manage_tenant, get_user_role, VALID_ROLES, hash_password, count_platform_admins, invalidate_user_sessions
from app.plans import get_effective_tenant_features, get_effective_tenant_limits, get_tenant_usage, get_tenant_usage_alerts, get_tenant_usage_vs_limits, check_tenant_limit_agents, check_tenant_limit_internal_users, get_plan_features, get_active_plan_for_tenant
from app.routers.billing import check_billing_not_blocked, get_tenant_billing_state
from app.audit import log_audit_event
from app.notifications import create_internal_notification

router = APIRouter(prefix="/admin/tenants", tags=["admin"])

VALID_FEATURE_KEYS = {"chat", "crm", "catalog", "takeover", "stats", "tasks", "kanban"}

# Valores padrão para montar o dict de features (mesma ordem do seed em main)
DEFAULT_FEATURES_MAP = {
    "chat": True,
    "crm": True,
    "catalog": True,
    "takeover": True,
    "stats": True,
    "tasks": False,
    "kanban": False,
}


def _tenant_features_dict(db: Session, tenant_id: int) -> Dict[str, bool]:
    """Monta o dicionário feature_key -> enabled para o tenant. Falta de registro => valor padrão."""
    result = dict(DEFAULT_FEATURES_MAP)
    rows = db.query(TenantFeature).filter(TenantFeature.tenant_id == tenant_id).all()
    for row in rows:
        result[row.feature_key] = bool(row.enabled)
    return result


@router.get("", response_model=List[TenantAdminListItem])
def list_tenants(
    db: Session = Depends(get_db),
    _: User = Depends(require_platform_admin),
):
    """Lista todos os tenants. Ordenado por created_at DESC."""
    tenants = (
        db.query(Tenant)
        .order_by(Tenant.created_at.desc())
        .all()
    )
    return [
        TenantAdminListItem(
            id=t.id,
            slug=t.slug,
            name=t.name,
            status=t.status or "active",
            created_at=getattr(t, "created_at", None),
        )
        for t in tenants
    ]


def _normalize_slug(s: str) -> str:
    """Slug único: lowercase, espaços -> hífen, só alfanum e hífen."""
    s = (s or "").strip().lower().replace(" ", "-")
    return "".join(c for c in s if c.isalnum() or c == "-").strip("-") or "tenant"


@router.post("", response_model=TenantAdminListItem, status_code=201)
def create_tenant(
    payload: TenantCreateBody,
    db: Session = Depends(get_db),
    user: User = Depends(require_platform_admin),
):
    """
    Cria tenant completo: Tenant, TenantPlan, TenantFeature (do plano), TenantSettings, opcionalmente primeiro usuário (tenant_admin).
    Atômico: em caso de falha faz rollback e não deixa lixo no banco.
    """
    slug = _normalize_slug(payload.slug)
    if not slug:
        raise HTTPException(400, "slug inválido ou vazio após normalização")
    if db.query(Tenant).filter(Tenant.slug == slug).first():
        raise HTTPException(400, "slug já existe")
    name = (payload.name or "").strip()
    if not name:
        raise HTTPException(400, "name é obrigatório")
    plan_key = (payload.plan_key or "starter").strip().lower()
    plan = db.query(Plan).filter(Plan.key == plan_key).first()
    if not plan:
        raise HTTPException(400, f"Plano '{plan_key}' não encontrado")
    admin_email = (payload.admin_email or "").strip().lower() if payload.admin_email else None
    admin_password = (payload.admin_password or "").strip() if payload.admin_password else None
    if admin_email and not admin_password:
        raise HTTPException(400, "admin_password é obrigatório quando admin_email é informado")
    if admin_email and "@" not in admin_email:
        raise HTTPException(400, "admin_email inválido")
    if admin_email and db.query(User).filter(User.email == admin_email).first():
        raise HTTPException(400, "admin_email já está em uso")
    status = (payload.status or "active").strip() or "active"

    try:
        tenant = Tenant(slug=slug, name=name, status=status)
        db.add(tenant)
        db.flush()

        db.add(TenantPlan(tenant_id=tenant.id, plan_id=plan.id, status="active"))
        plan_feats = get_plan_features(db, plan.id)
        for fk, enabled in plan_feats.items():
            if fk in VALID_FEATURE_KEYS:
                db.add(TenantFeature(tenant_id=tenant.id, feature_key=fk, enabled=enabled))
        db.add(TenantSettings(tenant_id=tenant.id))
        db.flush()

        if admin_email and admin_password:
            admin_user = User(
                email=admin_email,
                password_hash=hash_password(admin_password),
                tenant_id=tenant.id,
                role="tenant_admin",
                is_active=True,
            )
            db.add(admin_user)
            db.flush()

        db.commit()
        db.refresh(tenant)
    except Exception as e:
        db.rollback()
        raise HTTPException(500, f"Falha ao criar tenant: {str(e)}") from e

    from app.logger import log_info
    log_info("Tenant created", tenant_id=tenant.id, user_id=user.id)
    log_audit_event(
        db,
        action="tenant_created",
        resource_type="tenant",
        resource_id=tenant.id,
        tenant_id=tenant.id,
        user_id=user.id,
        message=f"Tenant '{tenant.name}' ({tenant.slug}) criado com plano {plan_key}",
        payload={
            "tenant_id": tenant.id,
            "slug": tenant.slug,
            "plan_key": plan_key,
            "admin_email": admin_email,
            "created_by": user.id,
        },
    )
    return TenantAdminListItem(
        id=tenant.id,
        slug=tenant.slug,
        name=tenant.name,
        status=tenant.status or "active",
        created_at=getattr(tenant, "created_at", None),
    )


VALID_BILLING_OVERRIDE = {"force_active", "force_blocked"}


def _compute_setup_status(db: Session, tenant_id: int) -> TenantSetupStatus:
    """Calcula status de onboarding do tenant (branding, agent, SMTP, usuários, convite, atividade)."""
    ts = db.query(TenantSettings).filter(TenantSettings.tenant_id == tenant_id).first()
    branding_ok = bool(
        ts and (
            (getattr(ts, "brand_name", None) or "").strip()
            or (getattr(ts, "brand_logo_url", None) or "").strip()
            or (getattr(ts, "primary_color", None) or "").strip()
        )
    )
    agents_active = db.query(Agent).filter(Agent.tenant_id == tenant_id, Agent.is_active.is_(True)).count()
    smtp_ok = bool(
        ts and getattr(ts, "smtp_enabled", False)
        and (getattr(ts, "smtp_host", None) or "").strip()
        and (getattr(ts, "smtp_user", None) or "").strip()
    )
    users_total = db.query(User).filter(User.tenant_id == tenant_id).count()
    has_extra = users_total >= 2
    invite_sent = db.query(TenantUserInvite).filter(TenantUserInvite.tenant_id == tenant_id).limit(1).count() >= 1
    threads_total = db.query(Thread).filter(Thread.tenant_id == tenant_id).count()
    contacts_total = db.query(Contact).filter(Contact.tenant_id == tenant_id).count()
    msg_count = db.query(Message).join(Thread).filter(Thread.tenant_id == tenant_id).count()
    has_activity = threads_total > 0 or contacts_total > 0 or msg_count > 0
    return TenantSetupStatus(
        branding_configured=branding_ok,
        has_active_agent=agents_active >= 1,
        smtp_configured=smtp_ok,
        has_extra_user=has_extra,
        invite_sent=invite_sent,
        has_activity=has_activity,
    )


@router.get("/{tenant_id}/setup-status", response_model=TenantSetupStatus)
def get_tenant_setup_status(
    tenant_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_can_manage_tenant),
):
    """Status de onboarding do tenant (primeiros passos). Acesso: platform_admin ou tenant_admin do próprio tenant."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    return _compute_setup_status(db, tenant_id)


@router.get("/{tenant_id}/go-live-check", response_model=TenantGoLiveCheckOut)
def get_tenant_go_live_check(
    tenant_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_can_manage_tenant),
):
    """Checklist técnico go-live do tenant. Acesso: platform_admin ou tenant_admin do próprio tenant."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    setup = _compute_setup_status(db, tenant_id)
    plan = get_active_plan_for_tenant(db, tenant_id)
    has_plan = plan is not None
    has_branding = setup.branding_configured
    has_active_agent = setup.has_active_agent
    users_active = db.query(User).filter(User.tenant_id == tenant_id, User.is_active.is_(True)).count()
    has_active_user = users_active >= 1
    onboarding_ok = (
        setup.branding_configured
        and setup.has_active_agent
        and setup.has_extra_user
        and setup.invite_sent
    )
    billing_state = get_tenant_billing_state(db, tenant_id)
    billing_blocked = bool(billing_state.get("should_block"))
    warnings: List[str] = []
    if not has_plan:
        warnings.append("tenant sem plano ativo")
    if not has_branding:
        warnings.append("branding não configurado")
    if not has_active_agent:
        warnings.append("nenhum agent ativo")
    if not has_active_user:
        warnings.append("nenhum usuário ativo")
    if not onboarding_ok:
        warnings.append("onboarding incompleto")
    if billing_blocked:
        warnings.append("billing bloqueado")
    ok = has_plan and has_active_agent and has_active_user and not billing_blocked
    return TenantGoLiveCheckOut(
        ok=ok,
        tenant_id=tenant_id,
        has_plan=has_plan,
        has_branding=has_branding,
        has_active_agent=has_active_agent,
        has_active_user=has_active_user,
        onboarding_ok=onboarding_ok,
        billing_blocked=billing_blocked,
        warnings=warnings,
    )


@router.get("/{tenant_id}/billing-state")
def get_tenant_billing_state_endpoint(
    tenant_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_platform_admin),
):
    """Estado comercial do tenant: billing, billing_state (com grace/override), usage, usage_vs_limits, usage_alerts, plan, limits."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    tp = db.query(TenantPlan).filter(TenantPlan.tenant_id == tenant_id, TenantPlan.status == "active").first()
    plan = db.get(Plan, tp.plan_id) if tp else None
    tb = db.query(TenantBilling).filter(TenantBilling.tenant_id == tenant_id).first()
    billing_out: Dict[str, Any] = {
        "stripe_customer_id": tb.stripe_customer_id if tb else None,
        "stripe_subscription_id": tb.stripe_subscription_id if tb else None,
        "stripe_price_id": tb.stripe_price_id if tb else None,
        "billing_status": (tb.billing_status or "inactive") if tb else "inactive",
        "current_period_start": tb.current_period_start if tb else None,
        "current_period_end": tb.current_period_end if tb else None,
        "cancel_at_period_end": bool(tb.cancel_at_period_end) if tb else False,
        "grace_until": getattr(tb, "grace_until", None) if tb else None,
        "billing_override_status": getattr(tb, "billing_override_status", None) if tb else None,
        "billing_override_reason": getattr(tb, "billing_override_reason", None) if tb else None,
    }
    return {
        "tenant_id": tenant_id,
        "plan": {"id": plan.id, "key": plan.key, "name": plan.name, "status": plan.status or "active"} if plan else None,
        "billing": billing_out,
        "billing_state": get_tenant_billing_state(db, tenant_id),
        "usage": get_tenant_usage(db, tenant_id),
        "usage_vs_limits": get_tenant_usage_vs_limits(db, tenant_id),
        "usage_alerts": get_tenant_usage_alerts(db, tenant_id),
        "limits": get_effective_tenant_limits(db, tenant_id),
    }


@router.patch("/{tenant_id}/billing/override")
def update_tenant_billing_override(
    tenant_id: int,
    payload: BillingOverrideUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_platform_admin),
):
    """Define ou remove override manual de billing do tenant. Valores: force_active, force_blocked ou null."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    ov = (payload.override_status or "").strip().lower() or None
    if ov is not None and ov not in VALID_BILLING_OVERRIDE:
        raise HTTPException(400, "override_status must be force_active, force_blocked, or null")
    tb = db.query(TenantBilling).filter(TenantBilling.tenant_id == tenant_id).first()
    if not tb:
        tb = TenantBilling(tenant_id=tenant_id)
        db.add(tb)
        db.flush()
    tb.billing_override_status = ov
    tb.billing_override_reason = ((payload.reason or "").strip() or None) if ov else None
    db.commit()
    db.refresh(tb)
    log_audit_event(
        db, action="tenant_billing_override_updated", resource_type="tenant", resource_id=tenant_id,
        tenant_id=tenant_id, user_id=user.id,
        message=f"Override de billing do tenant {tenant.slug}: {ov or 'removido'}",
        payload={"override_status": ov, "reason": tb.billing_override_reason},
    )
    if ov in ("force_active", "force_blocked"):
        create_internal_notification(
            db, tenant_id=tenant_id, level="info",
            title="Override de billing",
            message=f"Billing do tenant foi definido como {ov}" + (f": {tb.billing_override_reason}" if tb.billing_override_reason else ""),
            dedupe_same_day=True,
        )
    return {
        "success": True,
        "billing_override_status": getattr(tb, "billing_override_status", None),
        "billing_override_reason": getattr(tb, "billing_override_reason", None),
        "billing_state": get_tenant_billing_state(db, tenant_id),
    }


@router.get("/{tenant_id}/audit", response_model=List[TenantAuditEntryOut])
def get_tenant_audit(
    tenant_id: int,
    action: Optional[str] = Query(None),
    resource_type: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(require_can_manage_tenant),
):
    """Auditoria do tenant. entity = resource_type, entity_id = resource_id. Acesso: platform_admin ou tenant_admin do tenant."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    q = db.query(AuditLog).filter(AuditLog.tenant_id == tenant_id)
    if action:
        q = q.filter(AuditLog.action == action)
    if resource_type:
        q = q.filter(AuditLog.resource_type == resource_type)
    rows = q.order_by(desc(AuditLog.created_at)).limit(limit).all()
    return [
        TenantAuditEntryOut(
            id=r.id,
            action=r.action,
            user_id=r.user_id,
            entity=r.resource_type or "",
            entity_id=r.resource_id,
            created_at=r.created_at,
            message=r.message,
            metadata=r.payload,
        )
        for r in rows
    ]


@router.get("/{tenant_id}/debug")
def get_tenant_debug(
    tenant_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_can_manage_tenant),
):
    """Dados consolidados do tenant para suporte: plan, features, usage, agents, users, invites. Acesso: platform_admin ou tenant_admin do tenant."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    plan = get_active_plan_for_tenant(db, tenant_id)
    plan_out = None
    if plan:
        plan_out = {"id": plan.id, "key": plan.key, "name": plan.name, "status": plan.status or "active"}
    features = get_effective_tenant_features(db, tenant_id)
    usage = get_tenant_usage(db, tenant_id)
    limits = get_effective_tenant_limits(db, tenant_id)
    agents = db.query(Agent).filter(Agent.tenant_id == tenant_id).order_by(Agent.id).all()
    users = db.query(User).filter(User.tenant_id == tenant_id).order_by(User.id).all()
    invites = db.query(TenantUserInvite).filter(TenantUserInvite.tenant_id == tenant_id).order_by(desc(TenantUserInvite.created_at)).limit(50).all()
    return {
        "tenant_id": tenant_id,
        "tenant": {"id": tenant.id, "slug": tenant.slug, "name": tenant.name, "status": tenant.status},
        "plan": plan_out,
        "features": features,
        "usage": usage,
        "limits": limits,
        "agents": [{"id": a.id, "name": a.name, "slug": a.slug, "is_active": getattr(a, "is_active", True)} for a in agents],
        "users": [{"id": u.id, "email": u.email, "role": get_user_role(u), "is_active": getattr(u, "is_active", True)} for u in users],
        "invites": [{"id": i.id, "email": i.email, "role": i.role, "created_at": i.created_at.isoformat() if i.created_at else None, "expires_at": i.expires_at.isoformat() if i.expires_at else None, "accepted_at": i.accepted_at.isoformat() if i.accepted_at else None} for i in invites],
    }


@router.get("/{tenant_id}/billing")
def get_tenant_billing(
    tenant_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_platform_admin),
):
    """Billing do tenant: plano, billing status, uso, limites."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    tp = db.query(TenantPlan).filter(TenantPlan.tenant_id == tenant_id, TenantPlan.status == "active").first()
    plan = db.get(Plan, tp.plan_id) if tp else None
    tb = db.query(TenantBilling).filter(TenantBilling.tenant_id == tenant_id).first()
    billing_out = {
        "stripe_customer_id": tb.stripe_customer_id if tb else None,
        "stripe_subscription_id": tb.stripe_subscription_id if tb else None,
        "stripe_price_id": tb.stripe_price_id if tb else None,
        "billing_status": (tb.billing_status or "inactive") if tb else "inactive",
        "current_period_start": tb.current_period_start if tb else None,
        "current_period_end": tb.current_period_end if tb else None,
        "cancel_at_period_end": bool(tb.cancel_at_period_end) if tb else False,
    }
    plan_out = None
    if plan:
        plan_out = {"id": plan.id, "key": plan.key, "name": plan.name, "status": plan.status or "active"}
    return {
        "tenant_id": tenant_id,
        "tenant": {"id": tenant.id, "slug": tenant.slug, "name": tenant.name},
        "plan": plan_out,
        "billing": billing_out,
        "limits": get_effective_tenant_limits(db, tenant_id),
        "usage": get_tenant_usage(db, tenant_id),
    }


@router.get("/{tenant_id}/plan")
def get_tenant_plan(
    tenant_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_platform_admin),
):
    """Plano atual do tenant."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    tp = db.query(TenantPlan).filter(TenantPlan.tenant_id == tenant_id, TenantPlan.status == "active").first()
    if not tp:
        return {"tenant_id": tenant_id, "plan": None, "limits": get_effective_tenant_limits(db, tenant_id)}
    plan = db.get(Plan, tp.plan_id)
    if not plan:
        return {"tenant_id": tenant_id, "plan": None, "limits": get_effective_tenant_limits(db, tenant_id)}
    return {
        "tenant_id": tenant_id,
        "plan": {"id": plan.id, "key": plan.key, "name": plan.name, "status": plan.status or "active"},
        "limits": get_effective_tenant_limits(db, tenant_id),
        "features": get_effective_tenant_features(db, tenant_id),
    }


@router.patch("/{tenant_id}/plan")
def update_tenant_plan(
    tenant_id: int,
    payload: TenantPlanUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_platform_admin),
):
    """Troca o plano do tenant."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    plan = db.query(Plan).filter(Plan.key == payload.plan_key).first()
    if not plan:
        raise HTTPException(400, "Plan not found")
    tp = db.query(TenantPlan).filter(TenantPlan.tenant_id == tenant_id).first()
    if tp:
        tp.plan_id = plan.id
        tp.status = "active"
    else:
        db.add(TenantPlan(tenant_id=tenant_id, plan_id=plan.id, status="active"))
    db.commit()
    log_audit_event(
        db, action="tenant_plan_updated", resource_type="tenant", resource_id=tenant_id,
        tenant_id=tenant_id, user_id=user.id,
        message=f"Plano do tenant {tenant.slug} alterado para {plan.key}",
        payload={"plan_key": plan.key},
    )
    return {
        "success": True,
        "plan": {"id": plan.id, "key": plan.key, "name": plan.name, "status": plan.status or "active"},
        "limits": get_effective_tenant_limits(db, tenant_id),
    }


@router.get("/{tenant_id}", response_model=TenantAdminOut)
def get_tenant(
    tenant_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_can_manage_tenant),
):
    """Detalhe do tenant com mapa de features (efetivas: plano + override) e usage_vs_limits para alertas de plano."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    features = get_effective_tenant_features(db, tenant_id)
    usage_vs_limits = get_tenant_usage_vs_limits(db, tenant_id)
    return TenantAdminOut(
        id=tenant.id,
        slug=tenant.slug,
        name=tenant.name,
        status=tenant.status or "active",
        features=features,
        usage_vs_limits=usage_vs_limits,
    )


class AgentCreateBody(BaseModel):
    name: str
    slug: Optional[str] = None
    whatsapp_provider: Optional[str] = None
    whatsapp_phone_e164: Optional[str] = None
    zapi_instance_id: Optional[str] = None
    prompt_text: Optional[str] = None
    welcome_message: Optional[str] = None
    owner_user_id: Optional[int] = None
    settings: Optional[Dict[str, Any]] = None


def _get_agent_for_tenant(db: Session, tenant_id: int, agent_id: int) -> Agent:
    """Retorna o agent se existir e pertencer ao tenant; senão 404."""
    agent = db.get(Agent, agent_id)
    if not agent or agent.tenant_id != tenant_id:
        raise HTTPException(404, "Agent not found")
    return agent


@router.get("/{tenant_id}/agents", response_model=List[AgentOut])
def list_tenant_agents(
    tenant_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_can_manage_tenant),
):
    """Lista agents do tenant."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    rows = db.query(Agent).filter(Agent.tenant_id == tenant_id).order_by(Agent.id.asc()).all()
    return [AgentOut.model_validate(r) for r in rows]


@router.get("/{tenant_id}/agents/{agent_id}", response_model=AgentOut)
def get_tenant_agent(
    tenant_id: int,
    agent_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_can_manage_tenant),
):
    """Detalhe de um agent do tenant."""
    agent = _get_agent_for_tenant(db, tenant_id, agent_id)
    return AgentOut.model_validate(agent)


@router.post("/{tenant_id}/agents", response_model=AgentOut, status_code=201)
def create_tenant_agent(
    tenant_id: int,
    payload: AgentCreateBody,
    db: Session = Depends(get_db),
    user: User = Depends(require_can_manage_tenant),
):
    """Cria um agente para o tenant. Respeita limite max_agents do plano e billing ativo."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    check_billing_not_blocked(db, tenant_id)
    check_tenant_limit_agents(db, tenant_id)
    slug = (payload.slug or (payload.name or "").lower().replace(" ", "-"))[:64] or None
    if payload.owner_user_id is not None:
        owner = db.get(User, payload.owner_user_id)
        if not owner or owner.tenant_id != tenant_id:
            raise HTTPException(400, "owner_user_id deve ser um usuário do mesmo tenant")
    agent = Agent(
        tenant_id=tenant_id,
        name=(payload.name or "").strip() or "Novo Agente",
        slug=slug,
        whatsapp_provider=(payload.whatsapp_provider or "").strip() or None,
        whatsapp_phone_e164=(payload.whatsapp_phone_e164 or "").strip() or None,
        zapi_instance_id=(payload.zapi_instance_id or "").strip() or None,
        prompt_text=(payload.prompt_text or "").strip() or None,
        welcome_message=(payload.welcome_message or "").strip() or None,
        owner_user_id=payload.owner_user_id,
        settings=payload.settings if isinstance(payload.settings, dict) else None,
        is_active=True,
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    from app.logger import log_info
    log_info("Agent created", tenant_id=tenant_id, user_id=user.id)
    log_audit_event(
        db, action="agent_created", resource_type="agent", resource_id=agent.id,
        tenant_id=tenant_id, user_id=user.id,
        message=f"Agente '{agent.name}' criado no tenant {tenant.slug}",
        payload={"agent_id": agent.id, "name": agent.name, "slug": agent.slug},
    )
    return AgentOut.model_validate(agent)


@router.patch("/{tenant_id}/agents/{agent_id}", response_model=AgentOut)
def update_tenant_agent(
    tenant_id: int,
    agent_id: int,
    payload: AgentUpdateBody,
    db: Session = Depends(get_db),
    user: User = Depends(require_can_manage_tenant),
):
    """Atualiza agent (parcial). Campos editáveis: name, slug, whatsapp_*, prompt_*, welcome_message, settings, owner_user_id."""
    agent = _get_agent_for_tenant(db, tenant_id, agent_id)
    data = payload.model_dump(exclude_unset=True)
    if "owner_user_id" in data and data["owner_user_id"] is not None:
        owner = db.get(User, data["owner_user_id"])
        if not owner or owner.tenant_id != tenant_id:
            raise HTTPException(400, "owner_user_id deve ser um usuário do mesmo tenant")
    for k, v in data.items():
        if hasattr(agent, k):
            setattr(agent, k, v)
    db.add(agent)
    db.commit()
    db.refresh(agent)
    log_audit_event(
        db, action="agent_updated", resource_type="agent", resource_id=agent.id,
        tenant_id=tenant_id, user_id=user.id,
        message=f"Agente '{agent.name}' atualizado",
        payload={"agent_id": agent.id},
    )
    return AgentOut.model_validate(agent)


@router.patch("/{tenant_id}/agents/{agent_id}/deactivate", response_model=AgentOut)
def deactivate_tenant_agent(
    tenant_id: int,
    agent_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_can_manage_tenant),
):
    """Desativa agent (lógico). Threads históricas permanecem; webhooks não usam agent inativo."""
    agent = _get_agent_for_tenant(db, tenant_id, agent_id)
    agent.is_active = False
    db.add(agent)
    db.commit()
    db.refresh(agent)
    log_audit_event(
        db, action="agent_deactivated", resource_type="agent", resource_id=agent.id,
        tenant_id=tenant_id, user_id=user.id,
        message=f"Agente '{agent.name}' desativado",
        payload={"agent_id": agent.id},
    )
    return AgentOut.model_validate(agent)


@router.patch("/{tenant_id}/agents/{agent_id}/reactivate", response_model=AgentOut)
def reactivate_tenant_agent(
    tenant_id: int,
    agent_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_can_manage_tenant),
):
    """Reativa agent desativado."""
    agent = _get_agent_for_tenant(db, tenant_id, agent_id)
    agent.is_active = True
    db.add(agent)
    db.commit()
    db.refresh(agent)
    log_audit_event(
        db, action="agent_reactivated", resource_type="agent", resource_id=agent.id,
        tenant_id=tenant_id, user_id=user.id,
        message=f"Agente '{agent.name}' reativado",
        payload={"agent_id": agent.id},
    )
    return AgentOut.model_validate(agent)


@router.patch("/{tenant_id}/features")
def update_tenant_features(
    tenant_id: int,
    payload: TenantFeatureUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_platform_admin),
):
    """Atualiza features do tenant. Apenas chaves válidas; cria registro se não existir."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")

    for key in payload.features:
        if key not in VALID_FEATURE_KEYS:
            raise HTTPException(400, "Invalid feature")

    for feature_key, enabled in payload.features.items():
        row = (
            db.query(TenantFeature)
            .filter(TenantFeature.tenant_id == tenant_id, TenantFeature.feature_key == feature_key)
            .first()
        )
        if row:
            row.enabled = bool(enabled)
        else:
            db.add(TenantFeature(tenant_id=tenant_id, feature_key=feature_key, enabled=bool(enabled)))

    db.commit()
    features = _tenant_features_dict(db, tenant_id)
    log_audit_event(
        db, action="tenant_features_updated", resource_type="tenant", resource_id=tenant_id,
        tenant_id=tenant_id, user_id=user.id,
        message=f"Features do tenant {tenant.slug} atualizadas",
        payload={"features": features},
    )
    return {"success": True, "features": features}


# Roles permitidos na criação de usuário (nunca platform_admin por este endpoint)
ALLOWED_CREATE_ROLES = frozenset(("tenant_admin", "member"))

# Convites (Fase 13): expiração em horas
INVITE_EXPIRE_HOURS = 48


@router.post("/{tenant_id}/users", response_model=TenantUserOut)
def create_tenant_user(
    tenant_id: int,
    payload: TenantUserCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_can_manage_tenant),
):
    """Cria usuário interno do tenant. Respeita max_internal_users. Role apenas member ou tenant_admin."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    if payload.role not in ALLOWED_CREATE_ROLES:
        raise HTTPException(400, "Invalid role: only member or tenant_admin allowed")
    existing = db.query(User).filter(User.email == (payload.email or "").strip().lower()).first()
    if existing:
        raise HTTPException(400, "Email already in use")
    check_tenant_limit_internal_users(db, tenant_id)
    email = (payload.email or "").strip().lower()
    if not email:
        raise HTTPException(400, "Email is required")
    password = payload.password or ""
    if not password:
        raise HTTPException(400, "Password is required")
    new_user = User(
        email=email,
        password_hash=hash_password(password),
        tenant_id=tenant_id,
        role=payload.role,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    log_audit_event(
        db,
        action="tenant_user_created",
        resource_type="user",
        resource_id=new_user.id,
        tenant_id=tenant_id,
        user_id=current_user.id,
        message=f"Usuário {new_user.email} criado no tenant {tenant.slug} com role {new_user.role}",
        payload={"user_id": new_user.id, "email": new_user.email, "role": new_user.role},
    )
    return TenantUserOut(
        id=new_user.id,
        email=new_user.email,
        tenant_id=new_user.tenant_id,
        role=get_user_role(new_user),
        is_active=getattr(new_user, "is_active", True),
        created_at=getattr(new_user, "created_at", None),
    )


@router.post("/{tenant_id}/invites")
def create_tenant_invite(
    tenant_id: int,
    payload: InviteCreateBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_can_manage_tenant),
):
    """Cria convite por e-mail. Usuário só é criado ao aceitar. Respeita max_internal_users."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    email = (payload.email or "").strip().lower()
    if not email or "@" not in email:
        raise HTTPException(400, "Invalid email")
    if payload.role not in ALLOWED_CREATE_ROLES:
        raise HTTPException(400, "Invalid role: only member or tenant_admin allowed")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(400, "Email already registered")
    pending = (
        db.query(TenantUserInvite)
        .filter(
            TenantUserInvite.tenant_id == tenant_id,
            TenantUserInvite.email == email,
            TenantUserInvite.accepted_at.is_(None),
            TenantUserInvite.expires_at > datetime.now(timezone.utc),
            TenantUserInvite.cancelled_at.is_(None),
        )
        .first()
    )
    if pending:
        raise HTTPException(400, "Pending invite already exists for this email")
    check_tenant_limit_internal_users(db, tenant_id)
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=INVITE_EXPIRE_HOURS)
    invite = TenantUserInvite(
        tenant_id=tenant_id,
        email=email,
        role=payload.role,
        token=token,
        created_by_user_id=current_user.id,
        expires_at=expires_at,
    )
    db.add(invite)
    db.commit()
    db.refresh(invite)
    from app.logger import log_info
    log_info("Invite sent", tenant_id=tenant_id, user_id=current_user.id)
    base = (os.getenv("PUBLIC_BASE_URL") or "").rstrip("/")
    invite_link = f"{base}/#/invite/{token}" if base else f"/#/invite/{token}"
    tenant_name = tenant.name or tenant.slug or "workspace"
    try:
        send_user_invite_email(email, invite_link, tenant_name=tenant_name)
    except Exception:
        pass
    log_audit_event(
        db,
        action="tenant_user_invited",
        resource_type="invite",
        resource_id=invite.id,
        tenant_id=tenant_id,
        user_id=current_user.id,
        message=f"Convite enviado para {email} no tenant {tenant.slug}",
        payload={"email": email, "role": payload.role, "tenant_id": tenant_id, "created_by": current_user.id},
    )
    return {
        "invite_id": invite.id,
        "email": email,
        "role": payload.role,
        "expires_at": expires_at.isoformat(),
        "message": "Invite created; email sent (or logged if no SMTP).",
    }


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Comparação segura: datetime naive do DB é tratado como UTC."""
    if not dt:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _invite_status(invite: TenantUserInvite, now: datetime) -> str:
    """Status do convite: accepted | cancelled | expired | pending (Fase 15)."""
    if getattr(invite, "accepted_at", None) is not None:
        return "accepted"
    if getattr(invite, "cancelled_at", None) is not None:
        return "cancelled"
    exp_utc = _as_utc(invite.expires_at)
    if exp_utc and exp_utc <= now:
        return "expired"
    return "pending"


@router.get("/{tenant_id}/invites", response_model=List[InviteListItemOut])
def list_tenant_invites(
    tenant_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_can_manage_tenant),
):
    """Lista convites do tenant (Fase 15). Campos: id, email, role, created_at, expires_at, accepted_at, status."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    now = datetime.now(timezone.utc)
    invites = db.query(TenantUserInvite).filter(TenantUserInvite.tenant_id == tenant_id).order_by(desc(TenantUserInvite.created_at)).all()
    return [
        InviteListItemOut(
            id=inv.id,
            email=inv.email or "",
            role=inv.role or "member",
            created_at=inv.created_at.isoformat() if inv.created_at else None,
            expires_at=inv.expires_at.isoformat() if inv.expires_at else None,
            accepted_at=inv.accepted_at.isoformat() if getattr(inv, "accepted_at", None) else None,
            cancelled_at=getattr(inv, "cancelled_at", None).isoformat() if getattr(inv, "cancelled_at", None) else None,
            status=_invite_status(inv, now),
        )
        for inv in invites
    ]


@router.post("/{tenant_id}/invites/{invite_id}/cancel")
def cancel_tenant_invite(
    tenant_id: int,
    invite_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_can_manage_tenant),
):
    """Cancela convite: só se não aceito e não cancelado (Fase 15)."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    invite = db.get(TenantUserInvite, invite_id)
    if not invite or invite.tenant_id != tenant_id:
        raise HTTPException(404, "Invite not found")
    if invite.accepted_at is not None:
        raise HTTPException(400, "Cannot cancel an accepted invite")
    if getattr(invite, "cancelled_at", None) is not None:
        raise HTTPException(400, "Invite already cancelled")
    invite.cancelled_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(invite)
    log_audit_event(
        db,
        action="tenant_user_invite_cancelled",
        resource_type="invite",
        resource_id=invite.id,
        tenant_id=tenant_id,
        user_id=current_user.id,
        message=f"Convite cancelado: {invite.email}",
        payload={"invite_id": invite.id, "email": invite.email, "tenant_id": tenant_id, "cancelled_by": current_user.id},
    )
    return {"success": True, "message": "Invite cancelled"}


@router.post("/{tenant_id}/invites/{invite_id}/resend")
def resend_tenant_invite(
    tenant_id: int,
    invite_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_can_manage_tenant),
):
    """Reenvia convite: novo token, nova expiração, novo e-mail (Fase 15). Só se não aceito e não cancelado."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    invite = db.get(TenantUserInvite, invite_id)
    if not invite or invite.tenant_id != tenant_id:
        raise HTTPException(404, "Invite not found")
    if invite.accepted_at is not None:
        raise HTTPException(400, "Cannot resend an accepted invite")
    if getattr(invite, "cancelled_at", None) is not None:
        raise HTTPException(400, "Cannot resend a cancelled invite")
    new_token = secrets.token_urlsafe(32)
    new_expires = datetime.now(timezone.utc) + timedelta(hours=INVITE_EXPIRE_HOURS)
    invite.token = new_token
    invite.expires_at = new_expires
    db.commit()
    db.refresh(invite)
    base = (os.getenv("PUBLIC_BASE_URL") or "").rstrip("/")
    invite_link = f"{base}/#/invite/{new_token}" if base else f"/#/invite/{new_token}"
    tenant_name = tenant.name or tenant.slug or "workspace"
    try:
        send_user_invite_email(invite.email or "", invite_link, tenant_name=tenant_name)
    except Exception:
        pass
    log_audit_event(
        db,
        action="tenant_user_invite_resent",
        resource_type="invite",
        resource_id=invite.id,
        tenant_id=tenant_id,
        user_id=current_user.id,
        message=f"Convite reenviado para {invite.email}",
        payload={"invite_id": invite.id, "email": invite.email, "tenant_id": tenant_id},
    )
    return {"success": True, "expires_at": new_expires.isoformat(), "message": "Invite resent"}


@router.get("/{tenant_id}/users", response_model=List[TenantUserOut])
def list_tenant_users(
    tenant_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_can_manage_tenant),
):
    """Lista usuários do tenant. platform_admin ou tenant_admin do próprio tenant."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    users = db.query(User).filter(User.tenant_id == tenant_id).all()
    return [
        TenantUserOut(
            id=u.id,
            email=u.email,
            tenant_id=u.tenant_id,
            role=get_user_role(u),
            is_active=getattr(u, "is_active", True),
            created_at=getattr(u, "created_at", None),
        )
        for u in users
    ]


@router.patch("/{tenant_id}/users/{user_id}/deactivate", response_model=TenantUserOut)
def deactivate_tenant_user(
    tenant_id: int,
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_can_manage_tenant),
):
    """Desativa usuário do tenant. Não permite auto-desativação nem desativar último platform_admin."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if target.tenant_id != tenant_id:
        raise HTTPException(404, "User not in this tenant")
    if current_user.id == target.id:
        raise HTTPException(400, "Cannot deactivate your own account")
    if get_user_role(target) == "platform_admin" and count_platform_admins(db) <= 1:
        raise HTTPException(400, "Cannot deactivate the last platform_admin")
    if getattr(target, "is_active", True) is False:
        return TenantUserOut(
            id=target.id,
            email=target.email,
            tenant_id=target.tenant_id,
            role=get_user_role(target),
            is_active=False,
            created_at=getattr(target, "created_at", None),
        )
    target.is_active = False
    invalidate_user_sessions(db, target)
    db.commit()
    db.refresh(target)
    log_audit_event(
        db,
        action="tenant_user_deactivated",
        resource_type="user",
        resource_id=target.id,
        tenant_id=tenant_id,
        user_id=current_user.id,
        message=f"Usuário {target.email} desativado no tenant {tenant.slug}",
        payload={
            "target_user_id": target.id,
            "email": target.email,
            "role": get_user_role(target),
            "tenant_id": tenant_id,
            "performed_by": current_user.id,
        },
    )
    log_audit_event(
        db,
        action="user_sessions_invalidated",
        resource_type="user",
        resource_id=target.id,
        tenant_id=tenant_id,
        user_id=current_user.id,
        message=f"Sessões invalidadas (desativação) para {target.email}",
        payload={"target_user_id": target.id, "reason": "deactivation"},
    )
    return TenantUserOut(
        id=target.id,
        email=target.email,
        tenant_id=target.tenant_id,
        role=get_user_role(target),
        is_active=False,
        created_at=getattr(target, "created_at", None),
    )


@router.patch("/{tenant_id}/users/{user_id}/reactivate", response_model=TenantUserOut)
def reactivate_tenant_user(
    tenant_id: int,
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_can_manage_tenant),
):
    """Reativa usuário do tenant. Idempotente se já ativo."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if target.tenant_id != tenant_id:
        raise HTTPException(404, "User not in this tenant")
    if getattr(target, "is_active", True) is True:
        return TenantUserOut(
            id=target.id,
            email=target.email,
            tenant_id=target.tenant_id,
            role=get_user_role(target),
            is_active=True,
            created_at=getattr(target, "created_at", None),
        )
    target.is_active = True
    db.commit()
    db.refresh(target)
    log_audit_event(
        db,
        action="tenant_user_reactivated",
        resource_type="user",
        resource_id=target.id,
        tenant_id=tenant_id,
        user_id=current_user.id,
        message=f"Usuário {target.email} reativado no tenant {tenant.slug}",
        payload={
            "target_user_id": target.id,
            "email": target.email,
            "tenant_id": tenant_id,
            "performed_by": current_user.id,
        },
    )
    return TenantUserOut(
        id=target.id,
        email=target.email,
        tenant_id=target.tenant_id,
        role=get_user_role(target),
        is_active=True,
        created_at=getattr(target, "created_at", None),
    )


@router.patch("/{tenant_id}/users/{user_id}/role")
def update_tenant_user_role(
    tenant_id: int,
    user_id: int,
    payload: UserRoleUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_can_manage_tenant),
):
    """Atualiza role do usuário. tenant_admin não pode promover a platform_admin."""
    if payload.role not in VALID_ROLES:
        raise HTTPException(400, "Invalid role")
    if get_user_role(current_user) == "tenant_admin" and payload.role == "platform_admin":
        raise HTTPException(403, "Forbidden: tenant admin cannot set platform_admin")
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if target.tenant_id != tenant_id:
        raise HTTPException(404, "User not in this tenant")
    old_role = get_user_role(target)
    if old_role == "platform_admin" and payload.role != "platform_admin":
        n = count_platform_admins(db)
        if n <= 1:
            log_audit_event(
                db,
                action="platform_admin_downgrade_blocked",
                resource_type="user",
                resource_id=target.id,
                tenant_id=tenant_id,
                user_id=current_user.id,
                message="Tentativa de rebaixar o último platform_admin bloqueada",
                payload={"user_id": target.id, "requested_role": payload.role},
            )
            raise HTTPException(400, "Cannot downgrade the last platform_admin")
    target.role = payload.role
    invalidate_user_sessions(db, target)
    db.commit()
    db.refresh(target)
    log_audit_event(
        db, action="user_role_updated", resource_type="user", resource_id=target.id,
        tenant_id=tenant_id, user_id=current_user.id,
        message=f"Role do usuário {target.email} alterado de {old_role} para {payload.role}",
        payload={"user_id": target.id, "old_role": old_role, "new_role": payload.role},
    )
    log_audit_event(
        db,
        action="user_sessions_invalidated",
        resource_type="user",
        resource_id=target.id,
        tenant_id=tenant_id,
        user_id=current_user.id,
        message=f"Sessões invalidadas (alteração de role) para {target.email}",
        payload={"target_user_id": target.id, "reason": "role_change"},
    )
    return {"success": True, "user_id": target.id, "role": payload.role}
