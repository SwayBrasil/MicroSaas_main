import React, { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { getPlans, type PlanListItem } from "../lib/api";

export default function AdminPlansPage() {
  const [plans, setPlans] = useState<PlanListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();

  useEffect(() => {
    let cancelled = false;
    setError(null);
    getPlans()
      .then((data) => { if (!cancelled) setPlans(data); })
      .catch((e: Error) => { if (!cancelled) setError(e?.message || "Erro ao carregar planos"); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  if (loading) return <div className="internal-page"><p style={{ color: "var(--muted)" }}>Carregando...</p></div>;
  if (error) {
    const is403 = error.includes("403") || error.toLowerCase().includes("forbidden");
    return (
      <div className="internal-page">
        <div role="alert" style={{ padding: 16, borderRadius: 12, background: "var(--danger-soft)", color: "var(--danger)" }}>
          {is403 ? "Acesso negado." : error}
        </div>
        <button type="button" className="btn soft" style={{ marginTop: 16 }} onClick={() => (is403 ? navigate("/profile") : setError(null))}>
          {is403 ? "Voltar" : "Tentar novamente"}
        </button>
      </div>
    );
  }

  return (
    <div className="internal-page">
      <div className="internal-page-header">
        <Link to="/profile">← Minha conta</Link>
      </div>
      <h1 className="internal-page-title">Planos</h1>
      <p className="internal-page-subtitle" style={{ marginBottom: 20 }}>
        Planos disponíveis na plataforma. Associe um plano ao tenant em Administrar tenants.
      </p>
      <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: 8 }}>
        {plans.map((p) => (
          <li key={p.id}>
            <Link
              to={`/admin/plans/${p.id}`}
              style={{
                display: "block",
                padding: "14px 16px",
                borderRadius: 12,
                background: "var(--panel)",
                border: "1px solid var(--border)",
                color: "var(--text)",
                textDecoration: "none",
                fontWeight: 600,
              }}
            >
              <span style={{ marginRight: 8 }}>{p.name}</span>
              <span style={{ color: "var(--muted)", fontWeight: 500, fontSize: 14 }}>({p.key})</span>
              {p.status !== "active" && <span style={{ marginLeft: 8, fontSize: 12, color: "var(--muted)" }}>— {p.status}</span>}
            </Link>
          </li>
        ))}
      </ul>
      {plans.length === 0 && <p style={{ color: "var(--muted)", marginTop: 16 }}>Nenhum plano encontrado.</p>}
    </div>
  );
}
