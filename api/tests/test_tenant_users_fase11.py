"""
Testes Fase 11: criação de usuário do tenant, limite max_internal_users, proteção último platform_admin.
Rodar: cd api && pytest tests/test_tenant_users_fase11.py -v
"""
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, User, Tenant, Plan, PlanLimit, TenantPlan
from app.auth import get_user_role, count_platform_admins
from app.plans import check_tenant_limit_internal_users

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


def test_count_platform_admins_zero(db):
    assert count_platform_admins(db) == 0


def test_count_platform_admins_one(db, tenant):
    u = User(email="pa@x.com", password_hash="h", tenant_id=tenant.id, role="platform_admin")
    db.add(u)
    db.commit()
    assert count_platform_admins(db) == 1


def test_count_platform_admins_two(db, tenant):
    for i, email in enumerate(["pa1@x.com", "pa2@x.com"]):
        u = User(email=email, password_hash="h", tenant_id=tenant.id, role="platform_admin")
        db.add(u)
    db.commit()
    assert count_platform_admins(db) == 2


def test_count_platform_admins_inbox_owner_fallback(db, tenant, monkeypatch):
    """Usuário com INBOX_OWNER_EMAIL e role null conta como platform_admin."""
    monkeypatch.setenv("INBOX_OWNER_EMAIL", "owner@sway.com")
    u = User(email="owner@sway.com", password_hash="h", tenant_id=tenant.id, role=None)
    db.add(u)
    db.commit()
    assert get_user_role(u) == "platform_admin"
    assert count_platform_admins(db) == 1


def test_count_platform_admins_mixed(db, tenant, monkeypatch):
    """Role explícito platform_admin + INBOX_OWNER sem role: contam 2."""
    monkeypatch.setenv("INBOX_OWNER_EMAIL", "owner@sway.com")
    u1 = User(email="owner@sway.com", password_hash="h", tenant_id=tenant.id, role=None)
    u2 = User(email="pa@x.com", password_hash="h", tenant_id=tenant.id, role="platform_admin")
    db.add_all([u1, u2])
    db.commit()
    assert count_platform_admins(db) == 2


def test_check_tenant_limit_internal_users_raises_when_at_limit(db, tenant):
    """Quando tenant já tem max_internal_users usuários, check_tenant_limit_internal_users levanta 403."""
    plan = Plan(key="tiny", name="Tiny", status="active")
    db.add(plan)
    db.commit()
    db.refresh(plan)
    pl = PlanLimit(plan_id=plan.id, limit_key="max_internal_users", limit_value=1)
    db.add(pl)
    db.add(TenantPlan(tenant_id=tenant.id, plan_id=plan.id, status="active"))
    u = User(email="one@x.com", password_hash="h", tenant_id=tenant.id, role="member")
    db.add(u)
    db.commit()
    with pytest.raises(HTTPException) as exc_info:
        check_tenant_limit_internal_users(db, tenant.id)
    assert exc_info.value.status_code == 403
    detail = exc_info.value.detail
    if isinstance(detail, dict):
        assert detail.get("error") == "plan_limit_reached"
        assert "message" in detail
    else:
        assert "max_internal_users" in (detail or "")
