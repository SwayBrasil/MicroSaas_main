"""
Testes Fase 8: billing state (grace, override), usage alerts, check_billing_not_blocked.
Rodar: cd api && pytest tests/test_billing.py -v
"""
from datetime import datetime, timezone, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, Tenant, TenantBilling, Plan, PlanLimit, TenantPlan, Contact, Thread, Agent, User
from app.routers.billing import get_tenant_billing_state, check_billing_not_blocked
from app.plans import get_tenant_usage_alerts
from fastapi import HTTPException

TEST_DB_URL = "sqlite:///:memory:"
engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False})
Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)


@pytest.fixture
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def tenant(db):
    t = Tenant(name="Test", slug="test", status="active")
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


@pytest.fixture
def tenant_billing(db, tenant):
    tb = TenantBilling(tenant_id=tenant.id, billing_status="inactive")
    db.add(tb)
    db.commit()
    db.refresh(tb)
    return tb


def test_billing_state_active(db, tenant, tenant_billing):
    tenant_billing.billing_status = "active"
    db.commit()
    state = get_tenant_billing_state(db, tenant.id)
    assert state["status"] == "active"
    assert state["is_active"] is True
    assert state["should_block"] is False
    assert state["is_grace"] is False


def test_billing_state_trialing(db, tenant, tenant_billing):
    tenant_billing.billing_status = "trialing"
    db.commit()
    state = get_tenant_billing_state(db, tenant.id)
    assert state["is_active"] is True
    assert state["should_block"] is False


def test_billing_state_inactive(db, tenant, tenant_billing):
    tenant_billing.billing_status = "inactive"
    db.commit()
    state = get_tenant_billing_state(db, tenant.id)
    assert state["is_active"] is False
    assert state["should_block"] is False


def test_billing_state_incomplete(db, tenant, tenant_billing):
    tenant_billing.billing_status = "incomplete"
    db.commit()
    state = get_tenant_billing_state(db, tenant.id)
    assert state["should_block"] is False


def test_billing_state_past_due_grace_valid(db, tenant, tenant_billing):
    tenant_billing.billing_status = "past_due"
    tenant_billing.grace_until = datetime.now(timezone.utc) + timedelta(days=3)
    db.commit()
    state = get_tenant_billing_state(db, tenant.id)
    assert state["is_grace"] is True
    assert state["should_block"] is False
    assert state["reason"] is None


def test_billing_state_past_due_grace_expired(db, tenant, tenant_billing):
    tenant_billing.billing_status = "past_due"
    tenant_billing.grace_until = datetime.now(timezone.utc) - timedelta(days=1)
    db.commit()
    state = get_tenant_billing_state(db, tenant.id)
    assert state["is_grace"] is False
    assert state["should_block"] is True
    assert "past due" in (state["reason"] or "").lower()


def test_billing_state_canceled(db, tenant, tenant_billing):
    tenant_billing.billing_status = "canceled"
    db.commit()
    state = get_tenant_billing_state(db, tenant.id)
    assert state["should_block"] is True
    assert state["reason"] is not None


def test_billing_state_override_force_active(db, tenant, tenant_billing):
    tenant_billing.billing_status = "past_due"
    tenant_billing.grace_until = None
    tenant_billing.billing_override_status = "force_active"
    tenant_billing.billing_override_reason = "Suporte"
    db.commit()
    state = get_tenant_billing_state(db, tenant.id)
    assert state["is_active"] is True
    assert state["should_block"] is False
    assert state["reason"] == "Suporte"


def test_billing_state_override_force_blocked(db, tenant, tenant_billing):
    tenant_billing.billing_status = "active"
    tenant_billing.billing_override_status = "force_blocked"
    tenant_billing.billing_override_reason = "Financeiro pendente"
    db.commit()
    state = get_tenant_billing_state(db, tenant.id)
    assert state["is_active"] is False
    assert state["should_block"] is True
    assert "Financeiro" in (state["reason"] or "")


def test_billing_state_no_tenant(db):
    state = get_tenant_billing_state(db, None)
    assert state["status"] == "inactive"
    assert state["should_block"] is False


def test_check_billing_not_blocked_raises_when_blocked(db, tenant, tenant_billing):
    tenant_billing.billing_status = "canceled"
    db.commit()
    with pytest.raises(HTTPException) as exc_info:
        check_billing_not_blocked(db, tenant.id)
    assert exc_info.value.status_code == 402


def test_check_billing_not_blocked_passes_when_active(db, tenant, tenant_billing):
    tenant_billing.billing_status = "active"
    db.commit()
    check_billing_not_blocked(db, tenant.id)


def test_check_billing_not_blocked_passes_when_no_billing(db, tenant):
    check_billing_not_blocked(db, tenant.id)


def test_check_billing_not_blocked_passes_when_override_active(db, tenant, tenant_billing):
    tenant_billing.billing_status = "canceled"
    tenant_billing.billing_override_status = "force_active"
    db.commit()
    check_billing_not_blocked(db, tenant.id)


@pytest.fixture
def plan_with_limits(db):
    p = Plan(key="test", name="Test", status="active")
    db.add(p)
    db.commit()
    db.refresh(p)
    db.add(PlanLimit(plan_id=p.id, limit_key="max_contacts", limit_value=10))
    db.add(PlanLimit(plan_id=p.id, limit_key="max_agents", limit_value=5))
    db.commit()
    return p


@pytest.fixture
def tenant_user(db, tenant):
    u = User(email="u@test.com", password_hash="h", tenant_id=tenant.id)
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def tenant_with_plan(db, tenant, plan_with_limits):
    db.add(TenantPlan(tenant_id=tenant.id, plan_id=plan_with_limits.id, status="active"))
    db.commit()
    return tenant


def test_usage_alerts_ok(db, tenant_with_plan):
    alerts = get_tenant_usage_alerts(db, tenant_with_plan.id)
    assert "contacts" in alerts
    assert alerts["contacts"]["level"] == "ok"
    assert alerts["contacts"]["percent"] == 0.0


def test_usage_alerts_warning(db, tenant_with_plan, tenant_user):
    for _ in range(8):
        t = Thread(
            tenant_id=tenant_with_plan.id,
            user_id=tenant_user.id,
            title="T",
            external_user_phone="+5511999999999",
            human_takeover=False,
        )
        db.add(t)
        db.flush()
        db.add(Contact(tenant_id=tenant_with_plan.id, thread_id=t.id, user_id=tenant_user.id))
    db.commit()
    alerts = get_tenant_usage_alerts(db, tenant_with_plan.id)
    assert alerts["contacts"]["level"] == "warning"
    assert alerts["contacts"]["percent"] >= 80


def test_usage_alerts_critical(db, tenant_with_plan, tenant_user):
    for _ in range(12):
        t = Thread(
            tenant_id=tenant_with_plan.id,
            user_id=tenant_user.id,
            title="T",
            external_user_phone="+5511999999999",
            human_takeover=False,
        )
        db.add(t)
        db.flush()
        db.add(Contact(tenant_id=tenant_with_plan.id, thread_id=t.id, user_id=tenant_user.id))
    db.commit()
    alerts = get_tenant_usage_alerts(db, tenant_with_plan.id)
    assert alerts["contacts"]["level"] == "critical"
    assert alerts["contacts"]["percent"] >= 100
    assert alerts["contacts"]["message"] is not None
