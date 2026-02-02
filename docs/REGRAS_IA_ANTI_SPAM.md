# Regras IA — Anti-Spam e Condução Correta

## 1. Lista NO_AUTOMATION (human-only)

**Variável:** `WHATSAPP_NO_AUTOMATION_E164` (env)
**Formato:** Números E.164 separados por vírgula (ex: `+5511999999999,+5521888888888`)

Para números nesta lista:
- ❌ Não envia mensagens automáticas
- ❌ Não envia catálogo
- ❌ Não inicia fluxo de vendas
- Apenas atendimento humano (handoff)

**Arquivo:** `api/app/main.py`
**Funções:** `_load_no_automation()`, `is_no_automation_number()`
**Debug:** `GET /debug/no-automation`

---

## 2. Regra estrita de catálogo

**Lógica:** `api/app/main.py` — bloco "Detecta catálogos" após `run_llm`

- Catálogo SÓ é enviado quando a LLM retorna o marcador `[ENVIAR_CATALOGO:agendas_femininas]` ou `[ENVIAR_CATALOGO:velas_aromatizadores]`
- **Removido** o fallback por palavras-chave que enviava catálogo baseado em "agenda", "catalogo", etc. no texto do cliente

**Prompt:** `api/app/agent_instructions.txt` — seção "Catálogo — REGRA ESTRITA"
- Cliente precisa pedir explicitamente ou confirmar que quer
- Proibido em "oi", "bom dia", "estão prontos"

---

## 3. Exceção: convite de casamento = humano

**Lógica:** `api/app/main.py` — função `_user_mentions_wedding()` e bloco antes da LLM

Keywords: convite de casamento, casamento, convite personalizado, convite especial

Quando detectado:
1. `human_takeover = true`
2. Envia mensagem fixa: "Fazemos sim convites de casamento 😊 Esse atendimento é feito diretamente com uma atendente humana. Vou chamar alguém para te ajudar."
3. Cancela batcher
4. Retorna sem chamar LLM

---

## 4. Redução de verbosidade

**Prompt:** `api/app/agent_instructions.txt`
- Seção "REGRAS ANTI-SPAM"
- Respostas 1–2 frases
- Proibido frases repetitivas
- Uma pergunta por vez
- Exemplos certo/errado

---

## 5. Flow control e endereço

**Prompt:**
- Endereço: Rua Padre Fernando, 41 — Vila Bom Pastor (Engenho de Serra)
- Uma pergunta por vez
- Não assumir intenção
- Exemplo: "Estão prontos?" → "Você está falando de qual produto?"

---

## 6. Proteção contra loop

- Batcher (15s) já agrupa mensagens e evita múltiplas respostas
- Dedup por fingerprint evita reprocessar retries
- Não implementada checagem extra de "última msg assistant"
