#!/usr/bin/env python3
"""
Seed de dados fictícios para demonstração da plataforma SWAY.
Limpa dados existentes (exceto platform_admin) e cria tenants, usuários, agents,
conversas, mensagens, tasks, convites e audit log.

Uso: python api/scripts/seed_demo_data.py
(Execute a partir da raiz do projeto ou com PYTHONPATH=api)
"""
import os
import sys
import secrets
from datetime import datetime, timezone, timedelta

# Garantir que o app está no path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import SessionLocal
from app.models import (
    Base,
    Tenant,
    User,
    Agent,
    Thread,
    Message,
    Task,
    TenantUserInvite,
    AuditLog,
    TenantFeature,
    TenantPlan,
    TenantBilling,
    TenantSettings,
    Plan,
    Contact,
    ContactTag,
    ContactNote,
    ContactReminder,
    InternalNotification,
)
from app.auth import hash_password

# Plan keys: usar "starter" como basic
PLAN_STARTER = "starter"
PLAN_PRO = "pro"

TENANTS_SPEC = [
    {"name": "Aurora Moda", "slug": "aurora-moda", "plan": PLAN_PRO, "primary_color": "#7c3aed"},
    {"name": "Clínica Vida+", "slug": "clinica-vida", "plan": PLAN_STARTER, "primary_color": "#10b981"},
    {"name": "AutoPrime Veículos", "slug": "autoprime", "plan": PLAN_PRO, "primary_color": "#2563eb"},
    {"name": "Demo", "slug": "demo", "plan": PLAN_STARTER, "primary_color": "#64748b"},
]

USERS_SPEC = [
    # Aurora Moda
    {"email": "admin@auroramoda.com", "password": "Demo123", "role": "tenant_admin", "tenant_slug": "aurora-moda"},
    {"email": "vendas@auroramoda.com", "password": "Demo123", "role": "member", "tenant_slug": "aurora-moda"},
    # Clínica Vida+
    {"email": "admin@clinicavida.com", "password": "Demo123", "role": "tenant_admin", "tenant_slug": "clinica-vida"},
    {"email": "recepcao@clinicavida.com", "password": "Demo123", "role": "member", "tenant_slug": "clinica-vida"},
    # AutoPrime
    {"email": "admin@autoprime.com", "password": "Demo123", "role": "tenant_admin", "tenant_slug": "autoprime"},
    {"email": "vendas@autoprime.com", "password": "Demo123", "role": "member", "tenant_slug": "autoprime"},
    # Demo
    {"email": "admin@demo.com", "password": "Demo123", "role": "tenant_admin", "tenant_slug": "demo"},
]

AGENTS_SPEC = [
    {"tenant_slug": "aurora-moda", "name": "Assistente Aurora", "phone": "5511991111111"},
    {"tenant_slug": "aurora-moda", "name": "Suporte Aurora", "phone": "5511991111112"},
    {"tenant_slug": "clinica-vida", "name": "Assistente Clínica Vida+", "phone": "5511992222222"},
    {"tenant_slug": "autoprime", "name": "Consultor AutoPrime", "phone": "5511993333333"},
    {"tenant_slug": "autoprime", "name": "Atendimento AutoPrime", "phone": "5511993333334"},
]

INVITES_SPEC = [
    {"tenant_slug": "aurora-moda", "email": "marketing@auroramoda.com", "role": "member"},
    {"tenant_slug": "clinica-vida", "email": "financeiro@clinicavida.com", "role": "member"},
    {"tenant_slug": "autoprime", "email": "gerente@autoprime.com", "role": "tenant_admin"},
]


def _ensure_plans(db):
    for key, name in [("starter", "Starter"), ("pro", "Pro"), ("enterprise", "Enterprise")]:
        if not db.query(Plan).filter(Plan.key == key).first():
            db.add(Plan(key=key, name=name, status="active"))
    db.commit()


def _clear_demo_data(db):
    """Remove dados de demonstração, mantendo apenas platform_admin."""
    # Desvincula platform_admin de tenant antes de apagar tenants
    for u in db.query(User).filter(User.role == "platform_admin").all():
        u.tenant_id = None
    db.commit()
    # Ordem por dependência
    db.query(Message).delete()
    db.query(ContactTag).delete()
    db.query(ContactNote).delete()
    db.query(ContactReminder).delete()
    db.query(Contact).delete()
    db.query(Task).delete()
    db.query(AuditLog).delete()
    db.query(InternalNotification).delete()
    db.query(TenantUserInvite).delete()
    db.query(Agent).delete()
    db.query(Thread).delete()
    db.query(TenantFeature).delete()
    db.query(TenantPlan).delete()
    db.query(TenantBilling).delete()
    db.query(TenantSettings).delete()
    db.query(Tenant).delete()
    # Usuários que não são platform_admin
    for u in db.query(User).filter(User.role != "platform_admin").all():
        db.delete(u)
    db.commit()


def _create_tenants_and_settings(db):
    plans = {p.key: p for p in db.query(Plan).all()}
    tenants = {}
    for spec in TENANTS_SPEC:
        plan = plans.get(spec["plan"]) or plans.get("starter")
        t = Tenant(slug=spec["slug"], name=spec["name"], status="active")
        db.add(t)
        db.flush()
        tenants[spec["slug"]] = t
        db.add(TenantPlan(tenant_id=t.id, plan_id=plan.id, status="active"))
        for fk in ["chat", "crm", "stats", "tasks", "takeover"]:
            db.add(TenantFeature(tenant_id=t.id, feature_key=fk, enabled=True))
        db.add(TenantSettings(tenant_id=t.id, primary_color=spec["primary_color"], brand_name=spec["name"]))
        db.add(TenantBilling(tenant_id=t.id, billing_status="active"))
    db.commit()
    for t in tenants.values():
        db.refresh(t)
    return tenants


def _create_users(db, tenants):
    users_by_tenant = {slug: [] for slug in tenants}
    for spec in USERS_SPEC:
        t = tenants.get(spec["tenant_slug"])
        if not t:
            continue
        u = User(
            email=spec["email"],
            password_hash=hash_password(spec["password"]),
            tenant_id=t.id,
            role=spec["role"],
            is_active=True,
        )
        db.add(u)
        db.flush()
        users_by_tenant[spec["tenant_slug"]].append(u)
    db.commit()
    for slug in users_by_tenant:
        for u in users_by_tenant[slug]:
            db.refresh(u)
    return users_by_tenant


def _create_agents(db, tenants):
    agents_by_tenant = {slug: [] for slug in tenants}
    for spec in AGENTS_SPEC:
        t = tenants.get(spec["tenant_slug"])
        if not t:
            continue
        a = Agent(
            tenant_id=t.id,
            name=spec["name"],
            slug=spec["name"].lower().replace(" ", "-")[:64],
            whatsapp_provider="zapi",
            whatsapp_phone_e164=spec["phone"],
            is_active=True,
        )
        db.add(a)
        db.flush()
        agents_by_tenant[spec["tenant_slug"]].append(a)
    db.commit()
    for slug in agents_by_tenant:
        for a in agents_by_tenant[slug]:
            db.refresh(a)
    return agents_by_tenant


def _create_threads_and_messages(db, tenants, users_by_tenant, agents_by_tenant):
    now = datetime.now(timezone.utc)
    convos = [
        # Aurora
        ("aurora-moda", "Camila", "5511998880001", [
            ("user", "Oi, vocês têm vestidos para festa?"),
            ("assistant", "Temos sim! Qual estilo você procura?"),
            ("user", "Algo elegante para casamento."),
            ("assistant", "Perfeito! Temos vários modelos novos."),
        ]),
        ("aurora-moda", "Ricardo", "5511998880002", [
            ("user", "Bom dia, qual o prazo de entrega?"),
            ("assistant", "Bom dia! Para sua região são em média 5 dias úteis."),
        ]),
        ("aurora-moda", "Fernanda", "5511998880003", [
            ("user", "Ainda tem aquele vestido rosa?"),
            ("assistant", "Vou verificar com a equipe e já te retorno!"),
        ]),
        ("aurora-moda", "Lucas", "5511998880004", [
            ("user", "Quero trocar um pedido."),
            ("assistant", "Claro! Passe o número do pedido que te ajudo."),
        ]),
        ("aurora-moda", "Juliana", "5511998880005", [
            ("user", "Qual forma de pagamento?"),
            ("assistant", "Aceitamos PIX, cartão e boleto."),
        ]),
        # Clínica
        ("clinica-vida", "Maria", "5511987770001", [
            ("user", "Quero agendar consulta"),
            ("assistant", "Claro! Qual especialidade?"),
            ("user", "Dermatologia"),
        ]),
        ("clinica-vida", "João", "5511987770002", [
            ("user", "Horário de funcionamento?"),
            ("assistant", "Segunda a sexta, 8h às 18h. Sábado 8h às 12h."),
        ]),
        ("clinica-vida", "Ana", "5511987770003", [
            ("user", "Tem vaga para hoje?"),
            ("assistant", "Deixe-me verificar a agenda. Um momento."),
        ]),
        ("clinica-vida", "Pedro", "5511987770004", [
            ("user", "Preciso remarcar."),
            ("assistant", "Sem problemas! Qual era a data do seu agendamento?"),
        ]),
        ("clinica-vida", "Carla", "5511987770005", [
            ("user", "Exames de sangue?"),
            ("assistant", "Sim, realizamos. Prefere manhã ou tarde?"),
        ]),
        # AutoPrime
        ("autoprime", "Roberto", "5511976660001", [
            ("user", "Esse carro ainda está disponível?"),
            ("assistant", "Está sim! Posso te passar mais detalhes."),
        ]),
        ("autoprime", "Patricia", "5511976660002", [
            ("user", "Qual a condição de financiamento?"),
            ("assistant", "Temos várias opções. Qual o valor de entrada que você tem em mente?"),
        ]),
        ("autoprime", "Marcos", "5511976660003", [
            ("user", "Agendar test drive"),
            ("assistant", "Perfeito! Qual dia e horário você prefere?"),
        ]),
        ("autoprime", "Luciana", "5511976660004", [
            ("user", "Tem desconto à vista?"),
            ("assistant", "Sim, para pagamento à vista temos condições especiais."),
        ]),
        ("autoprime", "Felipe", "5511976660005", [
            ("user", "Quero proposta do modelo X"),
            ("assistant", "Vou preparar a proposta e te envio em instantes."),
        ]),
    ]
    thread_count = 0
    msg_count = 0
    for tenant_slug, contact_name, phone, messages in convos:
        t = tenants.get(tenant_slug)
        agents = agents_by_tenant.get(tenant_slug, [])
        users = users_by_tenant.get(tenant_slug, [])
        if not t or not agents or not users:
            continue
        user = users[0]
        agent = agents[0]
        thread = Thread(
            title=contact_name,
            user_id=user.id,
            tenant_id=t.id,
            agent_id=agent.id,
            human_takeover=False,
            external_user_phone=f"+{phone}",
            origin="whatsapp",
            meta={"name": contact_name},
        )
        db.add(thread)
        db.flush()
        thread_count += 1
        for i, (role, content) in enumerate(messages):
            m = Message(
                thread_id=thread.id,
                role="user" if role == "user" else "assistant",
                content=content,
                is_human=(role == "assistant"),
            )
            db.add(m)
            msg_count += 1
    db.commit()
    return thread_count, msg_count


def _create_tasks(db, users_by_tenant, tenants):
    tasks_spec = [
        ("aurora-moda", "Responder cliente Camila", "open"),
        ("aurora-moda", "Enviar catálogo novo", "open"),
        ("clinica-vida", "Confirmar consulta dermatologia", "open"),
        ("clinica-vida", "Ligar para paciente Ana", "done"),
        ("autoprime", "Enviar proposta financiamento", "open"),
        ("autoprime", "Agendar test drive Marcos", "open"),
    ]
    count = 0
    for tenant_slug, title, status in tasks_spec:
        users = users_by_tenant.get(tenant_slug, [])
        t = tenants.get(tenant_slug)
        if not users or not t:
            continue
        db.add(Task(tenant_id=t.id, user_id=users[0].id, title=title, status=status))
        count += 1
    db.commit()
    return count


def _create_invites(db, tenants, users_by_tenant):
    count = 0
    for spec in INVITES_SPEC:
        t = tenants.get(spec["tenant_slug"])
        users = users_by_tenant.get(spec["tenant_slug"], [])
        if not t or not users:
            continue
        creator = next((u for u in users if u.role == "tenant_admin"), users[0])
        exp = datetime.now(timezone.utc) + timedelta(days=7)
        inv = TenantUserInvite(
            tenant_id=t.id,
            email=spec["email"],
            role=spec["role"],
            token=secrets.token_urlsafe(32),
            created_by_user_id=creator.id,
            expires_at=exp,
        )
        db.add(inv)
        count += 1
    db.commit()
    return count


def _create_audit_logs(db, tenants, users_by_tenant):
    actions = [
        ("tenant_created", "tenant", None),
        ("agent_created", "agent", None),
        ("invite_sent", "invite", None),
        ("task_created", "task", None),
        ("settings_updated", "tenant", None),
    ]
    count = 0
    for slug, tenant in tenants.items():
        users = users_by_tenant.get(slug, [])
        admin = next((u for u in users if u.role == "tenant_admin"), None)
        uid = admin.id if admin else None
        for action, entity, eid in actions:
            db.add(AuditLog(
                tenant_id=tenant.id,
                user_id=uid,
                action=action,
                resource_type=entity,
                resource_id=str(eid) if eid else None,
                message=f"Demo: {action}",
            ))
            count += 1
    db.commit()
    return count


def main():
    db = SessionLocal()
    try:
        _ensure_plans(db)
        _clear_demo_data(db)
        tenants = _create_tenants_and_settings(db)
        users_by_tenant = _create_users(db, tenants)
        agents_by_tenant = _create_agents(db, tenants)
        thread_count, msg_count = _create_threads_and_messages(db, tenants, users_by_tenant, agents_by_tenant)
        task_count = _create_tasks(db, users_by_tenant, tenants)
        invite_count = _create_invites(db, tenants, users_by_tenant)
        audit_count = _create_audit_logs(db, tenants, users_by_tenant)

        user_count = sum(len(u) for u in users_by_tenant.values())
        agent_count = sum(len(a) for a in agents_by_tenant.values())

        print("Demo data created successfully")
        print("")
        print(f"Tenants: {len(tenants)}")
        print(f"Users: {user_count}")
        print(f"Agents: {agent_count}")
        print(f"Conversations: {thread_count}")
        print(f"Messages: {msg_count}")
        print(f"Tasks: {task_count}")
        print(f"Invites: {invite_count}")
        print(f"Audit logs: {audit_count}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
