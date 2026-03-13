import React, { useEffect, useState } from "react";
import { useParams, Link, useNavigate } from "react-router-dom";
import {
  getPlan,
  updatePlan,
  updatePlanFeatures,
  updatePlanLimits,
  type PlanDetail,
} from "../lib/api";

const LIMIT_LABELS: Record<string, string> = {
  max_agents: "Agentes",
  max_internal_users: "Usuários internos",
  max_threads_month: "Threads / mês",
  max_messages_month: "Mensagens / mês",
  max_contacts: "Contatos",
};

const LIMIT_KEYS = Object.keys(LIMIT_LABELS);
const FEATURE_KEYS = ["chat", "crm", "catalog", "takeover", "stats", "tasks", "kanban"];

export default function AdminPlanDetailPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const [plan, setPlan] = useState<PlanDetail | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [status, setStatus] = useState("");
  const [stripeProductId, setStripeProductId] = useState("");
  const [stripePriceId, setStripePriceId] = useState("");
  const [features, setFeatures] = useState<Record<string, boolean>>({});
  const [limits, setLimits] = useState<Record<string, number>>({});
  const [loading, setLoading] = useState(true);
  const [savingBasic, setSavingBasic] = useState(false);
  const [savingFeatures, setSavingFeatures] = useState(false);
  const [savingLimits, setSavingLimits] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    setError(null);
    getPlan(id)
      .then((data) => {
        if (!cancelled) {
          setPlan(data);
          setName(data.name ?? "");
          setDescription(data.description ?? "");
          setStatus(data.status ?? "active");
          setStripeProductId(data.stripe_product_id ?? "");
          setStripePriceId(data.stripe_price_id ?? "");
          setFeatures(data.features ?? {});
          const defaultLimits: Record<string, number> = {};
          LIMIT_KEYS.forEach((k) => { defaultLimits[k] = 0; });
          setLimits({ ...defaultLimits, ...(data.limits ?? {}) });
        }
      })
      .catch((e: Error) => { if (!cancelled) setError(e?.message || "Erro ao carregar plano"); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [id]);

  const handleSaveBasic = () => {
    if (!id) return;
    setSavingBasic(true);
    setError(null);
    setSuccess(null);
    updatePlan(id, {
      name: name || undefined,
      description: description || undefined,
      status: status || undefined,
      stripe_product_id: stripeProductId || null,
      stripe_price_id: stripePriceId || null,
    })
      .then((updated) => {
        setPlan(updated);
        setSuccess("Dados salvos.");
      })
      .catch((e: Error) => setError(e?.message || "Erro ao salvar"))
      .finally(() => setSavingBasic(false));
  };

  const handleSaveFeatures = () => {
    if (!id) return;
    setSavingFeatures(true);
    setError(null);
    setSuccess(null);
    updatePlanFeatures(id, { features })
      .then((res) => {
        setFeatures(res.features);
        setSuccess("Features salvas.");
      })
      .catch((e: Error) => setError(e?.message || "Erro ao salvar"))
      .finally(() => setSavingFeatures(false));
  };

  const handleSaveLimits = () => {
    if (!id) return;
    setSavingLimits(true);
    setError(null);
    setSuccess(null);
    updatePlanLimits(id, { limits })
      .then((res) => {
        setLimits(res.limits);
        setSuccess("Limites salvos.");
      })
      .catch((e: Error) => setError(e?.message || "Erro ao salvar"))
      .finally(() => setSavingLimits(false));
  };

  if (loading) return <div className="internal-page"><p style={{ color: "var(--muted)" }}>Carregando...</p></div>;
  if (error && !plan) {
    const is403 = error.includes("403") || error.toLowerCase().includes("forbidden");
    return (
      <div className="internal-page">
        <div role="alert" style={{ padding: 16, borderRadius: 12, background: "var(--danger-soft)", color: "var(--danger)" }}>
          {is403 ? "Acesso negado." : error}
        </div>
        <button type="button" className="btn soft" style={{ marginTop: 16 }} onClick={() => navigate("/profile")}>
          Voltar
        </button>
      </div>
    );
  }
  if (!plan) return null;

  return (
    <div className="internal-page">
      <div className="internal-page-header">
        <Link to="/profile">← Minha conta</Link>
      </div>
      <h1 className="internal-page-title">{plan.name}</h1>
      <p className="internal-page-subtitle" style={{ marginBottom: 20 }}>Key: <code style={{ background: "var(--panel)", padding: "2px 6px", borderRadius: 4 }}>{plan.key}</code> (não editável)</p>

      {error && <div role="alert" style={{ marginBottom: 16, padding: 12, borderRadius: 10, background: "var(--danger-soft)", color: "var(--danger)" }}>{error}</div>}
      {success && <div style={{ marginBottom: 16, padding: 12, borderRadius: 10, background: "var(--primary-soft)", color: "var(--primary-color)" }}>{success}</div>}

      <section style={{ marginBottom: 28, padding: 16, borderRadius: 12, background: "var(--panel)", border: "1px solid var(--border)" }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>Dados básicos</h2>
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <label style={{ fontSize: 13 }}>Nome <input type="text" value={name} onChange={(e) => setName(e.target.value)} style={{ marginLeft: 8, padding: "6px 10px", width: 280, borderRadius: 6, border: "1px solid var(--border)" }} /></label>
          <label style={{ fontSize: 13 }}>Descrição <input type="text" value={description} onChange={(e) => setDescription(e.target.value)} style={{ marginLeft: 8, padding: "6px 10px", width: 360, borderRadius: 6, border: "1px solid var(--border)" }} /></label>
          <label style={{ fontSize: 13 }}>Status <select value={status} onChange={(e) => setStatus(e.target.value)} style={{ marginLeft: 8, padding: "6px 10px", borderRadius: 6, border: "1px solid var(--border)" }}><option value="active">active</option><option value="inactive">inactive</option></select></label>
          <label style={{ fontSize: 13 }}>Stripe Product ID <input type="text" value={stripeProductId} onChange={(e) => setStripeProductId(e.target.value)} placeholder="prod_xxx" style={{ marginLeft: 8, padding: "6px 10px", width: 280, borderRadius: 6, border: "1px solid var(--border)" }} /></label>
          <label style={{ fontSize: 13 }}>Stripe Price ID <input type="text" value={stripePriceId} onChange={(e) => setStripePriceId(e.target.value)} placeholder="price_xxx" style={{ marginLeft: 8, padding: "6px 10px", width: 280, borderRadius: 6, border: "1px solid var(--border)" }} /></label>
        </div>
        <button type="button" className="btn" onClick={handleSaveBasic} disabled={savingBasic} style={{ marginTop: 12 }}>{savingBasic ? "Salvando..." : "Salvar dados"}</button>
      </section>

      <section style={{ marginBottom: 28, padding: 16, borderRadius: 12, background: "var(--panel)", border: "1px solid var(--border)" }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>Features</h2>
        <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
          {FEATURE_KEYS.map((key) => (
            <li key={key} style={{ padding: "8px 0", borderBottom: "1px solid var(--border)", display: "flex", alignItems: "center", gap: 12 }}>
              <span style={{ minWidth: 100 }}>{key}</span>
              <input type="checkbox" checked={!!features[key]} onChange={() => setFeatures((p) => ({ ...p, [key]: !p[key] }))} style={{ width: 20, height: 20, accentColor: "var(--brand)" }} />
            </li>
          ))}
        </ul>
        <button type="button" className="btn" onClick={handleSaveFeatures} disabled={savingFeatures} style={{ marginTop: 12 }}>{savingFeatures ? "Salvando..." : "Salvar features"}</button>
      </section>

      <section style={{ marginBottom: 28, padding: 16, borderRadius: 12, background: "var(--panel)", border: "1px solid var(--border)" }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>Limites</h2>
        <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
          {LIMIT_KEYS.map((key) => (
            <li key={key} style={{ padding: "8px 0", borderBottom: "1px solid var(--border)", display: "flex", alignItems: "center", gap: 12 }}>
              <span style={{ minWidth: 180 }}>{LIMIT_LABELS[key]}</span>
              <input type="number" min={0} value={limits[key] ?? 0} onChange={(e) => setLimits((p) => ({ ...p, [key]: parseInt(e.target.value, 10) || 0 }))} style={{ padding: "6px 10px", width: 120, borderRadius: 6, border: "1px solid var(--border)" }} />
            </li>
          ))}
        </ul>
        <button type="button" className="btn" onClick={handleSaveLimits} disabled={savingLimits} style={{ marginTop: 12 }}>{savingLimits ? "Salvando..." : "Salvar limites"}</button>
      </section>

    </div>
  );
}
