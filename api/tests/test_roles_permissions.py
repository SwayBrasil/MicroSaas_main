"""
Testes Fase 10: roles, get_user_role, require_platform_admin, require_tenant_admin, require_can_manage_tenant.
Rodar: cd api && pytest tests/test_roles_permissions.py -v
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, User, Tenant
from app.auth import get_user_role, VALID_ROLES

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


def test_get_user_role_platform_admin(db, tenant):
    u = User(email="admin@x.com", password_hash="h", tenant_id=tenant.id, role="platform_admin")
    db.add(u)
    db.commit()
    assert get_user_role(u) == "platform_admin"


def test_get_user_role_tenant_admin(db, tenant):
    u = User(email="ta@x.com", password_hash="h", tenant_id=tenant.id, role="tenant_admin")
    db.add(u)
    db.commit()
    assert get_user_role(u) == "tenant_admin"


def test_get_user_role_member(db, tenant):
    u = User(email="m@x.com", password_hash="h", tenant_id=tenant.id, role="member")
    db.add(u)
    db.commit()
    assert get_user_role(u) == "member"


def test_get_user_role_null_fallback(db, tenant):
    u = User(email="n@x.com", password_hash="h", tenant_id=tenant.id, role=None)
    db.add(u)
    db.commit()
    assert get_user_role(u) == "member"


def test_get_user_role_invalid_fallback(db, tenant):
    u = User(email="i@x.com", password_hash="h", tenant_id=tenant.id, role="invalid")
    db.add(u)
    db.commit()
    assert get_user_role(u) == "member"


def test_valid_roles():
    assert "platform_admin" in VALID_ROLES
    assert "tenant_admin" in VALID_ROLES
    assert "member" in VALID_ROLES
    assert len(VALID_ROLES) == 3


def test_get_user_role_inbox_owner_fallback(db, tenant, monkeypatch):
    """INBOX_OWNER_EMAIL sem role no DB retorna platform_admin (compatibilidade)."""
    monkeypatch.setenv("INBOX_OWNER_EMAIL", "owner@sway.com")
    u = User(email="owner@sway.com", password_hash="h", tenant_id=tenant.id, role=None)
    db.add(u)
    db.commit()
    assert get_user_role(u) == "platform_admin"
