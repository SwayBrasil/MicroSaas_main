# app/providers/zapi.py
import os
import time
import re
import requests

# 🔧 Configurações de ambiente
INSTANCE_ID = os.getenv("ZAPI_INSTANCE_ID")
TOKEN = os.getenv("ZAPI_TOKEN")
CLIENT_TOKEN = os.getenv("ZAPI_CLIENT_TOKEN")

# Base URL da API Z-API
BASE_URL = f"https://api.z-api.io/instances/{INSTANCE_ID}/token/{TOKEN}"

# Limite de caracteres (mantém consistência com Twilio)
ZAPI_MAX_LENGTH = 1600

# Timeout para requisições HTTP
REQUEST_TIMEOUT = 25


def is_zapi_group_message(payload: dict) -> bool:
    """
    Detecta se uma mensagem do Z-API é de um grupo do WhatsApp.
    
    Implementa detecção defensiva por múltiplos sinais:
    1. Campo explícito (isGroup, groupId, group.id, group.name)
    2. Identificadores terminando com "@g.us" (padrão WhatsApp para grupos)
    3. Heurística combinada
    
    Args:
        payload: Payload JSON recebido do webhook Z-API
    
    Returns:
        True se a mensagem for de grupo, False caso contrário
    """
    if not payload or not isinstance(payload, dict):
        return False
    
    # 1) Campo explícito (se existir)
    if payload.get("isGroup") is True:
        return True
    
    if payload.get("groupId") is not None:
        return True
    
    group_obj = payload.get("group", {})
    if isinstance(group_obj, dict):
        if group_obj.get("id") is not None or group_obj.get("name") is not None:
            return True
    
    # 2) "remoteJid" / "chatId" / "from" / "to" / "conversationId" indicando grupo
    # Padrão WhatsApp: grupos terminam com "@g.us"
    group_indicators = ["chatId", "remoteJid", "from", "to", "conversationId"]
    
    for key in group_indicators:
        value = payload.get(key)
        if value and isinstance(value, str) and value.endswith("@g.us"):
            return True
    
    # Verifica também dentro de objetos aninhados (ex: key.remoteJid)
    key_obj = payload.get("key", {})
    if isinstance(key_obj, dict):
        remote_jid = key_obj.get("remoteJid")
        if remote_jid and isinstance(remote_jid, str) and remote_jid.endswith("@g.us"):
            return True
    
    # Busca recursiva por valores string contendo "@g.us" em chaves comuns
    # (future-proof para variações de payload)
    def _search_for_gus(value, depth=0):
        """Busca recursiva por '@g.us' em valores string"""
        if depth > 3:  # Limite de profundidade para evitar loops
            return False
        
        if isinstance(value, str):
            return "@g.us" in value
        elif isinstance(value, dict):
            # Verifica valores de chaves comuns primeiro
            for common_key in ["chatId", "remoteJid", "from", "to", "conversationId", "groupId"]:
                if common_key in value:
                    if _search_for_gus(value[common_key], depth + 1):
                        return True
            # Se não encontrou, busca recursivamente em todos os valores
            for v in value.values():
                if _search_for_gus(v, depth + 1):
                    return True
        elif isinstance(value, list):
            for item in value:
                if _search_for_gus(item, depth + 1):
                    return True
        
        return False
    
    # Executa busca recursiva no payload
    if _search_for_gus(payload):
        return True
    
    # 3) Heurística pelo phone:
    # Se payload tem "phone" mas também tem um identificador com "@g.us", tratar como grupo
    has_phone = payload.get("phone") is not None
    if has_phone:
        # Já verificamos os campos acima, mas fazemos uma última verificação
        # em campos que podem ter sido perdidos
        for key, value in payload.items():
            if isinstance(value, str) and "@g.us" in value:
                return True
    
    return False


def _normalize_to_e164_like(num: str) -> str:
    """
    Normaliza número para formato E.164 (+55...).
    Aceita entradas: "+55...", "whatsapp:+55...", "55..."
    """
    if not num:
        return ""
    # Remove prefixo whatsapp:
    normalized = str(num).replace("whatsapp:", "").strip()
    # Remove espaços e caracteres especiais (exceto +)
    normalized = normalized.replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
    # Garante que comece com +
    if normalized and not normalized.startswith("+"):
        normalized = "+" + normalized
    return normalized


def _to_zapi_phone(num: str) -> str:
    """
    Converte número E.164 para formato Z-API (somente dígitos, sem +).
    Exemplo: "+5561947565536" => "5561947565536"
    """
    e164 = _normalize_to_e164_like(num)
    # Remove o + e retorna apenas dígitos
    return e164.lstrip("+") if e164 else ""


def _split_message(text: str, max_length: int = ZAPI_MAX_LENGTH) -> list[str]:
    """
    Divide uma mensagem longa em chunks menores de forma inteligente.
    Reutiliza o mesmo algoritmo do Twilio para garantir comportamento idêntico.
    Respeita parágrafos, listas e mantém contexto semântico.
    """
    if len(text) <= max_length:
        return [text]
    
    # Não reserva espaço para indicador (removido conforme solicitado)
    effective_max = max_length
    
    chunks = []
    remaining = text.strip()
    
    while len(remaining) > effective_max:
        chunk = remaining[:effective_max]
        
        # Prioridade 1: Quebra dupla de linha (parágrafo)
        last_double_newline = chunk.rfind('\n\n')
        if last_double_newline != -1 and last_double_newline > effective_max * 0.5:
            split_pos = last_double_newline + 2
            chunks.append(remaining[:split_pos].strip())
            remaining = remaining[split_pos:].strip()
            continue
        
        # Prioridade 2: Detectar itens de lista numerada e quebrar APÓS cada item completo
        # Procura por padrões de lista: "1. **", "2. **", etc. (produtos)
        # Busca TODOS os itens no chunk atual para encontrar o último item completo
        list_patterns = [
            r'\n(\d+)\.\s+\*\*',  # "6. **["
            r'\n(\d+)\.\s+',       # "6. "
        ]
        
        best_list_break = -1
        last_item_end = -1
        
        # Busca todos os itens de lista no chunk
        for pattern in list_patterns:
            matches = list(re.finditer(pattern, remaining))
            if matches:
                # Encontra o último item completo que cabe no limite
                for match in reversed(matches):
                    item_start = match.start()
                    item_num = match.group(1) if match.groups() else None
                    
                    # Se o item começa antes do limite, procura onde ele termina
                    if item_start < effective_max:
                        # Procura o próximo item ou fim do texto
                        next_item_match = None
                        for next_match in matches:
                            if next_match.start() > item_start:
                                next_item_match = next_match
                                break
                        
                        if next_item_match:
                            # Item termina antes do próximo item
                            item_end = next_item_match.start()
                        else:
                            # É o último item, termina no fim do texto ou no limite
                            item_end = min(len(remaining), effective_max)
                        
                        # Se o item completo cabe, usa ele
                        if item_end <= effective_max and item_end > effective_max * 0.3:
                            last_item_end = item_end
                            best_list_break = item_end
                            break
                
                if best_list_break != -1:
                    break
        
        if best_list_break != -1:
            # Quebra após o item completo
            split_pos = best_list_break
            chunks.append(remaining[:split_pos].strip())
            remaining = remaining[split_pos:].strip()
            continue
        
        # Prioridade 3: Quebra simples de linha (se não estiver muito no início)
        last_newline = chunk.rfind('\n')
        if last_newline != -1 and last_newline > effective_max * 0.3:
            # Verifica se a próxima linha parece ser início de item de lista
            if last_newline + 1 < len(remaining):
                next_char = remaining[last_newline + 1:last_newline + 10]
                # Verifica padrões comuns de início de lista
                is_list_item = (
                    next_char.strip().startswith(('-', '*', '•')) or
                    (len(next_char) >= 2 and next_char[0].isdigit() and next_char[1] in ['.', ')'])
                )
                
                if is_list_item:
                    # Se a próxima linha é item de lista, quebra antes dela
                    split_pos = last_newline + 1
                    chunks.append(remaining[:split_pos].strip())
                    remaining = remaining[split_pos:].strip()
                    continue
            
            # Quebra normal em linha
            split_pos = last_newline + 1
            chunks.append(remaining[:split_pos].strip())
            remaining = remaining[split_pos:].strip()
            continue
        
        # Prioridade 3: Espaço (evita cortar palavras)
        last_space = chunk.rfind(' ')
        if last_space != -1 and last_space > effective_max * 0.5:
            split_pos = last_space + 1
            chunks.append(remaining[:split_pos].strip())
            remaining = remaining[split_pos:].strip()
            continue
        
        # Prioridade 4: Pontuação (ponto, vírgula, ponto e vírgula)
        for punct in ['. ', ', ', '; ', '! ', '? ']:
            last_punct = chunk.rfind(punct)
            if last_punct != -1 and last_punct > effective_max * 0.4:
                split_pos = last_punct + len(punct)
                chunks.append(remaining[:split_pos].strip())
                remaining = remaining[split_pos:].strip()
                break
        else:
            # Último recurso: corta no limite (evita cortar no meio de uma palavra se possível)
            # Tenta encontrar o último caractere não-alfanumérico
            for i in range(effective_max - 1, max(0, effective_max - 50), -1):
                if not chunk[i].isalnum():
                    split_pos = i + 1
                    chunks.append(remaining[:split_pos].strip())
                    remaining = remaining[split_pos:].strip()
                    break
            else:
                # Força corte no limite
                split_pos = effective_max
                chunks.append(remaining[:split_pos].strip())
                remaining = remaining[split_pos:].strip()
    
    # Adiciona o último pedaço
    if remaining:
        chunks.append(remaining)
    
    # Retorna chunks sem indicadores de parte (removido conforme solicitado)
    return chunks


def send_text(to_e164: str, body: str, sender: str = "BOT") -> str:
    """
    Envia mensagem de texto pelo WhatsApp via Z-API.
    Se a mensagem for maior que 1600 caracteres, divide em múltiplas mensagens.
    sender: "BOT" ou "HUMANO" (apenas para log)
    Retorna o messageId/zaapId da primeira mensagem enviada.
    """
    if not INSTANCE_ID or not TOKEN or not CLIENT_TOKEN:
        raise RuntimeError(
            "❌ ZAPI envs faltando (ZAPI_INSTANCE_ID / ZAPI_TOKEN / ZAPI_CLIENT_TOKEN)"
        )

    # Normaliza e converte para formato Z-API (somente dígitos)
    phone_digits = _to_zapi_phone(to_e164)
    
    if not phone_digits:
        raise ValueError(f"Número de telefone inválido: {to_e164}")

    # Divide a mensagem se necessário
    chunks = _split_message(body, ZAPI_MAX_LENGTH)
    
    if len(chunks) > 1:
        print(f"\033[93m[ZAPI] Mensagem longa detectada ({len(body)} chars), dividindo em {len(chunks)} partes\033[0m")
    
    first_message_id = None
    
    # Headers para todas as requisições
    headers = {
        "Content-Type": "application/json",
        "Client-Token": CLIENT_TOKEN
    }
    
    # Envia cada chunk
    for i, chunk in enumerate(chunks):
        try:
            url = f"{BASE_URL}/send-text"
            payload = {
                "phone": phone_digits,
                "message": chunk
            }
            
            response = requests.post(url, json=payload, headers=headers, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            
            result = response.json()
            # Z-API pode retornar messageId, zaapId ou id
            message_id = result.get("messageId") or result.get("zaapId") or result.get("id") or ""
            
            if first_message_id is None:
                first_message_id = message_id
            
            # Log detalhado no terminal
            part_info = f" ({i+1}/{len(chunks)})" if len(chunks) > 1 else ""
            if sender.upper() == "BOT":
                print(f"\033[94m[ZAPI][BOT] → {phone_digits}{part_info} | ID={message_id} | {len(chunk)} chars\033[0m")  # azul
            else:
                print(f"\033[92m[ZAPI][HUMANO] → {phone_digits}{part_info} | ID={message_id} | {len(chunk)} chars\033[0m")  # verde
            
            # Pequeno delay entre mensagens para evitar rate limiting (apenas se houver múltiplas partes)
            if i < len(chunks) - 1:
                time.sleep(0.5)  # 500ms entre mensagens
                
        except requests.exceptions.RequestException as e:
            error_msg = str(e)
            if hasattr(e, 'response') and e.response is not None:
                try:
                    error_detail = e.response.json()
                    error_msg = f"{error_msg} - {error_detail}"
                except:
                    error_msg = f"{error_msg} - Status: {e.response.status_code}"
            
            print(f"\033[91m[ZAPI] Erro ao enviar parte {i+1}/{len(chunks)}: {error_msg}\033[0m")
            # Se for a primeira mensagem e falhar, propaga o erro
            if i == 0:
                raise RuntimeError(f"Erro ao enviar mensagem via Z-API: {error_msg}")
            # Se for uma mensagem subsequente, apenas loga o erro mas continua
        except Exception as e:
            print(f"\033[91m[ZAPI] Erro inesperado ao enviar parte {i+1}/{len(chunks)}: {str(e)}\033[0m")
            if i == 0:
                raise
    
    return first_message_id or ""


def send_media(to_e164: str, media_url: str, media_type: str = "image", sender: str = "BOT") -> str:
    """
    Envia mídia (imagem, PDF, etc) pelo WhatsApp via Z-API.
    
    Args:
        to_e164: Número do destinatário (formato E.164)
        media_url: URL pública da mídia para enviar
        media_type: "image" ou "document"
        sender: "BOT" ou "HUMANO" (apenas para log)
    
    Returns:
        messageId/zaapId da mensagem enviada
    """
    if not INSTANCE_ID or not TOKEN or not CLIENT_TOKEN:
        raise RuntimeError(
            "❌ ZAPI envs faltando (ZAPI_INSTANCE_ID / ZAPI_TOKEN / ZAPI_CLIENT_TOKEN)"
        )

    # Normaliza e converte para formato Z-API (somente dígitos)
    phone_digits = _to_zapi_phone(to_e164)
    
    if not phone_digits:
        raise ValueError(f"Número de telefone inválido: {to_e164}")

    headers = {
        "Content-Type": "application/json",
        "Client-Token": CLIENT_TOKEN
    }

    try:
        if media_type == "image":
            url = f"{BASE_URL}/send-image"
            payload = {
                "phone": phone_digits,
                "image": media_url
            }
        else:  # document (PDF ou outros)
            # Z-API usa /send-document/{extension}
            # Detecta extensão da URL ou usa "pdf" como padrão
            extension = "pdf"
            if media_url.lower().endswith(('.pdf',)):
                extension = "pdf"
            elif media_url.lower().endswith(('.doc', '.docx')):
                extension = "docx"
            elif media_url.lower().endswith(('.xls', '.xlsx')):
                extension = "xlsx"
            else:
                # Tenta extrair da URL ou usa pdf como padrão
                import urllib.parse
                parsed = urllib.parse.urlparse(media_url)
                path = parsed.path.lower()
                if path.endswith('.pdf'):
                    extension = "pdf"
                elif path.endswith(('.doc', '.docx')):
                    extension = "docx"
                elif path.endswith(('.xls', '.xlsx')):
                    extension = "xlsx"
            
            url = f"{BASE_URL}/send-document/{extension}"
            # Extrai nome do arquivo da URL se possível
            import urllib.parse
            parsed = urllib.parse.urlparse(media_url)
            filename = parsed.path.split("/")[-1] or f"documento.{extension}"
            
            payload = {
                "phone": phone_digits,
                "document": media_url,
                "fileName": filename
            }
        
        response = requests.post(url, json=payload, headers=headers, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        
        result = response.json()
        message_id = result.get("messageId") or result.get("zaapId") or result.get("id") or ""
        
        if sender.upper() == "BOT":
            print(f"\033[94m[ZAPI][BOT] → {phone_digits} | Mídia {media_type} | ID={message_id} | URL={media_url[:50]}...\033[0m")
        else:
            print(f"\033[92m[ZAPI][HUMANO] → {phone_digits} | Mídia {media_type} | ID={message_id} | URL={media_url[:50]}...\033[0m")
        
        return message_id
        
    except requests.exceptions.RequestException as e:
        error_msg = str(e)
        if hasattr(e, 'response') and e.response is not None:
            try:
                error_detail = e.response.json()
                error_msg = f"{error_msg} - {error_detail}"
            except:
                error_msg = f"{error_msg} - Status: {e.response.status_code}"
        
        print(f"\033[91m[ZAPI] Erro ao enviar mídia ({media_type}): {error_msg}\033[0m")
        print(f"\033[91m[ZAPI] URL tentada: {media_url}\033[0m")
        raise RuntimeError(f"Erro ao enviar mídia via Z-API: {error_msg}")
    except Exception as e:
        print(f"\033[91m[ZAPI] Erro inesperado ao enviar mídia ({media_type}): {str(e)}\033[0m")
        print(f"\033[91m[ZAPI] URL tentada: {media_url}\033[0m")
        raise
