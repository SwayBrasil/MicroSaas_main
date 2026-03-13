"""
Dashboard operacional (Fase 16): visão global (platform_admin) e visão tenant.
Reaproveita get_tenant_usage, get_tenant_usage_alerts, get_tenant_billing_state, AuditLog, etc.
"""
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import (
    Tenant,
    User,
    Agent,
    Thread,
    Contact,
    Message,
    TenantBilling,
    TenantUserInvite,
    TenantSettings,
    AuditLog,
    InternalNotification,
)
from app.auth import get_current_user, require_platform_admin
from app.plans import (
    get_tenant_usage,
    get_tenant_usage_vs_limits,
    get_tenant_usage_alerts,
    get_active_plan_for_tenant,
)
from app.routers.billing import get_tenant_billing_state
from app.schemas import (
    PlatformDashboardOut,
    PlatformDashboardTotals,
    PlatformDashboardBilling,
    PlatformDashboardUsageAlerts,
    PlatformDashboardInvites,
    DashboardRecentActivityItem,
    TopAttentionTenantItem,
    TenantDashboardOut,
    TenantDashboardTenant,
    TenantDashboardUsers,
    TenantDashboardAgents,
    TenantDashboardThreads,
    TenantDashboardContacts,
    TenantSetupStatus,
    InternalNotificationOut,
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _count_threads_total(db: Session, tenant_id: int) -> int:
    return db.query(Thread).filter(Thread.tenant_id == tenant_id).count()


# ---------- Platform dashboard (GET /dashboard/platform) ----------
@router.get("/platform", response_model=PlatformDashboardOut)
def get_platform_dashboard(
    db: Session = Depends(get_db),
    _: User = Depends(require_platform_admin),
):
    """Dashboard global: totais, billing, alertas, convites, atividade recente, tenants que precisam de atenção."""
    now = datetime.now(timezone.utc)
    tenants = db.query(Tenant).all()
    tenant_ids = [t.id for t in tenants]
    active_tenants = sum(1 for t in tenants if (t.status or "").lower() == "active")
    inactive_tenants = len(tenants) - active_tenants

    totals = PlatformDashboardTotals(
        tenants=len(tenants),
        active_tenants=active_tenants,
        inactive_tenants=inactive_tenants,
        users=db.query(User).count(),
        agents=db.query(Agent).count(),
        threads=db.query(Thread).count(),
        contacts=db.query(Contact).count(),
    )

    billing_active = 0
    billing_trialing = 0
    billing_past_due = 0
    billing_canceled = 0
    blocked_count = 0
    for tb in db.query(TenantBilling).all():
        st = (tb.billing_status or "inactive").lower()
        if st == "active":
            billing_active += 1
        elif st == "trialing":
            billing_trialing += 1
        elif st == "past_due":
            billing_past_due += 1
        elif st == "canceled":
            billing_canceled += 1
        state = get_tenant_billing_state(db, tb.tenant_id)
        if state.get("should_block"):
            blocked_count += 1
    billing = PlatformDashboardBilling(
        active=billing_active,
        trialing=billing_trialing,
        past_due=billing_past_due,
        canceled=billing_canceled,
        blocked=blocked_count,
    )

    warning_tenants = 0
    critical_tenants = 0
    top_attention: List[TopAttentionTenantItem] = []
    for t in tenants:
        alerts = get_tenant_usage_alerts(db, t.id)
        has_warning = any(a.get("level") == "warning" for a in (alerts or {}).values())
        has_critical = any(a.get("level") == "critical" for a in (alerts or {}).values())
        if has_warning:
            warning_tenants += 1
        if has_critical:
            critical_tenants += 1
        state = get_tenant_billing_state(db, t.id)
        q_exp = db.query(TenantUserInvite).filter(
            TenantUserInvite.tenant_id == t.id,
            TenantUserInvite.accepted_at.is_(None),
            TenantUserInvite.expires_at < now,
        )
        if hasattr(TenantUserInvite, "cancelled_at"):
            q_exp = q_exp.filter(TenantUserInvite.cancelled_at.is_(None))
        expired_invites = q_exp.count()
        if state.get("should_block"):
            top_attention.append(
                TopAttentionTenantItem(tenant_id=t.id, name=t.name or "", slug=t.slug or "", problem="billing_blocked")
            )
        elif has_critical:
            top_attention.append(
                TopAttentionTenantItem(tenant_id=t.id, name=t.name or "", slug=t.slug or "", problem="critical_alert")
            )
        elif expired_invites >= 3:
            top_attention.append(
                TopAttentionTenantItem(tenant_id=t.id, name=t.name or "", slug=t.slug or "", problem="expired_invites")
            )
    usage_alerts = PlatformDashboardUsageAlerts(
        warning_tenants=warning_tenants,
        critical_tenants=critical_tenants,
    )

    pending_invites = (
        db.query(TenantUserInvite)
        .filter(
            TenantUserInvite.accepted_at.is_(None),
            TenantUserInvite.expires_at > now,
        )
    )
    if hasattr(TenantUserInvite, "cancelled_at"):
        pending_invites = pending_invites.filter(TenantUserInvite.cancelled_at.is_(None))
    pending_invites = pending_invites.count()
    expired_invites = (
        db.query(TenantUserInvite)
        .filter(
            TenantUserInvite.accepted_at.is_(None),
            TenantUserInvite.expires_at < now,
        )
    )
    if hasattr(TenantUserInvite, "cancelled_at"):
        expired_invites = expired_invites.filter(TenantUserInvite.cancelled_at.is_(None))
    expired_invites = expired_invites.count()
    since_7d = now - timedelta(days=7)
    accepted_recent = (
        db.query(TenantUserInvite).filter(TenantUserInvite.accepted_at.isnot(None), TenantUserInvite.accepted_at >= since_7d).count()
    )
    invites = PlatformDashboardInvites(
        pending=pending_invites,
        expired=expired_invites,
        accepted_recent=accepted_recent,
    )

    recent = (
        db.query(AuditLog)
        .order_by(desc(AuditLog.created_at))
        .limit(20)
        .all()
    )
    recent_activity = [
        DashboardRecentActivityItem(
            id=a.id,
            action=a.action or "",
            resource_type=a.resource_type or "",
            message=a.message,
            created_at=a.created_at.isoformat() if a.created_at else None,
            tenant_id=a.tenant_id,
        )
        for a in recent
    ]

    return PlatformDashboardOut(
        totals=totals,
        billing=billing,
        usage_alerts=usage_alerts,
        invites=invites,
        recent_activity=recent_activity,
        top_attention_tenants=top_attention[:20],
    )


# ---------- Tenant dashboard (GET /dashboard/tenant) ----------
@router.get("/tenant", response_model=TenantDashboardOut)
def get_tenant_dashboard(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Dashboard do tenant: usa user.tenant_id, sem aceitar tenant_id por query."""
    now = datetime.now(timezone.utc)
    tenant_id = getattr(user, "tenant_id", None)
    if not tenant_id:
        return TenantDashboardOut(tenant=None)

    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        return TenantDashboardOut(tenant=None)

    plan = get_active_plan_for_tenant(db, tenant_id)
    plan_out = (
        {"id": plan.id, "key": plan.key, "name": plan.name, "status": getattr(plan, "status", "active")}
        if plan
        else None
    )
    tb = db.query(TenantBilling).filter(TenantBilling.tenant_id == tenant_id).first()
    billing_out = None
    if tb:
        billing_out = {
            "billing_status": tb.billing_status or "inactive",
            "current_period_end": tb.current_period_end.isoformat() if tb.current_period_end else None,
            "grace_until": tb.grace_until.isoformat() if getattr(tb, "grace_until", None) else None,
        }
    billing_state = get_tenant_billing_state(db, tenant_id)
    usage = get_tenant_usage(db, tenant_id)
    usage_vs_limits = get_tenant_usage_vs_limits(db, tenant_id)
    usage_alerts = get_tenant_usage_alerts(db, tenant_id)

    users_total = db.query(User).filter(User.tenant_id == tenant_id).count()
    users_active = db.query(User).filter(User.tenant_id == tenant_id, User.is_active == True).count()
    users_inactive = users_total - users_active
    pending_inv = (
        db.query(TenantUserInvite)
        .filter(
            TenantUserInvite.tenant_id == tenant_id,
            TenantUserInvite.accepted_at.is_(None),
            TenantUserInvite.expires_at > now,
        )
    )
    if hasattr(TenantUserInvite, "cancelled_at"):
        pending_inv = pending_inv.filter(TenantUserInvite.cancelled_at.is_(None))
    pending_invites_count = pending_inv.count()

    agents_total = db.query(Agent).filter(Agent.tenant_id == tenant_id).count()
    threads_total = _count_threads_total(db, tenant_id)
    threads_month = usage.get("threads_month_count", 0) or 0
    contacts_total = usage.get("contacts_count", 0) or 0

    recent = (
        db.query(AuditLog)
        .filter(AuditLog.tenant_id == tenant_id)
        .order_by(desc(AuditLog.created_at))
        .limit(20)
        .all()
    )
    recent_activity = [
        DashboardRecentActivityItem(
            id=a.id,
            action=a.action or "",
            resource_type=a.resource_type or "",
            message=a.message,
            created_at=a.created_at.isoformat() if a.created_at else None,
            tenant_id=a.tenant_id,
        )
        for a in recent
    ]

    notifs = (
        db.query(InternalNotification)
        .filter(InternalNotification.tenant_id == tenant_id)
        .order_by(desc(InternalNotification.created_at))
        .limit(10)
        .all()
    )
    notifications = [InternalNotificationOut.model_validate(n) for n in notifs]

    # Setup status (onboarding / primeiros passos)
    ts = db.query(TenantSettings).filter(TenantSettings.tenant_id == tenant_id).first()
    branding_ok = bool(
        ts and (
            (getattr(ts, "brand_name", None) or "").strip() or
            (getattr(ts, "brand_logo_url", None) or "").strip() or
            (getattr(ts, "primary_color", None) or "").strip()
        )
    )
    agents_active = db.query(Agent).filter(Agent.tenant_id == tenant_id, Agent.is_active.is_(True)).count()
    smtp_ok = bool(
        ts and getattr(ts, "smtp_enabled", False) and
        (getattr(ts, "smtp_host", None) or "").strip() and
        (getattr(ts, "smtp_user", None) or "").strip()
    )
    has_extra = users_total >= 2
    invites_any = db.query(TenantUserInvite).filter(TenantUserInvite.tenant_id == tenant_id).limit(1).count() >= 1
    msg_count = db.query(Message).join(Thread).filter(Thread.tenant_id == tenant_id).count()
    has_activity = (threads_total or 0) > 0 or (contacts_total or 0) > 0 or msg_count > 0
    setup_status = TenantSetupStatus(
        branding_configured=branding_ok,
        has_active_agent=agents_active >= 1,
        smtp_configured=smtp_ok,
        has_extra_user=has_extra,
        invite_sent=invites_any,
        has_activity=has_activity,
    )

    return TenantDashboardOut(
        tenant=TenantDashboardTenant(id=tenant.id, name=tenant.name or "", slug=tenant.slug or ""),
        plan=plan_out,
        billing=billing_out,
        billing_state=billing_state,
        usage=usage,
        usage_vs_limits=usage_vs_limits,
        usage_alerts=usage_alerts,
        users=TenantDashboardUsers(
            total=users_total,
            active=users_active,
            inactive=users_inactive,
            pending_invites=pending_invites_count,
        ),
        agents=TenantDashboardAgents(total=agents_total),
        threads=TenantDashboardThreads(total=threads_total, month=threads_month),
        contacts=TenantDashboardContacts(total=contacts_total),
        recent_activity=recent_activity,
        notifications=notifications,
        setup_status=setup_status,
    )
