# app/routers/admin_plans.py
"""API admin de planos (Fase 5 + Fase 7: PATCH plan, features, limits)."""
import os
from typing import Dict, List, Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Plan, PlanFeature, PlanLimit, User
from app.auth import get_current_user, require_platform_admin
from app.schemas import PlanUpdate, PlanFeaturesUpdate, PlanLimitsUpdate
from app.plans import DEFAULT_GLOBAL_FEATURES, DEFAULT_GLOBAL_LIMITS
from app.audit import log_audit_event

router = APIRouter(prefix="/admin/plans", tags=["admin"])

VALID_FEATURE_KEYS = frozenset(DEFAULT_GLOBAL_FEATURES.keys())
VALID_LIMIT_KEYS = frozenset(DEFAULT_GLOBAL_LIMITS.keys())


@router.get("")
def list_plans(
    db: Session = Depends(get_db),
    _: User = Depends(require_platform_admin),
):
    """Lista todos os planos."""
    plans = db.query(Plan).order_by(Plan.id.asc()).all()
    return [
        {"id": p.id, "key": p.key, "name": p.name, "status": p.status or "active", "description": p.description}
        for p in plans
    ]


@router.get("/{plan_id}")
def get_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_platform_admin),
):
    """Detalhe do plano com features e limits."""
    plan = db.get(Plan, plan_id)
    if not plan:
        raise HTTPException(404, "Plan not found")
    features: Dict[str, bool] = {}
    for pf in db.query(PlanFeature).filter(PlanFeature.plan_id == plan_id).all():
        features[pf.feature_key] = bool(pf.enabled)
    limits: Dict[str, int] = {}
    for pl in db.query(PlanLimit).filter(PlanLimit.plan_id == plan_id).all():
        limits[pl.limit_key] = int(pl.limit_value)
    return {
        "id": plan.id,
        "key": plan.key,
        "name": plan.name,
        "description": plan.description,
        "status": plan.status or "active",
        "stripe_product_id": getattr(plan, "stripe_product_id", None),
        "stripe_price_id": getattr(plan, "stripe_price_id", None),
        "features": features,
        "limits": limits,
    }


@router.patch("/{plan_id}")
def update_plan(
    plan_id: int,
    payload: PlanUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_platform_admin),
):
    """Atualiza dados básicos do plano (name, description, status, stripe ids). Não edita key."""
    plan = db.get(Plan, plan_id)
    if not plan:
        raise HTTPException(404, "Plan not found")
    if payload.name is not None:
        plan.name = payload.name
    if payload.description is not None:
        plan.description = payload.description
    if payload.status is not None:
        plan.status = payload.status
    if payload.stripe_product_id is not None:
        plan.stripe_product_id = payload.stripe_product_id or None
    if payload.stripe_price_id is not None:
        plan.stripe_price_id = payload.stripe_price_id or None
    db.commit()
    db.refresh(plan)
    log_audit_event(
        db, action="plan_updated", resource_type="plan", resource_id=plan_id,
        user_id=user.id,
        message=f"Plano {plan.key} atualizado",
        payload={"plan_key": plan.key},
    )
    features = {}
    for pf in db.query(PlanFeature).filter(PlanFeature.plan_id == plan_id).all():
        features[pf.feature_key] = bool(pf.enabled)
    limits = {}
    for pl in db.query(PlanLimit).filter(PlanLimit.plan_id == plan_id).all():
        limits[pl.limit_key] = int(pl.limit_value)
    return {
        "id": plan.id,
        "key": plan.key,
        "name": plan.name,
        "description": plan.description,
        "status": plan.status or "active",
        "stripe_product_id": getattr(plan, "stripe_product_id", None),
        "stripe_price_id": getattr(plan, "stripe_price_id", None),
        "features": features,
        "limits": limits,
    }


@router.patch("/{plan_id}/features")
def update_plan_features(
    plan_id: int,
    payload: PlanFeaturesUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_platform_admin),
):
    """Atualiza features do plano. Chaves inválidas → 400."""
    plan = db.get(Plan, plan_id)
    if not plan:
        raise HTTPException(404, "Plan not found")
    for key in payload.features:
        if key not in VALID_FEATURE_KEYS:
            raise HTTPException(400, f"Invalid feature_key: {key}")
    for fk, enabled in payload.features.items():
        pf = db.query(PlanFeature).filter(PlanFeature.plan_id == plan_id, PlanFeature.feature_key == fk).first()
        if pf:
            pf.enabled = bool(enabled)
        else:
            db.add(PlanFeature(plan_id=plan_id, feature_key=fk, enabled=bool(enabled)))
    db.commit()
    features = {}
    for pf in db.query(PlanFeature).filter(PlanFeature.plan_id == plan_id).all():
        features[pf.feature_key] = bool(pf.enabled)
    log_audit_event(
        db, action="plan_features_updated", resource_type="plan", resource_id=plan_id,
        user_id=user.id,
        message=f"Features do plano {plan.key} atualizadas",
        payload={"features": features},
    )
    return {"success": True, "features": features}


@router.patch("/{plan_id}/limits")
def update_plan_limits(
    plan_id: int,
    payload: PlanLimitsUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_platform_admin),
):
    """Atualiza limites do plano. Chaves inválidas → 400."""
    plan = db.get(Plan, plan_id)
    if not plan:
        raise HTTPException(404, "Plan not found")
    for key in payload.limits:
        if key not in VALID_LIMIT_KEYS:
            raise HTTPException(400, f"Invalid limit_key: {key}")
    for lk, val in payload.limits.items():
        pl = db.query(PlanLimit).filter(PlanLimit.plan_id == plan_id, PlanLimit.limit_key == lk).first()
        if pl:
            pl.limit_value = int(val)
        else:
            db.add(PlanLimit(plan_id=plan_id, limit_key=lk, limit_value=int(val)))
    db.commit()
    limits = {}
    for pl in db.query(PlanLimit).filter(PlanLimit.plan_id == plan_id).all():
        limits[pl.limit_key] = int(pl.limit_value)
    log_audit_event(
        db, action="plan_limits_updated", resource_type="plan", resource_id=plan_id,
        user_id=user.id,
        message=f"Limites do plano {plan.key} atualizados",
        payload={"limits": limits},
    )
    return {"success": True, "limits": limits}
