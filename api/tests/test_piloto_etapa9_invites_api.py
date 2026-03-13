"""
Testes Etapa 9 (piloto): convites via API — criar, listar, cancelar, reenviar, aceitar.
Regras: aceito não cancela; cancelado não aceita/reenvia; pendente duplicado bloqueia; cancelado libera mesmo e-mail.
"""
import pytest
from datetime import datetime, timezone, timedelta
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import (
    Base, User, Tenant, TenantUserInvite, TenantPlan, TenantSettings, TenantFeature, Plan,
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
def tenant(db):
    p = _seed_plan(db)
    t = Tenant(name="InviteTenant", slug="inv-tenant", status="active")
    db.add(t)
    db.flush()
    db.add(TenantPlan(tenant_id=t.id, plan_id=p.id, status="active"))
    db.add(TenantSettings(tenant_id=t.id))
    db.add(TenantFeature(tenant_id=t.id, feature_key="chat", enabled=True))
    db.commit()
    db.refresh(t)
    return t


@pytest.fixture
def tenant_admin(db, tenant):
    u = User(
        email="ta@inv.com",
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


def test_create_invite_success(db, tenant, tenant_admin):
    """POST /admin/tenants/{id}/invites cria convite."""
    client = _client(db)
    token = create_token(tenant_admin.id, tenant_admin.tenant_id)
    resp = client.post(
        f"/admin/tenants/{tenant.id}/invites",
        json={"email": "new@example.com", "role": "member"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    invites = db.query(TenantUserInvite).filter(TenantUserInvite.tenant_id == tenant.id).all()
    assert len(invites) == 1
    assert invites[0].email == "new@example.com"
    assert invites[0].accepted_at is None
    assert getattr(invites[0], "cancelled_at", None) is None
    app.dependency_overrides.pop(get_db, None)


def test_list_invites(db, tenant, tenant_admin):
    """GET /admin/tenants/{id}/invites lista convites com status."""
    exp = datetime.now(timezone.utc) + timedelta(hours=48)
    inv = TenantUserInvite(
        tenant_id=tenant.id,
        email="list@test.com",
        role="member",
        token="tok-list",
        created_by_user_id=tenant_admin.id,
        expires_at=exp,
    )
    db.add(inv)
    db.commit()
    client = _client(db)
    token = create_token(tenant_admin.id, tenant_admin.tenant_id)
    resp = client.get(f"/admin/tenants/{tenant.id}/invites", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert any(i["email"] == "list@test.com" for i in data)
    assert any(i["status"] == "pending" for i in data)
    app.dependency_overrides.pop(get_db, None)


def test_cancel_invite_success(db, tenant, tenant_admin):
    """POST .../invites/{id}/cancel marca cancelled_at."""
    exp = datetime.now(timezone.utc) + timedelta(hours=48)
    inv = TenantUserInvite(
        tenant_id=tenant.id,
        email="cancel@test.com",
        role="member",
        token="tok-cancel",
        created_by_user_id=tenant_admin.id,
        expires_at=exp,
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)
    client = _client(db)
    token = create_token(tenant_admin.id, tenant_admin.tenant_id)
    resp = client.post(
        f"/admin/tenants/{tenant.id}/invites/{inv.id}/cancel",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    db.refresh(inv)
    assert getattr(inv, "cancelled_at", None) is not None
    app.dependency_overrides.pop(get_db, None)


def test_resend_invite_success(db, tenant, tenant_admin):
    """POST .../invites/{id}/resend atualiza token e expiração."""
    exp = datetime.now(timezone.utc) + timedelta(hours=48)
    inv = TenantUserInvite(
        tenant_id=tenant.id,
        email="resend@test.com",
        role="member",
        token="tok-old",
        created_by_user_id=tenant_admin.id,
        expires_at=exp,
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)
    old_token = inv.token
    client = _client(db)
    token = create_token(tenant_admin.id, tenant_admin.tenant_id)
    resp = client.post(
        f"/admin/tenants/{tenant.id}/invites/{inv.id}/resend",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    db.refresh(inv)
    assert inv.token != old_token
    app.dependency_overrides.pop(get_db, None)


def test_cancel_accepted_invite_forbidden(db, tenant, tenant_admin):
    """Convite aceito não pode ser cancelado — 400."""
    now = datetime.now(timezone.utc)
    exp = now + timedelta(hours=48)
    inv = TenantUserInvite(
        tenant_id=tenant.id,
        email="done@test.com",
        role="member",
        token="tok-done",
        created_by_user_id=tenant_admin.id,
        expires_at=exp,
        accepted_at=now,
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)
    client = _client(db)
    token = create_token(tenant_admin.id, tenant_admin.tenant_id)
    resp = client.post(
        f"/admin/tenants/{tenant.id}/invites/{inv.id}/cancel",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400
    app.dependency_overrides.pop(get_db, None)


def test_resend_cancelled_invite_forbidden(db, tenant, tenant_admin):
    """Convite cancelado não pode ser reenviado — 400."""
    now = datetime.now(timezone.utc)
    exp = now + timedelta(hours=48)
    inv = TenantUserInvite(
        tenant_id=tenant.id,
        email="cancelled@test.com",
        role="member",
        token="tok-canc",
        created_by_user_id=tenant_admin.id,
        expires_at=exp,
        cancelled_at=now,
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)
    client = _client(db)
    token = create_token(tenant_admin.id, tenant_admin.tenant_id)
    resp = client.post(
        f"/admin/tenants/{tenant.id}/invites/{inv.id}/resend",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400
    app.dependency_overrides.pop(get_db, None)


def test_duplicate_pending_invite_blocks(db, tenant, tenant_admin):
    """Convite pendente para mesmo e-mail bloqueia novo convite — 400."""
    exp = datetime.now(timezone.utc) + timedelta(hours=48)
    inv = TenantUserInvite(
        tenant_id=tenant.id,
        email="dup@test.com",
        role="member",
        token="tok-dup",
        created_by_user_id=tenant_admin.id,
        expires_at=exp,
    )
    db.add(inv)
    db.commit()
    client = _client(db)
    token = create_token(tenant_admin.id, tenant_admin.tenant_id)
    resp = client.post(
        f"/admin/tenants/{tenant.id}/invites",
        json={"email": "dup@test.com", "role": "member"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400
    assert "pending" in (resp.json().get("detail") or "").lower() or "already" in (resp.json().get("detail") or "").lower()
    app.dependency_overrides.pop(get_db, None)


def test_after_cancel_new_invite_same_email_allowed(db, tenant, tenant_admin):
    """Após cancelar convite, novo convite para mesmo e-mail é permitido."""
    now = datetime.now(timezone.utc)
    exp = now + timedelta(hours=48)
    inv = TenantUserInvite(
        tenant_id=tenant.id,
        email="reuse@test.com",
        role="member",
        token="tok-reuse",
        created_by_user_id=tenant_admin.id,
        expires_at=exp,
        cancelled_at=now,
    )
    db.add(inv)
    db.commit()
    client = _client(db)
    token = create_token(tenant_admin.id, tenant_admin.tenant_id)
    resp = client.post(
        f"/admin/tenants/{tenant.id}/invites",
        json={"email": "reuse@test.com", "role": "member"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    app.dependency_overrides.pop(get_db, None)


def test_accept_invite_creates_user(db, tenant, tenant_admin):
    """POST /auth/invite/{token}/accept cria usuário e marca accepted_at."""
    exp = datetime.now(timezone.utc) + timedelta(hours=48)
    inv = TenantUserInvite(
        tenant_id=tenant.id,
        email="accept@test.com",
        role="member",
        token="tok-accept",
        created_by_user_id=tenant_admin.id,
        expires_at=exp,
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)
    client = _client(db)
    resp = client.post(
        f"/auth/invite/{inv.token}/accept",
        json={"password": "newpass123"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "token" in data
    assert data.get("tenant_id") == tenant.id
    user = db.query(User).filter(User.email == "accept@test.com").first()
    assert user is not None
    assert user.tenant_id == tenant.id
    db.refresh(inv)
    assert inv.accepted_at is not None
    app.dependency_overrides.pop(get_db, None)


def test_accept_invite_invalid_token(db):
    """Aceitar com token inválido — 400."""
    client = _client(db)
    resp = client.post(
        "/auth/invite/invalid-token-xyz/accept",
        json={"password": "x"},
    )
    assert resp.status_code == 400
    app.dependency_overrides.pop(get_db, None)


def test_accept_invite_twice_rejected(db, tenant, tenant_admin):
    """Reutilizar token após aceitar — 400."""
    now = datetime.now(timezone.utc)
    exp = now + timedelta(hours=48)
    inv = TenantUserInvite(
        tenant_id=tenant.id,
        email="once@test.com",
        role="member",
        token="tok-once",
        created_by_user_id=tenant_admin.id,
        expires_at=exp,
        accepted_at=now,
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)
    client = _client(db)
    resp = client.post(
        f"/auth/invite/{inv.token}/accept",
        json={"password": "x"},
    )
    assert resp.status_code == 400
    app.dependency_overrides.pop(get_db, None)
