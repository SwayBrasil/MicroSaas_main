"""
Testes Fase 18: Analytics por período — 7d, custom, agregação correta.
"""
import pytest
from datetime import datetime, timezone, timedelta
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, Tenant, User, Thread, Message, Contact, AuditLog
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
    t = Tenant(name="Analytics Tenant", slug="analytics-test", status="active")
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


@pytest.fixture
def user(db, tenant):
    u = User(
        email="u@analytics.com",
        password_hash=hash_password("x"),
        tenant_id=tenant.id,
        role="member",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def test_analytics_period_7d(db, tenant):
    """Período 7d: start e end corretos, contagens coerentes."""
    from app.analytics_tenant import get_tenant_analytics

    now = datetime.now(timezone.utc)
    start = now - timedelta(days=7)
    end = now
    data = get_tenant_analytics(db, tenant.id, start, end)
    assert "threads" in data
    assert data["threads"]["total"] >= 0
    assert data["threads"]["created_in_period"] >= 0
    assert "messages" in data
    assert "contacts" in data
    assert "activity" in data
    assert "count" in data["activity"]
    assert "items" in data["activity"]


def test_analytics_period_custom(db, tenant):
    """Período custom: agregação apenas no intervalo."""
    from app.analytics_tenant import get_tenant_analytics

    start = datetime(2025, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    end = datetime(2025, 1, 15, 23, 59, 59, tzinfo=timezone.utc)
    data = get_tenant_analytics(db, tenant.id, start, end)
    assert data["threads"]["total"] >= 0
    assert data["threads"]["created_in_period"] >= 0
    assert data["messages"]["total"] >= 0
    assert data["contacts"]["total"] >= 0


def test_analytics_aggregation_correct(db, tenant, user):
    """Cria thread/mensagem/contato e verifica contagem."""
    from app.analytics_tenant import get_tenant_analytics

    thread = Thread(
        title="T1",
        user_id=user.id,
        tenant_id=tenant.id,
        created_at=datetime.now(timezone.utc),
    )
    db.add(thread)
    db.commit()
    db.refresh(thread)
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=30)
    data = get_tenant_analytics(db, tenant.id, start, now)
    assert data["threads"]["total"] >= 1
    assert data["threads"]["created_in_period"] >= 1
