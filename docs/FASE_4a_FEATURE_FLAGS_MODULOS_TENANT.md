# Fase 4a — Feature flags e módulos por tenant

## 1. RESUMO EXECUTIVO

**O que foi implementado**

- **Modelo TenantFeature:** Nova tabela `tenant_features` (tenant_id, feature_key, enabled, created_at, updated_at) com unicidade (tenant_id, feature_key). Cada tenant passa a ter um conjunto de features (chat, crm, catalog, takeover, stats, tasks, kanban) que podem ser habilitadas ou desabilitadas.
- **Seed idempotente:** `_ensure_default_tenant_features(db)` garante que todos os tenants tenham todas as features padrão; valores iniciais: chat, crm, catalog, takeover, stats = true; tasks, kanban = false.
- **Validação no backend:** Dependency `require_feature(feature_key)` e helper `check_feature(user, db, feature_key)` bloqueiam acesso com 403 quando a feature está desabilitada. Fallback: sem tenant ou sem registro da feature → considerado habilitado (compatibilidade).
- **Rotas protegidas:** Chat (threads, messages, stream, websocket), CRM (contacts), takeover, stats e tasks passam a usar a feature correspondente; login, /me, health e webhooks não são protegidos por feature.
- **/me com features:** O endpoint `/me` retorna um objeto `features: { [key]: boolean }` com o estado de cada feature do tenant; ausência de registro continua retornando true para não quebrar clientes.
- **Frontend:** Tipos e auth context passam a armazenar `features`; hook `useFeature(featureKey)`; menus (desktop e mobile) exibem apenas itens cuja feature está habilitada; `FeatureGuard` redireciona para `/chat` quando a rota acessada exige uma feature desabilitada.

**Impacto na arquitetura**

- Backend: uma dependência a mais por rota protegida e uma consulta por request (TenantFeature) quando o usuário tem tenant_id; sem impacto em login, /me ou webhooks.
- Frontend: decisões de exibição e roteamento baseadas em `features` vindas do /me; fallback seguro quando `features` está vazio ou ausente.

---

## 2. ARQUIVOS ALTERADOS

| Arquivo | Alterações |
|--------|------------|
| `api/app/models.py` | Novo modelo `TenantFeature`; relação `Tenant.features`; `UniqueConstraint(tenant_id, feature_key)`. |
| `api/app/main.py` | Import de `TenantFeature`; `DEFAULT_TENANT_FEATURES`, `_ensure_default_tenant_features`, `_me_features_for_tenant`; chamada ao seed no startup; `MeOut.features`; `require_feature("chat")` em list/get/create/patch/delete threads e get/post messages; `check_feature(user, db, "chat")` em stream e websocket; `require_feature("stats")` em `/stats`. |
| `api/app/auth.py` | Import de `TenantFeature`; `require_feature(feature_key)` (dependency); `check_feature(user, db, feature_key)` (helper para stream/ws). |
| `api/app/routers/crm.py` | Import de `require_feature`; `Depends(require_feature("crm"))` em todas as rotas; correção de `user_id` → `user.id` em `_get_or_create_contact`. |
| `api/app/routers/takeover.py` | Import de `require_feature`; `Depends(require_feature("takeover"))` em set_takeover e human_reply. |
| `api/app/routers/tasks.py` | Import de `require_feature`; `Depends(require_feature("tasks"))` em list, create, update, delete tasks. |
| `frontend/src/lib/api.ts` | `MeResponse.features?: Record<string, boolean> \| null`. |
| `frontend/src/auth.tsx` | Estado `features`; preenchimento a partir de `getMe()` e login; `features` no contexto e no value do provider. |
| `frontend/src/hooks/useFeature.ts` | Novo hook `useFeature(featureKey)` com fallback true. |
| `frontend/src/components/AppHeader.tsx` | Uso de `features` para exibir condicionalmente Chat, Contatos, Kanban, Tarefas (desktop e mobile). |
| `frontend/src/components/FeatureGuard.tsx` | Novo componente que redireciona para `fallback` quando a feature está desabilitada. |
| `frontend/src/main.tsx` | Uso de `FeatureGuard` nas rotas /contacts, /contacts/:threadId, /kanban, /tasks. |
| `frontend/src/App.tsx` | Uso de `FeatureGuard` em dashboard (stats), contacts, kanban, tasks. |

---

## 3. MODELAGEM

**TenantFeature**

- **Tabela:** `tenant_features`
- **Campos:** id, tenant_id (FK tenants.id), feature_key (string 64, index), enabled (boolean, default true), created_at, updated_at
- **Constraint:** `UniqueConstraint("tenant_id", "feature_key", name="uq_tenant_feature")`
- **Relação:** `Tenant.features` → lista de TenantFeature; cascade delete ao remover tenant

Uso: um registro por (tenant, feature_key). `enabled = false` desativa a feature para aquele tenant. Novos tenants recebem o conjunto padrão via `_ensure_default_tenant_features`.

---

## 4. SEED

**_ensure_default_tenant_features(db)**

- Percorre todos os tenants.
- Para cada tenant e cada par (feature_key, enabled) em `DEFAULT_TENANT_FEATURES`, verifica se já existe registro em `TenantFeature`; se não existir, insere um novo com esse tenant_id, feature_key e enabled.
- Commit único no final.
- Idempotente: múltiplas execuções não duplicam registros.
- Chamada no startup, após `_ensure_default_tenant_and_agent(db)`.

**Valores padrão**

| feature_key | enabled |
|-------------|---------|
| chat        | true    |
| crm         | true    |
| catalog     | true    |
| takeover    | true    |
| stats       | true    |
| tasks       | false   |
| kanban      | false   |

---

## 5. BACKEND

**require_feature(feature_key)**

- Dependency FastAPI que usa `get_current_user` e `get_db`.
- Obtém `user.tenant_id`; se None, retorna (permite, legado).
- Busca `TenantFeature` por (tenant_id, feature_key); se não existir, retorna (fallback habilitado).
- Se existir e `enabled == False`, levanta `HTTPException(403, "Feature disabled for this tenant")`.
- Uso: `_: None = Depends(require_feature("crm"))` (ou outro key) nas rotas.

**check_feature(user, db, feature_key)**

- Função síncrona que recebe user, db e feature_key.
- Mesma lógica de require_feature; usada onde não há Depends (stream SSE e WebSocket).
- Em stream e ws: após obter o user, chama-se `check_feature(user, db, "chat")`; em caso de 403 no WebSocket, o connection é fechado com reason "Feature disabled for this tenant".

**Onde foi aplicado**

- **chat:** GET/POST /threads, GET/PATCH/DELETE /threads/{id}, GET/POST /threads/{id}/messages, GET /threads/{id}/stream, WebSocket /ws/threads/{id}
- **crm:** Todas as rotas em `routers/crm.py` (list, get by id, get by thread, create, update, tags, notes, reminders)
- **takeover:** POST /threads/{id}/takeover, POST /threads/{id}/human-reply
- **stats:** GET /stats
- **tasks:** GET/POST /tasks, PATCH/DELETE /tasks/{id}
- **catalog:** Não há rota HTTP dedicada de catálogo; a lógica de envio de catálogo está no webhook (não protegido por feature). A chave "catalog" existe no padrão e em /me para uso futuro no frontend.
- **kanban:** Não há rota de API específica de kanban; a chave "kanban" existe no padrão e em /me; o frontend usa para menu e FeatureGuard.

---

## 6. /ME

- O campo `features` foi adicionado ao schema de resposta (`MeOut.features: Optional[Dict[str, bool]]`).
- A função `_me_features_for_tenant(db, tenant_id)` monta um dicionário com todas as chaves de `DEFAULT_TENANT_FEATURES`; para cada uma, se existir registro em `TenantFeature` para o tenant, usa o valor de `enabled`; caso contrário, usa o valor padrão do seed (true/false conforme tabela). Assim, o cliente sempre recebe um conjunto completo de chaves.
- Se o usuário não tiver tenant_id, é retornado o dicionário padrão (todas as features com os valores da tabela acima).

---

## 7. FRONTEND

**Onde as features são armazenadas**

- No estado do `AuthProvider`: `features: Record<string, boolean>`, preenchido por `getMe()` (e após login quando não há redirect).
- No tipo `MeResponse`: `features?: Record<string, boolean> | null`.

**Menus**

- `AppHeader` lê `features` do contexto e define `showChat`, `showCrm`, `showKanban`, `showTasks` com fallback true quando a chave não existe.
- No desktop: os `NavBtn` de Chat, Contatos, Kanban e Tarefas são renderizados apenas quando a feature correspondente está habilitada; Minha conta permanece sempre visível.
- No mobile: os itens do menu dropdown seguem a mesma regra (Chat, Contatos, Kanban, Tarefas condicionais; Minha conta sempre).

**Rotas**

- `FeatureGuard` envolve as rotas que dependem de feature: em `main.tsx`, /contacts e /contacts/:threadId (crm), /kanban (kanban), /tasks (tasks); em `App.tsx`, também /dashboard (stats).
- Se a feature estiver desabilitada, o usuário é redirecionado para `fallback` (por padrão `/chat`).
- O hook `useFeature(featureKey)` está disponível para outros componentes; retorna boolean com fallback true.

---

## 8. COMPATIBILIDADE

- **Tenant sem registros em TenantFeature:** O seed roda no startup e preenche todas as features para todos os tenants existentes; após o primeiro boot, todo tenant terá registros. Se por algum motivo um tenant não tiver uma feature, o backend trata como habilitada (require_feature/check_feature) e o /me retorna o valor padrão da lista.
- **Usuário sem tenant_id:** Backend considera todas as features habilitadas; /me retorna o dicionário padrão. Frontend, com `features` vazio ou com valores padrão, mantém o comportamento anterior (tudo visível e acessível).
- **Cliente antigo que não consome `features`:** O campo é opcional; menus e rotas usam fallback true quando a chave não existe, então a experiência permanece a mesma.
- **Webhooks, login, /me, health:** Não passam por require_feature; continuam funcionando como antes.

---

## 9. LIMITES

- Não foi implementado: tenant_actions, plugins, marketplace, billing, subdomínios, login por tenant, branding extra.
- Não há UI de administração para alterar features de um tenant; a alteração é feita diretamente no banco (update em `tenant_features`) ou por API futura.
- A feature "catalog" não bloqueia nenhuma rota no backend (o catálogo é enviado no fluxo do webhook); está disponível em /me e no frontend para uso futuro (ex.: esconder opção de catálogo na UI).
- Kanban não possui endpoint próprio; a feature controla apenas visibilidade de menu e rota no frontend.

---

## 10. PRÓXIMO PASSO RECOMENDADO

- **API ou painel para gestão de features:** Endpoints ou tela para listar/atualizar `TenantFeature` por tenant (ex.: PATCH /tenants/{id}/features ou /admin/tenants/{id}/features).
- **Fase 4b (se desejado):** Ações por tenant, integrações opcionais por tenant, ou refinamento de permissões (ex.: roles por usuário dentro do tenant).
- **Testes:** Testes automatizados para require_feature (403 quando disabled) e para o seed (idempotência e valores padrão).
