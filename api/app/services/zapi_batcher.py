# app/services/zapi_batcher.py
"""
Z-API: dedup de eventos, batching por usuário (15s debounce) e rate-limit de catálogo.
- Idempotência: ignora eventos duplicados (webhook retries).
- Batching: agrupa mensagens do mesmo usuário em janela de 15s e responde UMA vez.
- Catálogo: envia no máximo 1 vez por (phone, catalog_key) a cada 10 min.
"""
import asyncio
import hashlib
import json
import logging
import os
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable, Awaitable

logger = logging.getLogger(__name__)

# Configurações (env)
ZAPI_BATCH_WINDOW_SECONDS = int(os.getenv("ZAPI_BATCH_WINDOW_SECONDS", "15"))
ZAPI_DEDUP_TTL_SECONDS = int(os.getenv("ZAPI_DEDUP_TTL_SECONDS", "600"))
ZAPI_CATALOG_TTL_SECONDS = int(os.getenv("ZAPI_CATALOG_TTL_SECONDS", "600"))


# ---------------------------------------------------------------------------
# PARTE A — IDEMPOTÊNCIA (anti-retry / anti-duplicação)
# ---------------------------------------------------------------------------

def zapi_event_fingerprint(payload: dict) -> str:
    """
    Gera fingerprint único do evento para dedup.
    Prioridade: messageId/id; fallback: sha256 de campos estáveis.
    """
    # Prioridade 1: IDs explícitos
    msg_id = (
        payload.get("messageId")
        or payload.get("zaapId")
        or payload.get("id")
    )
    if msg_id:
        return f"id:{msg_id}"

    key = payload.get("key", {})
    if isinstance(key, dict) and key.get("id"):
        return f"key_id:{key['id']}"

    text_obj = payload.get("text", {})
    if isinstance(text_obj, dict) and text_obj.get("id"):
        return f"text_id:{text_obj['id']}"

    # Fallback: campos estáveis normalizados
    phone = (
        payload.get("phone")
        or payload.get("phoneNumber")
        or payload.get("from")
        or ""
    )
    if isinstance(phone, str):
        phone = phone.replace("@s.whatsapp.net", "").replace("@c.us", "").strip()

    ts = payload.get("timestamp") or payload.get("serverTimestamp") or 0
    text_msg = ""
    text_data = payload.get("text", {})
    if isinstance(text_data, dict):
        text_msg = text_data.get("message", "") or text_data.get("body", "")
    elif isinstance(text_data, str):
        text_msg = text_data

    image_url = ""
    if payload.get("image") and isinstance(payload["image"], dict):
        image_url = payload["image"].get("imageUrl") or payload["image"].get("url") or ""
    audio_url = ""
    if payload.get("audio") and isinstance(payload["audio"], dict):
        audio_url = payload["audio"].get("audioUrl") or payload["audio"].get("url") or ""
    doc_url = ""
    if payload.get("document") and isinstance(payload.get("document"), dict):
        doc_url = payload["document"].get("documentUrl") or payload["document"].get("url") or ""

    canonical = json.dumps(
        {"p": phone, "t": ts, "text": text_msg, "img": image_url, "aud": audio_url, "doc": doc_url},
        sort_keys=True,
        ensure_ascii=False,
    )
    h = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"hash:{h}"


# Cache em memória com TTL (limitação: múltiplas instâncias podem duplicar)
_processed_events: dict[str, float] = {}
_processed_lock = asyncio.Lock()


def _clean_expired_processed():
    now = time.monotonic()
    expired = [k for k, v in _processed_events.items() if (now - v) > ZAPI_DEDUP_TTL_SECONDS]
    for k in expired:
        del _processed_events[k]


async def is_duplicate_event(fp: str) -> bool:
    async with _processed_lock:
        _clean_expired_processed()
        return fp in _processed_events


async def mark_event_processed(fp: str) -> None:
    async with _processed_lock:
        _processed_events[fp] = time.monotonic()


# ---------------------------------------------------------------------------
# PARTE C — Rate-limit de catálogo (1 envio por phone+catalog_key a cada TTL)
# ---------------------------------------------------------------------------

_catalog_sent: dict[tuple[str, str], float] = {}
_catalog_lock = asyncio.Lock()


def _clean_expired_catalog():
    now = time.monotonic()
    expired = [
        k for k, v in _catalog_sent.items()
        if (now - v) > ZAPI_CATALOG_TTL_SECONDS
    ]
    for k in expired:
        del _catalog_sent[k]


async def catalog_already_sent_recently(phone_e164: str, catalog_key: str) -> bool:
    key = (phone_e164.strip(), catalog_key.strip().lower())
    async with _catalog_lock:
        _clean_expired_catalog()
        return key in _catalog_sent


async def mark_catalog_sent(phone_e164: str, catalog_key: str) -> None:
    key = (phone_e164.strip(), catalog_key.strip().lower())
    async with _catalog_lock:
        _catalog_sent[key] = time.monotonic()


# ---------------------------------------------------------------------------
# PARTE B — Batching (janela deslizante 15s)
# ---------------------------------------------------------------------------

@dataclass
class MediaItem:
    type: str
    url: str
    mime_type: str | None
    filename: str | None
    zapi_message_id: str | None = None


@dataclass
class BatchBuffer:
    texts: list[str] = field(default_factory=list)
    medias: list[MediaItem] = field(default_factory=list)
    profile_name: str | None = None
    last_updated: float = field(default_factory=time.monotonic)


# Tipo do callback de processamento: (from_e164, body_text, medias, profile_name) -> None
ProcessCallback = Callable[[str, str, list[dict], str | None], Awaitable[None]]


class ZapiMessageBatcher:
    """
    Agrupa mensagens por phone em janela deslizante (15s) e dispara UMA resposta por bloco.
    """
    def __init__(self, process_callback: ProcessCallback):
        self._process = process_callback
        self._buffers: dict[str, BatchBuffer] = {}
        self._timers: dict[str, asyncio.Task[None] | None] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._lock_creation = asyncio.Lock()

    async def _lock_for(self, phone: str) -> asyncio.Lock:
        async with self._lock_creation:
            if phone not in self._locks:
                self._locks[phone] = asyncio.Lock()
            return self._locks[phone]

    def _cancel_timer(self, phone: str) -> None:
        t = self._timers.get(phone)
        if t and not t.done():
            t.cancel()
        self._timers[phone] = None

    async def _run_flush(self, phone: str) -> None:
        lock = await self._lock_for(phone)
        async with lock:
            # Clear our own task reference so we don't cancel ourselves (we ARE the timer).
            self._timers[phone] = None
            buf = self._buffers.pop(phone, None)
            if not buf:
                return
            n_texts = len(buf.texts)
            n_medias = len(buf.medias)
            logger.info(
                "[ZAPI][BATCH] Flush para %s: %d texto(s), %d mídia(s) — respondendo UMA vez",
                phone, n_texts, n_medias
            )
            # Construir conteúdo agregado
            body_text = "\n".join(filter(None, buf.texts)) if buf.texts else ""
            medias = [
                {
                    "url": m.url,
                    "type": m.type,
                    "filename": m.filename,
                    "mime_type": m.mime_type,
                    "zapi_message_id": m.zapi_message_id,
                }
                for m in buf.medias
            ]
            profile_name = buf.profile_name
        # Fora do lock: processar (pode demorar). Callback é awaited no mesmo event loop.
        try:
            await self._process(phone, body_text, medias, profile_name)
        except Exception as e:
            logger.exception("[ZAPI][BATCH] Erro no flush para %s: %s", phone, e)
            logger.error("[ZAPI][BATCH] Traceback: %s", traceback.format_exc())

    def schedule_flush(self, phone: str) -> None:
        """Cancela timer anterior e agenda flush em ZAPI_BATCH_WINDOW_SECONDS."""
        self._cancel_timer(phone)

        async def _sleep_then_flush():
            try:
                await asyncio.sleep(ZAPI_BATCH_WINDOW_SECONDS)
                await self._run_flush(phone)
            except asyncio.CancelledError:
                pass

        self._timers[phone] = asyncio.create_task(_sleep_then_flush())

    def add_event(
        self,
        phone_e164: str,
        body_text: str,
        medias: list[dict],
        profile_name: str | None,
    ) -> None:
        """Adiciona evento ao buffer do usuário e re-agenda o flush (janela deslizante)."""
        phone = phone_e164.strip()
        if phone not in self._buffers:
            self._buffers[phone] = BatchBuffer()

        buf = self._buffers[phone]
        if body_text:
            buf.texts.append(body_text.strip())
        for m in medias:
            buf.medias.append(
                MediaItem(
                    type=m.get("type", "document"),
                    url=m.get("url", ""),
                    mime_type=m.get("mime_type"),
                    filename=m.get("filename"),
                    zapi_message_id=m.get("zapi_message_id"),
                )
            )
        if profile_name:
            buf.profile_name = profile_name
        buf.last_updated = time.monotonic()
        self.schedule_flush(phone)

    def cancel_flush_and_clear(self, phone: str) -> None:
        """
        Cancela timer ativo e limpa buffer para o phone.
        Idempotente: seguro chamar várias vezes.
        """
        phone = phone.strip()
        self._cancel_timer(phone)
        if phone in self._buffers:
            self._buffers.pop(phone, None)
            logger.info("[ZAPI][BATCH] cancel_flush_and_clear: phone=%s", phone)


# Registry global para acesso ao batcher (evita ciclo main <-> takeover)
_batcher_instance: ZapiMessageBatcher | None = None


def register_batcher(batcher: ZapiMessageBatcher) -> None:
    global _batcher_instance
    _batcher_instance = batcher


def get_batcher() -> ZapiMessageBatcher | None:
    return _batcher_instance


def parse_zapi_payload_to_event(payload: dict) -> tuple[str, str, list[dict], str | None] | None:
    """
    Extrai (phone_e164, body_text, medias, profile_name) do payload Z-API.
    Retorna None se não houver conteúdo real (texto ou mídia).
    """
    phone_digits = (
        payload.get("phone")
        or payload.get("phoneNumber")
        or payload.get("from")
        or ""
    )
    if isinstance(phone_digits, str):
        phone_digits = phone_digits.replace("@s.whatsapp.net", "").replace("@c.us", "").strip()
    if not phone_digits:
        key = payload.get("key", {})
        if isinstance(key, dict) and key.get("remoteJid"):
            phone_digits = key["remoteJid"].split("@")[0]
    if not phone_digits:
        return None

    from_e164 = "+" + phone_digits if not phone_digits.startswith("+") else phone_digits

    body_text = ""
    text_data = payload.get("text", {})
    if isinstance(text_data, dict):
        body_text = text_data.get("message", "") or text_data.get("body", "")
    elif isinstance(text_data, str):
        body_text = text_data
    if not body_text:
        msg_data = payload.get("message", {})
        if isinstance(msg_data, dict):
            text_obj = msg_data.get("text", {}) or msg_data.get("conversation", "")
            if isinstance(text_obj, dict):
                body_text = text_obj.get("message", "") or text_obj.get("body", "")
            elif isinstance(text_obj, str):
                body_text = text_obj
    if not body_text:
        body_text = payload.get("body", "") or payload.get("messageText", "") or ""

    zapi_message_id = (
        payload.get("messageId")
        or payload.get("zaapId")
        or payload.get("id")
        or (payload.get("key", {}) or {}).get("id") if isinstance(payload.get("key"), dict) else None
    )

    def _media_url(obj: dict, *keys: str) -> str:
        for k in keys:
            v = obj.get(k)
            if v and isinstance(v, str):
                return v
        return ""

    medias: list[dict] = []
    if payload.get("audio") and isinstance(payload["audio"], dict):
        a = payload["audio"]
        url = _media_url(a, "audioUrl", "url", "mediaUrl", "link", "downloadUrl")
        if url:
            medias.append({
                "url": url,
                "type": "audio",
                "filename": None,
                "mime_type": a.get("mimeType") or a.get("mimetype"),
                "zapi_message_id": zapi_message_id,
            })
    # image: payload.image ou payload.imageMessage ou payload.photo
    for img_key in ("image", "imageMessage", "photo"):
        img = payload.get(img_key) if isinstance(payload.get(img_key), dict) else None
        if img:
            url = _media_url(img, "imageUrl", "url", "mediaUrl", "link", "downloadUrl")
            if url:
                medias.append({
                    "url": url,
                    "type": "image",
                    "filename": img.get("fileName") or img.get("filename"),
                    "mime_type": img.get("mimeType") or img.get("mimetype"),
                    "zapi_message_id": zapi_message_id,
                })
            break
    # document: payload.document ou payload.documentMessage
    for doc_key in ("document", "documentMessage"):
        doc = payload.get(doc_key) if isinstance(payload.get(doc_key), dict) else None
        if doc:
            url = _media_url(doc, "documentUrl", "url", "mediaUrl", "link", "downloadUrl")
            if url:
                medias.append({
                    "url": url,
                    "type": "document",
                    "filename": doc.get("fileName") or doc.get("filename"),
                    "mime_type": doc.get("mimeType") or doc.get("mimetype"),
                    "zapi_message_id": zapi_message_id,
                })
            break

    if not body_text.strip() and not medias:
        return None

    profile_name = (
        payload.get("senderName")
        or payload.get("chatName")
        or payload.get("pushName")
        or payload.get("name")
    )

    return (from_e164, body_text.strip() or "", medias, profile_name)
