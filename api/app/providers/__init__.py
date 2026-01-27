# app/providers/__init__.py
"""
Facade para seleção do provedor WhatsApp (Twilio ou Z-API).
Mantém compatibilidade com código existente.
"""
import os

# Provider padrão: zapi
_PROVIDER_NAME = os.getenv("WHATSAPP_PROVIDER", "zapi").lower()

# Importa providers
from . import zapi as zapi_provider
from . import twilio as twilio_provider

# Provider ativo
_active_provider = None


def _get_provider():
    """Retorna o provider ativo baseado na variável de ambiente WHATSAPP_PROVIDER."""
    global _active_provider
    
    if _active_provider is None:
        if _PROVIDER_NAME == "zapi":
            _active_provider = zapi_provider
        elif _PROVIDER_NAME == "twilio":
            _active_provider = twilio_provider
        else:
            raise ValueError(
                f"WHATSAPP_PROVIDER inválido: {_PROVIDER_NAME}. "
                f"Valores aceitos: 'zapi', 'twilio'"
            )
    
    return _active_provider


def send_text(to_e164: str, body: str, sender: str = "BOT") -> str:
    """
    Envia mensagem de texto via provider ativo (Z-API ou Twilio).
    
    Args:
        to_e164: Número do destinatário (formato E.164)
        body: Conteúdo da mensagem
        sender: "BOT" ou "HUMANO" (apenas para log)
    
    Returns:
        ID da mensagem enviada (messageId/zaapId/SID)
    """
    provider = _get_provider()
    return provider.send_text(to_e164, body, sender)


def send_media(to_e164: str, media_url: str, media_type: str = "image", sender: str = "BOT") -> str:
    """
    Envia mídia via provider ativo (Z-API ou Twilio).
    
    Args:
        to_e164: Número do destinatário (formato E.164)
        media_url: URL pública da mídia
        media_type: "image" ou "document"
        sender: "BOT" ou "HUMANO" (apenas para log)
    
    Returns:
        ID da mensagem enviada (messageId/zaapId/SID)
    """
    provider = _get_provider()
    return provider.send_media(to_e164, media_url, media_type, sender)


# Exporta o provider ativo para uso direto (se necessário)
def get_active_provider():
    """Retorna o módulo do provider ativo."""
    return _get_provider()


# Exporta funções principais
__all__ = ["send_text", "send_media", "get_active_provider"]
