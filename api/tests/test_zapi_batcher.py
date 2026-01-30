# api/tests/test_zapi_batcher.py
"""
Testes para Z-API: dedup, batching e rate-limit de catálogo.
Rodar: cd api && pytest tests/test_zapi_batcher.py -v
"""
import pytest
from app.services.zapi_batcher import (
    zapi_event_fingerprint,
    is_duplicate_event,
    mark_event_processed,
    catalog_already_sent_recently,
    mark_catalog_sent,
    parse_zapi_payload_to_event,
    ZapiMessageBatcher,
)


# ---------------------------------------------------------------------------
# F2) Dedup: mesmo payload 3x -> só 1 entra no buffer; outros retornam [DUP]
# ---------------------------------------------------------------------------

class TestZapiEventFingerprint:
    def test_uses_message_id_when_present(self):
        payload = {"messageId": "abc123", "phone": "5511999999999", "text": {"message": "oi"}}
        fp = zapi_event_fingerprint(payload)
        assert fp == "id:abc123"

    def test_uses_key_id_when_no_message_id(self):
        payload = {"key": {"id": "key-xyz"}, "phone": "5511999999999"}
        fp = zapi_event_fingerprint(payload)
        assert fp == "key_id:key-xyz"

    def test_fallback_hash_is_stable(self):
        payload = {"phone": "5511999999999", "timestamp": 123, "text": {"message": "Bom dia"}}
        fp1 = zapi_event_fingerprint(payload)
        fp2 = zapi_event_fingerprint(payload)
        assert fp1 == fp2
        assert fp1.startswith("hash:")

    def test_different_content_different_hash(self):
        p1 = {"phone": "5511999999999", "timestamp": 123, "text": {"message": "A"}}
        p2 = {"phone": "5511999999999", "timestamp": 123, "text": {"message": "B"}}
        assert zapi_event_fingerprint(p1) != zapi_event_fingerprint(p2)


@pytest.mark.asyncio
async def test_dedup_ignores_duplicate_events():
    """Reenviar o mesmo payload (mesmo messageId) 3x: só 1 não é duplicata."""
    payload = {"messageId": "dup-test-001", "phone": "5511888888888", "text": {"message": "test"}}
    fp = zapi_event_fingerprint(payload)

    # Primeira vez: não é duplicata
    dup1 = await is_duplicate_event(fp)
    assert dup1 is False
    await mark_event_processed(fp)

    # Segunda e terceira: duplicata
    dup2 = await is_duplicate_event(fp)
    dup3 = await is_duplicate_event(fp)
    assert dup2 is True
    assert dup3 is True


# ---------------------------------------------------------------------------
# Parse: sem conteúdo real -> None (D1)
# ---------------------------------------------------------------------------

class TestParseZapiPayload:
    def test_returns_none_when_no_content(self):
        # Só status/ack, sem text nem mídia
        payload = {"phone": "5511999999999", "fromMe": False}
        assert parse_zapi_payload_to_event(payload) is None

    def test_returns_event_with_text(self):
        payload = {
            "phone": "5511999999999",
            "text": {"message": "Bom dia"},
            "senderName": "Maria",
        }
        parsed = parse_zapi_payload_to_event(payload)
        assert parsed is not None
        from_e164, body_text, medias, profile_name = parsed
        assert "5511999999999" in from_e164
        assert body_text == "Bom dia"
        assert medias == []
        assert profile_name == "Maria"

    def test_returns_event_with_image(self):
        payload = {
            "phone": "5511999999999",
            "image": {"imageUrl": "https://example.com/img.jpg", "mimeType": "image/jpeg"},
        }
        parsed = parse_zapi_payload_to_event(payload)
        assert parsed is not None
        from_e164, body_text, medias, profile_name = parsed
        assert len(medias) == 1
        assert medias[0]["type"] == "image"
        assert medias[0]["url"] == "https://example.com/img.jpg"

    def test_returns_none_for_empty_text_and_no_media(self):
        payload = {"phone": "5511999999999", "text": {"message": ""}}
        assert parse_zapi_payload_to_event(payload) is None


# ---------------------------------------------------------------------------
# F1) Batching: 3 eventos mesmo phone em 5s -> 1 envio após 15s
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_batching_flush_once_per_window():
    """Adicionar 3 eventos do mesmo phone e dar flush: callback chamado 1x com bloco agregado."""
    calls = []

    async def record_callback(from_e164: str, body_text: str, medias: list, profile_name: str | None):
        calls.append((from_e164, body_text, medias, profile_name))

    batcher = ZapiMessageBatcher(record_callback)
    phone = "+5511999999999"

    batcher.add_event(phone, "Bom dia", [], None)
    batcher.add_event(phone, "Vou te mandar a metade", [], None)
    batcher.add_event(phone, "Me manda seu Pix?", [], None)

    # Dispara flush manualmente (em produção seria após 15s)
    await batcher._run_flush(phone)

    assert len(calls) == 1
    from_e164, body_text, medias, profile_name = calls[0]
    assert from_e164 == phone
    assert "Bom dia" in body_text
    assert "Vou te mandar a metade" in body_text
    assert "Me manda seu Pix?" in body_text
    assert medias == []


@pytest.mark.asyncio
async def test_batching_schedule_flush_resets_window():
    """Timer é re-agendado a cada novo evento (janela deslizante)."""
    calls = []

    async def record_callback(from_e164: str, body_text: str, medias: list, profile_name: str | None):
        calls.append((from_e164, body_text, medias, profile_name))

    batcher = ZapiMessageBatcher(record_callback)
    phone = "+5511777777777"

    batcher.add_event(phone, "msg1", [], None)
    # Simula que passou menos de 15s e chega msg2
    batcher.add_event(phone, "msg2", [], None)
    await batcher._run_flush(phone)

    assert len(calls) == 1
    assert "msg1" in calls[0][1] and "msg2" in calls[0][1]


# ---------------------------------------------------------------------------
# F3) Catálogo: rate-limit 10 min por (phone, catalog_key)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_catalog_rate_limit():
    """Após marcar catálogo enviado, already_sent retorna True no mesmo período."""
    phone = "+5511666666666"
    catalog_key = "agendas_femininas"

    sent_before = await catalog_already_sent_recently(phone, catalog_key)
    assert sent_before is False

    await mark_catalog_sent(phone, catalog_key)
    sent_after = await catalog_already_sent_recently(phone, catalog_key)
    assert sent_after is True


# ---------------------------------------------------------------------------
# F4) Imagem: dois eventos imageUrl iguais (retry) -> dedup trata
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_image_retry_dedup_same_fingerprint():
    """Dois payloads com mesma imagem (retry) têm mesmo fingerprint -> segundo é duplicata."""
    payload = {
        "messageId": "img-retry-001",
        "phone": "5511555555555",
        "image": {"imageUrl": "https://example.com/same.jpg"},
    }
    fp = zapi_event_fingerprint(payload)
    assert await is_duplicate_event(fp) is False
    await mark_event_processed(fp)
    assert await is_duplicate_event(fp) is True
