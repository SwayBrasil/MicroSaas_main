// frontend/src/pages/AdminDashboard.tsx — Dashboard global (Fase 16)
import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getPlatformDashboard, getReadiness, type PlatformDashboardResponse, type ReadinessResponse } from "../lib/api";

export default function AdminDashboardPage() {
  const [data, setData] = useState<PlatformDashboardResponse | null>(null);
  const [readiness, setReadiness] = useState<ReadinessResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    setError(null);
    getPlatformDashboard()
      .then(setData)
      .catch((e: Error) => setError(e?.message || "Erro ao carregar dashboard"))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    getReadiness()
      .then(setReadiness)
      .catch(() => setReadiness(null));
  }, []);

  if (loading) {
    return (
      <div className="internal-page">
        <p style={{ color: "var(--muted)" }}>Carregando dashboard da plataforma…</p>
      </div>
    );
  }
  if (error || !data) {
    return (
      <div className="internal-page">
        <p style={{ color: "var(--danger)" }}>{error || "Falha ao carregar"}</p>
        <div className="internal-page-header">
          <Link to="/profile">← Minha conta</Link>
        </div>
      </div>
    );
  }

  const { totals, billing, usage_alerts, invites, recent_activity, top_attention_tenants } = data;

  return (
    <div className="internal-page">
      <div className="internal-page-header">
        <Link to="/profile">← Minha conta</Link>
      </div>
      <h1 className="internal-page-title" style={{ marginBottom: 24 }}>Dashboard da plataforma</h1>

      {readiness && (
        <section style={{ marginBottom: 24, padding: 14, background: readiness.ok ? "var(--soft)" : "rgba(200,80,80,0.08)", borderRadius: 10, border: `1px solid ${readiness.ok ? "var(--border)" : "var(--danger)"}` }}>
          <h2 style={{ fontSize: 14, fontWeight: 600, marginBottom: 8, color: "var(--muted)" }}>Readiness (deploy)</h2>
          <div style={{ fontSize: 13, display: "flex", flexWrap: "wrap", gap: "12px 16px", marginBottom: readiness.warnings.length ? 8 : 0 }}>
            <span>Ambiente: <strong>{readiness.app_env}</strong></span>
            <span>DB: {readiness.database ? "✓" : "✗"}</span>
            <span>Platform admin: {readiness.has_platform_admin ? "✓" : "✗"}</span>
            <span>Planos: {readiness.has_plans ? "✓" : "✗"}</span>
            <span>Stripe: {readiness.stripe_configured ? "✓" : "—"}</span>
            <span>SMTP: {readiness.smtp_configured ? "✓" : "—"}</span>
            <span>Debug protegido: {readiness.debug_protected ? "✓" : "—"}</span>
          </div>
          {readiness.warnings.length > 0 && (
            <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: "var(--muted)" }}>
              {readiness.warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          )}
        </section>
      )}

      <section style={{ marginBottom: 24 }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12, color: "var(--muted)" }}>Totais</h2>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(100px, 1fr))", gap: 12 }}>
          <div className="profile-card" style={{ padding: 12, textAlign: "center" }}>
            <div style={{ fontSize: 20, fontWeight: 700, color: "var(--text)" }}>{totals.tenants}</div>
            <div className="small" style={{ color: "var(--muted)" }}>Tenants</div>
          </div>
          <div className="profile-card" style={{ padding: 12, textAlign: "center" }}>
            <div style={{ fontSize: 20, fontWeight: 700, color: "var(--text)" }}>{totals.active_tenants}</div>
            <div className="small" style={{ color: "var(--muted)" }}>Ativos</div>
          </div>
          <div className="profile-card" style={{ padding: 12, textAlign: "center" }}>
            <div style={{ fontSize: 20, fontWeight: 700, color: "var(--text)" }}>{totals.users}</div>
            <div className="small" style={{ color: "var(--muted)" }}>Usuários</div>
          </div>
          <div className="profile-card" style={{ padding: 12, textAlign: "center" }}>
            <div style={{ fontSize: 20, fontWeight: 700, color: "var(--text)" }}>{totals.agents}</div>
            <div className="small" style={{ color: "var(--muted)" }}>Agentes</div>
          </div>
          <div className="profile-card" style={{ padding: 12, textAlign: "center" }}>
            <div style={{ fontSize: 20, fontWeight: 700, color: "var(--text)" }}>{totals.threads}</div>
            <div className="small" style={{ color: "var(--muted)" }}>Threads</div>
          </div>
          <div className="profile-card" style={{ padding: 12, textAlign: "center" }}>
            <div style={{ fontSize: 20, fontWeight: 700, color: "var(--text)" }}>{totals.contacts}</div>
            <div className="small" style={{ color: "var(--muted)" }}>Contatos</div>
          </div>
        </div>
      </section>

      <section style={{ marginBottom: 24 }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12, color: "var(--muted)" }}>Billing</h2>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
          <span style={{ padding: "6px 12px", background: "var(--panel)", borderRadius: 8, border: "1px solid var(--border)", fontSize: 13 }}>
            active: <strong>{billing.active}</strong>
          </span>
          <span style={{ padding: "6px 12px", background: "var(--panel)", borderRadius: 8, border: "1px solid var(--border)", fontSize: 13 }}>
            trialing: <strong>{billing.trialing}</strong>
          </span>
          <span style={{ padding: "6px 12px", background: "var(--panel)", borderRadius: 8, border: "1px solid var(--border)", fontSize: 13 }}>
            past_due: <strong>{billing.past_due}</strong>
          </span>
          <span style={{ padding: "6px 12px", background: "var(--panel)", borderRadius: 8, border: "1px solid var(--border)", fontSize: 13 }}>
            canceled: <strong>{billing.canceled}</strong>
          </span>
          <span style={{ padding: "6px 12px", background: "var(--danger)", color: "#fff", borderRadius: 8, fontSize: 13 }}>
            blocked: <strong>{billing.blocked}</strong>
          </span>
        </div>
      </section>

      <section style={{ marginBottom: 24 }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12, color: "var(--muted)" }}>Alertas de uso</h2>
        <div style={{ display: "flex", gap: 12, fontSize: 13 }}>
          <span>Tenants com warning: <strong>{usage_alerts.warning_tenants}</strong></span>
          <span>Tenants com critical: <strong style={{ color: "var(--danger)" }}>{usage_alerts.critical_tenants}</strong></span>
        </div>
      </section>

      <section style={{ marginBottom: 24 }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12, color: "var(--muted)" }}>Convites</h2>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 10, fontSize: 13 }}>
          <span>Pendentes: <strong>{invites.pending}</strong></span>
          <span>Expirados: <strong>{invites.expired}</strong></span>
          <span>Aceitos (7 dias): <strong>{invites.accepted_recent}</strong></span>
        </div>
      </section>

      {top_attention_tenants.length > 0 && (
        <section style={{ marginBottom: 24 }}>
          <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12, color: "var(--muted)" }}>Tenants que precisam de atenção</h2>
          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
              <thead>
                <tr style={{ borderBottom: "1px solid var(--border)", textAlign: "left" }}>
                  <th style={{ padding: "8px 10px" }}>Tenant</th>
                  <th style={{ padding: "8px 10px" }}>Problema</th>
                </tr>
              </thead>
              <tbody>
                {top_attention_tenants.map((t) => (
                  <tr key={t.tenant_id} style={{ borderBottom: "1px solid var(--border)" }}>
                    <td style={{ padding: "8px 10px" }}>
                      <Link to={`/admin/tenants/${t.tenant_id}`} style={{ color: "var(--brand)", textDecoration: "none" }}>
                        {t.name} ({t.slug})
                      </Link>
                    </td>
                    <td style={{ padding: "8px 10px", color: t.problem === "billing_blocked" ? "var(--danger)" : "var(--text)" }}>
                      {t.problem === "billing_blocked" ? "Billing bloqueado" : t.problem === "critical_alert" ? "Alerta critical" : "Convites expirados"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12, color: "var(--muted)" }}>Atividade recente</h2>
        <ul style={{ listStyle: "none", padding: 0, margin: 0, fontSize: 13 }}>
          {recent_activity.slice(0, 15).map((a) => (
            <li key={a.id} style={{ padding: "6px 0", borderBottom: "1px solid var(--border)", color: "var(--text)" }}>
              {a.action} — {a.message || a.resource_type}
              {a.created_at && <span style={{ color: "var(--muted)", marginLeft: 8 }}>{new Date(a.created_at).toLocaleString("pt-BR")}</span>}
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
