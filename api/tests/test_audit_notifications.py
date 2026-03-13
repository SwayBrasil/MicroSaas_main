"""
Testes Fase 9: auditoria e notificações.
Rodar: cd api && pytest tests/test_audit_notifications.py -v
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, Tenant, User, AuditLog, InternalNotification
from app.audit import log_audit_event
from app.notifications import create_internal_notification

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


@pytest.fixture
def user(db, tenant):
    u = User(email="admin@test.com", password_hash="h", tenant_id=tenant.id)
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def test_log_audit_event_creates_record(db, tenant, user):
    log_audit_event(
        db,
        action="tenant_features_updated",
        resource_type="tenant",
        resource_id=tenant.id,
        tenant_id=tenant.id,
        user_id=user.id,
        message="Features atualizadas",
        payload={"features": {"chat": True}},
    )
    row = db.query(AuditLog).filter(AuditLog.action == "tenant_features_updated").first()
    assert row is not None
    assert row.tenant_id == tenant.id
    assert row.user_id == user.id
    assert row.resource_type == "tenant"
    assert row.message == "Features atualizadas"
    assert row.payload == {"features": {"chat": True}}


def test_log_audit_event_without_tenant_or_user(db):
    log_audit_event(db, action="plan_updated", resource_type="plan", resource_id=1, message="Plano atualizado")
    row = db.query(AuditLog).filter(AuditLog.action == "plan_updated").first()
    assert row is not None
    assert row.tenant_id is None
    assert row.user_id is None


def test_audit_filter_by_tenant(db, tenant, user):
    log_audit_event(db, action="a1", resource_type="tenant", resource_id=tenant.id, tenant_id=tenant.id, user_id=user.id, message="M1")
    t2 = Tenant(name="Other", slug="other", status="active")
    db.add(t2)
    db.commit()
    db.refresh(t2)
    log_audit_event(db, action="a2", resource_type="tenant", resource_id=t2.id, tenant_id=t2.id, message="M2")
    rows = db.query(AuditLog).filter(AuditLog.tenant_id == tenant.id).all()
    assert len(rows) == 1
    assert rows[0].action == "a1"


def test_create_internal_notification(db, tenant):
    n = create_internal_notification(db, tenant_id=tenant.id, level="warning", title="Uso alto", message="Mensagens acima de 80%", dedupe_same_day=True)
    assert n is not None
    assert n.tenant_id == tenant.id
    assert n.level == "warning"
    assert n.title == "Uso alto"
    assert n.read is False


def test_create_internal_notification_dedupe_same_day(db, tenant):
    n1 = create_internal_notification(db, tenant_id=tenant.id, level="warning", title="Uso: messages_month", message="Msg", dedupe_same_day=True)
    n2 = create_internal_notification(db, tenant_id=tenant.id, level="warning", title="Uso: messages_month", message="Msg", dedupe_same_day=True)
    assert n1 is not None
    assert n2 is None
    count = db.query(InternalNotification).filter(InternalNotification.tenant_id == tenant.id).count()
    assert count == 1


def test_create_internal_notification_different_title_creates_two(db, tenant):
    n1 = create_internal_notification(db, tenant_id=tenant.id, level="warning", title="Uso: agents", message="A", dedupe_same_day=True)
    n2 = create_internal_notification(db, tenant_id=tenant.id, level="warning", title="Uso: contacts", message="B", dedupe_same_day=True)
    assert n1 is not None
    assert n2 is not None
    assert n1.id != n2.id
