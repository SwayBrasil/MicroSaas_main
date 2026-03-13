# app/routers/crm.py
from datetime import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import func, desc

from app.db import get_db
from app.models import Contact, ContactTag, ContactNote, ContactReminder, Thread, Message, User
from app.schemas import (
    ContactCreate, ContactUpdate, ContactRead,
    ContactTagCreate, ContactTagRead,
    ContactNoteCreate, ContactNoteRead,
    ContactReminderCreate, ContactReminderRead
)
from app.auth import get_current_user, require_feature
from app.plans import check_tenant_limit_contacts
from app.routers.billing import require_active_subscription

router = APIRouter(prefix="/contacts", tags=["crm"])


def _get_owned_thread_or_404(db: Session, thread_id: int, user_id: int) -> Thread:
    """Retorna a thread se existir e pertencer ao usuário; senão levanta 404."""
    thread = db.get(Thread, thread_id)
    if not thread or thread.user_id != user_id:
        raise HTTPException(404, "Thread not found")
    return thread


def _get_tenant_thread_or_404(db: Session, thread_id: int, user: User) -> Thread:
    """Retorna a thread se existir e pertencer ao escopo do usuário (tenant ou user)."""
    thread = db.get(Thread, thread_id)
    if not thread:
        raise HTTPException(404, "Thread not found")
    if getattr(user, "tenant_id", None) is not None:
        if thread.tenant_id != user.tenant_id:
            raise HTTPException(404, "Thread not found")
    else:
        if thread.user_id != user.id:
            raise HTTPException(404, "Thread not found")
    return thread


def _get_owned_contact_or_404(db: Session, contact_id: int, user_id: int) -> Contact:
    """Retorna o contato se existir e a thread pertencer ao usuário; senão levanta 404."""
    contact = db.get(Contact, contact_id)
    if not contact:
        raise HTTPException(404, "Contact not found")
    thread = db.get(Thread, contact.thread_id)
    if not thread or thread.user_id != user_id:
        raise HTTPException(404, "Contact not found")
    return contact


def _get_tenant_contact_or_404(db: Session, contact_id: int, user: User) -> Contact:
    """Retorna o contato se existir e a thread pertencer ao escopo do usuário (tenant ou user)."""
    contact = db.get(Contact, contact_id)
    if not contact:
        raise HTTPException(404, "Contact not found")
    thread = db.get(Thread, contact.thread_id)
    if not thread:
        raise HTTPException(404, "Contact not found")
    if getattr(user, "tenant_id", None) is not None:
        if thread.tenant_id != user.tenant_id:
            raise HTTPException(404, "Contact not found")
    else:
        if thread.user_id != user.id:
            raise HTTPException(404, "Contact not found")
    return contact


def _get_or_create_contact(thread_id: int, user: User, db: Session) -> Contact:
    """Obtém ou cria um contato para a thread (thread já deve ter sido validada como do user)."""
    thread = _get_tenant_thread_or_404(db, thread_id, user)
    contact = db.query(Contact).filter(Contact.thread_id == thread_id).first()
    if not contact:
        # Extrai dados básicos da thread
        contact = Contact(
            thread_id=thread_id,
            user_id=user.id,
            phone=thread.external_user_phone,
            name=thread.title or f"Contato {thread_id}",
        )
        db.add(contact)
        db.commit()
        db.refresh(contact)
    return contact


@router.get("/thread/{thread_id}", response_model=ContactRead)
def get_contact_by_thread(
    thread_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("crm")),
):
    """Obtém contato por thread_id (cria se não existir). Thread deve pertencer ao escopo do usuário."""
    contact = _get_or_create_contact(thread_id, user, db)
    return contact


@router.get("", response_model=List[ContactRead])
def list_contacts(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("crm")),
):
    """Lista contatos cuja thread pertence ao escopo do usuário (tenant ou user)."""
    q = (
        db.query(Contact)
        .join(Thread, Contact.thread_id == Thread.id)
        .order_by(desc(Contact.last_interaction_at))
    )
    if getattr(user, "tenant_id", None) is not None:
        q = q.filter(Thread.tenant_id == user.tenant_id)
    else:
        q = q.filter(Thread.user_id == user.id)
    contacts = q.all()
    return contacts


@router.get("/{contact_id}", response_model=ContactRead)
def get_contact(
    contact_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("crm")),
):
    """Obtém detalhes de um contato. Contato deve pertencer ao escopo do usuário (via thread)."""
    contact = _get_tenant_contact_or_404(db, contact_id, user)
    return contact


@router.post("", response_model=ContactRead)
def create_contact(
    payload: ContactCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("crm")),
    __: None = Depends(require_active_subscription),
):
    """Cria um novo contato. Thread deve pertencer ao escopo do usuário."""
    thread = _get_tenant_thread_or_404(db, payload.thread_id, user)

    # Verifica se já existe
    existing = db.query(Contact).filter(Contact.thread_id == payload.thread_id).first()
    if existing:
        raise HTTPException(400, "Contact already exists for this thread")

    if getattr(thread, "tenant_id", None) is not None:
        check_tenant_limit_contacts(db, thread.tenant_id)

    contact = Contact(
        thread_id=payload.thread_id,
        user_id=user.id,
        tenant_id=getattr(thread, "tenant_id", None),
        name=payload.name,
        email=payload.email,
        phone=payload.phone or thread.external_user_phone,
        company=payload.company,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


@router.patch("/{contact_id}", response_model=ContactRead)
def update_contact(
    contact_id: int,
    payload: ContactUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("crm")),
):
    """Atualiza dados do contato. Contato deve pertencer ao escopo do usuário (via thread)."""
    contact = _get_tenant_contact_or_404(db, contact_id, user)

    if payload.name is not None:
        contact.name = payload.name
    if payload.email is not None:
        contact.email = payload.email
    if payload.phone is not None:
        contact.phone = payload.phone
    if payload.company is not None:
        contact.company = payload.company
    
    db.commit()
    db.refresh(contact)
    return contact


# ================== Tags ==================
@router.post("/{contact_id}/tags", response_model=ContactTagRead)
def add_tag(
    contact_id: int,
    payload: ContactTagCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("crm")),
):
    """Adiciona tag ao contato. Contato deve pertencer ao escopo do usuário (via thread)."""
    contact = _get_tenant_contact_or_404(db, contact_id, user)

    # Verifica se já existe
    existing = db.query(ContactTag).filter(
        ContactTag.contact_id == contact_id,
        ContactTag.tag == payload.tag
    ).first()
    if existing:
        return existing
    
    tag = ContactTag(contact_id=contact_id, tag=payload.tag)
    db.add(tag)
    db.commit()
    db.refresh(tag)
    return tag


@router.delete("/{contact_id}/tags/{tag_id}")
def remove_tag(
    contact_id: int,
    tag_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("crm")),
):
    """Remove tag do contato. Contato deve pertencer ao escopo do usuário (via thread)."""
    contact = _get_tenant_contact_or_404(db, contact_id, user)

    tag = db.get(ContactTag, tag_id)
    if not tag or tag.contact_id != contact_id:
        raise HTTPException(404, "Tag not found")
    
    db.delete(tag)
    db.commit()
    return {"ok": True}


# ================== Notes ==================
@router.post("/{contact_id}/notes", response_model=ContactNoteRead)
def add_note(
    contact_id: int,
    payload: ContactNoteCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("crm")),
):
    """Adiciona nota ao contato. Contato deve pertencer ao escopo do usuário (via thread)."""
    contact = _get_tenant_contact_or_404(db, contact_id, user)

    note = ContactNote(
        contact_id=contact_id,
        user_id=user.id,
        content=payload.content
    )
    db.add(note)
    db.commit()
    db.refresh(note)
    return note


@router.delete("/{contact_id}/notes/{note_id}")
def delete_note(
    contact_id: int,
    note_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("crm")),
):
    """Remove nota do contato. Contato deve pertencer ao escopo do usuário (via thread)."""
    contact = _get_tenant_contact_or_404(db, contact_id, user)

    note = db.get(ContactNote, note_id)
    if not note or note.contact_id != contact_id:
        raise HTTPException(404, "Note not found")
    
    db.delete(note)
    db.commit()
    return {"ok": True}


# ================== Reminders ==================
@router.post("/{contact_id}/reminders", response_model=ContactReminderRead)
def create_reminder(
    contact_id: int,
    payload: ContactReminderCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("crm")),
):
    """Cria lembrete de follow-up. Contato deve pertencer ao escopo do usuário (via thread)."""
    contact = _get_tenant_contact_or_404(db, contact_id, user)

    reminder = ContactReminder(
        contact_id=contact_id,
        user_id=user.id,
        message=payload.message,
        due_date=payload.due_date
    )
    db.add(reminder)
    db.commit()
    db.refresh(reminder)
    return reminder


@router.patch("/{contact_id}/reminders/{reminder_id}", response_model=ContactReminderRead)
def update_reminder(
    contact_id: int,
    reminder_id: int,
    completed: Optional[bool] = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("crm")),
):
    """Atualiza lembrete (marca como completo). Contato deve pertencer ao escopo do usuário (via thread)."""
    contact = _get_tenant_contact_or_404(db, contact_id, user)

    reminder = db.get(ContactReminder, reminder_id)
    if not reminder or reminder.contact_id != contact_id:
        raise HTTPException(404, "Reminder not found")
    
    if completed is not None:
        reminder.completed = completed
    
    db.commit()
    db.refresh(reminder)
    return reminder


@router.get("/{contact_id}/reminders", response_model=List[ContactReminderRead])
def list_reminders(
    contact_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("crm")),
):
    """Lista lembretes do contato. Contato deve pertencer ao escopo do usuário (via thread)."""
    contact = _get_tenant_contact_or_404(db, contact_id, user)

    return contact.reminders

