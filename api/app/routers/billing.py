# app/routers/billing.py
"""
Billing Stripe (Fase 6): checkout, portal, webhook sync.
Stripe é opcional: se não configurado, /billing/me funciona e checkout/portal retornam erro claro.
"""
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Plan, Tenant, TenantBilling, TenantPlan, User
from app.schemas import BillingOut, CheckoutSessionRequest, CheckoutSessionResponse, PortalSessionResponse
from app.auth import get_current_user
from app.plans import (
    get_active_plan_for_tenant,
    get_effective_tenant_limits,
    get_tenant_usage,
    get_tenant_usage_alerts,
    get_tenant_usage_vs_limits,
)
from app.audit import log_audit_event
from app.notifications import create_internal_notification

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/billing", tags=["billing"])

STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET")
STRIPE_SUCCESS_URL = os.getenv("STRIPE_SUCCESS_URL", "http://localhost:3000/#/billing")
STRIPE_CANCEL_URL = os.getenv("STRIPE_CANCEL_URL", "http://localhost:3000/#/billing")
BILLING_GRACE_DAYS = int(os.getenv("BILLING_GRACE_DAYS", "7"))


def _get_stripe():
    """Retorna o módulo stripe se a chave estiver configurada."""
    if not STRIPE_SECRET_KEY:
        return None
    try:
        import stripe
        stripe.api_key = STRIPE_SECRET_KEY
        return stripe
    except Exception:
        return None


def _billing_out(tb: Optional[TenantBilling]) -> Dict[str, Any]:
    if not tb:
        return {"billing_status": "inactive", "grace_until": None, "billing_override_status": None, "billing_override_reason": None}
    return {
        "stripe_customer_id": tb.stripe_customer_id,
        "stripe_subscription_id": tb.stripe_subscription_id,
        "stripe_price_id": tb.stripe_price_id,
        "billing_status": tb.billing_status or "inactive",
        "current_period_start": tb.current_period_start,
        "current_period_end": tb.current_period_end,
        "cancel_at_period_end": bool(tb.cancel_at_period_end),
        "grace_until": getattr(tb, "grace_until", None),
        "billing_override_status": getattr(tb, "billing_override_status", None),
        "billing_override_reason": getattr(tb, "billing_override_reason", None),
    }


@router.get("/me")
def billing_me(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Dados de billing do tenant logado: plan, billing, limits, usage, usage_vs_limits, billing_state."""
    tenant_id = getattr(user, "tenant_id", None)
    plan = get_active_plan_for_tenant(db, tenant_id)
    plan_out = None
    if plan:
        plan_out = {"id": plan.id, "key": plan.key, "name": plan.name, "status": plan.status or "active"}
    tb = db.query(TenantBilling).filter(TenantBilling.tenant_id == tenant_id).first() if tenant_id else None
    billing_out = _billing_out(tb)
    limits = get_effective_tenant_limits(db, tenant_id)
    usage = get_tenant_usage(db, tenant_id)
    usage_vs_limits = get_tenant_usage_vs_limits(db, tenant_id)
    billing_state = get_tenant_billing_state(db, tenant_id)
    usage_alerts = get_tenant_usage_alerts(db, tenant_id)
    if tenant_id and usage_alerts:
        for key, alert in usage_alerts.items():
            if alert.get("level") in ("warning", "critical") and alert.get("message"):
                create_internal_notification(
                    db, tenant_id=tenant_id, level=alert["level"],
                    title=f"Uso: {key}",
                    message=alert["message"],
                    dedupe_same_day=True,
                )
    return {
        "plan": plan_out,
        "billing": billing_out,
        "limits": limits,
        "usage": usage,
        "usage_vs_limits": usage_vs_limits,
        "usage_alerts": usage_alerts,
        "billing_state": billing_state,
    }


@router.post("/checkout-session", response_model=CheckoutSessionResponse)
def create_checkout_session(
    payload: CheckoutSessionRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cria sessão Stripe Checkout para o plano indicado. Retorna URL da sessão."""
    if not STRIPE_SECRET_KEY:
        raise HTTPException(503, "Stripe is not configured")
    stripe = _get_stripe()
    if not stripe:
        raise HTTPException(503, "Stripe is not configured")
    tenant_id = getattr(user, "tenant_id", None)
    if not tenant_id:
        raise HTTPException(400, "User has no tenant")
    plan = db.query(Plan).filter(Plan.key == payload.plan_key).first()
    if not plan:
        raise HTTPException(400, "Plan not found")
    if not getattr(plan, "stripe_price_id", None):
        raise HTTPException(400, "Plan has no Stripe price configured")
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    tb = db.query(TenantBilling).filter(TenantBilling.tenant_id == tenant_id).first()
    customer_id = tb.stripe_customer_id if tb else None
    if not customer_id:
        try:
            cust = stripe.Customer.create(
                email=user.email,
                metadata={"tenant_id": str(tenant_id), "sway_tenant_id": str(tenant_id)},
            )
            customer_id = cust.id
            if tb:
                tb.stripe_customer_id = customer_id
                db.commit()
            else:
                tb = TenantBilling(tenant_id=tenant_id, stripe_customer_id=customer_id)
                db.add(tb)
                db.commit()
                db.refresh(tb)
        except Exception as e:
            logger.exception("Stripe customer create failed: %s", e)
            raise HTTPException(502, "Failed to create billing customer")
    try:
        session = stripe.checkout.Session.create(
            mode="subscription",
            customer=customer_id,
            line_items=[{"price": plan.stripe_price_id, "quantity": 1}],
            success_url=STRIPE_SUCCESS_URL + "?session_id={CHECKOUT_SESSION_ID}",
            cancel_url=STRIPE_CANCEL_URL,
            metadata={"tenant_id": str(tenant_id), "sway_tenant_id": str(tenant_id)},
            subscription_data={"metadata": {"tenant_id": str(tenant_id), "sway_tenant_id": str(tenant_id)}},
        )
        return CheckoutSessionResponse(url=session.url or "")
    except Exception as e:
        logger.exception("Stripe checkout session create failed: %s", e)
        raise HTTPException(502, "Failed to create checkout session")


@router.post("/portal-session", response_model=PortalSessionResponse)
def create_portal_session(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cria sessão do Stripe Billing Portal para o tenant logado."""
    if not STRIPE_SECRET_KEY:
        raise HTTPException(503, "Stripe is not configured")
    stripe = _get_stripe()
    if not stripe:
        raise HTTPException(503, "Stripe is not configured")
    tenant_id = getattr(user, "tenant_id", None)
    if not tenant_id:
        raise HTTPException(400, "User has no tenant")
    tb = db.query(TenantBilling).filter(TenantBilling.tenant_id == tenant_id).first()
    if not tb or not tb.stripe_customer_id:
        raise HTTPException(400, "No billing customer; complete a checkout first")
    try:
        session = stripe.billing_portal.Session.create(
            customer=tb.stripe_customer_id,
            return_url=STRIPE_SUCCESS_URL or STRIPE_CANCEL_URL,
        )
        return PortalSessionResponse(url=session.url or "")
    except Exception as e:
        logger.exception("Stripe portal session create failed: %s", e)
        raise HTTPException(502, "Failed to create portal session")


# ---------- Sync: Stripe -> TenantPlan / TenantBilling ----------
def _plan_from_stripe_price_id(db: Session, stripe_price_id: Optional[str]) -> Optional[Plan]:
    if not stripe_price_id:
        return None
    return db.query(Plan).filter(Plan.stripe_price_id == stripe_price_id).first()


def _tenant_from_customer_or_metadata(db: Session, stripe_customer_id: Optional[str], metadata: Optional[Dict]) -> Optional[Tenant]:
    tenant_id = None
    if metadata:
        tenant_id = metadata.get("tenant_id") or metadata.get("sway_tenant_id")
    if tenant_id is not None:
        try:
            tenant_id = int(tenant_id)
        except (TypeError, ValueError):
            tenant_id = None
    if tenant_id is not None:
        t = db.get(Tenant, tenant_id)
        if t:
            return t
    if stripe_customer_id:
        tb = db.query(TenantBilling).filter(TenantBilling.stripe_customer_id == stripe_customer_id).first()
        if tb:
            return db.get(Tenant, tb.tenant_id)
    return None


def sync_tenant_plan_from_stripe(
    db: Session,
    subscription_id: str,
    customer_id: str,
    price_id: Optional[str],
    status: str,
    current_period_start: Optional[datetime],
    current_period_end: Optional[datetime],
    cancel_at_period_end: bool = False,
    metadata: Optional[Dict[str, Any]] = None,
) -> bool:
    """
    Sincroniza estado Stripe para TenantBilling e TenantPlan.
    Retorna True se atualizou algo, False se não encontrou tenant/plan.
    """
    tenant = _tenant_from_customer_or_metadata(db, customer_id, metadata)
    if not tenant:
        logger.warning("[BILLING] sync: tenant not found for customer=%s metadata=%s", customer_id, metadata)
        return False
    plan = _plan_from_stripe_price_id(db, price_id)
    if not plan and price_id:
        logger.warning("[BILLING] sync: plan not found for stripe_price_id=%s", price_id)
    tb = db.query(TenantBilling).filter(TenantBilling.tenant_id == tenant.id).first()
    if not tb:
        tb = TenantBilling(tenant_id=tenant.id)
        db.add(tb)
        db.flush()
    tb.stripe_customer_id = tb.stripe_customer_id or customer_id
    tb.stripe_subscription_id = subscription_id
    tb.stripe_price_id = price_id or tb.stripe_price_id
    tb.billing_status = status if status else "inactive"
    tb.current_period_start = current_period_start
    tb.current_period_end = current_period_end
    tb.cancel_at_period_end = cancel_at_period_end
    now_utc = datetime.now(timezone.utc)
    if (status or "").lower() == "past_due":
        grace_until = getattr(tb, "grace_until", None)
        if not grace_until or grace_until <= now_utc:
            from datetime import timedelta
            tb.grace_until = now_utc + timedelta(days=BILLING_GRACE_DAYS)
    elif (status or "").lower() in ("active", "trialing"):
        tb.grace_until = None
    elif (status or "").lower() == "canceled":
        tb.grace_until = None
    db.commit()
    db.refresh(tb)
    if plan:
        tp = db.query(TenantPlan).filter(TenantPlan.tenant_id == tenant.id).first()
        if tp:
            tp.plan_id = plan.id
            tp.status = "active" if status in ("active", "trialing") else (status or "active")
        else:
            db.add(TenantPlan(tenant_id=tenant.id, plan_id=plan.id, status="active" if status in ("active", "trialing") else (status or "active")))
        db.commit()
    return True


def is_tenant_billing_active(db: Session, tenant_id: Optional[int]) -> bool:
    """True se o tenant tem billing ativo (status active ou trialing)."""
    if not tenant_id:
        return False
    tb = db.query(TenantBilling).filter(TenantBilling.tenant_id == tenant_id).first()
    if not tb:
        return False
    return (tb.billing_status or "").lower() in ("active", "trialing")


def get_tenant_billing_state(db: Session, tenant_id: Optional[int]) -> Dict[str, Any]:
    """
    Estado de billing do tenant. Prioridade: override > grace > status.
    Retorna: status, is_active, is_grace, should_block, reason, grace_until, override_status, override_reason.
    """
    out: Dict[str, Any] = {
        "status": "inactive",
        "is_active": False,
        "is_grace": False,
        "should_block": False,
        "reason": None,
        "grace_until": None,
        "override_status": None,
        "override_reason": None,
    }
    if not tenant_id:
        return out
    tb = db.query(TenantBilling).filter(TenantBilling.tenant_id == tenant_id).first()
    if not tb:
        return out
    status = (tb.billing_status or "inactive").lower()
    out["status"] = status
    grace_until = getattr(tb, "grace_until", None)
    override_status = getattr(tb, "billing_override_status", None) or None
    override_reason = getattr(tb, "billing_override_reason", None) or None
    out["grace_until"] = grace_until
    out["override_status"] = override_status
    out["override_reason"] = override_reason

    if override_status == "force_active":
        out["is_active"] = True
        out["should_block"] = False
        out["reason"] = override_reason or "Billing override: active"
        return out
    if override_status == "force_blocked":
        out["is_active"] = False
        out["should_block"] = True
        out["reason"] = override_reason or "Billing override: blocked"
        return out

    if status in ("active", "trialing"):
        out["is_active"] = True
        return out
    if status == "past_due":
        now_utc = datetime.now(timezone.utc)
        grace_until_aware = grace_until.replace(tzinfo=timezone.utc) if grace_until and getattr(grace_until, "tzinfo", None) is None else grace_until
        if grace_until_aware and now_utc < grace_until_aware:
            out["is_grace"] = True
            out["should_block"] = False
            out["reason"] = None
        else:
            out["should_block"] = True
            out["reason"] = "Payment past due. Please update your payment method."
        return out
    if status == "canceled":
        out["should_block"] = True
        out["reason"] = "Subscription inactive or past due. Please update your billing to continue."
        return out
    return out


def check_billing_not_blocked(db: Session, tenant_id: Optional[int]) -> None:
    """Levanta HTTPException(402) se o tenant estiver em estado que deve bloquear uso."""
    state = get_tenant_billing_state(db, tenant_id)
    if state.get("should_block"):
        raise HTTPException(
            402,
            state.get("reason") or "Billing status does not allow this action.",
        )


def require_active_subscription(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """
    Dependency: exige que o billing do tenant não esteja em estado de bloqueio (past_due, canceled).
    Se tenant_id for None (usuário sem tenant), não bloqueia (compatibilidade).
    Retorna 402 Payment Required quando should_block.
    """
    tenant_id = getattr(user, "tenant_id", None)
    check_billing_not_blocked(db, tenant_id)


def handle_stripe_webhook(body: bytes, signature: Optional[str], db: Session) -> None:
    """
    Processa webhook Stripe: verifica assinatura e atualiza TenantBilling/TenantPlan.
    Levanta HTTPException se assinatura inválida ou evento não tratável.
    """
    if not STRIPE_WEBHOOK_SECRET:
        raise HTTPException(503, "Stripe webhook secret not configured")
    stripe = _get_stripe()
    if not stripe:
        raise HTTPException(503, "Stripe not configured")
    try:
        event = stripe.Webhook.construct_event(body, signature or "", STRIPE_WEBHOOK_SECRET)
    except ValueError as e:
        logger.warning("[BILLING] Webhook invalid payload: %s", e)
        raise HTTPException(400, "Invalid payload")
    except Exception as e:
        logger.warning("[BILLING] Webhook signature verification failed: %s", e)
        raise HTTPException(400, "Invalid signature")
    typ = event.get("type")
    data = event.get("data", {})
    obj = data.get("object", {}) if isinstance(data, dict) else {}
    if typ == "checkout.session.completed":
        customer_id = obj.get("customer")
        subscription_id = obj.get("subscription")
        metadata = obj.get("metadata") or {}
        if subscription_id and customer_id:
            try:
                sub = stripe.Subscription.retrieve(subscription_id, expand=["items.data.price"])
            except Exception as e:
                logger.warning("[BILLING] Failed to retrieve subscription %s: %s", subscription_id, e)
                return
            price_id = None
            items_data = (sub.get("items") or {}).get("data") or []
            if items_data:
                first = items_data[0]
                price = first.get("price") if isinstance(first, dict) else getattr(first, "price", None)
                price_id = price.get("id") if isinstance(price, dict) else (getattr(price, "id", None) if price else None)
            sync_tenant_plan_from_stripe(
                db,
                subscription_id=subscription_id,
                customer_id=str(customer_id),
                price_id=price_id,
                status=sub.get("status", "active"),
                current_period_start=datetime.fromtimestamp(sub["current_period_start"], tz=timezone.utc) if sub.get("current_period_start") else None,
                current_period_end=datetime.fromtimestamp(sub["current_period_end"], tz=timezone.utc) if sub.get("current_period_end") else None,
                cancel_at_period_end=bool(sub.get("cancel_at_period_end")),
                metadata=metadata or sub.get("metadata"),
            )
            tb = db.query(TenantBilling).filter(TenantBilling.stripe_subscription_id == subscription_id).first()
            if tb:
                log_audit_event(
                    db, action="stripe_checkout_completed", resource_type="tenant", resource_id=tb.tenant_id,
                    tenant_id=tb.tenant_id,
                    message="Checkout Stripe concluído",
                    payload={"subscription_id": subscription_id},
                )
        return
    if typ in ("customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted"):
        sub = obj
        subscription_id = sub.get("id")
        customer_id = sub.get("customer")
        if isinstance(customer_id, dict):
            customer_id = customer_id.get("id")
        items = sub.get("items") or {}
        data_list = items.get("data", []) if isinstance(items, dict) else []
        price_id = None
        if data_list:
            first = data_list[0]
            price = first.get("price") if isinstance(first, dict) else getattr(first, "price", None)
            price_id = price.get("id") if isinstance(price, dict) else (getattr(price, "id", None) if price else None)
        if subscription_id and customer_id:
            status = sub.get("status", "canceled" if typ == "customer.subscription.deleted" else "active")
            sync_tenant_plan_from_stripe(
                db,
                subscription_id=subscription_id,
                customer_id=str(customer_id),
                price_id=price_id,
                status=status,
                current_period_start=datetime.fromtimestamp(sub["current_period_start"], tz=timezone.utc) if sub.get("current_period_start") else None,
                current_period_end=datetime.fromtimestamp(sub["current_period_end"], tz=timezone.utc) if sub.get("current_period_end") else None,
                cancel_at_period_end=bool(sub.get("cancel_at_period_end")),
                metadata=sub.get("metadata"),
            )
            tb = db.query(TenantBilling).filter(TenantBilling.stripe_subscription_id == subscription_id).first()
            if tb:
                action_map = {
                    "customer.subscription.created": "stripe_subscription_created",
                    "customer.subscription.updated": "stripe_subscription_updated",
                    "customer.subscription.deleted": "stripe_subscription_deleted",
                }
                log_audit_event(
                    db, action=action_map.get(typ, "stripe_subscription_updated"), resource_type="tenant", resource_id=tb.tenant_id,
                    tenant_id=tb.tenant_id,
                    message=f"Assinatura Stripe {action_map.get(typ, typ)}",
                    payload={"subscription_id": subscription_id, "status": status},
                )
        return
    logger.info("[BILLING] Webhook event ignored: %s", typ)
