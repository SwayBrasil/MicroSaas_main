"""
Serviço para processar mídia recebida via WhatsApp:
- Áudio: transcrição com Whisper
- Imagens: descrição com GPT-4 Vision
- Documentos: extração de texto/descrição com GPT-4 Vision
"""
import os
import httpx
import tempfile
from typing import Optional, Dict, Any
from openai import OpenAI

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))


async def download_media_from_zapi(media_id: str = None, message_id: str = None) -> bytes:
    """
    Tenta baixar mídia diretamente da API do Z-API usando messageId.
    Nota: O Z-API pode não ter endpoint direto para download, mas tentamos como fallback.
    """
    import httpx
    import logging
    logger = logging.getLogger(__name__)
    
    zapi_instance_id = os.getenv("ZAPI_INSTANCE_ID")
    zapi_token = os.getenv("ZAPI_TOKEN")
    zapi_client_token = os.getenv("ZAPI_CLIENT_TOKEN")
    
    if not zapi_instance_id or not zapi_token or not zapi_client_token:
        raise Exception("Credenciais Z-API não configuradas")
    
    # Usa messageId se disponível, senão mediaId
    identifier = message_id or media_id
    if not identifier:
        raise Exception("messageId ou mediaId necessário para baixar mídia do Z-API")
    
    base_url = f"https://api.z-api.io/instances/{zapi_instance_id}/token/{zapi_token}"
    headers = {
        "Client-Token": zapi_client_token
    }
    
    # Tenta diferentes endpoints possíveis do Z-API
    possible_endpoints = [
        f"{base_url}/download-media/{identifier}",
        f"{base_url}/media/{identifier}",
        f"{base_url}/message/{identifier}/media",
    ]
    
    async with httpx.AsyncClient(timeout=60.0) as http_client:
        for endpoint in possible_endpoints:
            try:
                logger.info(f"[ZAPI_DOWNLOAD] Tentando endpoint: {endpoint}")
                response = await http_client.get(endpoint, headers=headers)
                if response.status_code == 200:
                    logger.info(f"[ZAPI_DOWNLOAD] Download bem-sucedido via {endpoint}: {len(response.content)} bytes")
                    return response.content
            except httpx.HTTPStatusError as e:
                logger.warning(f"[ZAPI_DOWNLOAD] Endpoint {endpoint} retornou {e.response.status_code}")
                continue
            except Exception as e:
                logger.warning(f"[ZAPI_DOWNLOAD] Erro ao tentar {endpoint}: {str(e)}")
                continue
        
        # Se nenhum endpoint funcionou, retorna erro
        raise Exception(f"Nenhum endpoint do Z-API funcionou para baixar mídia com messageId {identifier}")


async def download_media(url: str, auth: tuple = None, zapi_message_id: str = None) -> bytes:
    """
    Baixa mídia de diferentes provedores:
    - Twilio: requer autenticação Basic Auth
    - Backblaze B2 (Z-API): URLs assinadas temporárias, tenta via API Z-API se falhar
    - Outros: tenta sem autenticação primeiro
    
    Args:
        url: URL da mídia
        auth: Tupla (username, password) para autenticação (opcional)
        zapi_message_id: ID da mensagem do Z-API para tentar download direto se URL falhar
    """
    import logging
    logger = logging.getLogger(__name__)
    
    # Detecta o provedor pela URL
    is_backblaze = "backblazeb2.com" in url.lower()
    is_twilio = "twilio.com" in url.lower() or "twilio" in url.lower()
    
    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True, max_redirects=10) as http_client:
        try:
            # Para Backblaze B2 (Z-API), tenta primeiro sem autenticação (URLs assinadas)
            if is_backblaze:
                try:
                    logger.info(f"[MEDIA_DOWNLOAD] Tentando baixar do Backblaze B2: {url[:100]}...")
                    # URLs do Backblaze B2 geralmente são assinadas e não precisam de auth
                    response = await http_client.get(url)
                    response.raise_for_status()
                    logger.info(f"[MEDIA_DOWNLOAD] Download do Backblaze bem-sucedido: {len(response.content)} bytes")
                    return response.content
                except httpx.HTTPStatusError as e:
                    if e.response.status_code == 401:
                        logger.warning(f"[MEDIA_DOWNLOAD] Erro 401 ao baixar do Backblaze, tentando via API Z-API...")
                        # Se falhar com 401, tenta baixar via API do Z-API se tiver messageId
                        if zapi_message_id:
                            try:
                                logger.info(f"[MEDIA_DOWNLOAD] Tentando baixar via API Z-API com messageId: {zapi_message_id}")
                                return await download_media_from_zapi(message_id=zapi_message_id)
                            except Exception as zapi_error:
                                logger.error(f"[MEDIA_DOWNLOAD] Erro ao baixar via Z-API: {str(zapi_error)}")
                                # Continua para tentar outras opções
                        
                        # Tenta com credenciais do Backblaze se disponíveis
                        b2_key_id = os.getenv("BACKBLAZE_B2_KEY_ID")
                        b2_app_key = os.getenv("BACKBLAZE_B2_APP_KEY")
                        if b2_key_id and b2_app_key:
                            logger.info(f"[MEDIA_DOWNLOAD] Tentando com credenciais do Backblaze...")
                            response = await http_client.get(url, auth=(b2_key_id, b2_app_key))
                            response.raise_for_status()
                            return response.content
                        else:
                            # Se não tiver credenciais e não conseguiu via Z-API, retorna erro
                            raise Exception(f"Erro 401 ao baixar mídia do Backblaze. URL pode ter expirado. Tente novamente ou configure credenciais do Backblaze. URL: {url[:100]}...")
                    raise
            
            # Para Twilio, usa autenticação
            elif is_twilio:
                if auth:
                    response = await http_client.get(url, auth=auth)
                else:
                    # Tenta com credenciais do Twilio se disponíveis
                    twilio_sid = os.getenv("TWILIO_ACCOUNT_SID")
                    twilio_token = os.getenv("TWILIO_AUTH_TOKEN")
                    if twilio_sid and twilio_token:
                        response = await http_client.get(url, auth=(twilio_sid, twilio_token))
                    else:
                        response = await http_client.get(url)
                
                response.raise_for_status()
                return response.content
            
            # Para outros provedores, tenta sem autenticação primeiro
            else:
                response = await http_client.get(url)
                response.raise_for_status()
                return response.content
                
        except httpx.HTTPStatusError as e:
            # Se for redirect, tenta seguir manualmente
            if e.response.status_code in (301, 302, 303, 307, 308):
                redirect_url = e.response.headers.get("Location")
                if redirect_url:
                    # URL do redirect geralmente não precisa de autenticação
                    response = await http_client.get(redirect_url)
                    response.raise_for_status()
                    return response.content
            raise


async def transcribe_audio(audio_bytes: bytes, filename: str = "audio.ogg") -> str:
    """
    Transcreve áudio usando Whisper API da OpenAI.
    Retorna o texto transcrito.
    """
    try:
        # Cria arquivo temporário
        with tempfile.NamedTemporaryFile(delete=False, suffix=".ogg") as tmp_file:
            tmp_file.write(audio_bytes)
            tmp_path = tmp_file.name
        
        try:
            # Transcreve com Whisper
            with open(tmp_path, "rb") as audio_file:
                transcript = client.audio.transcriptions.create(
                    model="whisper-1",
                    file=audio_file,
                    language="pt"  # Português
                )
            return transcript.text
        finally:
            # Remove arquivo temporário
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
    except Exception as e:
        raise Exception(f"Erro ao transcrever áudio: {str(e)}")


async def describe_image(image_bytes: bytes, filename: str = "image.jpg") -> str:
    """
    Descreve imagem usando GPT-4 Vision.
    Retorna descrição detalhada da imagem.
    """
    try:
        import base64
        
        # Converte para base64
        image_base64 = base64.b64encode(image_bytes).decode('utf-8')
        
        # Determina o tipo MIME baseado na extensão
        mime_type = "image/jpeg"
        if filename.lower().endswith('.png'):
            mime_type = "image/png"
        elif filename.lower().endswith('.gif'):
            mime_type = "image/gif"
        elif filename.lower().endswith('.webp'):
            mime_type = "image/webp"
        
        # Usa GPT-4 Vision para descrever
        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "Descreva detalhadamente esta imagem. Inclua todos os elementos visíveis, textos, cores, objetos, pessoas, cenário e qualquer informação relevante. Se for um documento, descreva o conteúdo textual e visual."
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{mime_type};base64,{image_base64}"
                            }
                        }
                    ]
                }
            ],
            max_tokens=1000
        )
        
        return response.choices[0].message.content
    except Exception as e:
        raise Exception(f"Erro ao descrever imagem: {str(e)}")


async def process_document(document_bytes: bytes, filename: str, mime_type: str) -> str:
    """
    Processa documentos (PDF, DOCX, etc).
    Para PDFs e imagens, usa GPT-4 Vision.
    Para outros formatos, tenta extrair texto.
    """
    # Se for PDF ou imagem, usa GPT-4 Vision
    if mime_type.startswith("image/") or mime_type == "application/pdf":
        return await describe_image(document_bytes, filename)
    
    # Para outros formatos, tenta extrair texto básico
    # (pode ser expandido com bibliotecas específicas)
    try:
        if mime_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
            # DOCX - requer python-docx (não implementado ainda)
            return "Documento Word recebido. Por favor, descreva o conteúdo ou envie como PDF/imagem."
        elif mime_type == "text/plain":
            # Texto simples
            return document_bytes.decode('utf-8', errors='ignore')
        else:
            return f"Documento recebido ({mime_type}). Por favor, descreva o conteúdo ou envie como PDF/imagem."
    except Exception as e:
        return f"Erro ao processar documento: {str(e)}"


async def process_media(
    media_url: str,
    media_type: str,  # "audio", "image", "document"
    filename: str = None,
    mime_type: str = None,
    zapi_message_id: str = None  # ID da mensagem do Z-API para download alternativo
) -> Dict[str, Any]:
    """
    Processa mídia recebida e retorna o texto/descrição.
    
    Args:
        media_url: URL da mídia (Twilio, Backblaze B2, etc)
        media_type: "audio", "image", ou "document"
        filename: Nome do arquivo (opcional)
        mime_type: Tipo MIME (opcional)
    
    Returns:
        Dict com:
        - success: bool
        - content: str (texto transcrito/descrito)
        - error: str (se houver erro)
    """
    import logging
    logger = logging.getLogger(__name__)
    
    try:
        logger.info(f"[MEDIA_PROCESSOR] Iniciando download de mídia: type={media_type}, url={media_url[:100]}...")
        
        # Baixa a mídia
        try:
            media_bytes = await download_media(media_url, zapi_message_id=zapi_message_id)
            logger.info(f"[MEDIA_PROCESSOR] Download concluído: {len(media_bytes)} bytes")
        except Exception as download_error:
            error_msg = str(download_error)
            logger.error(f"[MEDIA_PROCESSOR] Erro ao baixar mídia: {error_msg}")
            
            # Mensagem de erro mais amigável
            if "401" in error_msg or "unauthorized" in error_msg.lower():
                return {
                    "success": False,
                    "error": f"Erro de autenticação ao baixar mídia. A URL pode ter expirado ou requer credenciais. Detalhes: {error_msg}"
                }
            else:
                return {
                    "success": False,
                    "error": f"Erro ao baixar mídia: {error_msg}"
                }
        
        if media_type == "audio":
            logger.info(f"[MEDIA_PROCESSOR] Transcrevendo áudio...")
            content = await transcribe_audio(media_bytes, filename or "audio.ogg")
            logger.info(f"[MEDIA_PROCESSOR] Transcrição concluída: {len(content)} caracteres")
            return {
                "success": True,
                "content": content,
                "type": "transcription"
            }
        elif media_type == "image":
            logger.info(f"[MEDIA_PROCESSOR] Descrevendo imagem...")
            content = await describe_image(media_bytes, filename or "image.jpg")
            logger.info(f"[MEDIA_PROCESSOR] Descrição concluída: {len(content)} caracteres")
            return {
                "success": True,
                "content": content,
                "type": "description"
            }
        elif media_type == "document":
            logger.info(f"[MEDIA_PROCESSOR] Processando documento...")
            content = await process_document(
                media_bytes,
                filename or "document",
                mime_type or "application/octet-stream"
            )
            logger.info(f"[MEDIA_PROCESSOR] Processamento concluído: {len(content)} caracteres")
            return {
                "success": True,
                "content": content,
                "type": "extraction"
            }
        else:
            return {
                "success": False,
                "error": f"Tipo de mídia não suportado: {media_type}"
            }
    except Exception as e:
        logger.error(f"[MEDIA_PROCESSOR] Erro geral ao processar mídia: {str(e)}", exc_info=True)
        return {
            "success": False,
            "error": str(e)
        }

