# Fase 4b — API e painel de administração de features por tenant

## 1. RESUMO EXECUTIVO

Foi implementada a **API administrativa de tenants** e um **painel simples no frontend** para listar tenants, ver detalhe e editar features (ativar/desativar módulos) por tenant.

- **Backend:** Novo router `admin_tenants.py` com três endpoints: `GET /admin/tenants` (lista), `GET /admin/tenants/{tenant_id}` (detalhe com features), `PATCH /admin/tenants/{tenant_id}/features` (atualizar features). Acesso restrito a usuário cujo `email == INBOX_OWNER_EMAIL` (403 para demais).
- **Frontend:** Página lista (`/admin/tenants`), página detalhe (`/admin/tenants/:id`) com switches por feature e botão Salvar; funções `getTenants()`, `getTenant(id)`, `updateTenantFeatures(id, payload)` em `lib/api.ts`. Link "Administrar tenants (admin)" na página de perfil.
- **Validações:** Tenant inexistente → 404; `feature_key` fora da lista válida → 400; usuário não admin → 403.
- **Compatibilidade:** Estrutura de `TenantFeature`, `require_feature`, `/me` e frontend da Fase 4a permanecem inalterados; tenant default e demais fluxos seguem funcionando.

---

## 2. ARQUIVOS ALTERADOS

| Arquivo | Alterações |
|--------|------------|
| `api/app/schemas.py` | `TenantAdminListItem`, `TenantAdminOut`, `TenantFeatureUpdate`. |
| `api/app/routers/admin_tenants.py` | **Novo.** Router `/admin/tenants` com list, get, patch features; `_require_admin`, `_tenant_features_dict`; validação de feature_key. |
| `api/app/main.py` | `include_router(admin_tenants.router)`. |
| `frontend/src/lib/api.ts` | Tipos `TenantAdminListItem`, `TenantAdminOut`; `getTenants()`, `getTenant(id)`, `updateTenantFeatures(id, payload)`. |
| `frontend/src/pages/AdminTenants.tsx` | **Novo.** Lista de tenants com link para detalhe; loading, erro (incl. 403). |
| `frontend/src/pages/AdminTenantDetail.tsx` | **Novo.** Detalhe do tenant (nome, slug, status), switches por feature, Salvar/Cancelar; loading, erro, sucesso. |
| `frontend/src/main.tsx` | Rotas `/admin/tenants` e `/admin/tenants/:id` com `ProtectedRoute`. |
| `frontend/src/pages/Profile.tsx` | Link "Administrar tenants (admin)" para `/admin/tenants`. |

---

## 3. BACKEND

**Endpoints**

1. **GET /admin/tenants**  
   - Resposta: lista de `{ id, slug, name, status, created_at }`.  
   - Ordenação: `created_at DESC`.  
   - Exige admin (`_require_admin`).

2. **GET /admin/tenants/{tenant_id}**  
   - Resposta: `{ id, slug, name, status, features }` com `features` no formato `{ chat: bool, crm: bool, ... }`.  
   - Features ausentes no banco usam o valor padrão (mesmo do seed).  
   - 404 se o tenant não existir.  
   - Exige admin.

3. **PATCH /admin/tenants/{tenant_id}/features**  
   - Body: `{ features: { [key]: boolean } }`.  
   - Apenas chaves válidas: `chat`, `crm`, `catalog`, `takeover`, `stats`, `tasks`, `kanban`.  
   - Se a feature não existir para o tenant, é criado o registro; caso contrário só atualiza `enabled`.  
   - Resposta: `{ success: true, features: { ... } }`.  
   - 404 se o tenant não existir; 400 se alguma chave for inválida.  
   - Exige admin.

**Segurança**

- Dependency `_require_admin`: obtém o usuário com `get_current_user` e compara `user.email` com `os.getenv("INBOX_OWNER_EMAIL", "Admin")`.  
- Se diferente → `HTTPException(403, "Forbidden")`.  
- O modelo `User` não possui `is_admin`; só o e-mail do “owner” é usado como admin global.

---

## 4. FRONTEND

**Telas**

- **AdminTenantsPage (`/admin/tenants`):** Lista todos os tenants (nome e slug) com link para `/admin/tenants/:id`. Estados de loading e de erro (mensagem genérica ou “Acesso negado” em 403).
- **AdminTenantDetailPage (`/admin/tenants/:id`):** Exibe nome, slug e status do tenant; lista de features na ordem: Chat, CRM, Catálogo, Takeover, Estatísticas, Tarefas, Kanban. Cada feature é um switch (checkbox) com rótulo “Ativo”/“Inativo”. Botão **Salvar** envia `PATCH /admin/tenants/{id}/features` com o objeto `features` atual; em sucesso mostra “Salvo com sucesso” e atualiza o estado; em erro exibe a mensagem. Botão **Cancelar** volta para a lista.

**API (lib/api.ts)**

- `getTenants()` → `GET /admin/tenants`.  
- `getTenant(id)` → `GET /admin/tenants/:id`.  
- `updateTenantFeatures(id, { features })` → `PATCH /admin/tenants/:id/features`.

**Acesso**

- Rotas protegidas por `ProtectedRoute` (login obrigatório).  
- Backend retorna 403 se o usuário não for admin; o frontend trata 403 exibindo “Acesso negado”.  
- Link na página de perfil: “Administrar tenants (admin)” → `/admin/tenants`.

---

## 5. SEGURANÇA

- **Quem é admin:** Usuário cujo `email` é igual a `INBOX_OWNER_EMAIL` (env; default `"Admin"`).  
- **Como é validado:** Em cada endpoint do router admin, a dependency `_require_admin` usa `get_current_user` e verifica `user.email == admin_email`; se não for, responde 403 e não executa a lógica do endpoint.  
- **Sem `is_admin`:** O modelo `User` não tem campo `is_admin`; a regra é apenas o e-mail do owner, conforme descrito no prompt.

---

## 6. COMPATIBILIDADE

- **Tenant default:** Continua com as mesmas features definidas pelo seed; a lista e o detalhe apenas leem/atualizam `TenantFeature` sem alterar estrutura ou seed.  
- **/me:** Não foi alterado; segue retornando `features` como na Fase 4a.  
- **require_feature:** Inalterado; as rotas protegidas por feature continuam iguais.  
- **Frontend (menus, FeatureGuard):** Nenhuma mudança; o painel admin só adiciona rotas e chamadas à nova API.  
- **Estrutura de TenantFeature:** Nenhuma alteração de modelo ou constraint.

---

## 7. PRÓXIMA FASE

- **Gestão de tenants:** CRUD completo de tenants (criar/editar slug, nome, status) além de features.  
- **Roles/permissões:** Campo `is_admin` ou tabela de roles por usuário/tenant para distinguir admin global de admin por tenant.  
- **Auditoria:** Registro de quem alterou features e quando (log ou tabela de histórico).  
- **UI admin:** Menu ou área “Admin” condicional (ex.: só para usuário admin) em vez de link fixo no perfil.
