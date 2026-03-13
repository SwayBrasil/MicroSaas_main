"""
Testes Etapa 3: criação de tenant (POST /admin/tenants), gestão de agents (list/create/update/deactivate).
Permissões: platform_admin cria tenant; require_can_manage_tenant para agents.
Rodar: cd api && pytest tests/test_tenant_agents_etapa3.py -v
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import (
    Base,
    User,
    Tenant,
    TenantPlan,
    TenantFeature,
    TenantSettings,
    Plan,
    PlanFeature,
    PlanLimit,
    Agent,
)
from app.auth import hash_password, create_token
from sqlalchemy.pool import StaticPool

TEST_DB_URL = "sqlite:///:memory:"
engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False}, poolclass=StaticPool)
Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _seed_plan_starter(db):
    """Cria plano starter com features e limits mínimos."""
    plan = Plan(key="starter", name="Starter", status="active")
    db.add(plan)
    db.flush()
    for fk in ["chat", "crm", "stats"]:
        db.add(PlanFeature(plan_id=plan.id, feature_key=fk, enabled=True))
    db.add(PlanLimit(plan_id=plan.id, limit_key="max_agents", limit_value=2))
    db.add(PlanLimit(plan_id=plan.id, limit_key="max_internal_users", limit_value=5))
    db.commit()
    db.refresh(plan)
    return plan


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
def plan_starter(db):
    return _seed_plan_starter(db)


@pytest.fixture
def tenant_a(db, plan_starter):
    t = Tenant(name="Tenant A", slug="tenant-a", status="active")
    db.add(t)
    db.flush()
    db.add(TenantPlan(tenant_id=t.id, plan_id=plan_starter.id, status="active"))
    db.add(TenantSettings(tenant_id=t.id))
    for fk in ["chat", "crm"]:
        db.add(TenantFeature(tenant_id=t.id, feature_key=fk, enabled=True))
    db.commit()
    db.refresh(t)
    return t


@pytest.fixture
def platform_admin_user(db, tenant_a):
    u = User(
        email="pa@test.com",
        password_hash=hash_password("secret"),
        tenant_id=tenant_a.id,
        role="platform_admin",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def tenant_admin_user(db, tenant_a):
    u = User(
        email="ta@test.com",
        password_hash=hash_password("secret"),
        tenant_id=tenant_a.id,
        role="tenant_admin",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def member_user(db, tenant_a):
    u = User(
        email="member@test.com",
        password_hash=hash_password("secret"),
        tenant_id=tenant_a.id,
        role="member",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def tenant_b(db, plan_starter):
    """Segundo tenant para testar isolamento (tenant_admin não pode gerenciar tenant_b)."""
    t = Tenant(name="Tenant B", slug="tenant-b", status="active")
    db.add(t)
    db.flush()
    db.add(TenantPlan(tenant_id=t.id, plan_id=plan_starter.id, status="active"))
    db.add(TenantSettings(tenant_id=t.id))
    db.add(TenantFeature(tenant_id=t.id, feature_key="chat", enabled=True))
    db.commit()
    db.refresh(t)
    return t


def _client_with_db(app, db_session):
    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[app.dependency_overrides.get.__wrapped__] = None
    from app.db import get_db
    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)


def test_create_tenant_success(db, plan_starter, platform_admin_user):
    """POST /admin/tenants cria tenant com plano starter e retorna 201."""
    from app.main import app
    from app.db import get_db

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    token = create_token(platform_admin_user.id, platform_admin_user.tenant_id)
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.post(
        "/admin/tenants",
        json={"name": "Novo Tenant", "slug": "novo-tenant", "plan_key": "starter"},
        headers=headers,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Novo Tenant"
    assert data["slug"] == "novo-tenant"
    assert data["id"] > 0

    # Tenant, TenantPlan, TenantFeature, TenantSettings criados
    from app.models import Tenant as T
    t = db.query(T).filter(T.slug == "novo-tenant").first()
    assert t is not None
    assert t.name == "Novo Tenant"
    tp = db.query(TenantPlan).filter(TenantPlan.tenant_id == t.id).first()
    assert tp is not None
    assert tp.plan_id == plan_starter.id
    ts = db.query(TenantSettings).filter(TenantSettings.tenant_id == t.id).first()
    assert ts is not None
    app.dependency_overrides.pop(get_db, None)


def test_create_tenant_with_admin_user(db, plan_starter, platform_admin_user):
    """POST /admin/tenants com admin_email e admin_password cria primeiro usuário tenant_admin."""
    from app.main import app
    from app.db import get_db

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    token = create_token(platform_admin_user.id, platform_admin_user.tenant_id)
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.post(
        "/admin/tenants",
        json={
            "name": "Com Admin",
            "slug": "com-admin",
            "plan_key": "starter",
            "admin_email": "admin@novo.com",
            "admin_password": "senha123",
        },
        headers=headers,
    )
    assert resp.status_code == 201
    t = db.query(Tenant).filter(Tenant.slug == "com-admin").first()
    assert t is not None
    admin = db.query(User).filter(User.email == "admin@novo.com").first()
    assert admin is not None
    assert admin.tenant_id == t.id
    assert admin.role == "tenant_admin"
    app.dependency_overrides.pop(get_db, None)


def test_create_tenant_duplicate_slug(db, plan_starter, platform_admin_user, tenant_a):
    """POST /admin/tenants com slug já existente retorna 400."""
    from app.main import app
    from app.db import get_db

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    token = create_token(platform_admin_user.id, platform_admin_user.tenant_id)
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.post(
        "/admin/tenants",
        json={"name": "Outro", "slug": tenant_a.slug, "plan_key": "starter"},
        headers=headers,
    )
    assert resp.status_code == 400
    detail = resp.json().get("detail") or ""
    if isinstance(detail, list):
        detail = " ".join(str(x) for x in detail)
    assert "slug" in detail.lower()
    app.dependency_overrides.pop(get_db, None)


def test_create_tenant_plan_not_found(db, platform_admin_user, tenant_a):
    """POST /admin/tenants com plan_key inexistente retorna 400."""
    from app.main import app
    from app.db import get_db

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    token = create_token(platform_admin_user.id, platform_admin_user.tenant_id)
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.post(
        "/admin/tenants",
        json={"name": "X", "slug": "x-tenant", "plan_key": "nonexistent"},
        headers=headers,
    )
    assert resp.status_code == 400
    app.dependency_overrides.pop(get_db, None)


def test_list_agents(db, tenant_a, tenant_admin_user):
    """GET /admin/tenants/{id}/agents retorna lista de agents do tenant."""
    from app.main import app
    from app.db import get_db

    ag = Agent(tenant_id=tenant_a.id, name="Agent 1", slug="ag1", is_active=True)
    db.add(ag)
    db.commit()
    db.refresh(ag)

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    token = create_token(tenant_admin_user.id, tenant_admin_user.tenant_id)
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.get(f"/admin/tenants/{tenant_a.id}/agents", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) >= 1
    names = [a["name"] for a in data]
    assert "Agent 1" in names
    app.dependency_overrides.pop(get_db, None)


def test_create_agent(db, tenant_a, tenant_admin_user):
    """POST /admin/tenants/{id}/agents cria agent e retorna 201."""
    from app.main import app
    from app.db import get_db

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    token = create_token(tenant_admin_user.id, tenant_admin_user.tenant_id)
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.post(
        f"/admin/tenants/{tenant_a.id}/agents",
        json={"name": "Novo Agent", "slug": "novo-ag"},
        headers=headers,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Novo Agent"
    assert data["slug"] == "novo-ag"
    assert data["tenant_id"] == tenant_a.id
    assert data.get("is_active", True) is True

    ag = db.query(Agent).filter(Agent.tenant_id == tenant_a.id, Agent.slug == "novo-ag").first()
    assert ag is not None
    app.dependency_overrides.pop(get_db, None)


def test_update_agent(db, tenant_a, tenant_admin_user):
    """PATCH /admin/tenants/{id}/agents/{agent_id} atualiza agent."""
    from app.main import app
    from app.db import get_db

    ag = Agent(
        tenant_id=tenant_a.id,
        name="Original",
        slug="orig",
        whatsapp_phone_e164=None,
        is_active=True,
    )
    db.add(ag)
    db.commit()
    db.refresh(ag)

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    token = create_token(tenant_admin_user.id, tenant_admin_user.tenant_id)
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.patch(
        f"/admin/tenants/{tenant_a.id}/agents/{ag.id}",
        json={"name": "Updated", "whatsapp_phone_e164": "+5511999999999"},
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["name"] == "Updated"
    assert data["whatsapp_phone_e164"] == "+5511999999999"

    db.refresh(ag)
    assert ag.name == "Updated"
    app.dependency_overrides.pop(get_db, None)


def test_deactivate_agent(db, tenant_a, tenant_admin_user):
    """PATCH .../agents/{id}/deactivate seta is_active=False sem apagar registro."""
    from app.main import app
    from app.db import get_db

    ag = Agent(tenant_id=tenant_a.id, name="To Deactivate", slug="deact", is_active=True)
    db.add(ag)
    db.commit()
    db.refresh(ag)

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    token = create_token(tenant_admin_user.id, tenant_admin_user.tenant_id)
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.patch(
        f"/admin/tenants/{tenant_a.id}/agents/{ag.id}/deactivate",
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json().get("is_active") is False

    db.refresh(ag)
    assert ag.is_active is False
    app.dependency_overrides.pop(get_db, None)


def test_reactivate_agent(db, tenant_a, tenant_admin_user):
    """PATCH .../agents/{id}/reactivate seta is_active=True."""
    from app.main import app
    from app.db import get_db

    ag = Agent(tenant_id=tenant_a.id, name="To Reactivate", slug="react", is_active=False)
    db.add(ag)
    db.commit()
    db.refresh(ag)

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    token = create_token(tenant_admin_user.id, tenant_admin_user.tenant_id)
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.patch(
        f"/admin/tenants/{tenant_a.id}/agents/{ag.id}/reactivate",
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json().get("is_active") is True
    app.dependency_overrides.pop(get_db, None)


def test_agent_other_tenant_forbidden(db, tenant_a, tenant_b, tenant_admin_user):
    """tenant_admin do tenant_a não pode acessar agents do tenant_b (404 ou 403)."""
    from app.main import app
    from app.db import get_db

    ag_b = Agent(tenant_id=tenant_b.id, name="Agent B", slug="ag-b", is_active=True)
    db.add(ag_b)
    db.commit()
    db.refresh(ag_b)

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    token = create_token(tenant_admin_user.id, tenant_admin_user.tenant_id)
    headers = {"Authorization": f"Bearer {token}"}

    # Listar agents do tenant_b com user do tenant_a: require_can_manage_tenant só permite próprio tenant para não-PA
    resp = client.get(f"/admin/tenants/{tenant_b.id}/agents", headers=headers)
    assert resp.status_code in (403, 404)

    resp2 = client.get(f"/admin/tenants/{tenant_b.id}/agents/{ag_b.id}", headers=headers)
    assert resp2.status_code in (403, 404)
    app.dependency_overrides.pop(get_db, None)


def test_member_cannot_manage_agents(db, tenant_a, member_user):
    """Usuário member não pode listar/criar agents (403)."""
    from app.main import app
    from app.db import get_db

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    token = create_token(member_user.id, member_user.tenant_id)
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.get(f"/admin/tenants/{tenant_a.id}/agents", headers=headers)
    assert resp.status_code == 403

    resp2 = client.post(
        f"/admin/tenants/{tenant_a.id}/agents",
        json={"name": "X", "slug": "x"},
        headers=headers,
    )
    assert resp2.status_code == 403
    app.dependency_overrides.pop(get_db, None)


def test_platform_admin_can_create_tenant_and_manage_any_tenant_agents(db, plan_starter, platform_admin_user, tenant_b):
    """platform_admin pode criar tenant e gerenciar agents de qualquer tenant."""
    from app.main import app
    from app.db import get_db

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    token = create_token(platform_admin_user.id, platform_admin_user.tenant_id)
    headers = {"Authorization": f"Bearer {token}"}

    # Criar tenant
    r1 = client.post(
        "/admin/tenants",
        json={"name": "PA Tenant", "slug": "pa-tenant", "plan_key": "starter"},
        headers=headers,
    )
    assert r1.status_code == 201

    # Listar agents do tenant_b (outro tenant)
    r2 = client.get(f"/admin/tenants/{tenant_b.id}/agents", headers=headers)
    assert r2.status_code == 200

    # Criar agent no tenant_b
    r3 = client.post(
        f"/admin/tenants/{tenant_b.id}/agents",
        json={"name": "Agent by PA", "slug": "by-pa"},
        headers=headers,
    )
    assert r3.status_code == 201
    app.dependency_overrides.pop(get_db, None)
