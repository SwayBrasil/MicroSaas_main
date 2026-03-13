"""
Testes Fase 13: convites por e-mail, validação de token, aceitação.
Rodar: cd api && pytest tests/test_invites_fase13.py -v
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


def test_invite_model_creation(db, tenant, admin_user):
    """Criação de registro de convite com token e expiração."""
    expires_at = datetime.now(timezone.utc) + timedelta(hours=48)
    invite = TenantUserInvite(
        tenant_id=tenant.id,
        email="new@test.com",
        role="member",
        token="test-token-123",
        created_by_user_id=admin_user.id,
        expires_at=expires_at,
    )
    db.add(invite)
    db.commit()
    db.refresh(invite)
    assert invite.id is not None
    assert invite.email == "new@test.com"
    assert invite.role == "member"
    assert invite.accepted_at is None
    expires = invite.expires_at
    now_utc = datetime.now(timezone.utc)
    expires_aware = expires.replace(tzinfo=timezone.utc) if expires.tzinfo is None else expires
    assert expires_aware > now_utc


def test_invite_expired(db, tenant, admin_user):
    """Convite com expires_at no passado não é válido."""
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    invite = TenantUserInvite(
        tenant_id=tenant.id,
        email="expired@test.com",
        role="member",
        token="expired-token",
        created_by_user_id=admin_user.id,
        expires_at=past,
    )
    db.add(invite)
    db.commit()
    expires = invite.expires_at
    now_utc = datetime.now(timezone.utc)
    expires_aware = expires.replace(tzinfo=timezone.utc) if expires.tzinfo is None else expires
    assert expires_aware <= now_utc


def test_invite_accepted_at_set(db, tenant, admin_user):
    """accepted_at preenchido indica convite já usado."""
    now = datetime.now(timezone.utc)
    invite = TenantUserInvite(
        tenant_id=tenant.id,
        email="used@test.com",
        role="member",
        token="used-token",
        created_by_user_id=admin_user.id,
        expires_at=now + timedelta(hours=48),
        accepted_at=now,
    )
    db.add(invite)
    db.commit()
    db.refresh(invite)
    assert invite.accepted_at is not None
