"""
Testes Etapa 9 (piloto): agents — complementar test_tenant_agents_etapa3.
Cobre: member 403 em editar/desativar/reativar; agent inativo permanece no banco e na listagem.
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
def tenant(db):
    p = _seed_plan(db)
    t = Tenant(name="T1", slug="t1", status="active")
    db.add(t)
    db.flush()
    db.add(TenantPlan(tenant_id=t.id, plan_id=p.id, status="active"))
    db.add(TenantSettings(tenant_id=t.id))
    db.add(TenantFeature(tenant_id=t.id, feature_key="chat", enabled=True))
    db.commit()
    db.refresh(t)
    return t


@pytest.fixture
def tenant_admin_user(db, tenant):
    u = User(
        email="ta@t.com",
        password_hash=hash_password("x"),
        tenant_id=tenant.id,
        role="tenant_admin",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def member_user(db, tenant):
    u = User(
        email="m@t.com",
        password_hash=hash_password("x"),
        tenant_id=tenant.id,
        role="member",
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


def test_member_cannot_edit_agent(db, tenant, member_user):
    """Member não pode editar agent (PATCH) — 403."""
    ag = Agent(tenant_id=tenant.id, name="A1", slug="a1", is_active=True)
    db.add(ag)
    db.commit()
    db.refresh(ag)
    client = _client(db)
    token = create_token(member_user.id, member_user.tenant_id)
    resp = client.patch(
        f"/admin/tenants/{tenant.id}/agents/{ag.id}",
        json={"name": "Hacked"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403
    app.dependency_overrides.pop(get_db, None)


def test_member_cannot_deactivate_agent(db, tenant, member_user):
    """Member não pode desativar agent — 403."""
    ag = Agent(tenant_id=tenant.id, name="A1", slug="a1", is_active=True)
    db.add(ag)
    db.commit()
    db.refresh(ag)
    client = _client(db)
    token = create_token(member_user.id, member_user.tenant_id)
    resp = client.patch(
        f"/admin/tenants/{tenant.id}/agents/{ag.id}/deactivate",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403
    app.dependency_overrides.pop(get_db, None)


def test_member_cannot_reactivate_agent(db, tenant, member_user):
    """Member não pode reativar agent — 403."""
    ag = Agent(tenant_id=tenant.id, name="A1", slug="a1", is_active=False)
    db.add(ag)
    db.commit()
    db.refresh(ag)
    client = _client(db)
    token = create_token(member_user.id, member_user.tenant_id)
    resp = client.patch(
        f"/admin/tenants/{tenant.id}/agents/{ag.id}/reactivate",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403
    app.dependency_overrides.pop(get_db, None)


def test_inactive_agent_still_in_db_after_deactivate(db, tenant, tenant_admin_user):
    """Desativar agent: registro permanece no banco com is_active=False."""
    ag = Agent(tenant_id=tenant.id, name="ToDeact", slug="td", is_active=True)
    db.add(ag)
    db.commit()
    db.refresh(ag)
    aid = ag.id
    client = _client(db)
    token = create_token(tenant_admin_user.id, tenant_admin_user.tenant_id)
    resp = client.patch(
        f"/admin/tenants/{tenant.id}/agents/{aid}/deactivate",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json().get("is_active") is False
    still = db.get(Agent, aid)
    assert still is not None
    assert still.is_active is False
    app.dependency_overrides.pop(get_db, None)


def test_inactive_agent_appears_in_list(db, tenant, tenant_admin_user):
    """Listagem de agents inclui inativos; is_active refletido."""
    ag1 = Agent(tenant_id=tenant.id, name="Active", slug="act", is_active=True)
    ag2 = Agent(tenant_id=tenant.id, name="Inactive", slug="inact", is_active=False)
    db.add_all([ag1, ag2])
    db.commit()
    client = _client(db)
    token = create_token(tenant_admin_user.id, tenant_admin_user.tenant_id)
    resp = client.get(f"/admin/tenants/{tenant.id}/agents", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    data = resp.json()
    names = {a["name"]: a for a in data}
    assert "Active" in names and names["Active"]["is_active"] is True
    assert "Inactive" in names and names["Inactive"]["is_active"] is False
    app.dependency_overrides.pop(get_db, None)
