import React, { useEffect, useState } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import { useAuth, useIsPlatformAdmin } from "../auth";
import {
  getTenant,
  updateTenantFeatures,
  getTenantPlan,
  getTenantBillingState,
  getPlans,
  updateTenantPlan,
  updateTenantBillingOverride,
  getTenantUsers,
  createTenantUser,
  createTenantInvite,
  getTenantInvites,
  cancelTenantInvite,
  resendTenantInvite,
  deactivateTenantUser,
  reactivateTenantUser,
  updateTenantUserRole,
  getTenantAgents,
  getTenantSetupStatus,
  getTenantGoLiveCheck,
  createTenantAgent,
  updateTenantAgent,
  deactivateTenantAgent,
  reactivateTenantAgent,
  ApiError,
  type TenantAdminOut,
  type TenantPlanResponse,
  type TenantBillingStateResponse,
  type PlanListItem,
  type TenantUserOut,
  type InviteListItem,
  type AgentOut,
  type AgentCreateBody,
  type TenantSetupStatus,
  type TenantGoLiveCheck,
} from "../lib/api";
import { HelpTooltip } from "../components/HelpTooltip";

const FEATURE_ORDER: Array<{ key: string; label: string }> = [
  { key: "chat", label: "Chat" },
  { key: "crm", label: "CRM" },
  { key: "catalog", label: "Catálogo" },
  { key: "takeover", label: "Takeover" },
  { key: "stats", label: "Estatísticas" },
  { key: "tasks", label: "Tarefas" },
  { key: "kanban", label: "Kanban" },
];

const LIMIT_LABELS: Record<string, string> = {
  max_agents: "Agentes",
  max_internal_users: "Usuários internos",
  max_threads_month: "Threads / mês",
  max_messages_month: "Mensagens / mês",
  max_contacts: "Contatos",
};

export default function AdminTenantDetailPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const isPlatformAdmin = useIsPlatformAdmin();
  const [tenant, setTenant] = useState<TenantAdminOut | null>(null);
  const [features, setFeatures] = useState<Record<string, boolean>>({});
  const [planData, setPlanData] = useState<TenantPlanResponse | null>(null);
  const [billingStateData, setBillingStateData] = useState<TenantBillingStateResponse | null>(null);
  const [plansList, setPlansList] = useState<PlanListItem[]>([]);
  const [selectedPlanKey, setSelectedPlanKey] = useState<string>("");
  const [overrideStatus, setOverrideStatus] = useState<string>("");
  const [overrideReason, setOverrideReason] = useState<string>("");
  const [savingOverride, setSavingOverride] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [savingPlan, setSavingPlan] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);
  const [successPlan, setSuccessPlan] = useState(false);
  const [successOverride, setSuccessOverride] = useState(false);
  const [tenantUsers, setTenantUsers] = useState<TenantUserOut[]>([]);
  const [savingRole, setSavingRole] = useState<number | null>(null);
  const [newUserEmail, setNewUserEmail] = useState("");
  const [newUserPassword, setNewUserPassword] = useState("");
  const [newUserRole, setNewUserRole] = useState<"member" | "tenant_admin">("member");
  const [creatingUser, setCreatingUser] = useState(false);
  const [createUserSuccess, setCreateUserSuccess] = useState(false);
  const [togglingUserId, setTogglingUserId] = useState<number | null>(null);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<"member" | "tenant_admin">("member");
  const [sendingInvite, setSendingInvite] = useState(false);
  const [inviteSuccess, setInviteSuccess] = useState(false);
  const [tenantInvites, setTenantInvites] = useState<InviteListItem[]>([]);
  const [inviteActionId, setInviteActionId] = useState<number | null>(null);
  const [tenantAgents, setTenantAgents] = useState<AgentOut[]>([]);
  const [agentsLoading, setAgentsLoading] = useState(false);
  const [showAgentModal, setShowAgentModal] = useState<"create" | "edit" | null>(null);
  const [editingAgent, setEditingAgent] = useState<AgentOut | null>(null);
  const [agentName, setAgentName] = useState("");
  const [agentSlug, setAgentSlug] = useState("");
  const [agentProvider, setAgentProvider] = useState("");
  const [agentPhone, setAgentPhone] = useState("");
  const [agentZapiId, setAgentZapiId] = useState("");
  const [agentPrompt, setAgentPrompt] = useState("");
  const [agentWelcome, setAgentWelcome] = useState("");
  const [agentOwnerId, setAgentOwnerId] = useState<number | "">("");
  const [savingAgent, setSavingAgent] = useState(false);
  const [agentActionId, setAgentActionId] = useState<number | null>(null);
  const [setupStatus, setSetupStatus] = useState<TenantSetupStatus | null>(null);
  const [goLiveCheck, setGoLiveCheck] = useState<TenantGoLiveCheck | null>(null);
  const [operationFeedback, setOperationFeedback] = useState<{ type: "success" | "error"; message: string } | null>(null);
  const { user: currentUser } = useAuth();

  const clearOperationFeedback = () => setOperationFeedback(null);
  useEffect(() => {
    if (!operationFeedback) return;
    const t = setTimeout(clearOperationFeedback, 4000);
    return () => clearTimeout(t);
  }, [operationFeedback]);

  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    setError(null);
    Promise.all([
      getTenant(id),
      getTenantPlan(id),
      getTenantBillingState(id).catch(() => null),
      getPlans(),
      getTenantSetupStatus(id).catch(() => null),
      getTenantGoLiveCheck(id).catch(() => null),
    ])
      .then(([tenantRes, planRes, billingStateRes, plans, setupRes, goLiveRes]) => {
        if (!cancelled) {
          setTenant(tenantRes);
          setFeatures(tenantRes.features || {});
          setPlanData(planRes);
          setBillingStateData(billingStateRes ?? null);
          setPlansList(plans);
          setSelectedPlanKey(planRes.plan?.key ?? plans[0]?.key ?? "");
          const ov = billingStateRes?.billing_state?.override_status ?? "";
          setOverrideStatus(ov === "force_active" || ov === "force_blocked" ? ov : "");
          setOverrideReason(billingStateRes?.billing_state?.override_reason ?? "");
          setSetupStatus(setupRes ?? null);
          setGoLiveCheck(goLiveRes ?? null);
        }
      })
      .catch((e: Error) => {
        if (!cancelled) setError(e?.message || "Erro ao carregar tenant");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [id]);

  useEffect(() => {
    if (!id) return;
    getTenantUsers(id)
      .then(setTenantUsers)
      .catch(() => setTenantUsers([]));
  }, [id]);

  useEffect(() => {
    if (!id) return;
    getTenantInvites(id)
      .then(setTenantInvites)
      .catch(() => setTenantInvites([]));
  }, [id]);

  useEffect(() => {
    if (!id) return;
    setAgentsLoading(true);
    getTenantAgents(id)
      .then(setTenantAgents)
      .catch(() => setTenantAgents([]))
      .finally(() => setAgentsLoading(false));
  }, [id]);

  const refetchAgents = () => {
    if (id) getTenantAgents(id).then(setTenantAgents).catch(() => {});
    if (id) getTenantSetupStatus(id).then(setSetupStatus).catch(() => {});
    if (id) getTenantGoLiveCheck(id).then(setGoLiveCheck).catch(() => {});
  };

  const openCreateAgentModal = () => {
    setError(null);
    setEditingAgent(null);
    setAgentName("");
    setAgentSlug("");
    setAgentProvider("");
    setAgentPhone("");
    setAgentZapiId("");
    setAgentPrompt("");
    setAgentWelcome("");
    setAgentOwnerId("");
    setShowAgentModal("create");
  };

  const openEditAgentModal = (agent: AgentOut) => {
    setError(null);
    setEditingAgent(agent);
    setAgentName(agent.name);
    setAgentSlug(agent.slug ?? "");
    setAgentProvider(agent.whatsapp_provider ?? "");
    setAgentPhone(agent.whatsapp_phone_e164 ?? "");
    setAgentZapiId(agent.zapi_instance_id ?? "");
    setAgentPrompt(agent.prompt_text ?? "");
    setAgentWelcome(agent.welcome_message ?? "");
    setAgentOwnerId(agent.owner_user_id ?? "");
    setShowAgentModal("edit");
  };

  const handleSaveAgent = () => {
    if (!id) return;
    const name = agentName.trim();
    if (!name) {
      setError("Nome do agente é obrigatório.");
      return;
    }
    setSavingAgent(true);
    setError(null);
    if (showAgentModal === "create") {
      const body: AgentCreateBody = {
        name,
        slug: agentSlug.trim() || undefined,
        whatsapp_provider: agentProvider.trim() || undefined,
        whatsapp_phone_e164: agentPhone.trim() || undefined,
        zapi_instance_id: agentZapiId.trim() || undefined,
        prompt_text: agentPrompt.trim() || undefined,
        welcome_message: agentWelcome.trim() || undefined,
        owner_user_id: agentOwnerId === "" ? undefined : Number(agentOwnerId),
      };
      createTenantAgent(id, body)
        .then(() => {
          setShowAgentModal(null);
          refetchAgents();
          setOperationFeedback({ type: "success", message: "Agent criado com sucesso." });
        })
        .catch((e: unknown) => setError(e instanceof ApiError && e.body?.message ? e.body.message : (e as Error)?.message || "Erro ao criar agente"))
        .finally(() => setSavingAgent(false));
    } else if (editingAgent) {
      updateTenantAgent(id, editingAgent.id, {
        name,
        slug: agentSlug.trim() || undefined,
        whatsapp_provider: agentProvider.trim() || undefined,
        whatsapp_phone_e164: agentPhone.trim() || undefined,
        zapi_instance_id: agentZapiId.trim() || undefined,
        prompt_text: agentPrompt.trim() || undefined,
        welcome_message: agentWelcome.trim() || undefined,
        owner_user_id: agentOwnerId === "" ? undefined : Number(agentOwnerId),
      })
        .then((updated) => {
          setTenantAgents((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
          setShowAgentModal(null);
          setOperationFeedback({ type: "success", message: "Agent atualizado." });
        })
        .catch((e: Error) => setError(e?.message || "Erro ao atualizar agente"))
        .finally(() => setSavingAgent(false));
    }
  };

  const handleDeactivateAgent = (agentId: number) => {
    if (!id) return;
    setAgentActionId(agentId);
    deactivateTenantAgent(id, agentId)
      .then((updated) => {
        setTenantAgents((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
        setOperationFeedback({ type: "success", message: "Agent desativado. Não receberá mais webhooks." });
      })
      .catch((e: Error) => setError(e?.message || "Erro ao desativar"))
      .finally(() => setAgentActionId(null));
  };

  const handleReactivateAgent = (agentId: number) => {
    if (!id) return;
    setAgentActionId(agentId);
    reactivateTenantAgent(id, agentId)
      .then((updated) => {
        setTenantAgents((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
        setOperationFeedback({ type: "success", message: "Agent reativado." });
      })
      .catch((e: Error) => setError(e?.message || "Erro ao reativar"))
      .finally(() => setAgentActionId(null));
  };

  const handleRoleChange = (userId: number, newRole: string) => {
    if (!id) return;
    setSavingRole(userId);
    setError(null);
    updateTenantUserRole(id, userId, { role: newRole })
      .then(() => {
        setTenantUsers((prev) => prev.map((u) => (u.id === userId ? { ...u, role: newRole } : u)));
      })
      .catch((e: Error) => setError(e?.message || "Erro ao atualizar role"))
      .finally(() => setSavingRole(null));
  };

  const handleCreateUser = () => {
    if (!id || !newUserEmail.trim() || !newUserPassword) {
      setError("Preencha e-mail e senha.");
      return;
    }
    setCreatingUser(true);
    setError(null);
    setCreateUserSuccess(false);
    createTenantUser(id, { email: newUserEmail.trim(), password: newUserPassword, role: newUserRole })
      .then((user) => {
        setTenantUsers((prev) => [...prev, user]);
        setOperationFeedback({ type: "success", message: "Usuário criado." });
        if (id) {
          getTenantSetupStatus(id).then(setSetupStatus).catch(() => {});
          getTenantGoLiveCheck(id).then(setGoLiveCheck).catch(() => {});
        }
        setNewUserEmail("");
        setNewUserPassword("");
        setCreateUserSuccess(true);
      })
      .catch((e: unknown) => setError(e instanceof ApiError && e.body?.message ? e.body.message : (e as Error)?.message || "Erro ao criar usuário"))
      .finally(() => setCreatingUser(false));
  };

  const handleDeactivate = (userId: number) => {
    if (!id) return;
    setTogglingUserId(userId);
    setError(null);
    deactivateTenantUser(id, userId)
      .then((updated) => setTenantUsers((prev) => prev.map((u) => (u.id === userId ? updated : u))))
      .catch((e: Error) => setError(e?.message || "Erro ao desativar"))
      .finally(() => setTogglingUserId(null));
  };

  const handleReactivate = (userId: number) => {
    if (!id) return;
    setTogglingUserId(userId);
    setError(null);
    reactivateTenantUser(id, userId)
      .then((updated) => setTenantUsers((prev) => prev.map((u) => (u.id === userId ? updated : u))))
      .catch((e: Error) => setError(e?.message || "Erro ao reativar"))
      .finally(() => setTogglingUserId(null));
  };

  const refetchInvites = () => {
    if (id) getTenantInvites(id).then(setTenantInvites).catch(() => {});
  };

  const handleSendInvite = () => {
    if (!id || !inviteEmail.trim()) {
      setError("Informe o e-mail para convidar.");
      return;
    }
    setSendingInvite(true);
    setError(null);
    setInviteSuccess(false);
    createTenantInvite(id, { email: inviteEmail.trim(), role: inviteRole })
      .then(() => {
        setInviteEmail("");
        setInviteSuccess(true);
        refetchInvites();
        setOperationFeedback({ type: "success", message: "Convite enviado. O link foi enviado por e-mail (ou está no log se SMTP não estiver configurado)." });
        if (id) {
          getTenantSetupStatus(id).then(setSetupStatus).catch(() => {});
          getTenantGoLiveCheck(id).then(setGoLiveCheck).catch(() => {});
        }
      })
      .catch((e: unknown) => setError(e instanceof ApiError && e.body?.message ? e.body.message : (e as Error)?.message || "Erro ao enviar convite"))
      .finally(() => setSendingInvite(false));
  };

  const handleCancelInvite = (inviteId: number) => {
    if (!id) return;
    setInviteActionId(inviteId);
    setError(null);
    cancelTenantInvite(id, inviteId)
      .then(() => {
        refetchInvites();
        setOperationFeedback({ type: "success", message: "Convite cancelado." });
        if (id) {
          getTenantSetupStatus(id).then(setSetupStatus).catch(() => {});
          getTenantGoLiveCheck(id).then(setGoLiveCheck).catch(() => {});
        }
      })
      .catch((e: Error) => setError(e?.message || "Erro ao cancelar convite"))
      .finally(() => setInviteActionId(null));
  };

  const handleResendInvite = (inviteId: number) => {
    if (!id) return;
    setInviteActionId(inviteId);
    setError(null);
    resendTenantInvite(id, inviteId)
      .then(() => {
        refetchInvites();
        setOperationFeedback({ type: "success", message: "Convite reenviado. Novo link por e-mail." });
        if (id) {
          getTenantSetupStatus(id).then(setSetupStatus).catch(() => {});
          getTenantGoLiveCheck(id).then(setGoLiveCheck).catch(() => {});
        }
      })
      .catch((e: Error) => setError(e?.message || "Erro ao reenviar convite"))
      .finally(() => setInviteActionId(null));
  };

  const handleToggle = (key: string) => {
    setFeatures((prev) => ({ ...prev, [key]: !prev[key] }));
    setSuccess(false);
  };

  const handleSave = () => {
    if (!id) return;
    setSaving(true);
    setError(null);
    updateTenantFeatures(id, { features })
      .then((res) => {
        setFeatures(res.features);
        setSuccess(true);
      })
      .catch((e: Error) => {
        setError(e?.message || "Erro ao salvar");
      })
      .finally(() => setSaving(false));
  };

  const handleSavePlan = () => {
    if (!id || !selectedPlanKey) return;
    setSavingPlan(true);
    setError(null);
    setSuccessPlan(false);
    updateTenantPlan(id, { plan_key: selectedPlanKey })
      .then((res) => {
        setPlanData((prev) => (prev ? { ...prev, plan: res.plan, limits: res.limits } : prev));
        setSuccessPlan(true);
      })
      .catch((e: Error) => {
        setError(e?.message || "Erro ao salvar plano");
      })
      .finally(() => setSavingPlan(false));
  };

  const handleSaveOverride = () => {
    if (!id) return;
    setSavingOverride(true);
    setError(null);
    setSuccessOverride(false);
    updateTenantBillingOverride(id, {
      override_status: overrideStatus === "force_active" ? "force_active" : overrideStatus === "force_blocked" ? "force_blocked" : null,
      reason: overrideReason || undefined,
    })
      .then((res) => {
        setBillingStateData((prev) => (prev ? { ...prev, billing_state: res.billing_state } : prev));
        setSuccessOverride(true);
      })
      .catch((e: Error) => {
        setError(e?.message || "Erro ao salvar override");
      })
      .finally(() => setSavingOverride(false));
  };

  if (loading) {
    return (
      <div className="internal-page">
        <p style={{ color: "var(--muted)" }}>Carregando...</p>
      </div>
    );
  }

  if (error && !tenant) {
    const is403 = error.includes("403") || error.toLowerCase().includes("forbidden");
    return (
      <div className="internal-page">
        <div
          role="alert"
          style={{
            padding: 16,
            borderRadius: 12,
            background: "var(--danger-soft)",
            color: "var(--danger)",
            border: "1px solid var(--border)",
          }}
        >
          {is403 ? "Acesso negado." : error}
        </div>
        <button
          type="button"
          className="btn soft"
          style={{ marginTop: 16 }}
          onClick={() => navigate("/profile")}
        >
          Voltar
        </button>
      </div>
    );
  }

  if (!tenant) {
    return (
      <div className="internal-page">
        <p style={{ color: "var(--muted)" }}>Tenant não encontrado.</p>
        <div className="internal-page-header">
          <Link to="/profile">← Minha conta</Link>
        </div>
        <Link to="/profile" className="btn soft" style={{ marginTop: 16 }}>
          Minha conta
        </Link>
      </div>
    );
  }

  return (
    <div className="internal-page">
      <div className="internal-page-header">
        <Link to="/profile">← Minha conta</Link>
      </div>
      <h1 className="internal-page-title">{tenant.name}</h1>
      <p className="internal-page-subtitle" style={{ marginBottom: 8 }}>
        Centro de operação do workspace
      </p>

      {/* Visão geral do tenant */}
      <section style={{ marginBottom: 24, padding: "14px 0", borderBottom: "1px solid var(--border)" }}>
        <h2 style={{ margin: "0 0 10px", fontSize: 13, fontWeight: 600, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.05em" }}>Visão geral</h2>
        <p style={{ margin: "0 0 12px", fontSize: 14 }}>
          Slug: <code style={{ background: "var(--panel)", padding: "2px 6px", borderRadius: 4 }}>{tenant.slug}</code>
          {" · "}
          Status: <strong>{tenant.status}</strong>
        </p>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
          <Link to="/settings" className="btn soft" style={{ padding: "6px 12px", fontSize: 13, textDecoration: "none", color: "inherit" }}>Configurações (branding e SMTP)</Link>
          <Link to={`/admin/tenants/${id}/audit`} className="btn soft" style={{ padding: "6px 12px", fontSize: 13, textDecoration: "none", color: "inherit" }}>Auditoria</Link>
        </div>
      </section>

      {error && (
        <div role="alert" style={{ marginBottom: 16, padding: 12, borderRadius: 10, background: "var(--danger-soft)", color: "var(--danger)", border: "1px solid var(--danger)", fontSize: 13 }}>
          {error}
        </div>
      )}
      {operationFeedback && (
        <div
          role="status"
          style={{
            marginBottom: 16,
            padding: 12,
            borderRadius: 10,
            background: operationFeedback.type === "success" ? "var(--primary-soft)" : "var(--danger-soft)",
            color: operationFeedback.type === "success" ? "var(--primary-color)" : "var(--danger)",
            border: `1px solid ${operationFeedback.type === "success" ? "var(--primary-color)" : "var(--danger)"}`,
            fontSize: 13,
          }}
        >
          {operationFeedback.message}
        </div>
      )}

      {/* Prontidão go-live — mostra primeiro para leitura rápida */}
      {goLiveCheck && (
        <section style={{ marginBottom: 24, padding: 14, background: goLiveCheck.ok ? "var(--soft)" : "rgba(200,80,80,0.08)", borderRadius: 10, border: `1px solid ${goLiveCheck.ok ? "var(--border)" : "var(--danger)"}` }}>
          <h2 style={{ margin: "0 0 4px", fontSize: 13, fontWeight: 600, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.05em" }}>
            Prontidão go-live
          </h2>
          <p style={{ margin: "0 0 10px", fontSize: 12, color: "var(--muted)" }}>Este checklist é específico para este workspace.</p>
          <p style={{ margin: "0 0 10px", fontSize: 14, fontWeight: 600, color: goLiveCheck.ok ? "var(--primary-color)" : "var(--danger)" }}>
            {goLiveCheck.ok ? "Workspace pronto para operação" : "Há pendências antes de operar"}
          </p>
          <div style={{ fontSize: 13, marginBottom: 6 }}>
            Plano: {goLiveCheck.has_plan ? "✓" : "○"} · Branding: {goLiveCheck.has_branding ? "✓" : "○"} · Agent ativo: {goLiveCheck.has_active_agent ? "✓" : "○"} · Usuário ativo: {goLiveCheck.has_active_user ? "✓" : "○"} · Billing: {goLiveCheck.billing_blocked ? "Bloqueado" : "OK"}
          </div>
          {goLiveCheck.warnings.length > 0 && (
            <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: "var(--muted)" }}>
              {goLiveCheck.warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          )}
        </section>
      )}

      {/* Primeiros passos — checklist acionável */}
      {setupStatus && (() => {
        const s = setupStatus;
        const pending = !s.branding_configured || !s.has_active_agent || !s.smtp_configured || !s.has_extra_user || !s.invite_sent || !s.has_activity;
        if (!pending) return null;
        return (
          <section style={{ marginBottom: 24, padding: 14, background: "var(--soft)", borderRadius: 10, border: "1px solid var(--border)" }}>
            <h2 style={{ margin: "0 0 4px", fontSize: 13, fontWeight: 600, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.05em" }}>Primeiros passos</h2>
            <p style={{ margin: "0 0 12px", fontSize: 12, color: "var(--muted)" }}>Conclua os itens abaixo. Cada um tem um atalho para o lugar certo.</p>
            <ul style={{ listStyle: "none", padding: 0, margin: 0, fontSize: 13, display: "flex", flexDirection: "column", gap: 8 }}>
              <li style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                {s.branding_configured ? "✓" : "○"} <span style={{ color: s.branding_configured ? "var(--muted)" : "var(--text)" }}>Branding (nome, logo, cores) — define header e título do workspace</span>
                {!s.branding_configured && <Link to="/settings" className="btn soft" style={{ padding: "4px 10px", fontSize: 12, textDecoration: "none", color: "inherit" }}>Ir para Configurações</Link>}
              </li>
              <li style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                {s.has_active_agent ? "✓" : "○"} <span style={{ color: s.has_active_agent ? "var(--muted)" : "var(--text)" }}>Pelo menos um agent ativo (recebe mensagens e novas conversas)</span>
                {!s.has_active_agent && <button type="button" className="btn soft" style={{ padding: "4px 10px", fontSize: 12 }} onClick={() => document.getElementById("section-agents")?.scrollIntoView({ behavior: "smooth" })}>Ir para Agents</button>}
              </li>
              <li style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                {s.smtp_configured ? "✓" : "○"} <span style={{ color: s.smtp_configured ? "var(--muted)" : "var(--text)" }}>SMTP configurado — necessário para enviar convites por e-mail</span>
                {!s.smtp_configured && <Link to="/settings" className="btn soft" style={{ padding: "4px 10px", fontSize: 12, textDecoration: "none", color: "inherit" }}>Ir para Configurações</Link>}
              </li>
              <li style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                {s.invite_sent ? "✓" : "○"} <span style={{ color: s.invite_sent ? "var(--muted)" : "var(--text)" }}>Convite enviado (convidar usuário por e-mail)</span>
                {!s.invite_sent && <button type="button" className="btn soft" style={{ padding: "4px 10px", fontSize: 12 }} onClick={() => document.getElementById("section-invites")?.scrollIntoView({ behavior: "smooth" })}>Ir para Convites</button>}
              </li>
              <li style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                {s.has_activity ? "✓" : "○"} <span style={{ color: s.has_activity ? "var(--muted)" : "var(--text)" }}>Workspace em uso (chat ou contatos já utilizados)</span>
              </li>
            </ul>
          </section>
        );
      })()}

      {/* Plano, billing e limites (apenas platform_admin pode alterar) */}
      {isPlatformAdmin && (
      <section style={{ marginBottom: 28, padding: "16px 0", borderBottom: "1px solid var(--border)" }}>
        <h2 style={{ margin: "0 0 4px", fontSize: 13, fontWeight: 600, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.05em" }}>Plano e billing</h2>
        <p style={{ margin: "0 0 12px", fontSize: 12, color: "var(--muted)" }}>Apenas platform admin pode alterar plano e override.</p>
        <p style={{ margin: "0 0 12px", color: "var(--muted)", fontSize: 13 }}>
          Plano atual: <strong>{planData?.plan?.name ?? "—"}</strong> ({planData?.plan?.key ?? "—"})
        </p>
        {billingStateData?.billing && (
          <p style={{ margin: "0 0 8px", fontSize: 13, color: "var(--muted)" }}>
            Status Stripe: <strong>{billingStateData.billing.billing_status ?? "inactive"}</strong>
            {billingStateData.billing.current_period_end && (
              <span> · Período até: {new Date(billingStateData.billing.current_period_end).toLocaleDateString("pt-BR")}</span>
            )}
            {billingStateData.billing.grace_until && (
              <span> · Graça até: {new Date(billingStateData.billing.grace_until).toLocaleDateString("pt-BR")}</span>
            )}
          </p>
        )}
        {billingStateData?.billing_state?.override_status && (
          <p style={{ margin: "0 0 8px", fontSize: 13, color: "var(--warning, #b45309)" }}>
            Override: <strong>{billingStateData.billing_state.override_status}</strong>
            {billingStateData.billing_state.override_reason && ` — ${billingStateData.billing_state.override_reason}`}
          </p>
        )}
        {billingStateData?.usage && (
          <p style={{ margin: "0 0 12px", fontSize: 13, color: "var(--muted)" }}>
            Uso: agentes {billingStateData.usage.agents_count}, usuários {billingStateData.usage.internal_users_count}, threads/mês {billingStateData.usage.threads_month_count}, msgs/mês {billingStateData.usage.messages_month_count}, contatos {billingStateData.usage.contacts_count}
          </p>
        )}
        {billingStateData?.usage_alerts && Object.keys(billingStateData.usage_alerts).length > 0 && (
          <ul style={{ listStyle: "none", margin: "0 0 12px", padding: 0, fontSize: 13 }}>
            {Object.entries(billingStateData.usage_alerts).map(([key, a]) => (
              <li key={key} style={{ color: a.level === "critical" ? "var(--danger)" : a.level === "warning" ? "var(--warning, #b45309)" : "var(--muted)" }}>
                {key}: {a.percent}% — {a.level}{a.message ? ` — ${a.message}` : ""}
              </li>
            ))}
          </ul>
        )}
        {planData?.limits && Object.keys(planData.limits).length > 0 && (
          <ul style={{ listStyle: "none", margin: "0 0 16px", padding: 0, fontSize: 13, color: "var(--muted)" }}>
            {Object.entries(planData.limits).map(([key, val]) => (
              <li key={key}>{LIMIT_LABELS[key] ?? key}: {val}</li>
            ))}
          </ul>
        )}
        <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          <select
            value={selectedPlanKey}
            onChange={(e) => { setSelectedPlanKey(e.target.value); setSuccessPlan(false); }}
            style={{ padding: "8px 12px", borderRadius: 8, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }}
          >
            {plansList.map((p) => (
              <option key={p.id} value={p.key}>{p.name} ({p.key})</option>
            ))}
          </select>
          <button type="button" className="btn" onClick={handleSavePlan} disabled={savingPlan} style={{ padding: "8px 16px" }}>
            {savingPlan ? "Salvando..." : "Salvar plano"}
          </button>
          {successPlan && <span style={{ fontSize: 13, color: "var(--primary-color)" }}>Plano atualizado.</span>}
        </div>
      </section>
      )}

      {/* Billing override (apenas platform_admin) */}
      {isPlatformAdmin && (
      <section style={{ marginBottom: 28, padding: "16px 0", borderBottom: "1px solid var(--border)" }}>
        <h2 style={{ margin: "0 0 12px", fontSize: 16, fontWeight: 600 }}>Billing override</h2>
        <p style={{ margin: "0 0 12px", color: "var(--muted)", fontSize: 13 }}>
          Estado atual: {billingStateData?.billing_state?.override_status ?? "nenhum"} {billingStateData?.billing_state?.override_reason && `— ${billingStateData.billing_state.override_reason}`}
        </p>
        <div style={{ display: "flex", flexDirection: "column", gap: 10, maxWidth: 360 }}>
          <label style={{ fontSize: 13 }}>
            Override
            <select
              value={overrideStatus}
              onChange={(e) => { setOverrideStatus(e.target.value); setSuccessOverride(false); }}
              style={{ marginLeft: 8, padding: "6px 10px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }}
            >
              <option value="">Sem override</option>
              <option value="force_active">Liberado (force_active)</option>
              <option value="force_blocked">Bloqueado (force_blocked)</option>
            </select>
          </label>
          <label style={{ fontSize: 13, display: "flex", flexDirection: "column", gap: 4 }}>
            Motivo (opcional)
            <input
              type="text"
              value={overrideReason}
              onChange={(e) => setOverrideReason(e.target.value)}
              placeholder="Ex.: Liberação manual para suporte"
              style={{ padding: "8px 10px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }}
            />
          </label>
          <button type="button" className="btn" onClick={handleSaveOverride} disabled={savingOverride} style={{ padding: "8px 16px", alignSelf: "flex-start" }}>
            {savingOverride ? "Salvando..." : "Salvar override"}
          </button>
          {successOverride && <span style={{ fontSize: 13, color: "var(--primary-color)" }}>Override salvo.</span>}
        </div>
      </section>
      )}

      <section id="section-users" style={{ marginBottom: 28, padding: "16px 0", borderBottom: "1px solid var(--border)" }}>
        <h2 style={{ margin: "0 0 4px", fontSize: 13, fontWeight: 600, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.05em" }}>Usuários do workspace e convites</h2>
        <p style={{ margin: "0 0 8px", fontSize: 14, color: "var(--muted)" }}>
          <strong>Usuários do workspace</strong> são pessoas que já têm acesso. <strong>Convites enviados</strong> são links pendentes ou históricos de acesso.
        </p>
        {tenant?.usage_vs_limits?.internal_users && tenant.usage_vs_limits.internal_users.limit > 0 && (
          <p style={{ margin: "0 0 12px", fontSize: 13, color: "var(--muted)" }}>
            Você está usando <strong>{Math.round(tenant.usage_vs_limits.internal_users.used)} de {Math.round(tenant.usage_vs_limits.internal_users.limit)}</strong> usuários do plano.
          </p>
        )}
        <div style={{ display: "flex", flexDirection: "column", gap: 10, marginBottom: 20, maxWidth: 400, padding: "12px 0", borderBottom: "1px solid var(--border)" }}>
          <span style={{ fontSize: 13, fontWeight: 600, color: "var(--muted)" }}>Convites enviados por e-mail</span>
          <label style={{ fontSize: 13 }}>
            E-mail do convidado
            <input
              type="email"
              value={inviteEmail}
              onChange={(e) => setInviteEmail(e.target.value)}
              placeholder="convidado@empresa.com"
              style={{ display: "block", marginTop: 4, padding: "8px 10px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)", width: "100%", boxSizing: "border-box" }}
            />
          </label>
          <label style={{ fontSize: 13 }}>
            Perfil
            <select
              value={inviteRole}
              onChange={(e) => setInviteRole(e.target.value as "member" | "tenant_admin")}
              style={{ marginLeft: 8, padding: "6px 10px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }}
            >
              <option value="member">Membro</option>
              <option value="tenant_admin">Administrador do workspace</option>
            </select>
          </label>
          <button type="button" className="btn soft" onClick={handleSendInvite} disabled={sendingInvite} style={{ alignSelf: "flex-start", padding: "8px 16px" }}>
            {sendingInvite ? "Enviando..." : "Enviar convite"}
          </button>
          {inviteSuccess && <span style={{ fontSize: 13, color: "var(--primary-color)" }}>Convite enviado. E-mail enviado (ou link no log se SMTP não configurado).</span>}
        </div>
        <div id="section-invites" style={{ marginBottom: 24 }}>
          <h3 style={{ fontSize: 14, fontWeight: 600, margin: "0 0 10px", color: "var(--muted)" }}>Convites enviados</h3>
          {tenantInvites.length === 0 ? (
            <p style={{ fontSize: 13, color: "var(--muted)", margin: 0 }}>Nenhum convite enviado ainda.</p>
          ) : (
            <div style={{ overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                <thead>
                  <tr style={{ borderBottom: "1px solid var(--border)", textAlign: "left" }}>
                    <th style={{ padding: "8px 10px" }}>E-mail</th>
                    <th style={{ padding: "8px 10px" }}>Papel</th>
                    <th style={{ padding: "8px 10px" }}>Status</th>
                    <th style={{ padding: "8px 10px" }}>Criado</th>
                    <th style={{ padding: "8px 10px" }}>Expira</th>
                    <th style={{ padding: "8px 10px" }}>Ações</th>
                  </tr>
                </thead>
                <tbody>
                  {tenantInvites.map((inv) => (
                    <tr key={inv.id} style={{ borderBottom: "1px solid var(--border)" }}>
                      <td style={{ padding: "8px 10px" }}>{inv.email}</td>
                      <td style={{ padding: "8px 10px" }}>{inv.role}</td>
                      <td style={{ padding: "8px 10px" }}>
                        <span
                          className="badge"
                          style={{
                            display: "inline-block",
                            padding: "2px 8px",
                            borderRadius: 6,
                            fontSize: 12,
                            fontWeight: 500,
                            background: inv.status === "accepted" ? "var(--primary-soft)" : inv.status === "expired" || inv.status === "cancelled" ? "var(--soft)" : "rgba(79, 70, 229, 0.15)",
                            color: inv.status === "accepted" ? "var(--primary-color)" : inv.status === "expired" || inv.status === "cancelled" ? "var(--muted)" : "var(--primary-color)",
                          }}
                        >
                          {inv.status === "pending" ? "Pendente" : inv.status === "accepted" ? "Aceito" : inv.status === "expired" ? "Expirado" : "Cancelado"}
                        </span>
                      </td>
                      <td style={{ padding: "8px 10px", color: "var(--muted)" }}>{inv.created_at ? new Date(inv.created_at).toLocaleString("pt-BR") : "—"}</td>
                      <td style={{ padding: "8px 10px", color: "var(--muted)" }}>{inv.expires_at ? new Date(inv.expires_at).toLocaleString("pt-BR") : "—"}</td>
                      <td style={{ padding: "8px 10px" }}>
                        {inv.status === "pending" && (
                          <>
                            <button type="button" className="btn soft" style={{ marginRight: 6, padding: "4px 10px", fontSize: 12 }} onClick={() => handleResendInvite(inv.id)} disabled={inviteActionId === inv.id}>
                              {inviteActionId === inv.id ? "..." : "Reenviar"}
                            </button>
                            <button type="button" className="btn" style={{ padding: "4px 10px", fontSize: 12 }} onClick={() => handleCancelInvite(inv.id)} disabled={inviteActionId === inv.id}>
                              {inviteActionId === inv.id ? "..." : "Cancelar"}
                            </button>
                          </>
                        )}
                        {inv.status === "expired" && (
                          <button type="button" className="btn soft" style={{ padding: "4px 10px", fontSize: 12 }} onClick={() => handleResendInvite(inv.id)} disabled={inviteActionId === inv.id}>
                            {inviteActionId === inv.id ? "..." : "Reenviar"}
                          </button>
                        )}
                        {inv.status === "accepted" && <span style={{ fontSize: 12, color: "var(--muted)" }}>—</span>}
                        {inv.status === "cancelled" && <span style={{ fontSize: 12, color: "var(--muted)" }}>—</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 10, marginBottom: 16, maxWidth: 400 }}>
          <label style={{ fontSize: 13 }}>
            E-mail
            <input
              type="email"
              value={newUserEmail}
              onChange={(e) => setNewUserEmail(e.target.value)}
              placeholder="novo@empresa.com"
              style={{ display: "block", marginTop: 4, padding: "8px 10px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)", width: "100%", boxSizing: "border-box" }}
            />
          </label>
          <label style={{ fontSize: 13 }}>
            Senha
            <input
              type="password"
              value={newUserPassword}
              onChange={(e) => setNewUserPassword(e.target.value)}
              placeholder="••••••••"
              style={{ display: "block", marginTop: 4, padding: "8px 10px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)", width: "100%", boxSizing: "border-box" }}
            />
          </label>
          <label style={{ fontSize: 13 }}>
            Papel
            <select
              value={newUserRole}
              onChange={(e) => setNewUserRole(e.target.value as "member" | "tenant_admin")}
              style={{ marginLeft: 8, padding: "6px 10px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }}
            >
              <option value="member">member</option>
              <option value="tenant_admin">tenant_admin</option>
            </select>
          </label>
          <button type="button" className="btn" onClick={handleCreateUser} disabled={creatingUser} style={{ alignSelf: "flex-start", padding: "8px 16px" }}>
            {creatingUser ? "Criando..." : "Criar usuário"}
          </button>
          {createUserSuccess && <span style={{ fontSize: 13, color: "var(--primary-color)" }}>Usuário criado.</span>}
        </div>
        {tenantUsers.length === 0 ? (
          <p style={{ color: "var(--muted)", fontSize: 13 }}>Nenhum usuário.</p>
        ) : (
          <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: 8 }}>
            {tenantUsers.map((u) => {
              const isSelf = (currentUser as { id?: number })?.id === u.id;
              const active = u.is_active !== false;
              return (
                <li
                  key={u.id}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    padding: "10px 12px",
                    borderRadius: 8,
                    background: "var(--panel)",
                    border: "1px solid var(--border)",
                    flexWrap: "wrap",
                    gap: 8,
                  }}
                >
                  <span style={{ fontWeight: 500 }}>{u.email}</span>
                  <span style={{ fontSize: 12, color: "var(--muted)" }}>{u.role}</span>
                  <span style={{ fontSize: 12, color: active ? "var(--primary-color)" : "var(--muted)" }}>
                    {active ? "Active" : "Inactive"}
                  </span>
                  <select
                    value={u.role}
                    onChange={(e) => handleRoleChange(u.id, e.target.value)}
                    disabled={savingRole === u.id}
                    style={{ padding: "4px 8px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--bg)", color: "var(--text)", fontSize: 13 }}
                  >
                    <option value="member">member</option>
                    <option value="tenant_admin">tenant_admin</option>
                    <option value="platform_admin">platform_admin</option>
                  </select>
                  {!isSelf && (
                    active ? (
                      <button
                        type="button"
                        className="btn soft"
                        onClick={() => handleDeactivate(u.id)}
                        disabled={togglingUserId === u.id}
                        style={{ padding: "4px 10px", fontSize: 12 }}
                      >
                        {togglingUserId === u.id ? "..." : "Deactivate"}
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="btn"
                        onClick={() => handleReactivate(u.id)}
                        disabled={togglingUserId === u.id}
                        style={{ padding: "4px 10px", fontSize: 12 }}
                      >
                        {togglingUserId === u.id ? "..." : "Reactivate"}
                      </button>
                    )
                  )}
                  {savingRole === u.id && <span style={{ fontSize: 12, color: "var(--muted)" }}>Salvando...</span>}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section id="section-agents" style={{ marginBottom: 28, padding: "16px 0", borderBottom: "1px solid var(--border)" }}>
        <h2 style={{ margin: "0 0 4px", fontSize: 13, fontWeight: 600, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.05em" }}>Agents do tenant</h2>
        <p style={{ margin: "0 0 8px", color: "var(--muted)", fontSize: 13 }}>
          Agentes de atendimento (WhatsApp, Z-API, etc.). Só agents <strong>ativos</strong> recebem mensagens e aparecem em novas conversas. Desativar não apaga histórico.
        </p>
        {tenant?.usage_vs_limits?.agents && tenant.usage_vs_limits.agents.limit > 0 && (
          <p style={{ margin: "0 0 12px", fontSize: 13, color: "var(--muted)" }}>
            Você está usando <strong>{Math.round(tenant.usage_vs_limits.agents.used)} de {Math.round(tenant.usage_vs_limits.agents.limit)}</strong> agents do plano.
          </p>
        )}
        {planData?.plan?.key && planData.plan.key !== "enterprise" && (
          <p style={{ margin: "0 0 12px", fontSize: 13, color: "var(--muted)" }}>
            Seu plano atual permite até <strong>1 agent ativo</strong>. Para operar com múltiplos agents no mesmo workspace, faça upgrade para o plano <strong>Enterprise</strong>.
          </p>
        )}
        {!agentsLoading && tenantAgents.length > 0 && (
          <p style={{ margin: "0 0 12px", fontSize: 12, color: "var(--muted)" }}>
            {tenantAgents.filter((a) => a.is_active).length} ativo(s), {tenantAgents.filter((a) => !a.is_active).length} inativo(s).
          </p>
        )}
        <div style={{ marginBottom: 12 }}>
          <button type="button" className="btn primary" onClick={openCreateAgentModal} style={{ padding: "8px 16px" }}>
            Criar agent
          </button>
        </div>
        {agentsLoading ? (
          <p style={{ color: "var(--muted)", fontSize: 13 }}>Carregando agents...</p>
        ) : tenantAgents.length === 0 ? (
          <p style={{ color: "var(--muted)", fontSize: 13 }}>Nenhum agent ainda.</p>
        ) : (
          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
              <thead>
                <tr style={{ borderBottom: "1px solid var(--border)", textAlign: "left" }}>
                  <th style={{ padding: "8px 10px" }}>Nome</th>
                  <th style={{ padding: "8px 10px" }}>Slug</th>
                  <th style={{ padding: "8px 10px" }}>Canal / Provedor</th>
                  <th style={{ padding: "8px 10px" }}>Número do WhatsApp / Instance</th>
                  <th style={{ padding: "8px 10px" }}>Responsável</th>
                  <th style={{ padding: "8px 10px" }}>Status</th>
                  <th style={{ padding: "8px 10px" }}>Ações</th>
                </tr>
              </thead>
              <tbody>
                {tenantAgents.map((ag) => (
                  <tr
                    key={ag.id}
                    style={{
                      borderBottom: "1px solid var(--border)",
                      background: ag.is_active ? "transparent" : "var(--soft)",
                    }}
                  >
                    <td style={{ padding: "8px 10px", fontWeight: 500 }}>{ag.name}</td>
                    <td style={{ padding: "8px 10px", color: "var(--muted)" }}>{ag.slug ?? "—"}</td>
                    <td style={{ padding: "8px 10px" }}>{ag.whatsapp_provider ?? "—"}</td>
                    <td style={{ padding: "8px 10px" }}>{ag.whatsapp_phone_e164 || ag.zapi_instance_id || "—"}</td>
                    <td style={{ padding: "8px 10px", color: "var(--muted)" }}>
                      {ag.owner_user_id != null
                        ? tenantUsers.find((u) => u.id === ag.owner_user_id)?.email ?? `#${ag.owner_user_id}`
                        : "—"}
                    </td>
                    <td style={{ padding: "8px 10px" }}>
                      <span style={{ color: ag.is_active ? "var(--primary-color)" : "var(--muted)", fontWeight: ag.is_active ? 600 : 400 }}>
                        {ag.is_active ? "Ativo (operacional)" : "Inativo"}
                      </span>
                    </td>
                    <td style={{ padding: "8px 10px" }}>
                      <button
                        type="button"
                        className="btn soft"
                        style={{ marginRight: 6, padding: "4px 10px", fontSize: 12 }}
                        onClick={() => openEditAgentModal(ag)}
                      >
                        Editar
                      </button>
                      {ag.is_active ? (
                        <button
                          type="button"
                          className="btn"
                          style={{ padding: "4px 10px", fontSize: 12 }}
                          onClick={() => handleDeactivateAgent(ag.id)}
                          disabled={agentActionId === ag.id}
                        >
                          {agentActionId === ag.id ? "..." : "Desativar"}
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="btn"
                          style={{ padding: "4px 10px", fontSize: 12 }}
                          onClick={() => handleReactivateAgent(ag.id)}
                          disabled={agentActionId === ag.id}
                        >
                          {agentActionId === ag.id ? "..." : "Reativar"}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {showAgentModal && (
        <div
          role="dialog"
          aria-modal="true"
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(0,0,0,0.4)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 1000,
          }}
          onClick={() => !savingAgent && setShowAgentModal(null)}
        >
          <div
            style={{
              background: "var(--panel)",
              borderRadius: 12,
              padding: 24,
              maxWidth: 480,
              width: "100%",
              maxHeight: "90vh",
              overflow: "auto",
              border: "1px solid var(--border)",
              boxShadow: "0 8px 24px rgba(0,0,0,0.15)",
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <h2 style={{ margin: "0 0 16px", fontSize: 18 }}>
              {showAgentModal === "create" ? "Criar agent" : "Editar agent"}
            </h2>
            {error && (
              <div role="alert" style={{ marginBottom: 12, padding: 10, borderRadius: 8, background: "var(--danger-soft)", color: "var(--danger)", fontSize: 13 }}>{error}</div>
            )}
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <label>
                <span style={{ display: "block", marginBottom: 4, fontSize: 14 }}>Nome *</span>
                <input
                  type="text"
                  value={agentName}
                  onChange={(e) => setAgentName(e.target.value)}
                  placeholder="Ex.: Atendimento WhatsApp"
                  style={{ width: "100%", padding: 8, borderRadius: 8, border: "1px solid var(--border)", boxSizing: "border-box" }}
                />
                <span style={{ fontSize: 11, color: "var(--muted)", display: "block", marginTop: 4 }}>Identificação interna do agent.</span>
              </label>
              <label>
                <span style={{ display: "block", marginBottom: 4, fontSize: 14 }}>Slug</span>
                <input
                  type="text"
                  value={agentSlug}
                  onChange={(e) => setAgentSlug(e.target.value)}
                  placeholder="Ex.: atendimento-whatsapp"
                  style={{ width: "100%", padding: 8, borderRadius: 8, border: "1px solid var(--border)", boxSizing: "border-box" }}
                />
              </label>
              <label>
                <span style={{ display: "block", marginBottom: 4, fontSize: 14 }}>Provider</span>
                <input
                  type="text"
                  value={agentProvider}
                  onChange={(e) => setAgentProvider(e.target.value)}
                  placeholder="Ex.: zapi, meta, twilio"
                  style={{ width: "100%", padding: 8, borderRadius: 8, border: "1px solid var(--border)", boxSizing: "border-box" }}
                />
                <span style={{ fontSize: 11, color: "var(--muted)", display: "block", marginTop: 4 }}>Integração de WhatsApp (zapi, meta, etc.).</span>
              </label>
              <label>
                <span style={{ display: "block", marginBottom: 4, fontSize: 14 }}>Número WhatsApp (E.164)</span>
                <input
                  type="text"
                  value={agentPhone}
                  onChange={(e) => setAgentPhone(e.target.value)}
                  placeholder="5511999999999"
                  style={{ width: "100%", padding: 8, borderRadius: 8, border: "1px solid var(--border)", boxSizing: "border-box" }}
                />
                <span style={{ fontSize: 11, color: "var(--muted)", display: "block", marginTop: 4 }}>Número no formato internacional, sem +.</span>
              </label>
              <label>
                <span style={{ display: "block", marginBottom: 4, fontSize: 14 }}>Z-API instance ID</span>
                <input
                  type="text"
                  value={agentZapiId}
                  onChange={(e) => setAgentZapiId(e.target.value)}
                  placeholder="Se usar Z-API"
                  style={{ width: "100%", padding: 8, borderRadius: 8, border: "1px solid var(--border)", boxSizing: "border-box" }}
                />
              </label>
              <label>
                <span style={{ display: "block", marginBottom: 4, fontSize: 14 }}>Prompt</span>
                <textarea
                  value={agentPrompt}
                  onChange={(e) => setAgentPrompt(e.target.value)}
                  rows={3}
                  placeholder="Instruções para o agente (comportamento, tom, regras)"
                  style={{ width: "100%", padding: 8, borderRadius: 8, border: "1px solid var(--border)", boxSizing: "border-box", resize: "vertical" }}
                />
              </label>
              <label>
                <span style={{ display: "block", marginBottom: 4, fontSize: 14 }}>Mensagem de boas-vindas</span>
                <textarea
                  value={agentWelcome}
                  onChange={(e) => setAgentWelcome(e.target.value)}
                  rows={2}
                  placeholder="Primeira mensagem ao iniciar conversa"
                  style={{ width: "100%", padding: 8, borderRadius: 8, border: "1px solid var(--border)", boxSizing: "border-box", resize: "vertical" }}
                />
              </label>
              <label>
                <span style={{ display: "block", marginBottom: 4, fontSize: 14 }}>Responsável (owner)</span>
                <select
                  value={agentOwnerId === "" ? "" : String(agentOwnerId)}
                  onChange={(e) => setAgentOwnerId(e.target.value === "" ? "" : Number(e.target.value))}
                  style={{ width: "100%", padding: 8, borderRadius: 8, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }}
                >
                  <option value="">— Nenhum —</option>
                  {tenantUsers.map((u) => (
                    <option key={u.id} value={u.id}>{u.email}</option>
                  ))}
                </select>
              </label>
            </div>
            <div style={{ marginTop: 20, display: "flex", gap: 8, justifyContent: "flex-end" }}>
              <button type="button" className="btn soft" onClick={() => !savingAgent && setShowAgentModal(null)} disabled={savingAgent}>
                Cancelar
              </button>
              <button type="button" className="btn primary" onClick={handleSaveAgent} disabled={savingAgent}>
                {savingAgent ? "Salvando…" : showAgentModal === "create" ? "Criar" : "Salvar"}
              </button>
            </div>
          </div>
        </div>
      )}

      <h2 style={{ margin: "0 0 12px", fontSize: 16, fontWeight: 600 }}>
        Features
      </h2>
      <p style={{ margin: "0 0 16px", color: "var(--muted)", fontSize: 13 }}>
        Ative ou desative os módulos disponíveis para este tenant.
      </p>
      <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: 8 }}>
        {FEATURE_ORDER.map(({ key, label }) => (
          <li
            key={key}
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              padding: "12px 14px",
              borderRadius: 10,
              background: "var(--panel)",
              border: "1px solid var(--border)",
            }}
          >
            <span style={{ fontWeight: 500 }}>{label}</span>
            <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
              <span style={{ fontSize: 13, color: "var(--muted)" }}>
                {features[key] ? "Ativo" : "Inativo"}
              </span>
              <input
                type="checkbox"
                checked={!!features[key]}
                onChange={() => handleToggle(key)}
                style={{ width: 20, height: 20, accentColor: "var(--brand)" }}
              />
            </label>
          </li>
        ))}
      </ul>

      {error && (
        <div
          role="alert"
          style={{
            marginTop: 16,
            padding: 12,
            borderRadius: 10,
            background: "var(--danger-soft)",
            color: "var(--danger)",
            fontSize: 14,
          }}
        >
          {error}
        </div>
      )}
      {success && (
        <div
          style={{
            marginTop: 16,
            padding: 12,
            borderRadius: 10,
            background: "var(--primary-soft)",
            color: "var(--primary-color)",
            fontSize: 14,
          }}
        >
          Salvo com sucesso.
        </div>
      )}

      <div style={{ marginTop: 24, display: "flex", gap: 12 }}>
        <button
          type="button"
          className="btn"
          onClick={handleSave}
          disabled={saving}
          style={{ padding: "10px 20px" }}
        >
          {saving ? "Salvando..." : "Salvar"}
        </button>
        <Link to="/profile" className="btn soft" style={{ padding: "10px 20px", textDecoration: "none" }}>
          ← Minha conta
        </Link>
      </div>
    </div>
  );
}
