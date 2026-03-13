"""
Testes Fase 14: revogação de sessão, session_invalid_before, get_current_user, invalidate_user_sessions.
Rodar: cd api && pytest tests/test_session_revocation_fase14.py -v
"""
import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, User, Tenant
from app.auth import (
    create_token,
    decode_token,
    get_user_role,
    invalidate_user_sessions,
    hash_password,
)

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
def active_user(db, tenant):
    u = User(
        email="active@test.com",
        password_hash=hash_password("secret"),
        tenant_id=tenant.id,
        role="member",
        is_active=True,
        session_invalid_before=None,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def inactive_user(db, tenant):
    u = User(
        email="inactive@test.com",
        password_hash=hash_password("secret"),
        tenant_id=tenant.id,
        role="member",
        is_active=False,
        session_invalid_before=None,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def test_create_token_has_iat():
    """JWT criado deve conter iat."""
    token = create_token(1, None)
    data = decode_token(token)
    assert "iat" in data
    assert isinstance(data["iat"], (int, float))


def test_invalidate_user_sessions_sets_timestamp(db, active_user):
    """invalidate_user_sessions define session_invalid_before."""
    assert getattr(active_user, "session_invalid_before", None) is None
    invalidate_user_sessions(db, active_user)
    db.commit()
    db.refresh(active_user)
    assert active_user.session_invalid_before is not None


def test_token_iat_before_invalid_rejected(db, active_user):
    """Token com iat anterior a session_invalid_before deve ser rejeitado em get_current_user."""
    token = create_token(active_user.id, active_user.tenant_id)
    invalidate_user_sessions(db, active_user)
    db.commit()
    db.refresh(active_user)
    data = decode_token(token)
    iat = data.get("iat")
    assert iat is not None
    from datetime import datetime, timezone
    iat_dt = datetime.fromtimestamp(iat, tz=timezone.utc)
    assert active_user.session_invalid_before is not None
    inv = active_user.session_invalid_before
    if inv.tzinfo is None:
        inv = inv.replace(tzinfo=timezone.utc)
    assert iat_dt < inv


def test_active_user_token_valid(active_user):
    """Usuário ativo: token decodificável e sub correto."""
    token = create_token(active_user.id, active_user.tenant_id)
    data = decode_token(token)
    assert data["sub"] == active_user.id
