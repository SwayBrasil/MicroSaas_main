# api/tests/test_takeover_auto_resume.py
"""
Testes para Human Takeover + Auto-Resume (Z-API).
Rodar: cd api && pytest tests/test_takeover_auto_resume.py -v
"""
import os
import logging
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, patch, MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Usar SQLite em memória para testes isolados (schema vem do model, sem migrations PG)
TEST_DB_URL = "sqlite:///:memory:"
engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False})
Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)


@pytest.fixture
def db_session():
    from app.models import Base, User, Thread
    Base.metadata.create_all(engine)
    session = Session()
    try:
        user = User(email="Admin", password_hash="hash")
        session.add(user)
        session.commit()
        session.refresh(user)
        yield session, user
    finally:
        session.close()


@pytest.fixture
def owner_and_thread(db_session):
    session, user = db_session
    from app.models import Thread
    t = Thread(
        user_id=user.id,
        title="Test",
        external_user_phone="+5511999999999",
        human_takeover=False,
    )
    session.add(t)
    session.commit()
    session.refresh(t)
    return session, user, t


@pytest.mark.asyncio
async def test_takeover_blocks_llm_when_lock_valid(owner_and_thread):
    """human_takeover=True e human_takeover_until no futuro → retorna skip, não chama LLM."""
    session, user, thread = owner_and_thread
    thread.human_takeover = True
    thread.human_takeover_until = datetime.now(timezone.utc) + timedelta(minutes=60)
    session.add(thread)
    session.commit()
    session.refresh(thread)

    logger = logging.getLogger("test")
    with patch("app.main.run_llm", new_callable=AsyncMock) as mock_llm:
        with patch("app.main.whatsapp_send_text"):
            from app.main import _process_incoming_whatsapp_message
            result = await _process_incoming_whatsapp_message(
                "ZAPI", "+5511999999999", "Oi", [], None, session, logger
            )
    assert result.get("skipped_llm") is True
    mock_llm.assert_not_called()


@pytest.mark.asyncio
async def test_auto_resume_by_expiration(owner_and_thread):
    """human_takeover=True e human_takeover_until no passado → IA volta a responder."""
    session, user, thread = owner_and_thread
    thread.human_takeover = True
    thread.human_takeover_until = datetime.now(timezone.utc) - timedelta(minutes=5)
    session.add(thread)
    session.commit()
    session.refresh(thread)

    logger = logging.getLogger("test")
    with patch("app.main.run_llm", new_callable=AsyncMock, return_value="Resposta da IA"):
        with patch("app.main.whatsapp_send_text"):
            from app.main import _process_incoming_whatsapp_message
            result = await _process_incoming_whatsapp_message(
                "ZAPI", "+5511999999999", "Oi", [], None, session, logger
            )
    assert result.get("skipped_llm") is not True
    session.refresh(thread)
    assert thread.human_takeover is False
    assert thread.human_takeover_until is None


@pytest.mark.asyncio
async def test_auto_resume_by_user_waiting(owner_and_thread):
    """last_user_message_at > last_human_message_at e espera >= HUMAN_AUTO_RESUME_USER_WAIT_MINUTES → IA volta."""
    session, user, thread = owner_and_thread
    now = datetime.now(timezone.utc)
    thread.human_takeover = True
    thread.last_human_message_at = now - timedelta(minutes=20)
    thread.last_user_message_at = now - timedelta(minutes=19)  # usuário falou depois do humano
    thread.human_takeover_until = now + timedelta(minutes=10)  # lock ainda válido
    session.add(thread)
    session.commit()
    session.refresh(thread)

    logger = logging.getLogger("test")
    with patch("app.main.run_llm", new_callable=AsyncMock, return_value="Resposta"):
        with patch("app.main.whatsapp_send_text"):
            from app.main import _process_incoming_whatsapp_message
            result = await _process_incoming_whatsapp_message(
                "ZAPI", "+5511999999999", "Oi", [], None, session, logger
            )
    assert result.get("skipped_llm") is not True
    session.refresh(thread)
    assert thread.human_takeover is False
    assert thread.human_takeover_until is None


@pytest.mark.asyncio
async def test_last_user_message_at_updated(owner_and_thread):
    """Mensagem inbound do usuário atualiza thread.last_user_message_at."""
    session, user, thread = owner_and_thread
    assert thread.last_user_message_at is None

    logger = logging.getLogger("test")
    with patch("app.main.run_llm", new_callable=AsyncMock, return_value="Ok"):
        with patch("app.main.whatsapp_send_text"):
            from app.main import _process_incoming_whatsapp_message
            await _process_incoming_whatsapp_message(
                "ZAPI", "+5511999999999", "Oi", [], None, session, logger
            )
    session.refresh(thread)
    assert thread.last_user_message_at is not None


@pytest.mark.asyncio
async def test_takeover_with_null_until_never_auto_resumes(owner_and_thread):
    """Takeover ativo com human_takeover_until=None (ex: no_automation/wedding) nunca auto-resume → sempre skip."""
    session, user, thread = owner_and_thread
    thread.human_takeover = True
    thread.human_takeover_until = None
    thread.last_human_message_at = None
    session.add(thread)
    session.commit()
    session.refresh(thread)

    logger = logging.getLogger("test")
    with patch("app.main.run_llm", new_callable=AsyncMock) as mock_llm:
        with patch("app.main.whatsapp_send_text"):
            from app.main import _process_incoming_whatsapp_message
            result = await _process_incoming_whatsapp_message(
                "ZAPI", "+5511999999999", "Oi", [], None, session, logger
            )
    assert result.get("skipped_llm") is True
    mock_llm.assert_not_called()
    session.refresh(thread)
    assert thread.human_takeover is True


@pytest.mark.asyncio
async def test_thread_with_null_timestamps_stable(owner_and_thread):
    """Thread sem timestamps (human_takeover_until, last_* null) não quebra; processamento segue se human_takeover=False."""
    session, user, thread = owner_and_thread
    thread.human_takeover = False
    thread.human_takeover_until = None
    thread.last_human_message_at = None
    thread.last_user_message_at = None
    session.add(thread)
    session.commit()
    session.refresh(thread)

    logger = logging.getLogger("test")
    with patch("app.main.run_llm", new_callable=AsyncMock, return_value="Resposta"):
        with patch("app.main.whatsapp_send_text"):
            from app.main import _process_incoming_whatsapp_message
            result = await _process_incoming_whatsapp_message(
                "ZAPI", "+5511999999999", "Oi", [], None, session, logger
            )
    assert result.get("status") == "ok"
    assert result.get("skipped_llm") is not True


# Teste do webhook: takeover ativado por humano seta human_takeover, last_human_message_at, human_takeover_until
@pytest.mark.asyncio
async def test_webhook_from_me_human_sets_takeover_fields():
    """POST /webhooks/zapi com fromMe=true, fromApi=false seta takeover e timestamps na thread."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db import get_db
    from app.models import Base, User, Thread

    Base.metadata.create_all(engine)
    session = Session()
    user = User(email="Admin", password_hash="hash")
    session.add(user)
    session.commit()
    session.refresh(user)
    thread = Thread(
        user_id=user.id,
        title="Test",
        external_user_phone="+5511888888888",
        human_takeover=False,
    )
    session.add(thread)
    session.commit()
    session.refresh(thread)
    thread_id = thread.id

    def override_get_db():
        try:
            yield session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    payload = {
        "fromMe": True,
        "fromApi": False,
        "phone": "5511888888888",
        "text": {"message": "Resposta do humano pelo celular"},
    }
    try:
        resp = client.post("/webhooks/zapi", json=payload)
        assert resp.status_code == 200
        session.refresh(thread)
        assert thread.human_takeover is True
        assert thread.last_human_message_at is not None
        assert thread.human_takeover_until is not None
    finally:
        app.dependency_overrides.pop(get_db, None)
        session.close()
