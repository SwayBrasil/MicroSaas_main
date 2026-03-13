"""
Testes Etapa 9 (piloto): tasks persistidas — CRUD, escopo usuário/tenant, created_at, due_date null, notes.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import (
    Base, User, Tenant, Task, TenantPlan, TenantSettings, TenantFeature, Plan,
)
from app.main import app
from app.db import get_db
from app.auth import hash_password, create_token
from sqlalchemy.pool import StaticPool

TEST_DB_URL = "sqlite:///:memory:"
engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False}, poolclass=StaticPool)
Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _seed_plan(db):
    p = Plan(key="starter", name="Starter", status="active")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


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
    p = _seed_plan(db)
    t = Tenant(name="TaskTenant", slug="task-tenant", status="active")
    db.add(t)
    db.flush()
    db.add(TenantPlan(tenant_id=t.id, plan_id=p.id, status="active"))
    db.add(TenantSettings(tenant_id=t.id))
    db.add(TenantFeature(tenant_id=t.id, feature_key="chat", enabled=True))
    db.add(TenantFeature(tenant_id=t.id, feature_key="tasks", enabled=True))
    db.commit()
    db.refresh(t)
    return t


@pytest.fixture
def user_a(db, tenant):
    u = User(
        email="a@t.com",
        password_hash=hash_password("x"),
        tenant_id=tenant.id,
        role="member",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def user_b(db, tenant):
    u = User(
        email="b@t.com",
        password_hash=hash_password("x"),
        tenant_id=tenant.id,
        role="member",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _client(db_session):
    def override_get_db():
        try:
            yield db_session
        finally:
            pass
    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)


def test_create_task(db, tenant, user_a):
    """POST /tasks cria task e retorna com created_at."""
    client = _client(db)
    token = create_token(user_a.id, user_a.tenant_id)
    resp = client.post(
        "/tasks",
        json={"title": "Minha task", "notes": "Detalhe"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["title"] == "Minha task"
    assert data["notes"] == "Detalhe"
    assert data["status"] == "open"
    assert "id" in data
    assert data.get("created_at") is not None
    app.dependency_overrides.pop(get_db, None)


def test_list_tasks(db, tenant, user_a):
    """GET /tasks lista apenas tasks do usuário."""
    t1 = Task(user_id=user_a.id, tenant_id=tenant.id, title="T1", status="open")
    db.add(t1)
    db.commit()
    client = _client(db)
    token = create_token(user_a.id, user_a.tenant_id)
    resp = client.get("/tasks", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) >= 1
    assert any(x["title"] == "T1" for x in data)
    app.dependency_overrides.pop(get_db, None)


def test_update_task_partial(db, tenant, user_a):
    """PATCH /tasks/{id} atualiza parcialmente."""
    task = Task(user_id=user_a.id, tenant_id=tenant.id, title="Original", status="open")
    db.add(task)
    db.commit()
    db.refresh(task)
    client = _client(db)
    token = create_token(user_a.id, user_a.tenant_id)
    resp = client.patch(
        f"/tasks/{task.id}",
        json={"title": "Updated", "status": "done"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["title"] == "Updated"
    assert resp.json()["status"] == "done"
    app.dependency_overrides.pop(get_db, None)


def test_update_task_clear_due_date(db, tenant, user_a):
    """PATCH /tasks/{id} com due_date null limpa a data."""
    from datetime import datetime
    task = Task(
        user_id=user_a.id,
        tenant_id=tenant.id,
        title="With due",
        status="open",
        due_date=datetime(2025, 12, 31),
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    client = _client(db)
    token = create_token(user_a.id, user_a.tenant_id)
    resp = client.patch(
        f"/tasks/{task.id}",
        json={"due_date": None},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json().get("due_date") is None
    db.refresh(task)
    assert task.due_date is None
    app.dependency_overrides.pop(get_db, None)


def test_delete_task(db, tenant, user_a):
    """DELETE /tasks/{id} remove task."""
    task = Task(user_id=user_a.id, tenant_id=tenant.id, title="ToDelete", status="open")
    db.add(task)
    db.commit()
    db.refresh(task)
    tid = task.id
    client = _client(db)
    token = create_token(user_a.id, user_a.tenant_id)
    resp = client.delete(f"/tasks/{tid}", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 204
    assert db.get(Task, tid) is None
    app.dependency_overrides.pop(get_db, None)


def test_user_cannot_see_other_user_task(db, tenant, user_a, user_b):
    """Um usuário não vê task de outro usuário."""
    task_b = Task(user_id=user_b.id, tenant_id=tenant.id, title="B task", status="open")
    db.add(task_b)
    db.commit()
    db.refresh(task_b)
    client = _client(db)
    token = create_token(user_a.id, user_a.tenant_id)
    resp = client.get("/tasks", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert not any(x["title"] == "B task" for x in resp.json())
    resp2 = client.patch(
        f"/tasks/{task_b.id}",
        json={"title": "Hacked"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp2.status_code == 404
    app.dependency_overrides.pop(get_db, None)


def test_task_response_has_created_at(db, tenant, user_a):
    """Response de list/create inclui created_at."""
    client = _client(db)
    token = create_token(user_a.id, user_a.tenant_id)
    resp = client.post(
        "/tasks",
        json={"title": "With date"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json().get("created_at") is not None
    app.dependency_overrides.pop(get_db, None)


def test_task_notes(db, tenant, user_a):
    """notes persiste e retorna corretamente."""
    client = _client(db)
    token = create_token(user_a.id, user_a.tenant_id)
    resp = client.post(
        "/tasks",
        json={"title": "Note task", "notes": "Minhas anotações"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["notes"] == "Minhas anotações"
    resp2 = client.patch(
        f"/tasks/{resp.json()['id']}",
        json={"notes": "Atualizado"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp2.status_code == 200
    assert resp2.json()["notes"] == "Atualizado"
    app.dependency_overrides.pop(get_db, None)
