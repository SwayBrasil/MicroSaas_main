import os, httpx
GRAPH_BASE = "https://graph.facebook.com/v20.0"
ACCESS_TOKEN = os.getenv("META_ACCESS_TOKEN")
PHONE_NUMBER_ID = os.getenv("META_PHONE_NUMBER_ID")


async def send_text(to: str, text: str):
    """to: número sem + (apenas dígitos)."""
    url = f"{GRAPH_BASE}/{PHONE_NUMBER_ID}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "text",
        "text": {"body": text},
    }
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(url, json=payload, headers=headers)
        r.raise_for_status()
        return r.json()


async def send_media(to: str, media_url: str, media_type: str = "document", filename: str | None = None):
    """Envia documento ou imagem por URL. to: número sem +. media_type: 'document' ou 'image'."""
    url = f"{GRAPH_BASE}/{PHONE_NUMBER_ID}/messages"
    kind = "image" if media_type == "image" else "document"
    body = {"link": media_url}
    if kind == "document" and filename:
        body["filename"] = filename
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": kind,
        kind: body,
    }
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(url, json=payload, headers=headers)
        r.raise_for_status()
        return r.json()
