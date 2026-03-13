# app/models.py
from __future__ import annotations

from sqlalchemy import (
    Column, Integer, String, Boolean, DateTime, ForeignKey, Text, func, UniqueConstraint
)
from sqlalchemy.orm import declarative_base, relationship
from sqlalchemy.types import JSON

Base = declarative_base()


# ================== Multi-tenant (base SWAY) ==================
class Tenant(Base):
    __tablename__ = "tenants"

    id = Column(Integer, primary_key=True)
    slug = Column(String(64), unique=True, nullable=False, index=True)
    name = Column(String(255), nullable=False)
    status = Column(String(32), default="active", nullable=False)
    settings = Column(JSON, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    users = relationship("User", back_populates="tenant")
    agents = relationship("Agent", back_populates="tenant", cascade="all, delete-orphan")
    threads = relationship("Thread", back_populates="tenant")
    features = relationship("TenantFeature", back_populates="tenant", cascade="all, delete-orphan")
    tenant_plans = relationship("TenantPlan", back_populates="tenant", cascade="all, delete-orphan")
    limit_overrides = relationship("TenantLimitOverride", back_populates="tenant", cascade="all, delete-orphan")
    billing = relationship("TenantBilling", back_populates="tenant", uselist=False, cascade="all, delete-orphan")
    settings = relationship("TenantSettings", back_populates="tenant", uselist=False, cascade="all, delete-orphan")


class TenantFeature(Base):
    """Feature flag por tenant. Controla se módulos (chat, crm, stats, etc.) estão habilitados."""
    __tablename__ = "tenant_features"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    feature_key = Column(String(64), nullable=False, index=True)
    enabled = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("tenant_id", "feature_key", name="uq_tenant_feature"),)

    tenant = relationship("Tenant", back_populates="features")


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=True, index=True)
    role = Column(String(32), nullable=True, index=True)  # platform_admin | tenant_admin | member (Fase 10)
    is_active = Column(Boolean, default=True, nullable=False)  # Fase 12: desativação reversível
    session_invalid_before = Column(DateTime, nullable=True)  # Fase 14: tokens emitidos antes são rejeitados
    created_at = Column(DateTime, server_default=func.now())

    tenant = relationship("Tenant", back_populates="users")
    threads = relationship("Thread", back_populates="user", cascade="all, delete-orphan")
    tasks = relationship("Task", back_populates="user", cascade="all, delete-orphan")


class TenantUserInvite(Base):
    """Convite de usuário por e-mail (Fase 13). Usuário só é criado ao aceitar."""
    __tablename__ = "tenant_user_invites"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    email = Column(String(255), nullable=False, index=True)
    role = Column(String(32), nullable=False)
    token = Column(String(64), unique=True, nullable=False, index=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    created_at = Column(DateTime, server_default=func.now())
    expires_at = Column(DateTime, nullable=False)
    accepted_at = Column(DateTime, nullable=True)
    cancelled_at = Column(DateTime, nullable=True)  # Fase 15: cancelamento de convite

    tenant = relationship("Tenant", backref="user_invites")
    created_by = relationship("User", backref="invites_created", foreign_keys=[created_by_user_id])


class Thread(Base):
    __tablename__ = "threads"

    id = Column(Integer, primary_key=True)
    external_thread_id = Column(String(255), nullable=True)
    title = Column(String(255), nullable=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    created_at = Column(DateTime, server_default=func.now())

    human_takeover = Column(Boolean, default=False, nullable=False)
    external_user_phone = Column(String(64), nullable=True)

    # Human takeover + auto-resume (Z-API)
    human_takeover_until = Column(DateTime, nullable=True)
    last_human_message_at = Column(DateTime, nullable=True)
    last_user_message_at = Column(DateTime, nullable=True)

    origin = Column(String(64), nullable=True)
    lead_level = Column(String(32), nullable=True)
    lead_score = Column(Integer, nullable=True)

    # ⚠️ Coluna real no banco: "meta"
    meta = Column(JSON, name="meta", nullable=True)

    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True, index=True)

    user = relationship("User", back_populates="threads")
    tenant = relationship("Tenant", back_populates="threads")
    agent = relationship("Agent", back_populates="threads")
    messages = relationship("Message", back_populates="thread", cascade="all, delete-orphan")


class Agent(Base):
    __tablename__ = "agents"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    slug = Column(String(64), nullable=True, index=True)
    whatsapp_provider = Column(String(32), nullable=True)
    whatsapp_phone_e164 = Column(String(32), nullable=True, index=True)
    zapi_instance_id = Column(String(128), nullable=True, index=True)
    owner_user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    prompt_source = Column(String(32), default="file", nullable=True)
    prompt_text = Column(Text, nullable=True)
    welcome_message = Column(Text, nullable=True)
    settings = Column(JSON, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)  # desativação lógica; webhooks ignoram inativos
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    tenant = relationship("Tenant", back_populates="agents")
    owner = relationship("User", backref="owned_agents")
    threads = relationship("Thread", back_populates="agent")


# ================== Planos e limites (Fase 5) ==================
class Plan(Base):
    """Plano de assinatura (starter, pro, enterprise)."""
    __tablename__ = "plans"

    id = Column(Integer, primary_key=True)
    key = Column(String(64), unique=True, nullable=False, index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    status = Column(String(32), default="active", nullable=False)
    stripe_product_id = Column(String(255), nullable=True, index=True)
    stripe_price_id = Column(String(255), nullable=True, index=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    plan_features = relationship("PlanFeature", back_populates="plan", cascade="all, delete-orphan")
    plan_limits = relationship("PlanLimit", back_populates="plan", cascade="all, delete-orphan")


class PlanFeature(Base):
    """Feature habilitada/desabilitada por plano."""
    __tablename__ = "plan_features"

    id = Column(Integer, primary_key=True)
    plan_id = Column(Integer, ForeignKey("plans.id"), nullable=False, index=True)
    feature_key = Column(String(64), nullable=False, index=True)
    enabled = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("plan_id", "feature_key", name="uq_plan_feature"),)
    plan = relationship("Plan", back_populates="plan_features")


class PlanLimit(Base):
    """Limite numérico por plano (max_agents, max_contacts, etc.)."""
    __tablename__ = "plan_limits"

    id = Column(Integer, primary_key=True)
    plan_id = Column(Integer, ForeignKey("plans.id"), nullable=False, index=True)
    limit_key = Column(String(64), nullable=False, index=True)
    limit_value = Column(Integer, nullable=False)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("plan_id", "limit_key", name="uq_plan_limit"),)
    plan = relationship("Plan", back_populates="plan_limits")


class TenantPlan(Base):
    """Associação tenant -> plano ativo. Um registro ativo por tenant (atualizado ao trocar plano)."""
    __tablename__ = "tenant_plans"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, unique=True, index=True)
    plan_id = Column(Integer, ForeignKey("plans.id"), nullable=False, index=True)
    status = Column(String(32), default="active", nullable=False)
    started_at = Column(DateTime, server_default=func.now())
    ends_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    tenant = relationship("Tenant", back_populates="tenant_plans")
    plan = relationship("Plan", backref="tenant_plans")


class TenantLimitOverride(Base):
    """Override manual de limite por tenant (prioridade sobre o plano)."""
    __tablename__ = "tenant_limit_overrides"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    limit_key = Column(String(64), nullable=False, index=True)
    limit_value = Column(Integer, nullable=False)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("tenant_id", "limit_key", name="uq_tenant_limit_override"),)
    tenant = relationship("Tenant", back_populates="limit_overrides")


class TenantBilling(Base):
    """Billing Stripe por tenant (Fase 6 + Fase 8: grace, override). Um registro por tenant."""
    __tablename__ = "tenant_billing"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, unique=True, index=True)
    stripe_customer_id = Column(String(255), nullable=True, index=True)
    stripe_subscription_id = Column(String(255), nullable=True, index=True)
    stripe_price_id = Column(String(255), nullable=True, index=True)
    billing_status = Column(String(32), default="inactive", nullable=False)
    current_period_start = Column(DateTime, nullable=True)
    current_period_end = Column(DateTime, nullable=True)
    cancel_at_period_end = Column(Boolean, default=False, nullable=False)
    grace_until = Column(DateTime, nullable=True)
    billing_override_status = Column(String(32), nullable=True)
    billing_override_reason = Column(String(512), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    tenant = relationship("Tenant", back_populates="billing")


class TenantSettings(Base):
    """Configuração self-service do tenant (Fase 17). Um registro por tenant."""
    __tablename__ = "tenant_settings"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, unique=True, index=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    # Branding
    brand_name = Column(String(255), nullable=True)
    brand_logo_url = Column(String(512), nullable=True)
    primary_color = Column(String(32), nullable=True)
    secondary_color = Column(String(32), nullable=True)

    # SMTP (smtp_password nunca retornado em API)
    smtp_host = Column(String(255), nullable=True)
    smtp_port = Column(Integer, nullable=True)
    smtp_user = Column(String(255), nullable=True)
    smtp_password = Column(String(512), nullable=True)
    smtp_from = Column(String(255), nullable=True)
    smtp_enabled = Column(Boolean, default=False, nullable=False)

    # Operacional
    timezone = Column(String(64), nullable=True)
    language = Column(String(16), nullable=True)
    notifications_enabled = Column(Boolean, default=True, nullable=False)

    # Agente
    default_agent_prompt = Column(Text, nullable=True)
    agent_response_style = Column(String(64), nullable=True)
    agent_temperature = Column(Integer, nullable=True)  # 0-100 ou null

    tenant = relationship("Tenant", back_populates="settings", uselist=False)


class AuditLog(Base):
    """Log de auditoria para eventos administrativos e operacionais (Fase 9)."""
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    action = Column(String(64), nullable=False, index=True)
    resource_type = Column(String(64), nullable=False, index=True)
    resource_id = Column(String(128), nullable=True)
    message = Column(Text, nullable=True)
    payload = Column(JSON, nullable=True)
    created_at = Column(DateTime, server_default=func.now(), index=True)

    tenant = relationship("Tenant", backref="audit_logs")
    user = relationship("User", backref="audit_logs")


class InternalNotification(Base):
    """Notificações internas por tenant (Fase 9)."""
    __tablename__ = "internal_notifications"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=True, index=True)
    level = Column(String(16), nullable=False, index=True)  # info, warning, critical
    title = Column(String(255), nullable=False)
    message = Column(Text, nullable=False)
    read = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, server_default=func.now(), index=True)

    tenant = relationship("Tenant", backref="internal_notifications")


class Message(Base):
    __tablename__ = "messages"

    id = Column(Integer, primary_key=True)
    thread_id = Column(Integer, ForeignKey("threads.id"), nullable=False, index=True)
    role = Column(String(16), nullable=False)  # "user" | "assistant" | "system"
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, server_default=func.now())
    is_human = Column(Boolean, default=False, nullable=False)  # Para mensagens enviadas por humanos
    external_id = Column(String(255), nullable=True)  # ID Z-API para dedup (messageId/zaapId)

    # Campos de mídia (opcionais)
    media_url = Column(Text, nullable=True)  # URL da mídia original
    media_type = Column(String(32), nullable=True)  # "audio", "image", "document"
    media_filename = Column(String(255), nullable=True)  # Nome do arquivo
    media_mime_type = Column(String(128), nullable=True)  # Tipo MIME

    thread = relationship("Thread", back_populates="messages")


# ================== CRM Models ==================
class Contact(Base):
    """Contato/CRM vinculado a uma thread"""
    __tablename__ = "contacts"

    id = Column(Integer, primary_key=True)
    thread_id = Column(Integer, ForeignKey("threads.id"), nullable=False, unique=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=True, index=True)

    # Dados básicos
    name = Column(String(255), nullable=True)
    email = Column(String(255), nullable=True, index=True)
    phone = Column(String(64), nullable=True, index=True)
    company = Column(String(255), nullable=True)
    
    # Métricas calculadas (cache)
    total_orders = Column(Integer, default=0, nullable=False)
    total_spent = Column(Integer, default=0, nullable=False)  # em centavos
    average_ticket = Column(Integer, nullable=True)  # em centavos
    most_bought_products = Column(JSON, nullable=True)  # [{"product": "Cartão", "count": 5}]
    
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    last_interaction_at = Column(DateTime, nullable=True)

    thread = relationship("Thread", backref="contact")
    tags = relationship("ContactTag", back_populates="contact", cascade="all, delete-orphan")
    notes = relationship("ContactNote", back_populates="contact", cascade="all, delete-orphan", order_by="ContactNote.created_at.desc()")
    reminders = relationship("ContactReminder", back_populates="contact", cascade="all, delete-orphan")


class ContactTag(Base):
    """Tags personalizadas para contatos"""
    __tablename__ = "contact_tags"

    id = Column(Integer, primary_key=True)
    contact_id = Column(Integer, ForeignKey("contacts.id"), nullable=False, index=True)
    tag = Column(String(64), nullable=False, index=True)
    created_at = Column(DateTime, server_default=func.now())

    contact = relationship("Contact", back_populates="tags")


class ContactNote(Base):
    """Notas internas sobre contatos"""
    __tablename__ = "contact_notes"

    id = Column(Integer, primary_key=True)
    contact_id = Column(Integer, ForeignKey("contacts.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    contact = relationship("Contact", back_populates="notes")


class ContactReminder(Base):
    """Lembretes de follow-up"""
    __tablename__ = "contact_reminders"

    id = Column(Integer, primary_key=True)
    contact_id = Column(Integer, ForeignKey("contacts.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    message = Column(Text, nullable=False)
    due_date = Column(DateTime, nullable=False, index=True)
    completed = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    contact = relationship("Contact", back_populates="reminders")


# ================== Tasks (persisted, multi-tenant) ==================
class Task(Base):
    """Tarefa por usuário e tenant. Persistida no banco (substitui armazenamento em memória)."""
    __tablename__ = "tasks"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)

    title = Column(String(512), nullable=False)
    description = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)

    status = Column(String(32), default="open", nullable=False)  # open | done
    priority = Column(String(32), nullable=True)  # low | medium | high ou null

    due_date = Column(DateTime, nullable=True)

    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    user = relationship("User", back_populates="tasks")
    tenant = relationship("Tenant", backref="tasks")
