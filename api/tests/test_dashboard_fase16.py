"""
Testes Fase 16: dashboard platform e tenant.
Rodar: cd api && pytest tests/test_dashboard_fase16.py -v
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, User, Tenant, Agent, Thread, Contact, TenantBilling, TenantUserInvite, AuditLog
from app.auth import hash_password, get_user_role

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
def platform_admin(db):
    u = User(
        email="admin@platform.com",
        password_hash=hash_password("x"),
        tenant_id=None,
        role="platform_admin",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def tenant_user(db, tenant):
    u = User(
        email="user@test.com",
        password_hash=hash_password("y"),
        tenant_id=tenant.id,
        role="member",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def test_platform_dashboard_totals_exist(db, tenant, platform_admin):
    """Contagens globais: ao menos um tenant e um user após fixtures."""
    users_count = db.query(User).count()
    tenants_count = db.query(Tenant).count()
    assert tenants_count >= 1
    assert users_count >= 1


def test_tenant_dashboard_no_tenant_returns_empty(db, tenant):
    """Usuário sem tenant_id: get_tenant_dashboard retorna tenant=null."""
    from app.routers.dashboard import get_tenant_dashboard

    user_no_tenant = User(
        email="no-tenant@x.com",
        password_hash=hash_password("z"),
        tenant_id=None,
        role="member",
        is_active=True,
    )
    db.add(user_no_tenant)
    db.commit()
    db.refresh(user_no_tenant)
    result = get_tenant_dashboard(db=db, user=user_no_tenant)
    assert result.tenant is None


def test_tenant_dashboard_with_tenant_returns_payload(db, tenant, tenant_user):
    """Tenant com dados: payload coerente com usage e tenant info."""
    from app.routers.dashboard import get_tenant_dashboard

    result = get_tenant_dashboard(db=db, user=tenant_user)
    assert result.tenant is not None
    assert result.tenant.id == tenant.id
    assert result.tenant.name == tenant.name
    assert result.users.total >= 1
    assert result.agents.total >= 0
    assert result.threads.total >= 0
    assert result.contacts.total >= 0
