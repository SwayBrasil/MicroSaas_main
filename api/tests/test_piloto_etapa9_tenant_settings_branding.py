"""
Testes Etapa 9 (piloto): tenant settings e branding em /me.
GET /tenant/settings cria registro se não existir; PATCH parcial; smtp_password nunca no response;
/me usa TenantSettings como fonte principal de branding.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, User, Tenant, TenantSettings, TenantPlan, Plan
from app.main import app
from app.db import get_db
from app.auth import hash_password, create_token
from sqlalchemy.pool import StaticPool

TEST_DB_URL = "sqlite:///:memory:"
engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False}, poolclass=StaticPool)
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
def plan(db):
    p = Plan(key="starter", name="Starter", status="active")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


@pytest.fixture
def tenant(db, plan):
    t = Tenant(name="BrandTenant", slug="brand-tenant", status="active")
    db.add(t)
    db.flush()
    db.add(TenantPlan(tenant_id=t.id, plan_id=plan.id, status="active"))
    db.commit()
    db.refresh(t)
    return t


@pytest.fixture
def tenant_admin_user(db, tenant):
    u = User(
        email="ta@brand.com",
        password_hash=hash_password("x"),
        tenant_id=tenant.id,
        role="tenant_admin",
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


def test_get_settings_creates_record_if_missing(db, tenant, tenant_admin_user):
    """GET /tenant/settings cria TenantSettings se não existir."""
    assert db.query(TenantSettings).filter(TenantSettings.tenant_id == tenant.id).first() is None
    client = _client(db)
    token = create_token(tenant_admin_user.id, tenant_admin_user.tenant_id)
    resp = client.get("/tenant/settings", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    row = db.query(TenantSettings).filter(TenantSettings.tenant_id == tenant.id).first()
    assert row is not None
    app.dependency_overrides.pop(get_db, None)


def test_patch_settings_partial(db, tenant, tenant_admin_user):
    """PATCH /tenant/settings atualiza apenas campos enviados."""
    row = TenantSettings(tenant_id=tenant.id, brand_name="Old", smtp_host="old.example.com")
    db.add(row)
    db.commit()
    db.refresh(row)
    client = _client(db)
    token = create_token(tenant_admin_user.id, tenant_admin_user.tenant_id)
    resp = client.patch(
        "/tenant/settings",
        json={"brand_name": "NewName"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json().get("brand_name") == "NewName"
    assert resp.json().get("smtp_host") == "old.example.com"
    db.refresh(row)
    assert row.brand_name == "NewName"
    assert row.smtp_host == "old.example.com"
    app.dependency_overrides.pop(get_db, None)


def test_smtp_password_never_in_response(db, tenant, tenant_admin_user):
    """smtp_password nunca aparece na resposta de GET/PATCH settings."""
    row = TenantSettings(tenant_id=tenant.id)
    row.smtp_password = "secret123"
    db.add(row)
    db.commit()
    db.refresh(row)
    client = _client(db)
    token = create_token(tenant_admin_user.id, tenant_admin_user.tenant_id)
    get_resp = client.get("/tenant/settings", headers={"Authorization": f"Bearer {token}"})
    assert get_resp.status_code == 200
    assert "smtp_password" not in get_resp.json()
    patch_resp = client.patch(
        "/tenant/settings",
        json={"brand_name": "X"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert patch_resp.status_code == 200
    assert "smtp_password" not in patch_resp.json()
    app.dependency_overrides.pop(get_db, None)


def test_me_returns_branding_from_tenant_settings(db, tenant, tenant_admin_user):
    """Branding salvo em TenantSettings aparece em GET /me como fonte principal."""
    row = TenantSettings(
        tenant_id=tenant.id,
        brand_name="Marca Piloto",
        primary_color="#ff0000",
    )
    db.add(row)
    db.commit()
    client = _client(db)
    token = create_token(tenant_admin_user.id, tenant_admin_user.tenant_id)
    resp = client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    data = resp.json()
    assert data.get("tenant") is not None
    branding = data["tenant"].get("branding")
    assert branding is not None
    assert branding.get("title") == "Marca Piloto"
    assert branding.get("primary_color") == "#ff0000"
    app.dependency_overrides.pop(get_db, None)


def test_me_returns_null_branding_when_tenant_settings_empty(db, tenant, tenant_admin_user):
    """Quando TenantSettings não tem branding, /me pode retornar tenant com branding null."""
    row = TenantSettings(tenant_id=tenant.id)
    db.add(row)
    db.commit()
    client = _client(db)
    token = create_token(tenant_admin_user.id, tenant_admin_user.tenant_id)
    resp = client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    data = resp.json()
    assert data.get("tenant") is not None
    # branding pode ser null ou objeto vazio
    branding = data["tenant"].get("branding")
    assert branding is None or (isinstance(branding, dict) and not any(
        branding.get(k) for k in ("title", "company_name", "logo_url", "primary_color") if branding
    ))
    app.dependency_overrides.pop(get_db, None)
