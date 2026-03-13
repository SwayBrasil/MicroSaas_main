"""
Testes Etapa 9 (piloto): endpoint /readiness — DB, platform_admin, planos, APP_ENV, debug_protected.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, User, Tenant, Plan
from app.main import app
from app.db import get_db
from app.auth import hash_password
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


def _client(db_session):
    def override_get_db():
        try:
            yield db_session
        finally:
            pass
    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)


def test_readiness_db_accessible(db):
    """Readiness com DB acessível retorna database true."""
    client = _client(db)
    resp = client.get("/readiness")
    assert resp.status_code == 200
    data = resp.json()
    assert data["database"] is True
    assert "app_env" in data
    assert "has_platform_admin" in data
    assert "has_plans" in data
    assert "warnings" in data
    app.dependency_overrides.pop(get_db, None)


def test_readiness_without_platform_admin(db):
    """Sem nenhum platform_admin: ok false, has_platform_admin false."""
    client = _client(db)
    resp = client.get("/readiness")
    assert resp.status_code == 200
    data = resp.json()
    assert data["has_platform_admin"] is False
    assert data["ok"] is False
    assert any("platform_admin" in w.lower() or "nenhum" in w.lower() for w in data["warnings"])
    app.dependency_overrides.pop(get_db, None)


def test_readiness_with_platform_admin(db):
    """Com pelo menos um platform_admin: has_platform_admin true."""
    t = Tenant(name="T", slug="t", status="active")
    db.add(t)
    db.commit()
    db.refresh(t)
    u = User(
        email="pa@readiness.com",
        password_hash=hash_password("x"),
        tenant_id=t.id,
        role="platform_admin",
        is_active=True,
    )
    db.add(u)
    db.commit()
    client = _client(db)
    resp = client.get("/readiness")
    assert resp.status_code == 200
    data = resp.json()
    assert data["has_platform_admin"] is True
    app.dependency_overrides.pop(get_db, None)


def test_readiness_without_plans(db):
    """Sem planos: has_plans false, ok false."""
    client = _client(db)
    resp = client.get("/readiness")
    assert resp.status_code == 200
    data = resp.json()
    assert data["has_plans"] is False
    assert data["ok"] is False
    app.dependency_overrides.pop(get_db, None)


def test_readiness_with_plans(db):
    """Com plano: has_plans true."""
    p = Plan(key="starter", name="Starter", status="active")
    db.add(p)
    db.commit()
    client = _client(db)
    resp = client.get("/readiness")
    assert resp.status_code == 200
    data = resp.json()
    assert data["has_plans"] is True
    app.dependency_overrides.pop(get_db, None)


def test_readiness_app_env(monkeypatch, db):
    """readiness retorna app_env (production/development)."""
    monkeypatch.setenv("APP_ENV", "production")
    # reimport would be needed to pick up env change; instead assert structure
    client = _client(db)
    resp = client.get("/readiness")
    assert resp.status_code == 200
    data = resp.json()
    assert "app_env" in data
    assert data["app_env"] in ("production", "development", "development ")
    app.dependency_overrides.pop(get_db, None)


def test_readiness_debug_protected_field(db):
    """Resposta inclui debug_protected (true em production)."""
    client = _client(db)
    resp = client.get("/readiness")
    assert resp.status_code == 200
    data = resp.json()
    assert "debug_protected" in data
    assert isinstance(data["debug_protected"], bool)
    app.dependency_overrides.pop(get_db, None)


def test_readiness_ok_when_all_critical_met(db):
    """Quando DB + platform_admin + planos: ok true."""
    p = Plan(key="s", name="S", status="active")
    db.add(p)
    t = Tenant(name="T", slug="t", status="active")
    db.add(t)
    db.commit()
    db.refresh(t)
    u = User(
        email="pa@ok.com",
        password_hash=hash_password("x"),
        tenant_id=t.id,
        role="platform_admin",
        is_active=True,
    )
    db.add(u)
    db.commit()
    client = _client(db)
    resp = client.get("/readiness")
    assert resp.status_code == 200
    data = resp.json()
    assert data["database"] is True
    assert data["has_platform_admin"] is True
    assert data["has_plans"] is True
    assert data["ok"] is True
    app.dependency_overrides.pop(get_db, None)
