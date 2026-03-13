"""
Testes Etapa 9 (piloto): permissões por role — tenant_admin só próprio tenant; member 403 em admin; platform_admin qualquer tenant.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, User, Tenant, Agent, TenantPlan, TenantSettings, TenantFeature, Plan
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
def tenant_a(db, plan):
    t = Tenant(name="Tenant A", slug="ta", status="active")
    db.add(t)
    db.flush()
    db.add(TenantPlan(tenant_id=t.id, plan_id=plan.id, status="active"))
    db.add(TenantSettings(tenant_id=t.id))
    db.add(TenantFeature(tenant_id=t.id, feature_key="chat", enabled=True))
    db.commit()
    db.refresh(t)
    return t


@pytest.fixture
def tenant_b(db, plan):
    t = Tenant(name="Tenant B", slug="tb", status="active")
    db.add(t)
    db.flush()
    db.add(TenantPlan(tenant_id=t.id, plan_id=plan.id, status="active"))
    db.add(TenantSettings(tenant_id=t.id))
    db.commit()
    db.refresh(t)
    return t


@pytest.fixture
def tenant_admin_a(db, tenant_a):
    u = User(
        email="ta@a.com",
        password_hash=hash_password("x"),
        tenant_id=tenant_a.id,
        role="tenant_admin",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def member_a(db, tenant_a):
    u = User(
        email="m@a.com",
        password_hash=hash_password("x"),
        tenant_id=tenant_a.id,
        role="member",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def platform_admin(db, tenant_a):
    u = User(
        email="pa@platform.com",
        password_hash=hash_password("x"),
        tenant_id=tenant_a.id,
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


def test_tenant_admin_access_own_tenant(db, tenant_a, tenant_admin_a):
    """tenant_admin acessa detalhe e agents do próprio tenant."""
    client = _client(db)
    token = create_token(tenant_admin_a.id, tenant_admin_a.tenant_id)
    resp = client.get(
        f"/admin/tenants/{tenant_a.id}/setup-status",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    resp2 = client.get(
        f"/admin/tenants/{tenant_a.id}/agents",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp2.status_code == 200
    app.dependency_overrides.pop(get_db, None)


def test_tenant_admin_cannot_access_other_tenant(db, tenant_a, tenant_b, tenant_admin_a):
    """tenant_admin do tenant_a não acessa tenant_b (403 ou 404)."""
    client = _client(db)
    token = create_token(tenant_admin_a.id, tenant_admin_a.tenant_id)
    resp = client.get(
        f"/admin/tenants/{tenant_b.id}/setup-status",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code in (403, 404)
    resp2 = client.get(
        f"/admin/tenants/{tenant_b.id}/agents",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp2.status_code in (403, 404)
    app.dependency_overrides.pop(get_db, None)


def test_member_403_admin_routes(db, tenant_a, member_a):
    """Member recebe 403 em rotas administrativas do tenant."""
    client = _client(db)
    token = create_token(member_a.id, member_a.tenant_id)
    resp = client.get(
        f"/admin/tenants/{tenant_a.id}/agents",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403
    resp2 = client.get(
        f"/admin/tenants/{tenant_a.id}/invites",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp2.status_code == 403
    app.dependency_overrides.pop(get_db, None)


def test_member_403_platform_admin_routes(db, member_a):
    """Member recebe 403 em rotas de platform admin (lista de tenants)."""
    client = _client(db)
    token = create_token(member_a.id, member_a.tenant_id)
    resp = client.get("/admin/tenants", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 403
    app.dependency_overrides.pop(get_db, None)


def test_member_access_normal_routes(db, tenant_a, member_a):
    """Member acessa rotas normais autenticadas (ex: /me)."""
    client = _client(db)
    token = create_token(member_a.id, member_a.tenant_id)
    resp = client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert resp.json().get("email") == member_a.email
    app.dependency_overrides.pop(get_db, None)


def test_platform_admin_access_any_tenant(db, tenant_a, tenant_b, platform_admin):
    """platform_admin acessa qualquer tenant."""
    client = _client(db)
    token = create_token(platform_admin.id, platform_admin.tenant_id)
    r1 = client.get(
        f"/admin/tenants/{tenant_a.id}/setup-status",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r1.status_code == 200
    r2 = client.get(
        f"/admin/tenants/{tenant_b.id}/setup-status",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r2.status_code == 200
    r3 = client.get("/admin/tenants", headers={"Authorization": f"Bearer {token}"})
    assert r3.status_code == 200
    app.dependency_overrides.pop(get_db, None)


def test_platform_admin_create_tenant(db, plan, platform_admin):
    """platform_admin pode criar tenant."""
    client = _client(db)
    token = create_token(platform_admin.id, platform_admin.tenant_id)
    resp = client.post(
        "/admin/tenants",
        json={"name": "New by PA", "slug": "new-by-pa", "plan_key": "starter"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    app.dependency_overrides.pop(get_db, None)
