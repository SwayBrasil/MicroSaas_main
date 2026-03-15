import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  getBillingMe,
  createCheckoutSession,
  createPortalSession,
  type BillingMeResponse,
} from "../lib/api";

const UPGRADE_PLANS = [{ key: "pro", name: "Pro" }, { key: "enterprise", name: "Enterprise" }];

const LIMIT_LABELS: Record<string, string> = {
  max_agents: "Agentes",
  max_internal_users: "Usuários",
  max_threads_month: "Threads / mês",
  max_messages_month: "Mensagens / mês",
  max_contacts: "Contatos",
};

export default function BillingPage() {
  const [data, setData] = useState<BillingMeResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [checkoutLoading, setCheckoutLoading] = useState<string | null>(null);
  const [portalLoading, setPortalLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    getBillingMe()
      .then((billing) => {
        if (!cancelled) setData(billing);
      })
      .catch((e: Error) => {
        if (!cancelled) setError(e?.message || "Erro ao carregar");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, []);

  const handleCheckout = (planKey: string) => {
    setCheckoutLoading(planKey);
    setError(null);
    createCheckoutSession(planKey)
      .then((res) => {
        if (res?.url) window.location.href = res.url;
      })
      .catch((e: Error) => setError(e?.message || "Erro ao criar checkout"))
      .finally(() => setCheckoutLoading(null));
  };

  const handlePortal = () => {
    setPortalLoading(true);
    setError(null);
    createPortalSession()
      .then((res) => {
        if (res?.url) window.location.href = res.url;
      })
      .catch((e: Error) => setError(e?.message || "Stripe não configurado ou sem assinatura"))
      .finally(() => setPortalLoading(false));
  };

  const formatDate = (s: string | null | undefined) => {
    if (!s) return "—";
    try {
      return new Date(s).toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit", year: "numeric" });
    } catch {
      return s;
    }
  };

  if (loading) {
    return <div className="internal-page"><p style={{ color: "var(--muted)" }}>Carregando...</p></div>;
  }

  if (error && !data) {
    return (
      <div className="internal-page">
        <div role="alert" style={{ padding: 16, borderRadius: 12, background: "var(--danger-soft)", color: "var(--danger)" }}>
          {error}
        </div>
        <div className="internal-page-header">
          <Link to="/profile">← Minha conta</Link>
        </div>
      </div>
    );
  }

  const plan = data?.plan ?? null;
  const billing = data?.billing ?? { billing_status: "inactive", cancel_at_period_end: false };
  const usage = data?.usage ?? {};
  const limits = data?.limits ?? {};
  const usageVsLimits = data?.usage_vs_limits ?? {};
  const usageAlerts = data?.usage_alerts ?? {};
  const billingState = data?.billing_state ?? { status: "inactive", is_active: false, is_grace: false, should_block: false, reason: null };
  const status = billing.billing_status || "inactive";
  const hasPortal = !!billing.stripe_customer_id;

  const USAGE_VS_LIMIT_ORDER = ["agents", "internal_users", "threads_month", "messages_month", "contacts"] as const;
  const usageVsLimitLabels: Record<string, string> = {
    agents: "Agentes",
    internal_users: "Usuários",
    threads_month: "Threads / mês",
    messages_month: "Mensagens / mês",
    contacts: "Contatos",
  };

  return (
    <div className="internal-page">
      <div className="internal-page-header">
        <Link to="/profile">← Minha conta</Link>
      </div>
      <h1 className="internal-page-title">Minha assinatura</h1>
      <p className="internal-page-subtitle" style={{ marginBottom: 24 }}>
        Plano atual, uso e limites. Upgrade e gerencie sua assinatura via Stripe.
      </p>

      {/* Banner: período de graça */}
      {billingState.is_grace && (
        <section style={{
          marginBottom: 16,
          padding: 16,
          borderRadius: 12,
          background: "var(--warning-soft, #fef3c7)",
          border: "1px solid var(--warning, #d97706)",
        }}>
          <p style={{ margin: 0, fontSize: 15, color: "var(--text)" }}>
            Seu plano está em período de graça até {billingState.grace_until ? formatDate(billingState.grace_until) : "—"}. Regularize o pagamento para continuar sem interrupção.
          </p>
        </section>
      )}

      {/* Banner: assinatura bloqueada */}
      {billingState.should_block && (
        <section style={{
          marginBottom: 16,
          padding: 16,
          borderRadius: 12,
          background: "var(--danger-soft)",
          border: "1px solid var(--danger)",
        }}>
          <p style={{ margin: 0, fontSize: 15, fontWeight: 600 }}>Sua assinatura está bloqueada.</p>
          {billingState.reason && (
            <p style={{ margin: "8px 0 0", fontSize: 13, color: "var(--danger)" }}>{billingState.reason}</p>
          )}
        </section>
      )}

      {/* Estado da assinatura */}
      <section style={{
        marginBottom: 24,
        padding: 16,
        borderRadius: 12,
        background: billingState.should_block ? "var(--danger-soft)" : billingState.is_active ? "var(--primary-soft)" : "var(--panel)",
        border: `1px solid ${billingState.should_block ? "var(--danger)" : "var(--border)"}`,
      }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>Estado da assinatura</h2>
        <p style={{ margin: 0, fontSize: 15 }}>
          Status: <strong>{billingState.status ?? status}</strong>
          {billingState.is_active && " · Ativo"}
          {billingState.is_grace && " · Período de graça"}
          {billingState.should_block && " · Uso bloqueado"}
        </p>
        {billingState.reason && !billingState.should_block && (
          <p style={{ margin: "8px 0 0", fontSize: 13, color: "var(--danger)" }}>{billingState.reason}</p>
        )}
      </section>

      <section style={{ marginBottom: 24, padding: 16, borderRadius: 12, background: "var(--panel)", border: "1px solid var(--border)" }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>Plano e assinatura</h2>
        <p style={{ margin: 0, fontSize: 15 }}>
          <strong>{plan?.name ?? "—"}</strong> ({plan?.key ?? "—"})
        </p>
        <p style={{ margin: "8px 0 0", fontSize: 13, color: "var(--muted)" }}>
          Status billing: <strong>{status}</strong>
          {billing.cancel_at_period_end && " (cancela ao final do período)"}
        </p>
        {billing.current_period_end && (
          <p style={{ margin: "4px 0 0", fontSize: 13, color: "var(--muted)" }}>
            Período atual até: {formatDate(billing.current_period_end)}
          </p>
        )}
        {plan?.key && (
          <div style={{ marginTop: 12, fontSize: 13, color: "var(--muted)" }}>
            <div style={{ marginBottom: 4, fontWeight: 600 }}>O que este plano permite</div>
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              {limits?.max_agents != null && (
                <li>
                  {plan.key === "enterprise"
                    ? "Múltiplos agents ativos, ideal para operação em escala."
                    : "Até 1 agent ativo neste workspace."}
                </li>
              )}
              {limits?.max_internal_users != null && (
                <li>Até {limits.max_internal_users} usuários internos com acesso ao workspace.</li>
              )}
              {limits?.max_contacts != null && (
                <li>Até {limits.max_contacts} contatos cadastrados.</li>
              )}
              {limits?.max_messages_month != null && (
                <li>Até {limits.max_messages_month} mensagens por mês.</li>
              )}
            </ul>
          </div>
        )}
      </section>

      {/* Alerta quando próximo do limite (agents ou usuários) */}
      {(() => {
        const agents = usageVsLimits?.agents;
        const users = usageVsLimits?.internal_users;
        const agentsNear = agents && agents.limit > 0 && agents.used >= agents.limit * 0.8;
        const usersNear = users && users.limit > 0 && users.used >= users.limit * 0.8;
        if (!agentsNear && !usersNear) return null;
        return (
          <section style={{
            marginBottom: 24,
            padding: 16,
            borderRadius: 12,
            background: "var(--warning-soft, #fef3c7)",
            border: "1px solid var(--warning, #d97706)",
          }}>
            <h2 style={{ fontSize: 14, fontWeight: 600, marginBottom: 8, color: "var(--warning, #b45309)" }}>Uso próximo do limite</h2>
            {agentsNear && (
              <p style={{ margin: 0, fontSize: 14 }}>
                Você está usando <strong>{Math.round(agents!.used)} de {Math.round(agents!.limit)}</strong> agents do plano.
                {agents!.used >= agents!.limit && " Não é possível criar novos agents até fazer upgrade."}
              </p>
            )}
            {usersNear && (
              <p style={{ margin: agentsNear ? "8px 0 0" : 0, fontSize: 14 }}>
                Você está usando <strong>{Math.round(users!.used)} de {Math.round(users!.limit)}</strong> usuários do plano.
                {users!.used >= users!.limit && " Não é possível criar usuários ou convites até fazer upgrade."}
              </p>
            )}
          </section>
        );
      })()}

      <section style={{ marginBottom: 24, padding: 16, borderRadius: 12, background: "var(--panel)", border: "1px solid var(--border)" }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>Uso vs limite</h2>
        <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
          {USAGE_VS_LIMIT_ORDER.map((key) => {
            const row = usageVsLimits[key];
            const alert = usageAlerts[key];
            if (!row) return <li key={key} style={{ padding: "6px 0", borderBottom: "1px solid var(--border)" }}>{usageVsLimitLabels[key] ?? key}: —</li>;
            const alertBg = alert?.level === "critical" ? "var(--danger-soft)" : alert?.level === "warning" ? "var(--warning-soft, #fef3c7)" : undefined;
            return (
              <li key={key} style={{ padding: "8px 12px", borderBottom: "1px solid var(--border)", background: alertBg, margin: "0 -12px" }}>
                <span style={{ fontWeight: 500 }}>{usageVsLimitLabels[key] ?? key}:</span>{" "}
                {Math.round(row.used)} / {Math.round(row.limit)} (restante: {Math.round(row.remaining)}) — {row.percent}%
                {alert?.level && alert.level !== "ok" && (
                  <span style={{ display: "block", fontSize: 12, color: alert.level === "critical" ? "var(--danger)" : "var(--warning, #b45309)", marginTop: 4 }}>
                    {alert.message ?? `${alert.level}`}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      </section>

      <section style={{ marginBottom: 24, padding: 16, borderRadius: 12, background: "var(--panel)", border: "1px solid var(--border)" }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>Limites do plano</h2>
        <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
          {Object.entries(limits).map(([key, val]) => (
            <li key={key} style={{ padding: "6px 0", borderBottom: "1px solid var(--border)" }}>
              {LIMIT_LABELS[key] ?? key}: {val}
            </li>
          ))}
        </ul>
      </section>

      {error && (
        <div role="alert" style={{ marginBottom: 16, padding: 12, borderRadius: 10, background: "var(--danger-soft)", color: "var(--danger)" }}>
          {error}
        </div>
      )}

      <div style={{ display: "flex", flexWrap: "wrap", gap: 12 }}>
        {UPGRADE_PLANS.filter((p) => p.key !== plan?.key).map((p) => (
          <button
            key={p.key}
            type="button"
            className="btn"
            onClick={() => handleCheckout(p.key)}
            disabled={!!checkoutLoading}
            style={{ padding: "10px 18px" }}
          >
            {checkoutLoading === p.key ? "Abrindo..." : `Upgrade para ${p.name}`}
          </button>
        ))}
        {hasPortal && (
          <button
            type="button"
            className="btn soft"
            onClick={handlePortal}
            disabled={portalLoading}
            style={{ padding: "10px 18px" }}
          >
            {portalLoading ? "Abrindo..." : "Gerenciar assinatura"}
          </button>
        )}
      </div>

      <div style={{ marginTop: 24 }}>
        <Link to="/profile" style={{ fontSize: 14, color: "var(--brand)", textDecoration: "none" }}>← Minha conta</Link>
      </div>
    </div>
  );
}
