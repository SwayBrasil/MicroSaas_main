// frontend/src/pages/Analytics.tsx — Analytics por período (Fase 18)
import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getTenantAnalytics, type TenantAnalyticsResponse } from "../lib/api";

const PERIODS = [
  { value: "7d", label: "Últimos 7 dias" },
  { value: "30d", label: "Últimos 30 dias" },
  { value: "90d", label: "Últimos 90 dias" },
  { value: "custom", label: "Personalizado" },
];

export default function AnalyticsPage() {
  const [period, setPeriod] = useState("30d");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [data, setData] = useState<TenantAnalyticsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = () => {
    setLoading(true);
    setError(null);
    const params: { period: string; start_date?: string; end_date?: string } = { period };
    if (period === "custom" && startDate && endDate) {
      params.start_date = startDate;
      params.end_date = endDate;
    }
    getTenantAnalytics(params)
      .then(setData)
      .catch((e: Error) => setError(e?.message || "Erro ao carregar"))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    if (period !== "custom") load();
  }, [period]);

  const handleApplyCustom = () => {
    if (period === "custom" && startDate && endDate) load();
  };

  return (
    <div className="internal-page">
      <div className="internal-page-header">
        <Link to="/profile">← Minha conta</Link>
      </div>
      <h1 className="internal-page-title" style={{ marginBottom: 24 }}>Analytics</h1>

      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 12, marginBottom: 24 }}>
        <label style={{ fontSize: 13 }}>
          Período
          <select value={period} onChange={(e) => setPeriod(e.target.value)} style={{ marginLeft: 8, padding: "6px 10px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }}>
            {PERIODS.map((p) => (
              <option key={p.value} value={p.value}>{p.label}</option>
            ))}
          </select>
        </label>
        {period === "custom" && (
          <>
            <label style={{ fontSize: 13 }}>Início <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} style={{ marginLeft: 4, padding: 6, borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }} /></label>
            <label style={{ fontSize: 13 }}>Fim <input type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} style={{ marginLeft: 4, padding: 6, borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }} /></label>
            <button type="button" className="btn soft" onClick={handleApplyCustom} style={{ padding: "6px 12px" }}>Aplicar</button>
          </>
        )}
      </div>

      {error && <p style={{ color: "var(--danger)", marginBottom: 16 }}>{error}</p>}
      {loading && <p style={{ color: "var(--muted)" }}>Carregando…</p>}
      {!loading && !data && !error && (
        <p style={{ color: "var(--muted)" }}>Ainda não há dados suficientes para analytics.</p>
      )}
      {!loading && data && (
        <>
          {data.start && data.end && (
            <p style={{ fontSize: 13, color: "var(--muted)", marginBottom: 16 }}>
              {new Date(data.start).toLocaleDateString("pt-BR")} — {new Date(data.end).toLocaleDateString("pt-BR")}
            </p>
          )}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(160px, 1fr))", gap: 12, marginBottom: 24 }}>
            <div className="profile-card" style={{ padding: 16, textAlign: "center" }}>
              <div style={{ fontSize: 24, fontWeight: 700, color: "var(--text)" }}>{data.threads.total}</div>
              <div className="small" style={{ color: "var(--muted)" }}>Threads (total)</div>
              <div style={{ fontSize: 14, color: "var(--brand)", marginTop: 4 }}>+{data.threads.created_in_period} no período</div>
            </div>
            <div className="profile-card" style={{ padding: 16, textAlign: "center" }}>
              <div style={{ fontSize: 24, fontWeight: 700, color: "var(--text)" }}>{data.messages.total}</div>
              <div className="small" style={{ color: "var(--muted)" }}>Mensagens (total)</div>
              <div style={{ fontSize: 14, color: "var(--brand)", marginTop: 4 }}>{data.messages.in_period} no período</div>
            </div>
            <div className="profile-card" style={{ padding: 16, textAlign: "center" }}>
              <div style={{ fontSize: 24, fontWeight: 700, color: "var(--text)" }}>{data.contacts.total}</div>
              <div className="small" style={{ color: "var(--muted)" }}>Contatos (total)</div>
              <div style={{ fontSize: 14, color: "var(--brand)", marginTop: 4 }}>+{data.contacts.created_in_period} no período</div>
            </div>
            <div className="profile-card" style={{ padding: 16, textAlign: "center" }}>
              <div style={{ fontSize: 24, fontWeight: 700, color: "var(--text)" }}>{data.activity.count}</div>
              <div className="small" style={{ color: "var(--muted)" }}>Eventos de atividade</div>
            </div>
          </div>
          {data.activity.items.length > 0 && (
            <section>
              <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>Atividade recente</h2>
              <div style={{ overflowX: "auto" }}>
                <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                  <thead>
                    <tr style={{ borderBottom: "1px solid var(--border)", textAlign: "left" }}>
                      <th style={{ padding: "8px 10px" }}>Ação</th>
                      <th style={{ padding: "8px 10px" }}>Tipo</th>
                      <th style={{ padding: "8px 10px" }}>Mensagem</th>
                      <th style={{ padding: "8px 10px" }}>Data</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.activity.items.map((a) => (
                      <tr key={a.id} style={{ borderBottom: "1px solid var(--border)" }}>
                        <td style={{ padding: "8px 10px" }}>{a.action}</td>
                        <td style={{ padding: "8px 10px", color: "var(--muted)" }}>{a.resource_type}</td>
                        <td style={{ padding: "8px 10px" }}>{a.message ?? "—"}</td>
                        <td style={{ padding: "8px 10px", color: "var(--muted)" }}>{a.created_at ? new Date(a.created_at).toLocaleString("pt-BR") : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
