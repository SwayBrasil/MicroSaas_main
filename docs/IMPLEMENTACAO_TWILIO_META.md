# 📋 Documentação: Implementação Twilio e Meta

## 📌 Visão Geral

Este documento descreve a implementação atual dos provedores de WhatsApp (Twilio e Meta) no sistema, incluindo variáveis de ambiente, funcionalidades, endpoints e fluxos de envio de mensagens.

---

## 🔧 1. Variáveis de Ambiente

### Twilio (`api/app/providers/twilio.py`)

| Variável | Descrição | Exemplo |
|----------|-----------|---------|
| `TWILIO_ACCOUNT_SID` | Account SID da conta Twilio | `ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx` |
| `TWILIO_AUTH_TOKEN` | Token de autenticação da Twilio | `xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx` |
| `TWILIO_WHATSAPP_FROM` | Número remetente no formato WhatsApp | `whatsapp:+5561947565536` |

**Configuração no `docker-compose.yml`:**
```yaml
TWILIO_ACCOUNT_SID: ${TWILIO_ACCOUNT_SID}
TWILIO_AUTH_TOKEN: ${TWILIO_AUTH_TOKEN}
TWILIO_WHATSAPP_FROM: ${TWILIO_WHATSAPP_FROM:-whatsapp:+14155238886}
```

### Meta (`api/app/providers/meta.py`)

| Variável | Descrição | Exemplo |
|----------|-----------|---------|
| `META_ACCESS_TOKEN` | Token de acesso da API do Facebook Graph | `EAAxxxxxxxxxxxxxxxxxxxxxxxxxxxxx` |
| `META_PHONE_NUMBER_ID` | ID do número de telefone no WhatsApp Business | `123456789012345` |
| `META_VERIFY_TOKEN` | Token para verificação do webhook (usado em `/webhooks/meta`) | `meu_token_secreto` |

**Configuração no código:**
```python
GRAPH_BASE = "https://graph.facebook.com/v20.0"
ACCESS_TOKEN = os.getenv("META_ACCESS_TOKEN")
PHONE_NUMBER_ID = os.getenv("META_PHONE_NUMBER_ID")
```

---

## 🚀 2. Funcionalidades Implementadas

### 2.1. Twilio Provider (`api/app/providers/twilio.py`)

#### Funções Principais

##### `send_text(to_e164: str, body: str, sender: str = "BOT") -> str`

**Descrição:** Envia mensagem de texto pelo WhatsApp via Twilio.

**Parâmetros:**
- `to_e164`: Número do destinatário (formato E.164, ex: `+5561947565536`)
- `body`: Conteúdo da mensagem
- `sender`: `"BOT"` ou `"HUMANO"` (apenas para logs)

**Retorno:** SID da primeira mensagem enviada

**Características:**
- ✅ Divide mensagens longas (>1600 caracteres) em múltiplas partes
- ✅ Formata número automaticamente para `whatsapp:+55...`
- ✅ Delay de 500ms entre partes para evitar rate limiting
- ✅ Logs coloridos (azul para BOT, verde para HUMANO)
- ✅ Tratamento de erros robusto

**Exemplo de uso:**
```python
from app.providers import twilio as twilio_provider

sid = twilio_provider.send_text("+5561947565536", "Olá! Como posso ajudar?")
```

##### `send_media(to_e164: str, media_url: str, media_type: str = "image", sender: str = "BOT") -> str`

**Descrição:** Envia mídia (imagem, PDF, etc) pelo WhatsApp via Twilio.

**Parâmetros:**
- `to_e164`: Número do destinatário
- `media_url`: URL pública da mídia para enviar
- `media_type`: `"image"` ou `"document"`
- `sender`: `"BOT"` ou `"HUMANO"` (apenas para logs)

**Retorno:** SID da mensagem enviada

**Características:**
- ✅ Suporta imagens e documentos (PDFs)
- ✅ Tratamento especial para PDFs (pode falhar se não suportado)
- ✅ Logs detalhados de sucesso/erro

**Exemplo de uso:**
```python
sid = twilio_provider.send_media(
    "+5561947565536", 
    "https://exemplo.com/catalogo.pdf", 
    "document"
)
```

##### `_split_message(text: str, max_length: int = 1600) -> list[str]`

**Descrição:** Divide uma mensagem longa em chunks menores de forma inteligente.

**Características:**
- ✅ Respeita parágrafos (quebra dupla de linha)
- ✅ Detecta e preserva itens de lista numerada
- ✅ Quebra em linhas simples quando possível
- ✅ Evita cortar palavras (quebra em espaços)
- ✅ Último recurso: quebra em pontuação ou caractere não-alfanumérico

**Prioridades de quebra:**
1. Quebra dupla de linha (`\n\n`)
2. Itens de lista numerada (preserva item completo)
3. Quebra simples de linha (`\n`)
4. Espaço (evita cortar palavras)
5. Pontuação (`. `, `, `, `; `, `! `, `? `)
6. Último recurso: caractere não-alfanumérico

##### `_fmt_whatsapp(num: str) -> str`

**Descrição:** Garante que o número esteja no formato `whatsapp:+55DDDNNNNNNN`.

**Exemplos:**
- `+5561947565536` → `whatsapp:+5561947565536`
- `5561947565536` → `whatsapp:+5561947565536`
- `whatsapp:+5561947565536` → `whatsapp:+5561947565536`

### 2.2. Meta Provider (`api/app/providers/meta.py`)

#### Funções Principais

##### `send_text(to: str, text: str) -> dict`

**Descrição:** Envia mensagem de texto via WhatsApp Business API (Meta).

**Parâmetros:**
- `to`: Número do destinatário (sem prefixo `whatsapp:`)
- `text`: Conteúdo da mensagem

**Retorno:** Resposta JSON da API

**Endpoint utilizado:**
```
POST https://graph.facebook.com/v20.0/{PHONE_NUMBER_ID}/messages
```

**Payload:**
```json
{
  "messaging_product": "whatsapp",
  "to": "+5561947565536",
  "type": "text",
  "text": {
    "body": "Olá! Como posso ajudar?"
  }
}
```

**Headers:**
```
Authorization: Bearer {META_ACCESS_TOKEN}
Content-Type: application/json
```

**Exemplo de uso:**
```python
from app.providers import meta as meta_provider

response = await meta_provider.send_text("5561947565536", "Olá!")
```

---

## 🌐 3. Endpoints de Webhook

### 3.1. Webhook Twilio (`/webhooks/twilio` - POST)

**URL:** `POST /webhooks/twilio`

**Descrição:** Recebe mensagens do WhatsApp via Twilio.

#### Dados Recebidos (Form Data)

| Campo | Descrição |
|-------|-----------|
| `From` | Número do remetente (ex: `whatsapp:+5561947565536`) |
| `Body` | Texto da mensagem |
| `NumMedia` | Quantidade de mídias anexadas |
| `MediaUrl{i}` | URL da mídia (i = 0, 1, 2...) |
| `MediaContentType{i}` | Tipo MIME da mídia |
| `MediaFilename{i}` | Nome do arquivo (se disponível) |
| `ProfileName` | Nome do perfil do WhatsApp |

#### Processamento

1. **Normalização do número:**
   - Remove prefixo `whatsapp:`
   - Remove espaços e caracteres especiais
   - Garante formato `+55...`

2. **Busca/Criação de Thread:**
   - Busca thread existente pelo número normalizado
   - Se não encontrar, cria nova thread
   - Atualiza metadata com nome do perfil

3. **Processamento de Mídia:**
   - Se `NumMedia > 0`, processa cada mídia:
     - **Áudio:** Transcreve usando Whisper
     - **Imagem:** Gera descrição usando GPT-4 Vision
     - **Documento:** Extrai texto (se PDF)
   - Envia mensagem "processando..." ao usuário

4. **Criação de Mensagem:**
   - Salva mensagem no banco com conteúdo completo (texto + contexto da mídia)
   - Armazena URLs e metadados da mídia

5. **Geração de Resposta:**
   - Se `human_takeover = False`, gera resposta via LLM
   - Detecta solicitação de catálogos na resposta
   - Envia catálogos (PDF/imagem) se detectado

6. **Envio da Resposta:**
   - Envia resposta final via `twilio_provider.send_text()`

#### Exemplo de Payload Recebido

```
From: whatsapp:+5561947565536
Body: Olá, quero ver o catálogo
NumMedia: 0
ProfileName: João Silva
```

### 3.2. Webhook Meta (`/webhooks/meta` - GET e POST)

#### GET `/webhooks/meta` - Verificação

**Descrição:** Endpoint para verificação do webhook (requisito do Facebook).

**Query Parameters:**
- `hub_mode`: Deve ser `"subscribe"`
- `hub_challenge`: Código de desafio enviado pelo Facebook
- `hub_verify_token`: Token de verificação (deve corresponder a `META_VERIFY_TOKEN`)

**Resposta:** Retorna `hub_challenge` se token válido, ou erro 403.

#### POST `/webhooks/meta` - Recebimento de Mensagens

**URL:** `POST /webhooks/meta`

**Descrição:** Recebe mensagens do WhatsApp via Meta (Facebook Graph API).

#### Estrutura do Payload Recebido

```json
{
  "entry": [
    {
      "changes": [
        {
          "value": {
            "messages": [
              {
                "from": "5561947565536",
                "text": {
                  "body": "Olá, quero ver o catálogo"
                }
              }
            ],
            "contacts": [
              {
                "profile": {
                  "name": "João Silva"
                }
              }
            ]
          }
        }
      ]
    }
  ]
}
```

#### Processamento

1. **Extração de Dados:**
   - Extrai número do remetente (`from`)
   - Extrai texto da mensagem (`text.body`)
   - Extrai nome do perfil (`contacts[0].profile.name`)

2. **Normalização do Número:**
   - Normaliza para formato `+55...`

3. **Busca/Criação de Thread:**
   - Similar ao webhook Twilio

4. **Geração de Resposta:**
   - Gera resposta via LLM
   - Envia resposta via `meta_provider.send_text()` (async)

---

## 📍 4. Onde São Usados

### 4.1. Twilio Provider

#### `api/app/main.py`

| Linha | Contexto | Função |
|-------|-----------|--------|
| 1697 | Webhook Twilio - processamento de mídia | `send_text()` - Envia "processando mídia..." |
| 1911 | Webhook Twilio - catálogo muito grande | `send_text()` - Envia link do PDF |
| 1934 | Webhook Twilio - envio de PDF | `send_media()` - Envia PDF do catálogo |
| 1947 | Webhook Twilio - fallback PDF | `send_text()` - Envia link se PDF falhar |
| 1977 | Webhook Twilio - envio de imagem | `send_media()` - Envia imagem do catálogo |
| 2078 | Webhook Twilio - resposta do LLM | `send_text()` - Envia resposta final |
| 2092 | Webhook Twilio - erro | `send_text()` - Envia mensagem de erro |

#### `api/app/routers/takeover.py`

| Linha | Contexto | Função |
|-------|-----------|--------|
| 44 | Resposta manual do humano | `send_text()` - Envia mensagem do operador |

### 4.2. Meta Provider

#### `api/app/main.py`

| Linha | Contexto | Função |
|-------|-----------|--------|
| 1291 | Webhook Meta - resposta do LLM | `send_text()` - Envia resposta final (async) |

---

## 🔄 5. Fluxos de Envio de Mensagem

### 5.1. Fluxo Via Twilio

```
┌─────────────────────────────────────────────────────────────┐
│ 1. Webhook recebe mensagem                                   │
│    POST /webhooks/twilio                                     │
│    Dados: From, Body, NumMedia, MediaUrl, ProfileName        │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│ 2. Normalização do número                                    │
│    _normalize_phone() → +5561947565536                      │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│ 3. Busca/Criação de Thread                                  │
│    - Busca thread existente pelo número                     │
│    - Se não encontrar, cria nova thread                     │
│    - Atualiza metadata com nome do perfil                   │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│ 4. Processamento de Mídia (se NumMedia > 0)                │
│    - Envia "processando..." ao usuário                      │
│    - Baixa mídia via media_processor                         │
│    - Transcreve áudio ou descreve imagem                    │
│    - Extrai texto de PDF                                    │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│ 5. Criação de Mensagem no DB                                │
│    - Salva mensagem com conteúdo completo                   │
│    - Armazena URLs e metadados da mídia                     │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│ 6. Geração de Resposta (se human_takeover = False)          │
│    - Chama run_llm() com histórico                          │
│    - Detecta [ENVIAR_CATALOGO:...] na resposta              │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│ 7. Envio de Catálogos (se detectado)                        │
│    - Envia PDF via send_media()                             │
│    - Envia imagem via send_media()                          │
│    - Se PDF muito grande, envia link                        │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│ 8. Envio da Resposta Final                                   │
│    twilio_provider.send_text()                              │
│    - Divide mensagem se >1600 chars                        │
│    - Envia múltiplas partes com delay                       │
└─────────────────────────────────────────────────────────────┘
```

### 5.2. Fluxo Via Meta

```
┌─────────────────────────────────────────────────────────────┐
│ 1. Webhook recebe mensagem                                   │
│    POST /webhooks/meta                                       │
│    Payload JSON: entry[0].changes[0].value                  │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│ 2. Extração de Dados                                        │
│    - from: número do remetente                              │
│    - text.body: conteúdo da mensagem                        │
│    - contacts[0].profile.name: nome do perfil               │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│ 3. Normalização e Busca/Criação de Thread                   │
│    (Similar ao fluxo Twilio)                                │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│ 4. Geração de Resposta                                      │
│    - Chama run_llm() com histórico                          │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│ 5. Envio da Resposta                                        │
│    await meta_provider.send_text()                          │
│    - POST para Graph API                                    │
│    - Payload JSON com messaging_product: "whatsapp"         │
└─────────────────────────────────────────────────────────────┘
```

---

## 🎯 6. Características Importantes

### 6.1. Normalização de Números

**Função:** `_normalize_phone(phone: str) -> str`

**Localização:** `api/app/main.py` (linha 1297)

**Comportamento:**
- Remove prefixo `whatsapp:`
- Remove espaços e caracteres especiais (exceto `+`)
- Garante que comece com `+`
- Usado para comparar números do banco com números recebidos

**Exemplos:**
```python
_normalize_phone("whatsapp:+5561947565536")  # → "+5561947565536"
_normalize_phone("+55 61 94756-5536")        # → "+556194765536"
_normalize_phone("5561947565536")           # → "+5561947565536"
```

### 6.2. Divisão de Mensagens Longas

**Limite:** 1600 caracteres (limite do Twilio para mensagens concatenadas)

**Algoritmo:** `_split_message()` com prioridades:
1. Parágrafos (`\n\n`)
2. Itens de lista numerada (preserva item completo)
3. Quebras de linha simples
4. Espaços (evita cortar palavras)
5. Pontuação
6. Último recurso: caractere não-alfanumérico

**Delay entre partes:** 500ms

### 6.3. Suporte a Mídia

**Tipos suportados:**
- **Áudio:** Transcrição via Whisper (`media_processor.transcribe_audio()`)
- **Imagem:** Descrição via GPT-4 Vision (`media_processor.describe_image()`)
- **PDF:** Extração de texto (`media_processor.extract_pdf_text()`)

**Processamento:**
- Mídia é baixada via `media_processor.download_media()`
- Contexto da mídia é adicionado ao conteúdo da mensagem
- URLs e metadados são salvos no banco

### 6.4. Envio Automático de Catálogos

**Detecção:**
- Padrão na resposta do LLM: `[ENVIAR_CATALOGO: agendas_femininas]` ou `[ENVIAR_CATALOGO: velas_aromatizadores]`
- Fallback: detecta palavras-chave na mensagem do usuário

**Catálogos disponíveis:**
- `agendas_femininas`: PDF + imagem de preview
- `velas_aromatizadores`: PDF apenas

**Processamento:**
- Verifica tamanho do PDF (limite: 15MB para WhatsApp)
- Se muito grande, envia link direto
- Envia PDF via `send_media()` com tipo `"document"`
- Envia imagem via `send_media()` com tipo `"image"`

### 6.5. Logs e Debug

**Twilio:**
- Logs coloridos no terminal:
  - 🔵 Azul: Mensagens do BOT
  - 🟢 Verde: Mensagens do HUMANO
  - 🔴 Vermelho: Erros
  - 🟡 Amarelo: Avisos

**Formato dos logs:**
```
[TWILIO][BOT] → whatsapp:+5561947565536 (1/3) | SID=SMxxxxx | 1600 chars
[TWILIO][HUMANO] → whatsapp:+5561947565536 | SID=SMxxxxx | 50 chars
```

### 6.6. Tratamento de Erros

**Twilio:**
- Se primeira mensagem falhar, propaga erro
- Se mensagem subsequente falhar, apenas loga e continua
- Fallback: envia link do PDF se `send_media()` falhar

**Meta:**
- `r.raise_for_status()` - levanta exceção se status HTTP não for 2xx

---

## 📁 7. Estrutura de Arquivos

```
api/app/
├── providers/
│   ├── __init__.py          # Vazio
│   ├── twilio.py            # 279 linhas - implementação completa
│   └── meta.py              # 18 linhas - implementação básica
├── main.py                  # Endpoints de webhook e uso dos providers
└── routers/
    └── takeover.py          # Uso do twilio_provider para envio manual
```

---

## 🔄 8. Diferenças Entre Twilio e Meta

| Aspecto | Twilio | Meta |
|---------|--------|------|
| **Formato do número** | `whatsapp:+55...` | `+55...` (sem prefixo) |
| **Divisão de mensagens** | ✅ Automática (>1600 chars) | ❌ Não implementado |
| **Envio de mídia** | ✅ `send_media()` completo | ❌ Não implementado |
| **Webhook** | Form Data | JSON (Graph API) |
| **Autenticação** | Account SID + Auth Token | Access Token (Bearer) |
| **Endpoint** | Twilio REST API | Facebook Graph API v20.0 |
| **Async** | ❌ Síncrono (usa `asyncio.to_thread()`) | ✅ Async nativo |

---

## 📝 9. Próximos Passos para Migração ZAPI

### Checklist de Migração

- [ ] Criar `api/app/providers/zapi.py`
- [ ] Identificar variáveis de ambiente necessárias da ZAPI
- [ ] Implementar `send_text()` compatível com ZAPI
- [ ] Implementar `send_media()` compatível com ZAPI
- [ ] Adaptar função de normalização de números (se necessário)
- [ ] Criar endpoint de webhook `/webhooks/zapi`
- [ ] Adaptar lógica de divisão de mensagens (se ZAPI tiver limite diferente)
- [ ] Atualizar `docker-compose.yml` com novas variáveis
- [ ] Testar envio de texto
- [ ] Testar envio de mídia
- [ ] Testar recebimento de mensagens via webhook
- [ ] Atualizar documentação

### Pontos de Atenção

1. **Formato de número:** Verificar se ZAPI usa `whatsapp:+` ou apenas `+`
2. **Limite de caracteres:** Verificar limite da ZAPI para mensagens
3. **Envio de mídia:** Verificar formato de URL e tipos suportados
4. **Webhook:** Verificar formato do payload recebido
5. **Autenticação:** Verificar método de autenticação (API Key, Bearer Token, etc.)

---

## 📚 Referências

- [Twilio WhatsApp API Documentation](https://www.twilio.com/docs/whatsapp)
- [Meta WhatsApp Business API Documentation](https://developers.facebook.com/docs/whatsapp)
- [ZAPI Documentation](https://developer.z-api.io/) (a ser consultado)

---

**Última atualização:** 2024
**Autor:** Sistema de Documentação Automática
