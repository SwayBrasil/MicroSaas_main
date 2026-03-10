# Validação técnica — Human Takeover + Auto-Resume (Z-API)

**Data:** 2025-03-10  
**Escopo:** Revisão da implementação já realizada; validação de fluxo, bugs, edge cases e testes.

---

## A. Status da revisão

**A implementação está correta, com um pequeno ajuste (teste adicional).**

- Lógica de ativação de takeover (webhook fromMe + !fromApi), persistência dos três campos na thread, cancelamento do batcher e logs estão corretos.
- Atualização de `last_user_message_at` no processador ocorre no momento certo (após contato, antes de mídia/LLM).
- Auto-resume por expiração e por “usuário esperando” está implementado conforme especificação; null safety com `getattr(..., None)` está presente.
- Revalidação de takeover antes do envio (evitar race) permanece em uso e consistente com o novo fluxo.
- Router de takeover (set_takeover e human_reply) preenche `human_takeover_until` e, no human_reply, `last_human_message_at`; `set_takeover(active=False)` limpa `human_takeover_until`.
- Casos no_automation e wedding continuam setando apenas `human_takeover=True` (sem `human_takeover_until`), o que mantém takeover “permanente” até desativação pela API — comportamento esperado.

Nenhum bug crítico foi encontrado. Foi adicionado um teste para o edge case “takeover ativo sem `human_takeover_until`” (cenário no_automation/wedding).

---

## B. Problemas encontrados

Nenhum problema que exija correção de código de produção.

- **Migração e SQLite:** `_fix_threads_takeover_columns` usa sintaxe PostgreSQL (`ADD COLUMN IF NOT EXISTS`, `TIMESTAMP WITH TIME ZONE`). Em ambiente com `DB_URL` SQLite, o startup pode falhar em SQLite antigo (ex.: &lt; 3.35.0 sem suporte a `IF NOT EXISTS` em `ADD COLUMN`). Em produção com PostgreSQL não há impacto. Tratado como risco residual (item F).
- **Timezone nos datetimes:** O código usa `datetime.now(timezone.utc)` ao gravar; o model usa `DateTime` sem `timezone=True`. Em PostgreSQL com colunas TIMESTAMPTZ o driver costuma devolver datetimes em UTC. Se em algum ambiente o valor vier naive, a comparação `now_utc >= until` pode ser incorreta. Não foi observado em código; registrado como risco residual.

---

## C. Alterações feitas

| Arquivo | Mudança | Motivo |
|--------|---------|--------|
| `api/tests/test_takeover_auto_resume.py` | Inclusão do teste `test_takeover_with_null_until_never_auto_resumes`: thread com `human_takeover=True`, `human_takeover_until=None`, `last_human_message_at=None`; esperado sempre skip e LLM não chamada. | Cobrir explicitamente o edge case de takeover “permanente” (no_automation/wedding), em que não deve haver auto-resume. |

Nenhuma alteração em modelos, main, router ou migração.

---

## D. Validação do fluxo final

1. **Mensagem normal**  
   Webhook → dedup/blocklist → batcher → flush → processador. Thread resolvida/criada; `last_user_message_at = now`; sem takeover ativo (ou com auto-resume aplicado) → LLM → resposta enviada. **Correto.**

2. **Humano assume (celular)**  
   Webhook com `fromMe=true` e `fromApi=false` → thread resolvida/criada; `human_takeover=True`, `last_human_message_at=now`, `human_takeover_until=now + HUMAN_TAKEOVER_LOCK_MINUTES`; batcher cancelado; mensagem humana persistida; retorno sem batcher. **Correto.**

3. **IA bloqueada**  
   No processador, após refresh: se `human_takeover=True` e nem expiração nem “usuário esperando” liberam → log “Takeover ativo — bloqueando resposta” e retorno com `skipped_llm: True`. Revalidação antes do envio mantida: se takeover for ativado durante o processamento, envia apenas aviso e não a resposta da IA. **Correto.**

4. **Auto-resume por tempo**  
   Se `human_takeover=True` e `human_takeover_until` não nulo e `now_utc >= human_takeover_until` → `human_takeover=False`, `human_takeover_until=None`, commit, log “Auto-resume por expiração do lock”, fluxo segue e a IA responde. **Correto.**

5. **Auto-resume por usuário esperando**  
   Se `human_takeover=True` e `last_human_message_at` e `last_user_message_at` não nulos, `last_user_message_at > last_human_message_at` e `(now_utc - last_human_message_at)` ≥ `HUMAN_AUTO_RESUME_USER_WAIT_MINUTES` → clear de takeover, log “Auto-resume por usuário esperando”, IA volta a responder. `last_user_message_at` é atualizado no início do processamento da mensagem inbound, portanto a referência de tempo está correta. **Correto.**

---

## E. Avaliação dos testes

- **Cobertura atual:**  
  - Takeover bloqueia LLM quando lock válido.  
  - Auto-resume por expiração.  
  - Auto-resume por usuário esperando.  
  - Atualização de `last_user_message_at`.  
  - Thread com timestamps nulos e `human_takeover=False` (estabilidade).  
  - Webhook fromMe+!fromApi seta `human_takeover`, `last_human_message_at` e `human_takeover_until`.  
  - (Novo) Takeover com `human_takeover_until=None` nunca auto-resume.

- **Suficiência:** Os cenários importantes estão cobertos. Os testes usam SQLite em memória e mocks para LLM e envio; o teste do webhook usa override de `get_db` e valida o branch fromMe humano.

- **Gaps aceitáveis:**  
  - Revalidação antes do envio (takeover ativado durante processamento) não tem teste dedicado; seria integração mais pesada e o comportamento já existe no código.  
  - Router (set_takeover / human-reply) não é testado diretamente; seria possível adicionar testes de API se desejar cobertura extra.

- **Fragilidade:** Nenhuma dependência indevida de detalhes internos; os testes assertam entradas/saídas e estado da thread.

- **Teste adicionado:** `test_takeover_with_null_until_never_auto_resumes` deixa explícito que takeover sem `human_takeover_until` nunca é liberado por auto-resume.

---

## F. Riscos residuais

1. **Migração em SQLite:** Em `DB_URL` SQLite (ex.: dev), `_fix_threads_takeover_columns` usa sintaxe PostgreSQL. Pode falhar em versões antigas de SQLite. Mitigação: usar PostgreSQL em ambientes onde a migração roda ou garantir SQLite ≥ 3.35 se usar SQLite em dev.

2. **DateTime naive vs aware:** Se em algum ambiente os valores lidos do banco forem naive, comparações com `now_utc` (aware) podem ser incorretas. Em PostgreSQL com TIMESTAMPTZ e driver típico isso não ocorre; risco baixo.

3. **Múltiplas instâncias:** Batcher e dedup são em memória por processo; o estado de takeover está no banco. Várias instâncias compartilham o mesmo estado de thread; o cancelamento do batcher no webhook vale apenas para a instância que recebeu o evento. Comportamento esperado e documentado.

4. **Takeover ativado pela API sem mensagem humana:** `set_takeover(active=True)` seta apenas `human_takeover_until`; `last_human_message_at` permanece null. Auto-resume por “usuário esperando” não se aplica; apenas auto-resume por expiração. Consistente com o desenho atual.

---

*Revisão concluída. Implementação validada; única alteração: um teste adicional para edge case de takeover sem `human_takeover_until`.*
