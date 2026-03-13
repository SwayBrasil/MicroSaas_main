# SWAY — Plano de Implementação Inicial

Passos concretos no código para transformar o projeto atual em base da plataforma SWAY, priorizando: **isolamento de tenant**, **modelagem de banco**, **login central**, **redirecionamento**, **branding dinâmico**, **customização por tenant**, **features por tenant** e **estrutura para actions/plugins**.

---

## Ordem de execução sugerida

1. **Fase 1a:** Isolamento por usuário (filtros em list_threads, list_contacts e ownership em get/patch/delete).
2. **Fase 2a:** Modelos e migrações (Tenant, Agent, colunas tenant_id).
3. **Fase 2b:** Auth com tenant (JWT, login response, dependency get_current_tenant).
4. **Fase 2c:** Filtros por tenant_id em todas as rotas.
5. **Fase 2d:** Webhooks resolvem agent por número/instância; config por agente (prompt, welcome, blocklist, catálogos).
6. **Fase 3a:** Login central e redirect no frontend; branding dinâmico.
7. **Fase 4a:** tenant_features e require_feature; estrutura tenant_actions.

---

# FASE 1a — Isolamento por usuário (ajuste mínimo)

Objetivo: garantir que cada usuário veja apenas suas threads e contatos, sem novas tabelas. Usa o `user_id` já existente em `Thread` e `Contact`.

## 1.1 Backend — Filtrar threads por `user_id`

**Arquivo:** `api/app/main.py`

**Local:** função `list_threads` (por volta das linhas 1071–1085).

**Antes:**
```python
@app.get("/threads")
def list_threads(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from sqlalchemy.orm import joinedload
    # Retorna todas as conversas para todos os usuários (compartilhadas)
    rows = (
        db.query(Thread)
        .options(joinedload(Thread.contact))
        .order_by(Thread.id.desc())
        .all()
    )
    return [_serialize_thread(t, db) for t in rows]
```

**Depois:**
```python
@app.get("/threads")
def list_threads(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from sqlalchemy.orm import joinedload
    rows = (
        db.query(Thread)
        .options(joinedload(Thread.contact))
        .filter(Thread.user_id == user.id)
        .order_by(Thread.id.desc())
        .all()
    )
    return [_serialize_thread(t, db) for t in rows]
```

## 1.2 Backend — Garantir ownership em get_thread

**Arquivo:** `api/app/main.py`

**Local:** função `get_thread` (linhas ~1087–1103).

**Alteração:** após `if not t: raise HTTPException(404, ...)`, adicionar:
```python
if t.user_id != user.id:
    raise HTTPException(404, "Thread not found")
```

## 1.3 Backend — Garantir ownership em update_thread_endpoint e delete_thread

**Arquivo:** `api/app/main.py`

- **update_thread_endpoint** (linhas ~1117–1149): após obter `t`, adicionar `if t.user_id != user.id: raise HTTPException(404, "Thread not found")`.
- **delete_thread** (linhas ~1153–1163): após `t = db.get(Thread, thread_id)`, adicionar `if not t or t.user_id != user.id: raise HTTPException(404, "Thread not found")`.

## 1.4 Backend — Garantir ownership em get_messages e send_message

**Arquivo:** `api/app/main.py`

- **get_messages** (linhas ~1166–1194): após `t = db.get(Thread, thread_id)`, adicionar verificação `if not t or t.user_id != user.id: raise HTTPException(404, "Thread not found")`.
- **send_message** (linhas ~1196–...): idem.

## 1.5 Backend — Filtrar contacts por usuário

**Arquivo:** `api/app/routers/crm.py`

**list_contacts** (linhas ~53–61): hoje retorna todos. Alterar para filtrar por contatos cujo `thread` pertence ao user ou cujo `user_id` é o user:

```python
# Antes
contacts = db.query(Contact).order_by(desc(Contact.last_interaction_at)).all()

# Depois
contacts = (
    db.query(Contact)
    .join(Thread, Contact.thread_id == Thread.id)
    .filter(Thread.user_id == user.id)
    .order_by(desc(Contact.last_interaction_at))
    .all()
)
```

**get_contact** (por contact_id): antes de retornar, verificar que `contact.thread.user_id == user.id` (ou que contact.user_id == user.id, dependendo da regra desejada; hoje Contact tem user_id).

**get_contact_by_thread:** já usa thread_id; garantir que a rota que chama verifique que a thread pertence ao user (ex.: no main, get_thread já será protegido).

Nos demais endpoints do CRM (create_contact, update, tags, notes, reminders), garantir que o `thread_id` ou `contact_id` usado pertença ao user (via thread.user_id ou contact em thread do user).

## 1.6 Backend — Takeover

**Arquivo:** `api/app/routers/takeover.py`

Em `set_takeover` e `human_reply`: após `t = db.get(Thread, thread_id)`, adicionar:
```python
if not t or t.user_id != user.id:
    raise HTTPException(404, "Thread not found")
```
(Quando existir tenant, será `t.tenant_id != user.tenant_id`.)

---

# FASE 2a — Modelagem de banco (Tenant, Agent, colunas)

## 2.1 Novos modelos em `api/app/models.py`

Adicionar após os imports e Base existentes:

```python
# ================== Multi-tenant ==================
class Tenant(Base):
    __tablename__ = "tenants"

    id = Column(Integer, primary_key=True)
    slug = Column(String(64), unique=True, nullable=False, index=True)
    name = Column(String(255), nullable=False)
    status = Column(String(32), default="active", nullable=False)  # active, suspended
    settings = Column(JSON, nullable=True)  # timezone, language, etc.
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    # relationships
    users = relationship("User", back_populates="tenant")
    agents = relationship("Agent", back_populates="tenant", cascade="all, delete-orphan")
    threads = relationship("Thread", back_populates="tenant")


class Agent(Base):
    __tablename__ = "agents"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    slug = Column(String(64), nullable=True, index=True)
    whatsapp_provider = Column(String(32), nullable=True)  # zapi, twilio, meta
    whatsapp_phone_e164 = Column(String(32), nullable=True, index=True)  # número do negócio
    zapi_instance_id = Column(String(128), nullable=True, index=True)
    owner_user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    prompt_source = Column(String(32), default="file", nullable=True)  # file, inline, url
    prompt_text = Column(Text, nullable=True)
    welcome_message = Column(Text, nullable=True)
    settings = Column(JSON, nullable=True)  # blocklist_e164, no_automation_e164, catalog_config, etc.
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    tenant = relationship("Tenant", back_populates="agents")
    owner = relationship("User", backref="owned_agents")
    threads = relationship("Thread", back_populates="agent")
```

Alterar **User**:
- Adicionar `tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=True, index=True)` (nullable para migração).
- Adicionar `relationship("Tenant", back_populates="users")` (ou `back_populates="users"` no Tenant e no User `tenant = relationship("Tenant", back_populates="users")`).

Alterar **Thread**:
- Adicionar `tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=True, index=True)`.
- Adicionar `agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True, index=True)`.
- Adicionar `relationship("Tenant", back_populates="threads")` e `relationship("Agent", back_populates="threads")`.

Alterar **Contact** (opcional mas recomendado):
- Adicionar `tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=True, index=True)`.

## 2.2 Migração de dados (script ou funções em startup)

No `main.py`, em `seed_user_and_migrate` (ou em um script de migração separado), após as migrações atuais:

1. Criar tabelas novas (Tenant, Agent) se não existirem: `Tenant.__table__.create(engine, checkfirst=True)`, `Agent.__table__.create(engine, checkfirst=True)`.
2. Adicionar colunas em `users`, `threads`, `contacts` se não existirem (usar `text("ALTER TABLE ... ADD COLUMN IF NOT EXISTS ...")` como nas funções `_fix_*` existentes).
3. Criar tenant default: `slug='default', name='Default'`.
4. Criar agent default para esse tenant: associar ao número/instância atual (ler de env); owner = user com email INBOX_OWNER_EMAIL.
5. Atualizar todos os users: `user.tenant_id = tenant_default.id` (ou apenas o user Admin).
6. Atualizar todos os threads: `thread.tenant_id = tenant_default.id`, `thread.agent_id = agent_default.id`.
7. Atualizar contacts: `contact.tenant_id = thread.tenant_id` onde contact.thread_id = thread.id.

Exemplo de criação de tenant e agent (pseudocódigo):

```python
def _ensure_tenant_and_agent(db: Session):
    from .models import Tenant, Agent
    t = db.query(Tenant).filter(Tenant.slug == "default").first()
    if not t:
        t = Tenant(slug="default", name="Default", status="active")
        db.add(t)
        db.commit()
        db.refresh(t)
    owner_email = os.getenv("INBOX_OWNER_EMAIL", "Admin")
    owner = db.query(User).filter(User.email == owner_email).first()
    if owner and not owner.tenant_id:
        owner.tenant_id = t.id
        db.commit()
    a = db.query(Agent).filter(Agent.tenant_id == t.id).first()
    if not a:
        phone = os.getenv("TWILIO_WHATSAPP_FROM") or os.getenv("ZAPI_INSTANCE_ID") or "default"
        a = Agent(tenant_id=t.id, name="Default Agent", whatsapp_phone_e164=phone, owner_user_id=owner.id if owner else None)
        db.add(a)
        db.commit()
        db.refresh(a)
    # Migrar threads
    for th in db.query(Thread).filter(Thread.tenant_id == None).all():
        th.tenant_id = t.id
        th.agent_id = a.id
    db.commit()
```

## 2.3 Tabelas auxiliares (tenant_features, tenant_branding)

Criar modelos (ou adicionar em migração SQL):

```python
class TenantFeature(Base):
    __tablename__ = "tenant_features"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    feature_key = Column(String(64), nullable=False, index=True)
    enabled = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, server_default=func.now())
    __table_args__ = (UniqueConstraint("tenant_id", "feature_key", name="uq_tenant_feature"),)

class TenantBranding(Base):
    __tablename__ = "tenant_branding"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, unique=True, index=True)
    logo_url = Column(String(512), nullable=True)
    favicon_url = Column(String(512), nullable=True)
    primary_color = Column(String(32), nullable=True)
    title = Column(String(255), nullable=True)
    company_name = Column(String(255), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
```

---

# FASE 2b — Auth com tenant (JWT, login response, get_current_tenant)

## 2.4 Incluir tenant_id no JWT

**Arquivo:** `api/app/auth.py`

**Função `create_token`:**
- Receber também `tenant_id: Optional[int] = None`.
- No payload, adicionar `"tenant_id": tenant_id` quando existir.

Exemplo:
```python
def create_token(user_id: int, tenant_id: Optional[int] = None) -> str:
    payload = {
        "sub": user_id,
        "exp": datetime.utcnow() + timedelta(minutes=JWT_EXPIRES_MINUTES),
        "iat": datetime.utcnow(),
    }
    if tenant_id is not None:
        payload["tenant_id"] = tenant_id
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")
```

## 2.5 Resposta do login com tenant e redirect_url

**Arquivo:** `api/app/schemas.py`

- Estender `LoginResponse` ou criar `LoginResponseOut`:
```python
class TenantInfo(BaseModel):
    id: int
    slug: str
    name: str

class LoginResponse(BaseModel):
    token: str
    user_id: int
    email: str
    tenant_id: Optional[int] = None
    tenant_slug: Optional[str] = None
    tenant_name: Optional[str] = None
    redirect_url: Optional[str] = None  # ex: /app/default/#/chat ou https://default.swaybrasil.com/#/chat
```

**Arquivo:** `api/app/main.py`

- No endpoint `POST /auth/login`, após validar credenciais e obter `u`:
  - Carregar `tenant` se `u.tenant_id`: `tenant = db.get(Tenant, u.tenant_id)`.
  - Montar `redirect_url`: por exemplo `f"/app/{tenant.slug}/#/chat"` se usar path, ou `f"https://{tenant.slug}.swaybrasil.com/#/chat"` se usar subdomínio.
  - Retornar `LoginResponse(token=create_token(u.id, u.tenant_id), user_id=u.id, email=u.email, tenant_id=u.tenant_id, tenant_slug=tenant.slug if tenant else None, tenant_name=tenant.name if tenant else None, redirect_url=redirect_url)`.

## 2.6 Dependency get_current_tenant

**Arquivo:** `api/app/auth.py` (ou novo `api/app/deps.py`)

```python
def get_current_tenant(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Optional[Tenant]:
    if not user.tenant_id:
        return None
    return db.get(Tenant, user.tenant_id)
```

Usar em rotas que precisam de tenant garantido: `tenant: Tenant = Depends(get_current_tenant)` e, se tenant for None, retornar 403.

---

# FASE 2c — Filtros por tenant_id em todas as rotas

## 2.7 Substituir filtro user_id por tenant_id onde houver tenant

Assim que `User.tenant_id` estiver preenchido e as listagens forem por tenant:

- **list_threads:** filtrar por `Thread.tenant_id == user.tenant_id` (e, se quiser, manter também `Thread.user_id == user.id` para compatibilidade; ou só tenant_id).
- **get_thread, update_thread, delete_thread, get_messages, send_message:** além de existir a thread, verificar `t.tenant_id == user.tenant_id`.
- **list_contacts:** join Thread e filtrar `Thread.tenant_id == user.tenant_id`.
- **takeover:** verificar `t.tenant_id == user.tenant_id`.

Isso garante isolamento por cliente mesmo com vários usuários no mesmo tenant.

---

# FASE 2d — Webhooks: resolver agent; config por agente

## 2.8 Função para resolver Agent por número/instância

**Arquivo:** `api/app/main.py` (ou novo `api/app/services/agent_resolver.py`)

```python
def resolve_agent_by_phone_or_instance(
    db: Session,
    phone_e164: Optional[str] = None,
    zapi_instance_id: Optional[str] = None,
) -> Optional[Agent]:
    if zapi_instance_id:
        return db.query(Agent).filter(Agent.zapi_instance_id == zapi_instance_id).first()
    if phone_e164:
        norm = _normalize_phone(phone_e164)
        return db.query(Agent).filter(Agent.whatsapp_phone_e164 == norm).first()
    return None
```

No webhook Twilio: usar o número "To" (quem recebeu a mensagem); no Meta: número do negócio; no Z-API: instance_id do payload. Chamar `resolve_agent_by_phone_or_instance(db, phone_e164=..., zapi_instance_id=...)` e, se não achar agent, retornar 400 ou ignorar. Com o agent, obter `tenant_id = agent.tenant_id` e `owner_user_id = agent.owner_user_id` (ou usar agent.tenant_id para criar/buscar thread com tenant_id e agent_id).

## 2.9 _process_incoming_whatsapp_message recebe agent (ou tenant_id + agent_id)

- Alterar assinatura para receber `agent: Agent` (ou tenant_id e agent_id) em vez de resolver owner por INBOX_OWNER_EMAIL.
- Dentro da função: usar `agent.tenant_id`, `agent.id` para criar/buscar thread; usar `agent.welcome_message` (ou settings) para welcome; usar `agent.settings` para blocklist e no_automation; usar `agent.prompt_text` ou path em agent para o prompt; usar `agent.settings.get("catalog_config")` para catálogos.
- Remover as três ocorrências de `owner_email = os.getenv("INBOX_OWNER_EMAIL")` e substituir pela resolução via agent.

## 2.10 run_llm com instruções por agente

**Arquivo:** `api/app/services/llm_service.py`

- Adicionar parâmetro `agent_id: Optional[int] = None` ou `instructions_override: Optional[str] = None` em `run_llm`.
- Se `instructions_override` for passado, usar como system prompt; senão, se `agent_id` for passado, carregar do BD (Agent.prompt_text ou arquivo por agent) e cache por agent_id com TTL; senão, manter comportamento atual (AGENT_INSTRUCTIONS global).

O chamador em `_process_incoming_whatsapp_message` passa o texto já carregado do agent ou o agent_id para o llm_service carregar.

---

# FASE 3a — Login central e redirect; branding dinâmico

## 3.1 Frontend — Resposta do login e redirect

**Arquivo:** `frontend/src/auth.tsx`

- Tipar a resposta do login para incluir `tenant_slug`, `redirect_url`, etc.
- Após `localStorage.setItem("token", accessToken)`, se a API retornar `redirect_url`, fazer `window.location.href = redirect_url` em vez de `navigate("/chat", { replace: true })`. Caso contrário, manter `navigate("/chat")`.

Exemplo:
```ts
const res = await loginRequest(email, password);
const data = res as { token: string; redirect_url?: string; tenant_slug?: string };
localStorage.setItem("token", data.token);
if (data.redirect_url) {
  window.location.href = data.redirect_url;
  return;
}
navigate("/chat", { replace: true });
```

## 3.2 Frontend — getMe com tenant e branding

**Arquivo:** `frontend/src/lib/api.ts`

- Garantir que `getMe()` (ou o endpoint usado) retorne o objeto com `tenant` (slug, name, branding). Backend: no `GET /me` retornar também tenant e branding (join Tenant e TenantBranding).

**Arquivo:** `api/app/main.py`

- Estender o response de `GET /me` (MeOut ou similar) para incluir `tenant: Optional[TenantOut]` e `branding: Optional[BrandingOut]`. TenantOut: id, slug, name. BrandingOut: logo_url, favicon_url, primary_color, title, company_name.

## 3.3 Frontend — Aplicar branding no load

**Arquivo:** `frontend/src/App.tsx` ou um componente `BrandingProvider` no main.tsx

- Após login (ou na carga da página se já tiver token), chamar getMe(); se a resposta tiver `branding`, aplicar:
  - `document.title = branding.title || "SWAY"`
  - favicon: `const link = document.querySelector("link[rel=icon]"); if (link && branding.favicon_url) link.href = branding.favicon_url;`
  - CSS variable: `document.documentElement.style.setProperty("--primary-color", branding.primary_color || "#2563eb");`
  - Logo no header: passar branding (ou tenant) para AppHeader para exibir logo_url.

---

# FASE 4a — tenant_features e require_feature; estrutura tenant_actions

## 4.1 Backend — require_feature

**Arquivo:** `api/app/deps.py` (ou auth.py)

```python
def require_feature(feature_key: str):
    def _inner(
        tenant: Tenant = Depends(get_current_tenant),
        db: Session = Depends(get_db),
    ):
        if not tenant:
            raise HTTPException(403, "Tenant required")
        from .models import TenantFeature
        f = db.query(TenantFeature).filter(
            TenantFeature.tenant_id == tenant.id,
            TenantFeature.feature_key == feature_key,
            TenantFeature.enabled == True,
        ).first()
        if not f:
            raise HTTPException(403, f"Feature {feature_key} not enabled")
        return tenant
    return _inner
```

Uso: em rotas de CRM, Tasks, etc., adicionar dependency `Depends(require_feature("crm"))` (ou "tasks", "catalog", etc.).

## 4.2 Seed de tenant_features

Na migração ou no seed, para o tenant default, inserir registros em `tenant_features` (feature_key='crm', 'catalog', 'takeover', etc., enabled=True).

## 4.3 Tabela tenant_actions (estrutura)

Criar modelo:
```python
class TenantAction(Base):
    __tablename__ = "tenant_actions"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    action_key = Column(String(64), nullable=False, index=True)
    name = Column(String(255), nullable=True)
    trigger_type = Column(String(64), nullable=False)  # message_received, thread_created, ...
    config = Column(JSON, nullable=True)
    enabled = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, server_default=func.now())
```

Serviço futuro (não obrigatório na primeira entrega): após processar mensagem ou criar thread, chamar `TenantActionsService.run_actions(tenant_id, trigger_type, payload)` que lê tenant_actions e executa (ex.: webhook HTTP). Isso fica como próximo passo após as fases acima.

---

# Checklist de implementação (resumo)

- [ ] **1.1** list_threads: filter Thread.user_id == user.id
- [ ] **1.2** get_thread: check t.user_id == user.id
- [ ] **1.3** update_thread, delete_thread: ownership check
- [ ] **1.4** get_messages, send_message: thread ownership
- [ ] **1.5** crm list_contacts: filter by thread.user_id; get_contact ownership
- [ ] **1.6** takeover: thread ownership
- [ ] **2.1** models: Tenant, Agent; User.tenant_id, Thread.tenant_id, Thread.agent_id, Contact.tenant_id
- [ ] **2.2** migration: create tenant default, agent default; fill tenant_id/agent_id
- [ ] **2.3** TenantFeature, TenantBranding models
- [ ] **2.4** create_token(user_id, tenant_id)
- [ ] **2.5** LoginResponse com tenant e redirect_url; login endpoint preenche e retorna
- [ ] **2.6** get_current_tenant dependency
- [ ] **2.7** list/get threads e contacts por tenant_id
- [ ] **2.8** resolve_agent_by_phone_or_instance
- [ ] **2.9** _process_incoming_whatsapp_message usa agent; config por agent
- [ ] **2.10** run_llm com instructions por agent
- [ ] **3.1** frontend login: redirect_url
- [ ] **3.2** GET /me com tenant e branding
- [ ] **3.3** frontend: aplicar branding (title, favicon, primary_color, logo)
- [ ] **4.1** require_feature dependency
- [ ] **4.2** seed tenant_features
- [ ] **4.3** modelo TenantAction (e serviço opcional depois)

Com isso você terá: isolamento por usuário/tenant, banco preparado para multi-tenant, login com tenant e redirect, branding dinâmico, e base para features e ações por tenant. Os próximos passos serão preencher agent.settings com blocklist/welcome/prompt/catalog por agente e conectar os webhooks ao resolver de agent.
