"""
Testes Etapa 9 (piloto): setup-status e go-live-check.
Cenários: tenant recém-criado, com branding, com agent ativo, SMTP, usuário extra, convite, atividade.
"""
import pytest
from datetime import datetime, timezone, timedelta
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import (
    Base, User, Tenant, TenantSettings, TenantPlan, TenantFeature, Plan,
    Agent, TenantUserInvite, Thread, Contact, Message,
)
from app.main import app
from app.db import get_db
from app.auth import hash_password, create_token
from sqlalchemy.pool import StaticPool

TEST_DB_URL = "sqlite:///:memory:"
engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False}, poolclass=StaticPool)
Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _seed_plan(db):
    p = Plan(key="starter", name="Starter", status="active")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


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
def plan(db):
    return _seed_plan(db)


@pytest.fixture
def tenant_fresh(db, plan):
    """Tenant recém-criado: só plano e settings vazio."""
    t = Tenant(name="Fresh", slug="fresh", status="active")
    db.add(t)
    db.flush()
    db.add(TenantPlan(tenant_id=t.id, plan_id=plan.id, status="active"))
    db.add(TenantSettings(tenant_id=t.id))
    db.add(TenantFeature(tenant_id=t.id, feature_key="chat", enabled=True))
    db.commit()
    db.refresh(t)
    return t


@pytest.fixture
def platform_admin(db, tenant_fresh):
    u = User(
        email="pa@test.com",
        password_hash=hash_password("x"),
        tenant_id=tenant_fresh.id,
        role="platform_admin",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _client(db_session):
    def override_get_db():
        try:
            yield db_session
        finally:
            pass
    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)


def test_setup_status_fresh_tenant(db, tenant_fresh, platform_admin):
    """Tenant recém-criado: branding_configured, has_active_agent, etc. falsos ou mínimo."""
    client = _client(db)
    token = create_token(platform_admin.id, platform_admin.tenant_id)
    resp = client.get(
        f"/admin/tenants/{tenant_fresh.id}/setup-status",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["branding_configured"] is False
    assert data["has_active_agent"] is False
    assert data["has_extra_user"] is False
    assert data["invite_sent"] is False
    assert data["has_activity"] is False
    app.dependency_overrides.pop(get_db, None)


def test_setup_status_with_branding(db, tenant_fresh, platform_admin):
    """Tenant com branding em TenantSettings → branding_configured true."""
    ts = db.query(TenantSettings).filter(TenantSettings.tenant_id == tenant_fresh.id).first()
    ts.brand_name = "Marca"
    db.commit()
    client = _client(db)
    token = create_token(platform_admin.id, platform_admin.tenant_id)
    resp = client.get(
        f"/admin/tenants/{tenant_fresh.id}/setup-status",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["branding_configured"] is True
    app.dependency_overrides.pop(get_db, None)


def test_setup_status_with_active_agent(db, tenant_fresh, platform_admin):
    """Tenant com agent ativo → has_active_agent true."""
    ag = Agent(tenant_id=tenant_fresh.id, name="A1", slug="a1", is_active=True)
    db.add(ag)
    db.commit()
    client = _client(db)
    token = create_token(platform_admin.id, platform_admin.tenant_id)
    resp = client.get(
        f"/admin/tenants/{tenant_fresh.id}/setup-status",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["has_active_agent"] is True
    app.dependency_overrides.pop(get_db, None)


def test_setup_status_with_smtp(db, tenant_fresh, platform_admin):
    """Tenant com SMTP configurado → smtp_configured true."""
    ts = db.query(TenantSettings).filter(TenantSettings.tenant_id == tenant_fresh.id).first()
    ts.smtp_enabled = True
    ts.smtp_host = "smtp.example.com"
    ts.smtp_user = "user"
    db.commit()
    client = _client(db)
    token = create_token(platform_admin.id, platform_admin.tenant_id)
    resp = client.get(
        f"/admin/tenants/{tenant_fresh.id}/setup-status",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["smtp_configured"] is True
    app.dependency_overrides.pop(get_db, None)


def test_setup_status_has_extra_user(db, tenant_fresh, platform_admin):
    """Tenant com 2+ usuários → has_extra_user true."""
    u2 = User(
        email="u2@t.com",
        password_hash=hash_password("x"),
        tenant_id=tenant_fresh.id,
        role="member",
        is_active=True,
    )
    db.add(u2)
    db.commit()
    client = _client(db)
    token = create_token(platform_admin.id, platform_admin.tenant_id)
    resp = client.get(
        f"/admin/tenants/{tenant_fresh.id}/setup-status",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["has_extra_user"] is True
    app.dependency_overrides.pop(get_db, None)


def test_setup_status_invite_sent(db, tenant_fresh, platform_admin):
    """Tenant com pelo menos um convite → invite_sent true."""
    exp = datetime.now(timezone.utc) + timedelta(hours=48)
    inv = TenantUserInvite(
        tenant_id=tenant_fresh.id,
        email="invited@test.com",
        role="member",
        token="tok",
        created_by_user_id=platform_admin.id,
        expires_at=exp,
    )
    db.add(inv)
    db.commit()
    client = _client(db)
    token = create_token(platform_admin.id, platform_admin.tenant_id)
    resp = client.get(
        f"/admin/tenants/{tenant_fresh.id}/setup-status",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["invite_sent"] is True
    app.dependency_overrides.pop(get_db, None)


def test_setup_status_has_activity(db, tenant_fresh, platform_admin):
    """Tenant com thread ou mensagem → has_activity true."""
    ag = Agent(tenant_id=tenant_fresh.id, name="A1", slug="a1", is_active=True)
    db.add(ag)
    db.flush()
    th = Thread(
        user_id=platform_admin.id,
        tenant_id=tenant_fresh.id,
        agent_id=ag.id,
        title="T1",
    )
    db.add(th)
    db.commit()
    client = _client(db)
    token = create_token(platform_admin.id, platform_admin.tenant_id)
    resp = client.get(
        f"/admin/tenants/{tenant_fresh.id}/setup-status",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["has_activity"] is True
    app.dependency_overrides.pop(get_db, None)


def test_go_live_check_tenant_not_ready(db, tenant_fresh, platform_admin):
    """Go-live check: tenant sem agent/plan completo → ok false, warnings."""
    client = _client(db)
    token = create_token(platform_admin.id, platform_admin.tenant_id)
    resp = client.get(
        f"/admin/tenants/{tenant_fresh.id}/go-live-check",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["tenant_id"] == tenant_fresh.id
    assert data["has_plan"] is True
    assert data["has_active_agent"] is False
    assert isinstance(data["warnings"], list)
    app.dependency_overrides.pop(get_db, None)


def test_go_live_check_tenant_ready(db, tenant_fresh, platform_admin):
    """Go-live check: tenant com plano, agent ativo, usuário ativo → ok true quando não bloqueado."""
    ag = Agent(tenant_id=tenant_fresh.id, name="A1", slug="a1", is_active=True)
    db.add(ag)
    db.commit()
    client = _client(db)
    token = create_token(platform_admin.id, platform_admin.tenant_id)
    resp = client.get(
        f"/admin/tenants/{tenant_fresh.id}/go-live-check",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["has_plan"] is True
    assert data["has_active_agent"] is True
    assert data["has_active_user"] is True
    assert data["billing_blocked"] is False
    assert data["ok"] is True
    app.dependency_overrides.pop(get_db, None)
