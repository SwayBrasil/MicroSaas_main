# app/plans.py
"""
Resolução de plano, features efetivas e limites efetivos por tenant (Fase 5).
Prioridade: override manual (tenant) > plano > default global.
"""
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.models import (
    Plan,
    PlanFeature,
    PlanLimit,
    Tenant,
    TenantFeature,
    TenantPlan,
    TenantLimitOverride,
    Agent,
    Contact,
    Thread,
    User,
)

# Default global: features (usado quando não há plano/override)
DEFAULT_GLOBAL_FEATURES: Dict[str, bool] = {
    "chat": True,
    "crm": True,
    "catalog": True,
    "takeover": True,
    "stats": True,
    "tasks": False,
    "kanban": False,
}

# Default global: limites (valores altos quando não há plano)
DEFAULT_GLOBAL_LIMITS: Dict[str, int] = {
    "max_agents": 999,
    "max_internal_users": 999,
    "max_threads_month": 999999,
    "max_messages_month": 999999,
    "max_contacts": 999999,
}

VALID_LIMIT_KEYS = frozenset(DEFAULT_GLOBAL_LIMITS.keys())


def get_active_plan_for_tenant(db: Session, tenant_id: Optional[int]) -> Optional[Plan]:
    """Retorna o plano ativo do tenant (um registro por tenant, status=active)."""
    if not tenant_id:
        return None
    tp = (
        db.query(TenantPlan)
        .filter(TenantPlan.tenant_id == tenant_id, TenantPlan.status == "active")
        .first()
    )
    if not tp:
        return None
    return db.get(Plan, tp.plan_id)


def get_plan_features(db: Session, plan_id: int) -> Dict[str, bool]:
    """Retorna o mapa feature_key -> enabled do plano."""
    result = dict(DEFAULT_GLOBAL_FEATURES)
    rows = db.query(PlanFeature).filter(PlanFeature.plan_id == plan_id).all()
    for row in rows:
        result[row.feature_key] = bool(row.enabled)
    return result


def get_plan_limits(db: Session, plan_id: int) -> Dict[str, int]:
    """Retorna o mapa limit_key -> limit_value do plano."""
    result = dict(DEFAULT_GLOBAL_LIMITS)
    rows = db.query(PlanLimit).filter(PlanLimit.plan_id == plan_id).all()
    for row in rows:
        result[row.limit_key] = int(row.limit_value)
    return result


def get_effective_tenant_features(db: Session, tenant_id: Optional[int]) -> Dict[str, bool]:
    """
    Features efetivas: default global -> plan -> tenant_features (override manual).
    Prioridade 1 = tenant_features, 2 = plan, 3 = default.
    """
    result = dict(DEFAULT_GLOBAL_FEATURES)
    if not tenant_id:
        return result
    plan = get_active_plan_for_tenant(db, tenant_id)
    if plan:
        plan_feats = get_plan_features(db, plan.id)
        for k, v in plan_feats.items():
            result[k] = v
    rows = db.query(TenantFeature).filter(TenantFeature.tenant_id == tenant_id).all()
    for row in rows:
        result[row.feature_key] = bool(row.enabled)
    return result


def get_effective_tenant_limits(db: Session, tenant_id: Optional[int]) -> Dict[str, int]:
    """
    Limites efetivos: default global -> plan_limits -> tenant_limit_overrides.
    Prioridade 1 = tenant_limit_overrides, 2 = plan, 3 = default.
    """
    result = dict(DEFAULT_GLOBAL_LIMITS)
    if not tenant_id:
        return result
    plan = get_active_plan_for_tenant(db, tenant_id)
    if plan:
        plan_lims = get_plan_limits(db, plan.id)
        for k, v in plan_lims.items():
            result[k] = v
    rows = db.query(TenantLimitOverride).filter(TenantLimitOverride.tenant_id == tenant_id).all()
    for row in rows:
        result[row.limit_key] = int(row.limit_value)
    return result


def _count_contacts_for_tenant(db: Session, tenant_id: int) -> int:
    return db.query(Contact).filter(Contact.tenant_id == tenant_id).count()


def _count_agents_for_tenant(db: Session, tenant_id: int) -> int:
    return db.query(Agent).filter(Agent.tenant_id == tenant_id).count()


def _count_internal_users_for_tenant(db: Session, tenant_id: int) -> int:
    return db.query(User).filter(User.tenant_id == tenant_id).count()


def _count_threads_this_month_for_tenant(db: Session, tenant_id: int) -> int:
    now = datetime.now(timezone.utc)
    start_of_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return (
        db.query(Thread)
        .filter(Thread.tenant_id == tenant_id, Thread.created_at >= start_of_month)
        .count()
    )


def _count_messages_this_month_for_tenant(db: Session, tenant_id: int) -> int:
    from app.models import Message
    now = datetime.now(timezone.utc)
    start_of_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return (
        db.query(Message)
        .join(Thread, Thread.id == Message.thread_id)
        .filter(Thread.tenant_id == tenant_id, Message.created_at >= start_of_month)
        .count()
    )


def check_tenant_limit_contacts(db: Session, tenant_id: int) -> None:
    """Levanta HTTPException(403) se o tenant exceder max_contacts."""
    from fastapi import HTTPException
    limits = get_effective_tenant_limits(db, tenant_id)
    max_contacts = limits.get("max_contacts", 999999)
    if _count_contacts_for_tenant(db, tenant_id) >= max_contacts:
        raise HTTPException(403, "Plan limit exceeded: max_contacts")


def check_tenant_limit_agents(db: Session, tenant_id: int) -> None:
    """Levanta HTTPException(403) se o tenant exceder max_agents. Resposta: plan_limit_reached."""
    from fastapi import HTTPException
    limits = get_effective_tenant_limits(db, tenant_id)
    max_agents = limits.get("max_agents", 999)
    if _count_agents_for_tenant(db, tenant_id) >= max_agents:
        raise HTTPException(
            status_code=403,
            detail={"error": "plan_limit_reached", "message": f"Your plan allows only {max_agents} agents"},
        )


def check_tenant_limit_internal_users(db: Session, tenant_id: int) -> None:
    """Levanta HTTPException(403) se o tenant exceder max_internal_users. Resposta: plan_limit_reached."""
    from fastapi import HTTPException
    limits = get_effective_tenant_limits(db, tenant_id)
    max_users = limits.get("max_internal_users", 999)
    if _count_internal_users_for_tenant(db, tenant_id) >= max_users:
        raise HTTPException(
            status_code=403,
            detail={"error": "plan_limit_reached", "message": f"Your plan allows only {max_users} users"},
        )


def check_tenant_limit_threads_month(db: Session, tenant_id: int) -> None:
    """Levanta HTTPException(403) se o tenant exceder max_threads_month no mês."""
    from fastapi import HTTPException
    limits = get_effective_tenant_limits(db, tenant_id)
    max_threads = limits.get("max_threads_month", 999999)
    if _count_threads_this_month_for_tenant(db, tenant_id) >= max_threads:
        raise HTTPException(403, "Plan limit exceeded: max_threads_month")


def check_tenant_limit_messages_month(db: Session, tenant_id: int) -> None:
    """Levanta HTTPException(403) se o tenant exceder max_messages_month no mês."""
    from fastapi import HTTPException
    limits = get_effective_tenant_limits(db, tenant_id)
    max_msgs = limits.get("max_messages_month", 999999)
    if _count_messages_this_month_for_tenant(db, tenant_id) >= max_msgs:
        raise HTTPException(403, "Plan limit exceeded: max_messages_month")


def get_tenant_usage(db: Session, tenant_id: Optional[int]) -> Dict[str, int]:
    """Uso atual do tenant: agents, users, threads/mês, messages/mês, contacts."""
    if not tenant_id:
        return {
            "agents_count": 0,
            "internal_users_count": 0,
            "threads_month_count": 0,
            "messages_month_count": 0,
            "contacts_count": 0,
        }
    return {
        "agents_count": _count_agents_for_tenant(db, tenant_id),
        "internal_users_count": _count_internal_users_for_tenant(db, tenant_id),
        "threads_month_count": _count_threads_this_month_for_tenant(db, tenant_id),
        "messages_month_count": _count_messages_this_month_for_tenant(db, tenant_id),
        "contacts_count": _count_contacts_for_tenant(db, tenant_id),
    }


# Mapeamento usage key -> limit key para get_tenant_usage_vs_limits
_USAGE_LIMIT_MAP = [
    ("agents_count", "max_agents"),
    ("internal_users_count", "max_internal_users"),
    ("threads_month_count", "max_threads_month"),
    ("messages_month_count", "max_messages_month"),
    ("contacts_count", "max_contacts"),
]


def get_tenant_usage_vs_limits(db: Session, tenant_id: Optional[int]) -> Dict[str, Dict[str, float]]:
    """
    Uso vs limite por categoria. remaining >= 0; percent pode passar de 100 se usado > limite.
    Chaves: agents, internal_users, threads_month, messages_month, contacts.
    """
    usage = get_tenant_usage(db, tenant_id)
    limits = get_effective_tenant_limits(db, tenant_id)
    result: Dict[str, Dict[str, float]] = {}
    key_to_label = {
        "agents_count": "agents",
        "internal_users_count": "internal_users",
        "threads_month_count": "threads_month",
        "messages_month_count": "messages_month",
        "contacts_count": "contacts",
    }
    for use_key, limit_key in _USAGE_LIMIT_MAP:
        used = usage.get(use_key, 0) or 0
        limit = limits.get(limit_key, 0) or 0
        remaining = max(0, limit - used)
        percent = round(100.0 * used / limit, 1) if limit > 0 else 0.0
        result[key_to_label[use_key]] = {
            "used": float(used),
            "limit": float(limit),
            "remaining": float(remaining),
            "percent": percent,
        }
    return result


def get_tenant_usage_alerts(db: Session, tenant_id: Optional[int]) -> Dict[str, Dict[str, Any]]:
    """
    Alertas de consumo por categoria. Regra: <80% ok, >=80% e <100% warning, >=100% critical.
    Retorna por chave (agents, internal_users, threads_month, messages_month, contacts):
    { level, percent, message }.
    """
    uvl = get_tenant_usage_vs_limits(db, tenant_id)
    result: Dict[str, Dict[str, Any]] = {}
    labels = {
        "agents": "agentes",
        "internal_users": "usuários",
        "threads_month": "threads (mês)",
        "messages_month": "mensagens (mês)",
        "contacts": "contatos",
    }
    for key, data in uvl.items():
        percent = data.get("percent", 0.0)
        if percent < 80:
            level = "ok"
            message = None
        elif percent < 100:
            level = "warning"
            message = f"Uso acima de 80% do limite de {labels.get(key, key)}"
        else:
            level = "critical"
            message = f"Limite de {labels.get(key, key)} excedido" if percent >= 100 else None
        result[key] = {"level": level, "percent": percent, "message": message}
    return result
