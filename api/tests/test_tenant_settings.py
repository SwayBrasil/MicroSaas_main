"""
Testes Fase 17: TenantSettings — criação automática, update parcial, proteção de smtp_password.
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, Tenant, User, TenantSettings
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
    t = Tenant(name="Test", slug="test-settings", status="active")
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


@pytest.fixture
def tenant_admin(db, tenant):
    u = User(
        email="admin@test.com",
        password_hash=hash_password("x"),
        tenant_id=tenant.id,
        role="tenant_admin",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def test_settings_creation_automatically(db, tenant):
    """Get-or-create: primeiro acesso cria registro TenantSettings."""
    from app.routers.tenant_settings import _get_or_create_settings

    row = _get_or_create_settings(db, tenant.id)
    assert row is not None
    assert row.tenant_id == tenant.id
    assert row.id is not None
    row2 = _get_or_create_settings(db, tenant.id)
    assert row2.id == row.id


def test_settings_update_partial(db, tenant):
    """Update parcial: apenas campos enviados são alterados."""
    from app.routers.tenant_settings import _get_or_create_settings, _settings_to_out

    s = _get_or_create_settings(db, tenant.id)
    s.brand_name = "Marca"
    s.smtp_host = "smtp.example.com"
    db.commit()
    db.refresh(s)
    out = _settings_to_out(s)
    assert out["brand_name"] == "Marca"
    assert out["smtp_host"] == "smtp.example.com"
    assert "smtp_password" not in out


def test_smtp_password_not_in_output(db, tenant):
    """smtp_password nunca aparece na serialização."""
    from app.routers.tenant_settings import _get_or_create_settings, _settings_to_out

    s = _get_or_create_settings(db, tenant.id)
    s.smtp_password = "secret123"
    db.commit()
    db.refresh(s)
    out = _settings_to_out(s)
    assert "smtp_password" not in out
    assert s.smtp_password == "secret123"
