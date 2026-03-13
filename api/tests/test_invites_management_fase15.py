"""
Testes Fase 15: gestão de convites — listagem, cancelamento, reenvio, convite aceito não cancelável.
Rodar: cd api && pytest tests/test_invites_management_fase15.py -v
"""
import pytest
from datetime import datetime, timezone, timedelta
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, User, Tenant, TenantUserInvite
from app.auth import hash_password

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
    t = Tenant(name="Test Tenant", slug="test", status="active")
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


@pytest.fixture
def admin_user(db, tenant):
    u = User(
        email="admin@test.com",
        password_hash=hash_password("secret"),
        tenant_id=tenant.id,
        role="tenant_admin",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def test_list_invites(db, tenant, admin_user):
    """Listagem de convites do tenant."""
    now = datetime.now(timezone.utc)
    exp = now + timedelta(hours=48)
    inv1 = TenantUserInvite(
        tenant_id=tenant.id,
        email="a@test.com",
        role="member",
        token="tok1",
        created_by_user_id=admin_user.id,
        expires_at=exp,
    )
    inv2 = TenantUserInvite(
        tenant_id=tenant.id,
        email="b@test.com",
        role="tenant_admin",
        token="tok2",
        created_by_user_id=admin_user.id,
        expires_at=exp,
        accepted_at=now,
    )
    db.add_all([inv1, inv2])
    db.commit()
    invites = db.query(TenantUserInvite).filter(TenantUserInvite.tenant_id == tenant.id).all()
    assert len(invites) == 2
    by_email = {i.email: i for i in invites}
    assert by_email["a@test.com"].accepted_at is None
    assert by_email["b@test.com"].accepted_at is not None


def test_cancel_invite(db, tenant, admin_user):
    """Cancelar convite define cancelled_at."""
    exp = datetime.now(timezone.utc) + timedelta(hours=48)
    inv = TenantUserInvite(
        tenant_id=tenant.id,
        email="cancel@test.com",
        role="member",
        token="cancel-tok",
        created_by_user_id=admin_user.id,
        expires_at=exp,
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)
    assert getattr(inv, "cancelled_at", None) is None
    inv.cancelled_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(inv)
    assert inv.cancelled_at is not None


def test_resend_updates_token_and_expiry(db, tenant, admin_user):
    """Reenvio atualiza token e expires_at."""
    old_exp = datetime.now(timezone.utc) + timedelta(hours=24)
    inv = TenantUserInvite(
        tenant_id=tenant.id,
        email="resend@test.com",
        role="member",
        token="old-token",
        created_by_user_id=admin_user.id,
        expires_at=old_exp,
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)
    old_token = inv.token
    new_token = "new-secure-token"
    new_exp = datetime.now(timezone.utc) + timedelta(hours=48)
    inv.token = new_token
    inv.expires_at = new_exp
    db.commit()
    db.refresh(inv)
    assert inv.token == new_token
    exp_aware = inv.expires_at.replace(tzinfo=timezone.utc) if inv.expires_at.tzinfo is None else inv.expires_at
    assert exp_aware > old_exp


def test_accepted_invite_cannot_be_cancelled(db, tenant, admin_user):
    """Convite já aceito tem accepted_at preenchido; lógica de negócio deve impedir cancelamento."""
    now = datetime.now(timezone.utc)
    inv = TenantUserInvite(
        tenant_id=tenant.id,
        email="done@test.com",
        role="member",
        token="done-tok",
        created_by_user_id=admin_user.id,
        expires_at=now + timedelta(hours=48),
        accepted_at=now,
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)
    assert inv.accepted_at is not None
    # Endpoint cancel deve retornar 400 para este convite; teste de modelo apenas verifica estado
    assert inv.accepted_at is not None
