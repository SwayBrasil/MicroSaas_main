# app/routers/tasks.py
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional, List, Union

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_feature
from app.db import get_db
from app.models import User, Task

TaskStatus = Literal["open", "done"]

# ===== Schemas =====
class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1)
    due_date: Optional[str] = Field(None, description="ISO (yyyy-mm-dd) ou null")
    notes: Optional[str] = None

class TaskUpdate(BaseModel):
    title: Optional[str] = None
    due_date: Optional[Optional[str]] = None  # permite setar null
    status: Optional[TaskStatus] = None
    notes: Optional[Optional[str]] = None      # permite setar null

class TaskOut(BaseModel):
    id: Union[int, str]
    title: str
    due_date: Optional[str] = None
    status: TaskStatus
    notes: Optional[str] = None
    created_at: Optional[str] = None

    class Config:
        from_attributes = True

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _parse_due_date(value: Optional[str]) -> Optional[datetime]:
    """Converte string ISO (yyyy-mm-dd) para datetime ou None."""
    if not value or not value.strip():
        return None
    try:
        return datetime.strptime(value.strip()[:10], "%Y-%m-%d")
    except (ValueError, TypeError):
        return None


def _task_to_out(t: Task) -> TaskOut:
    """Serializa Task para TaskOut (compatível com frontend)."""
    due = None
    if t.due_date:
        due = t.due_date.strftime("%Y-%m-%d") if hasattr(t.due_date, "strftime") else str(t.due_date)[:10]
    created = None
    if getattr(t, "created_at", None):
        created = t.created_at.isoformat() if hasattr(t.created_at, "isoformat") else str(t.created_at)
    return TaskOut(
        id=t.id,
        title=t.title or "",
        due_date=due,
        status=(t.status or "open") if t.status in ("open", "done") else "open",
        notes=t.notes,
        created_at=created,
    )


def _get_task_for_user(db: Session, task_id: int, user: User) -> Optional[Task]:
    """Retorna a task se existir e pertencer ao usuário (e ao tenant quando aplicável)."""
    task = db.get(Task, task_id)
    if not task or task.user_id != user.id:
        return None
    tenant_id = getattr(user, "tenant_id", None)
    if tenant_id is not None and task.tenant_id is not None and task.tenant_id != tenant_id:
        return None
    return task


# ===== Endpoints =====
@router.get("", response_model=List[TaskOut])
def list_tasks(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("tasks")),
):
    """Lista tasks do usuário (multi-tenant: apenas do tenant do user quando aplicável)."""
    q = db.query(Task).filter(Task.user_id == user.id)
    tenant_id = getattr(user, "tenant_id", None)
    if tenant_id is not None:
        q = q.filter((Task.tenant_id.is_(None)) | (Task.tenant_id == tenant_id))
    rows = q.order_by(Task.id.desc()).all()
    return [_task_to_out(t) for t in rows]


@router.post("", response_model=TaskOut)
def create_task(
    payload: TaskCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("tasks")),
):
    """Cria task para o usuário; tenant_id definido pelo user."""
    tenant_id = getattr(user, "tenant_id", None)
    task = Task(
        user_id=user.id,
        tenant_id=tenant_id,
        title=payload.title.strip(),
        due_date=_parse_due_date(payload.due_date),
        notes=(payload.notes or None),
        status="open",
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    from app.logger import log_info
    log_info("Task created", tenant_id=tenant_id, user_id=user.id)
    return _task_to_out(task)


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(
    task_id: int,
    payload: TaskUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("tasks")),
):
    """Atualiza task; apenas do próprio usuário."""
    task = _get_task_for_user(db, task_id, user)
    if not task:
        raise HTTPException(404, "Task not found")

    data = payload.model_dump(exclude_unset=True)
    if "title" in data:
        task.title = (payload.title or "").strip() or task.title
    if "due_date" in data:
        task.due_date = _parse_due_date(payload.due_date) if payload.due_date else None
    if "status" in data and payload.status in ("open", "done"):
        task.status = payload.status
    if "notes" in data:
        task.notes = payload.notes

    db.add(task)
    db.commit()
    db.refresh(task)
    return _task_to_out(task)


@router.delete("/{task_id}", status_code=204)
def delete_task(
    task_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("tasks")),
):
    """Remove task; apenas do próprio usuário."""
    task = _get_task_for_user(db, task_id, user)
    if not task:
        raise HTTPException(404, "Task not found")
    db.delete(task)
    db.commit()
    return None
