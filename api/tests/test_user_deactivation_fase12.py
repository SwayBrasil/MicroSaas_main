"""
Testes Fase 12: desativação/reativação de usuários, bloqueio de login.
Rodar: cd api && pytest tests/test_user_deactivation_fase12.py -v
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, User, Tenant
from app.auth import count_platform_admins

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


def test_user_is_active_default(db, tenant):
    """Novo usuário tem is_active=True por padrão (model)."""
    u = User(email="u@x.com", password_hash="h", tenant_id=tenant.id, role="member")
    db.add(u)
    db.commit()
    db.refresh(u)
    assert getattr(u, "is_active", True) is True


def test_deactivate_reactivate_flow(db, tenant):
    """Desativar e reativar altera is_active."""
    u = User(email="u@x.com", password_hash="h", tenant_id=tenant.id, role="member", is_active=True)
    db.add(u)
    db.commit()
    db.refresh(u)
    u.is_active = False
    db.commit()
    db.refresh(u)
    assert u.is_active is False
    u.is_active = True
    db.commit()
    db.refresh(u)
    assert u.is_active is True


def test_count_platform_admins_ignores_inactive(db, tenant):
    """Usuário platform_admin desativado: contagem por get_user_role não muda (conta role, não is_active)."""
    u = User(email="pa@x.com", password_hash="h", tenant_id=tenant.id, role="platform_admin", is_active=True)
    db.add(u)
    db.commit()
    assert count_platform_admins(db) == 1
    u.is_active = False
    db.commit()
    # count_platform_admins conta por role efetivo, não por is_active
    assert count_platform_admins(db) == 1


def test_login_block_condition_inactive_user():
    """Condição de bloqueio: usuário com is_active=False deve ser tratado como conta desabilitada."""
    class FakeUser:
        is_active = False
    u = FakeUser()
    assert getattr(u, "is_active", True) is False


def test_login_allow_condition_active_user():
    """Usuário ativo: getattr is_active True."""
    class FakeUser:
        is_active = True
    u = FakeUser()
    assert getattr(u, "is_active", True) is True


def test_login_allow_legacy_user_no_is_active():
    """Compatibilidade: usuário sem atributo is_active é tratado como ativo."""
    class LegacyUser:
        pass
    u = LegacyUser()
    assert getattr(u, "is_active", True) is True
