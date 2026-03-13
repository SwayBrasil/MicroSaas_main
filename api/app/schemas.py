# api/app/schemas.py
from datetime import datetime
from typing import Optional, Any, Dict, Union, List

from pydantic import BaseModel, EmailStr, Field
from pydantic import ConfigDict


# ================== Auth ==================
class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class BrandingOut(BaseModel):
    """Branding do tenant (title, logo, cor principal). Fallback SWAY quando ausente."""
    title: Optional[str] = None
    company_name: Optional[str] = None
    logo_url: Optional[str] = None
    favicon_url: Optional[str] = None
    primary_color: Optional[str] = None


class TenantOut(BaseModel):
    """Dados básicos do tenant para resposta de login e /me."""
    id: int
    slug: str
    name: str
    branding: Optional[BrandingOut] = None

    model_config = ConfigDict(from_attributes=True)


class LoginResponse(BaseModel):
    token: str
    tenant_id: Optional[int] = None
    tenant_slug: Optional[str] = None
    tenant_name: Optional[str] = None
    redirect_url: Optional[str] = None


# ================== Admin (tenants / features) ==================
class TenantAdminListItem(BaseModel):
    """Item da lista GET /admin/tenants."""
    id: int
    slug: str
    name: str
    status: str
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class TenantAdminOut(BaseModel):
    """Detalhe do tenant para GET /admin/tenants/{id}. Inclui usage_vs_limits para UI de limites."""
    id: int
    slug: str
    name: str
    status: str
    features: Dict[str, bool]
    usage_vs_limits: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(from_attributes=True)


class TenantFeatureUpdate(BaseModel):
    """Payload para PATCH /admin/tenants/{id}/features."""
    features: Dict[str, bool]


class TenantUserOut(BaseModel):
    """Usuário do tenant (lista GET /admin/tenants/{id}/users). Fase 12: is_active."""
    id: int
    email: str
    tenant_id: Optional[int] = None
    role: str
    is_active: bool = True
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class UserRoleUpdate(BaseModel):
    """Payload para PATCH /admin/tenants/{id}/users/{user_id}/role."""
    role: str  # platform_admin | tenant_admin | member


class TenantUserCreate(BaseModel):
    """Payload para POST /admin/tenants/{id}/users (Fase 11)."""
    email: str
    password: str
    role: str = "member"  # member | tenant_admin (nunca platform_admin por este endpoint)


# ================== Convites (Fase 13) ==================
class InviteCreateBody(BaseModel):
    """Payload para POST /admin/tenants/{id}/invites."""
    email: str
    role: str = "member"  # member | tenant_admin


class InviteValidateOut(BaseModel):
    """Resposta GET /auth/invite/{token}."""
    tenant_name: str
    email: str
    role: str
    expires_at: str  # ISO datetime
    valid: bool


class InviteAcceptBody(BaseModel):
    """Payload para POST /auth/invite/{token}/accept."""
    password: str


class InviteListItemOut(BaseModel):
    """Item da listagem GET /admin/tenants/{tenant_id}/invites (Fase 15)."""
    id: int
    email: str
    role: str
    created_at: Optional[str] = None  # ISO
    expires_at: Optional[str] = None  # ISO
    accepted_at: Optional[str] = None  # ISO
    cancelled_at: Optional[str] = None  # ISO
    status: str  # pending | accepted | expired | cancelled


# ================== Planos / Me (Fase 5) ==================
class PlanOut(BaseModel):
    """Plano no /me e em respostas admin."""
    id: int
    key: str
    name: str
    status: str


class TenantPlanUpdate(BaseModel):
    """Payload para PATCH /admin/tenants/{id}/plan."""
    plan_key: str


class TenantCreateBody(BaseModel):
    """Payload para POST /admin/tenants (criação completa de tenant)."""
    name: str
    slug: str
    status: Optional[str] = "active"
    plan_key: Optional[str] = "starter"
    admin_email: Optional[str] = None
    admin_password: Optional[str] = None
    admin_name: Optional[str] = None


class AgentOut(BaseModel):
    """Agent na listagem e detalhe."""
    id: int
    tenant_id: int
    name: str
    slug: Optional[str] = None
    whatsapp_provider: Optional[str] = None
    whatsapp_phone_e164: Optional[str] = None
    zapi_instance_id: Optional[str] = None
    owner_user_id: Optional[int] = None
    prompt_source: Optional[str] = None
    prompt_text: Optional[str] = None
    welcome_message: Optional[str] = None
    settings: Optional[Dict[str, Any]] = None
    is_active: bool = True
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class AgentUpdateBody(BaseModel):
    """Payload para PATCH /admin/tenants/{id}/agents/{agent_id} (parcial)."""
    name: Optional[str] = None
    slug: Optional[str] = None
    whatsapp_provider: Optional[str] = None
    whatsapp_phone_e164: Optional[str] = None
    zapi_instance_id: Optional[str] = None
    prompt_source: Optional[str] = None
    prompt_text: Optional[str] = None
    welcome_message: Optional[str] = None
    settings: Optional[Dict[str, Any]] = None
    owner_user_id: Optional[int] = None


class PlanUpdate(BaseModel):
    """Payload para PATCH /admin/plans/{id}. Não permite editar key."""
    name: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None
    stripe_product_id: Optional[str] = None
    stripe_price_id: Optional[str] = None


class PlanFeaturesUpdate(BaseModel):
    """Payload para PATCH /admin/plans/{id}/features."""
    features: Dict[str, bool]


class PlanLimitsUpdate(BaseModel):
    """Payload para PATCH /admin/plans/{id}/limits."""
    limits: Dict[str, int]


# ================== Billing (Fase 6 + Fase 8) ==================
class BillingOut(BaseModel):
    """Dados de billing Stripe do tenant."""
    stripe_customer_id: Optional[str] = None
    stripe_subscription_id: Optional[str] = None
    stripe_price_id: Optional[str] = None
    billing_status: str = "inactive"
    current_period_start: Optional[datetime] = None
    current_period_end: Optional[datetime] = None
    cancel_at_period_end: bool = False
    grace_until: Optional[datetime] = None
    billing_override_status: Optional[str] = None
    billing_override_reason: Optional[str] = None


class BillingOverrideUpdate(BaseModel):
    """Payload para override manual de billing (admin)."""
    override_status: Optional[str] = None  # "force_active" | "force_blocked" | null para remover
    reason: Optional[str] = None


# ================== Auditoria e notificações (Fase 9) ==================
class AuditLogOut(BaseModel):
    id: int
    tenant_id: Optional[int] = None
    user_id: Optional[int] = None
    action: str
    resource_type: str
    resource_id: Optional[str] = None
    message: Optional[str] = None
    payload: Optional[Dict[str, Any]] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TenantAuditEntryOut(BaseModel):
    """Entrada de audit para GET /admin/tenants/{id}/audit (entity = resource_type, entity_id = resource_id)."""
    id: Optional[int] = None
    action: str
    user_id: Optional[int] = None
    entity: str = ""
    entity_id: Optional[str] = None
    created_at: datetime
    message: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(from_attributes=True)


class InternalNotificationOut(BaseModel):
    id: int
    tenant_id: Optional[int] = None
    level: str
    title: str
    message: str
    read: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ================== Dashboard (Fase 16) ==================
class PlatformDashboardTotals(BaseModel):
    tenants: int = 0
    active_tenants: int = 0
    inactive_tenants: int = 0
    users: int = 0
    agents: int = 0
    threads: int = 0
    contacts: int = 0


class PlatformDashboardBilling(BaseModel):
    active: int = 0
    trialing: int = 0
    past_due: int = 0
    canceled: int = 0
    blocked: int = 0


class PlatformDashboardInvites(BaseModel):
    pending: int = 0
    expired: int = 0
    accepted_recent: int = 0


class PlatformDashboardUsageAlerts(BaseModel):
    warning_tenants: int = 0
    critical_tenants: int = 0


class DashboardRecentActivityItem(BaseModel):
    id: int
    action: str
    resource_type: str
    message: Optional[str] = None
    created_at: Optional[str] = None
    tenant_id: Optional[int] = None


class TopAttentionTenantItem(BaseModel):
    tenant_id: int
    name: str
    slug: str
    problem: str  # e.g. "billing_blocked", "critical_alert", "expired_invites"


class PlatformDashboardOut(BaseModel):
    totals: PlatformDashboardTotals
    billing: PlatformDashboardBilling
    usage_alerts: PlatformDashboardUsageAlerts
    invites: PlatformDashboardInvites
    recent_activity: List["DashboardRecentActivityItem"] = []
    top_attention_tenants: List[TopAttentionTenantItem] = []


class TenantDashboardTenant(BaseModel):
    id: int
    name: str
    slug: str


class TenantDashboardUsers(BaseModel):
    total: int = 0
    active: int = 0
    inactive: int = 0
    pending_invites: int = 0


class TenantDashboardAgents(BaseModel):
    total: int = 0


class TenantDashboardThreads(BaseModel):
    total: int = 0
    month: int = 0


class TenantDashboardContacts(BaseModel):
    total: int = 0


class TenantSetupStatus(BaseModel):
    """Status do onboarding inicial do tenant (primeiros passos)."""
    branding_configured: bool = False
    has_active_agent: bool = False
    smtp_configured: bool = False
    has_extra_user: bool = False
    invite_sent: bool = False
    has_activity: bool = False


class TenantGoLiveCheckOut(BaseModel):
    """Checklist técnico go-live por tenant (readiness para operação)."""
    ok: bool = False
    tenant_id: int = 0
    has_plan: bool = False
    has_branding: bool = False
    has_active_agent: bool = False
    has_active_user: bool = False
    onboarding_ok: bool = False
    billing_blocked: bool = False
    warnings: List[str] = []


class TenantDashboardOut(BaseModel):
    tenant: Optional[TenantDashboardTenant] = None
    plan: Optional[Dict[str, Any]] = None
    billing: Optional[Dict[str, Any]] = None
    billing_state: Optional[Dict[str, Any]] = None
    usage: Optional[Dict[str, Any]] = None
    usage_vs_limits: Optional[Dict[str, Any]] = None
    usage_alerts: Optional[Dict[str, Any]] = None
    users: TenantDashboardUsers = TenantDashboardUsers()
    agents: TenantDashboardAgents = TenantDashboardAgents()
    threads: TenantDashboardThreads = TenantDashboardThreads()
    contacts: TenantDashboardContacts = TenantDashboardContacts()
    recent_activity: List[DashboardRecentActivityItem] = []
    notifications: List[InternalNotificationOut] = []
    setup_status: Optional["TenantSetupStatus"] = None


# ================== Tenant Settings (Fase 17) ==================
class TenantSettingsOut(BaseModel):
    """Resposta GET /tenant/settings. Nunca inclui smtp_password."""
    id: int
    tenant_id: int
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    brand_name: Optional[str] = None
    brand_logo_url: Optional[str] = None
    primary_color: Optional[str] = None
    secondary_color: Optional[str] = None
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_user: Optional[str] = None
    smtp_from: Optional[str] = None
    smtp_enabled: bool = False
    timezone: Optional[str] = None
    language: Optional[str] = None
    notifications_enabled: bool = True
    default_agent_prompt: Optional[str] = None
    agent_response_style: Optional[str] = None
    agent_temperature: Optional[int] = None


class TenantSettingsUpdate(BaseModel):
    """Body parcial para PATCH /tenant/settings."""
    brand_name: Optional[str] = None
    brand_logo_url: Optional[str] = None
    primary_color: Optional[str] = None
    secondary_color: Optional[str] = None
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_from: Optional[str] = None
    smtp_enabled: Optional[bool] = None
    timezone: Optional[str] = None
    language: Optional[str] = None
    notifications_enabled: Optional[bool] = None
    default_agent_prompt: Optional[str] = None
    agent_response_style: Optional[str] = None
    agent_temperature: Optional[int] = None


class CheckoutSessionRequest(BaseModel):
    plan_key: str


class CheckoutSessionResponse(BaseModel):
    url: str


class PortalSessionResponse(BaseModel):
    url: str


# ================== Mensagens ==================
class MessageCreate(BaseModel):
    content: str


class MessageRead(BaseModel):
    id: int
    role: str
    content: str
    created_at: datetime
    is_human: Optional[bool] = None  # true = atendente humano
    # Campos de mídia (opcionais)
    media_url: Optional[str] = None
    media_type: Optional[str] = None  # "audio", "image", "document"
    media_filename: Optional[str] = None
    media_mime_type: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# ================== Threads ==================
class ThreadCreate(BaseModel):
    title: Optional[str] = None


class ThreadUpdate(BaseModel):
    # usado para PATCH/PUT parciais (ex.: alterar origin, lead_level etc.)
    title: Optional[str] = None
    human_takeover: Optional[bool] = None
    origin: Optional[str] = None
    lead_level: Optional[str] = None
    lead_score: Optional[int] = None
    # aceita metadata via API; no modelo está em "meta"
    metadata: Optional[Dict[str, Any]] = Field(default=None)


class TakeoverToggle(BaseModel):
    active: bool


class HumanReplyBody(BaseModel):
    content: str


class ThreadRead(BaseModel):
    id: int
    title: Optional[str] = None
    human_takeover: bool

    # ✅ campos que a UI usa
    origin: Optional[str] = None
    lead_level: Optional[str] = None
    lead_score: Optional[int] = None

    # ✅ expõe "metadata" pegando do atributo ORM "meta"
    metadata: Optional[Dict[str, Any]] = Field(default=None, alias="meta")

    external_user_phone: Optional[str] = None

    # Pydantic v2
    model_config = ConfigDict(
        from_attributes=True,       # substitui orm_mode=True
        populate_by_name=True       # permite preencher "metadata" a partir de "meta"
    )


# ================== CRM Schemas ==================
class ContactCreate(BaseModel):
    thread_id: int
    name: Optional[str] = None
    email: Union[str, None] = Field(default=None, description="Email do contato (aceita qualquer string, sem validação de formato)")
    phone: Optional[str] = None
    company: Optional[str] = None
    
    model_config = ConfigDict(extra="forbid")


class ContactUpdate(BaseModel):
    name: Optional[str] = None
    email: Union[str, None] = Field(default=None, description="Email do contato (aceita qualquer string, sem validação de formato)")
    phone: Optional[str] = None
    company: Optional[str] = None
    
    model_config = ConfigDict(extra="forbid")


class ContactTagCreate(BaseModel):
    tag: str = Field(..., min_length=1, max_length=64)


class ContactNoteCreate(BaseModel):
    content: str = Field(..., min_length=1)


class ContactReminderCreate(BaseModel):
    message: str = Field(..., min_length=1)
    due_date: datetime


class ContactTagRead(BaseModel):
    id: int
    tag: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class ContactNoteRead(BaseModel):
    id: int
    content: str
    created_at: datetime
    user_id: int
    model_config = ConfigDict(from_attributes=True)


class ContactReminderRead(BaseModel):
    id: int
    message: str
    due_date: datetime
    completed: bool
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class ContactRead(BaseModel):
    id: int
    thread_id: int
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    company: Optional[str] = None
    total_orders: int
    total_spent: int  # em centavos
    average_ticket: Optional[int] = None  # em centavos
    most_bought_products: Optional[Dict[str, Any]] = None
    last_interaction_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    tags: list[ContactTagRead] = []
    notes: list[ContactNoteRead] = []
    reminders: list[ContactReminderRead] = []
    model_config = ConfigDict(from_attributes=True)
