# Fase intermediária — Meta unificado, catálogo por agente, contexto do agente e fallbacks

## 1. RESUMO EXECUTIVO

**O que foi implementado**

- **Meta no mesmo fluxo:** O webhook Meta passou a usar o pipeline central `_process_incoming_whatsapp_message`. O payload é parseado em `_parse_meta_webhook_payload` (from_e164, body_text, profile_name, to_e164 a partir de `value.metadata.display_phone_number`); em seguida chama-se o fluxo central com `to_e164` para resolução do agent. O envio de resposta (e de todas as mensagens do fluxo) passou a ser feito por helpers que escolhem o provider: para META usa-se `meta_provider.send_text` / `meta_provider.send_media`; para Twilio/Z-API usa-se o provider ativo. Foi adicionado `send_media` em `api/app/providers/meta.py` para envio de documento/imagem por URL.
- **Catálogo por agente:** Foram criados `DEFAULT_CATALOG_FILES`, `get_catalog_config_for_agent(agent)` e `resolve_catalog_files(agent, slug)`. O fluxo de catálogo no processamento central usa `resolve_catalog_files(agent, normalized_catalog_name)`; quando `agent.settings["catalog_config"]` existe e é um dict válido, ele é usado; caso contrário, usa-se o catálogo global padrão.
- **Contexto do agente:** Foi criado `build_agent_context(agent, db)`, que retorna um dict com `tenant`, `owner`, `prompt_text`, `welcome_message`, `blocklist_override`, `no_automation_override`. O fluxo central usa esse contexto em vez de montar owner/blocklist/welcome/prompt espalhado.
- **Fallbacks endurecidos:** Removido o fallback que reutilizava thread de outro tenant (busca global + reassign de tenant_id/agent_id). Agora a thread é buscada apenas no tenant resolvido; se não existir, cria-se uma nova. Em `resolve_agent_from_webhook` o fallback para “primeiro agent do tenant default” usa `order_by(Agent.id.asc())` e a mensagem de erro de RuntimeError foi tornada explícita (depende do seed da Fase 2a).

**O que mudou no Meta**

- O handler `POST /webhooks/meta` não repete mais a lógica de owner/thread/mensagem/LLM. Ele apenas parseia o payload, extrai from, texto, perfil e to_e164 (metadata.display_phone_number) e chama `_process_incoming_whatsapp_message(..., provider_name="META", to_e164=to_e164)`. Blocklist, no_automation, welcome, prompt, catálogo e envio de resposta passam a ser os mesmos do fluxo central; apenas o envio final (e de todas as mensagens do fluxo) é feito via Meta quando `provider_name == "META"`.

**O que mudou no catálogo**

- O mapeamento fixo em código foi substituído por leitura de `agent.settings["catalog_config"]` quando existir, com a mesma estrutura (ex.: `agendas_femininas: { pdf, image }`). Mantido fallback para `DEFAULT_CATALOG_FILES`. A regex e o marcador da LLM `[ENVIAR_CATALOGO:...]` foram preservados.

**O que mudou nos fallbacks**

- Removida a reutilização de thread de outro tenant (isolamento por tenant estrito).
- Fallback de agent: apenas tenant default + primeiro agent (ordenado por id); sem criação automática de agent/tenant; erro claro se não houver agent.

---

## 2. ARQUIVOS ALTERADOS

| Arquivo | Alterações |
|--------|------------|
| `api/app/main.py` | Helpers `_send_text_via_provider`, `_send_media_via_provider`; `DEFAULT_CATALOG_FILES`, `get_catalog_config_for_agent`, `resolve_catalog_files`, `build_agent_context`; fluxo central passa a usar esses helpers para envio e `build_agent_context` para owner/blocklist/welcome/prompt; catálogo usa `resolve_catalog_files(agent, slug)`; `_parse_meta_webhook_payload` e `meta_webhook` refatorado para chamar `_process_incoming_whatsapp_message`; removido fallback de thread em outro tenant; `resolve_agent_from_webhook` com order_by e mensagem de erro explícita. |
| `api/app/providers/meta.py` | Adicionado `send_media(to, media_url, media_type, filename)` para envio de documento/imagem por URL (Graph API). |

---

## 3. META WEBHOOK

**Como ficou**

- `POST /webhooks/meta` lê o JSON do body, chama `_parse_meta_webhook_payload(data)`. Se o retorno for `None` (sem mensagem ou payload inválido), responde `{"status": "ignored"}`. Caso contrário, desempacota `(from_e164, body_text, profile_name, to_e164, medias)` e chama `_process_incoming_whatsapp_message(provider_name="META", from_e164=..., body_text=..., medias=[], profile_name=..., db=..., logger=..., to_e164=to_e164)`.
- Toda a lógica de thread, blocklist, welcome, LLM, catálogo e envio de resposta fica no fluxo central. A única diferença é o envio: quando `provider_name == "META"`, os helpers `_send_text_via_provider` e `_send_media_via_provider` usam `meta_provider.send_text` / `meta_provider.send_media` (número sem `+` no “to” da API Meta).

**Campos do payload usados**

- `data["entry"][0]["changes"][0]["value"]` → `value`
- `value.messages[0].from` → número do remetente (wa_id); normalizado para E.164 em `from_e164`
- `value.messages[0].text.body` ou `value.messages[0].caption` → `body_text`
- `value.contacts[0].profile.name` ou `value.contacts[0].name` → `profile_name`
- `value.metadata.display_phone_number` → número do negócio; normalizado para E.164 em `to_e164` (para resolver o agent)

**Resolução do agent**

- Meta envia `to_e164` (de `metadata.display_phone_number`). O fluxo central chama `resolve_agent_from_webhook(db, to_e164=to_e164)`, que busca o Agent por `whatsapp_phone_e164` (comparação normalizada). Se não achar, usa o tenant default e o primeiro agent desse tenant.

**Reaproveitamento do fluxo central**

- Thread: busca/criação por tenant + número; blocklist/no_automation; welcome na primeira interação do dia; takeover; no_automation; casamento; LLM com prompt do agente; detecção de catálogo e envio de PDF/imagem; envio da resposta final. Tudo idêntico a Twilio/Z-API. A única parte específica de Meta é o parse do payload (estrutura Meta) e o envio via Meta API nos helpers de envio.

**Tratamento específico**

- Mídia: no parse do Meta não é extraída mídia com URL (a API Meta envia id de mídia; obter URL exige chamada à Graph API). Por isso `medias` é sempre `[]` no chamado ao fluxo central; mensagens só de mídia sem caption viram texto vazio e o fluxo trata como “[Cliente enviou mídia(s); não foi possível analisar...]” quando aplicável. Incluir resolução de mídia Meta (por id) pode ser feito em fase futura.

---

## 4. CATÁLOGO POR AGENT

**Leitura de catalog_config**

- `get_catalog_config_for_agent(agent)` retorna `agent.settings["catalog_config"]` se `agent.settings` for dict e `catalog_config` for dict; senão retorna `DEFAULT_CATALOG_FILES`.
- `resolve_catalog_files(agent, slug)` retorna o mapeamento do slug nesse config (ex.: `{"pdf": "...", "image": "..."}`) ou `None` se o slug não existir ou não for dict.

**Fallback**

- Se não houver `catalog_config` válido no agent, usa-se `DEFAULT_CATALOG_FILES` (mesmo conteúdo do antigo mapeamento fixo: agendas_femininas, velas_aromatizadores com pdf/image).

**Resolução de arquivos**

- No loop de catálogos, para cada `normalized_catalog_name` (agendas_femininas ou velas_aromatizadores) chama-se `files = resolve_catalog_files(agent, normalized_catalog_name)`. Se `files` for `None`, dá `continue`. Caso contrário, usa-se `files["pdf"]`, `files["image"]` para montar URLs (base `PUBLIC_BASE_URL` + `/resources/` + nome do arquivo) e enviar via `_send_media_via_provider` / `_send_text_via_provider` (incluindo fallback de link quando o PDF for grande). A pasta base continua `resources/catalogos`.

---

## 5. CONTEXTO DO AGENT

**O que foi centralizado**

- `build_agent_context(agent, db)` retorna um dict com:
  - `tenant`: agent.tenant ou busca por tenant_id
  - `owner`: agent.owner ou usuário por INBOX_OWNER_EMAIL ou criação de usuário padrão
  - `prompt_text`: agent.prompt_text (strip) ou None
  - `welcome_message`: agent.welcome_message (strip) ou WELCOME_MESSAGE_FIRST_DAY
  - `blocklist_override`: set a partir de agent.settings["blocklist_e164"] ou None
  - `no_automation_override`: set a partir de agent.settings["no_automation_e164"] ou None

**Uso no fluxo**

- Após `resolve_agent_from_webhook`, o fluxo chama `ctx = build_agent_context(agent, db)` e usa:
  - `owner = ctx["owner"]`, `tenant = ctx["tenant"] or tenant`
  - blocklist com `ctx["blocklist_override"]`, no_automation com `ctx["no_automation_override"]`
  - welcome com `ctx["welcome_message"]`
  - LLM com `instructions_override=ctx["prompt_text"]`
- Catálogo continua usando o agente diretamente: `resolve_catalog_files(agent, slug)` (que internamente usa `get_catalog_config_for_agent(agent)`), sem precisar colocar catalog_config no contexto.

---

## 6. FALLBACKS E RISCOS

**Fallbacks mantidos**

- Resolução de agent: 1) por `zapi_instance_id`; 2) por `to_e164` (whatsapp_phone_e164 normalizado); 3) tenant default + primeiro agent (order_by id). Sem criação automática de tenant/agent.
- Owner: se o agent não tiver owner, usa INBOX_OWNER_EMAIL ou cria usuário padrão (comportamento anterior).
- Blocklist/no_automation: se o agent não definir em settings, usa-se as listas globais (comportamento anterior).
- Catálogo: se o agent não tiver catalog_config válido, usa-se DEFAULT_CATALOG_FILES.

**Fallbacks ajustados**

- Removida a reutilização de thread de outro tenant: não se busca mais thread por número em todos os tenants nem se reassigna tenant_id/agent_id. Só se busca no tenant resolvido; se não houver, cria-se nova thread.
- Resolução de agent: fallback para “primeiro agent do tenant default” com order_by(Agent.id.asc()) e RuntimeError com mensagem clara quando não houver agent (dependência do seed).

**Riscos que permanecem**

- Meta sem `metadata.display_phone_number`: nesse caso `to_e164` é None e o agent será resolvido pelo fallback (tenant default + primeiro agent). Se houver vários tenants/agents, o Meta pode acabar sempre no mesmo agent até que display_phone_number seja enviado ou se use outro critério (ex.: phone_number_id no Agent).
- Mídia no Meta: não é tratada (só texto/caption); incluir resolução de mídia por id seria evolução futura.
- Z-API batcher e fromMe continuam usando apenas `os.getenv("ZAPI_INSTANCE_ID")` para resolver o agent (sem instance no payload).

---

## 7. PRÓXIMO PASSO RECOMENDADO

- **Fase 3 (visual / login central):** Login central (ex.: swaybrasil.com/login), redirect por tenant, branding dinâmico (logo, cores, favicon por tenant/agent), e, se desejado, feature flags e white-label no frontend.
- **Melhorias opcionais antes da Fase 3:** Resolver mídia do Meta (obter URL por media id via Graph API e passar medias para o fluxo central); armazenar em Agent um identificador Meta (ex.: phone_number_id) para resolver agent quando não houver display_phone_number no webhook.
