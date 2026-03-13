# app/routers/takeover.py
import os
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.db import get_db
from app.models import Thread, Message, User
from app.schemas import TakeoverToggle, HumanReplyBody
from app.auth import get_current_user, require_feature

# ✅ provider WhatsApp (facade - Z-API ou Twilio)
from app.providers import send_text as whatsapp_send_text
from app.services.zapi_batcher import get_batcher

router = APIRouter(prefix="/threads", tags=["takeover"])

def _takeover_lock_minutes() -> int:
    return int(os.getenv("HUMAN_TAKEOVER_LOCK_MINUTES", "45"))

def _get_tenant_thread_or_404(db: Session, thread_id: int, user: User) -> Thread:
    """Retorna a thread se existir e pertencer ao escopo do usuário (tenant ou user)."""
    t = db.get(Thread, thread_id)
    if not t:
        raise HTTPException(404, "Thread not found")
    if getattr(user, "tenant_id", None) is not None:
        if t.tenant_id != user.tenant_id:
            raise HTTPException(404, "Thread not found")
    else:
        if t.user_id != user.id:
            raise HTTPException(404, "Thread not found")
    return t


@router.post("/{thread_id}/takeover")
def set_takeover(
    thread_id: int,
    body: TakeoverToggle,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("takeover")),
):
    t = _get_tenant_thread_or_404(db, thread_id, user)
    t.human_takeover = bool(body.active)
    if body.active:
        now_utc = datetime.now(timezone.utc)
        t.human_takeover_until = now_utc + timedelta(minutes=_takeover_lock_minutes())
    else:
        t.human_takeover_until = None
    db.add(t); db.commit(); db.refresh(t)
    return {"ok": True, "human_takeover": t.human_takeover}

@router.post("/{thread_id}/human-reply")
def human_reply(
    thread_id: int,
    body: HumanReplyBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("takeover")),
):
    t = _get_tenant_thread_or_404(db, thread_id, user)

    # 1) salva no histórico (marcado como mensagem humana)
    msg = Message(thread_id=t.id, role="assistant", content=body.content, is_human=True)
    db.add(msg)
    now_utc = datetime.now(timezone.utc)
    t.human_takeover = True
    t.last_human_message_at = now_utc
    t.human_takeover_until = now_utc + timedelta(minutes=_takeover_lock_minutes())
    db.commit(); db.refresh(msg); db.refresh(t)

    # 2) envia para o cliente via WhatsApp
    phone = (t.external_user_phone or "").strip()
    if not phone:
        print(f"[HUMAN-REPLY] thread {t.id} sem external_user_phone; nada enviado")
        return {"ok": True, "message_id": msg.id, "sent": False}

    try:
        sid = whatsapp_send_text(phone, body.content)  # <- síncrono, sem await
        print(f"[HUMAN-REPLY][WHATSAPP] thread={t.id} to={phone} id={sid}")
        sent = True
    except Exception as e:
        print(f"[HUMAN-REPLY][WHATSAPP][ERROR] thread={t.id} to={phone} err={e}")
        sent = False

    # 3) Cancelar batcher para impedir resposta da IA
    batcher = get_batcher()
    if batcher:
        phone_e164 = phone.replace("whatsapp:", "").strip()
        if phone_e164 and not phone_e164.startswith("+"):
            phone_e164 = "+" + phone_e164
        batcher.cancel_flush_and_clear(phone_e164)

    return {"ok": True, "message_id": msg.id, "sent": sent}
