import React, { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  getTenants,
  createTenant,
  getPlans,
  type TenantAdminListItem,
  type TenantCreateBody,
  type PlanListItem,
} from "../lib/api";
import { HelpTooltip } from "../components/HelpTooltip";

export default function AdminTenantsPage() {
  const [tenants, setTenants] = useState<TenantAdminListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [plans, setPlans] = useState<PlanListItem[]>([]);
  const [createName, setCreateName] = useState("");
  const [createSlug, setCreateSlug] = useState("");
  const [createPlanKey, setCreatePlanKey] = useState("starter");
  const [createAdminEmail, setCreateAdminEmail] = useState("");
  const [createAdminPassword, setCreateAdminPassword] = useState("");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [createSuccess, setCreateSuccess] = useState(false);
  const navigate = useNavigate();

  const refetch = () => {
    getTenants().then(setTenants).catch(() => {});
  };

  useEffect(() => {
    let cancelled = false;
    setError(null);
    getTenants()
      .then((data) => {
        if (!cancelled) setTenants(data);
      })
      .catch((e: Error) => {
        if (!cancelled) setError(e?.message || "Erro ao carregar tenants");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (showCreateModal && plans.length === 0) {
      getPlans().then(setPlans).catch(() => setPlans([]));
    }
  }, [showCreateModal, plans.length]);

  const openCreateModal = () => {
    setShowCreateModal(true);
    setCreateName("");
    setCreateSlug("");
    setCreatePlanKey(plans[0]?.key ?? "starter");
    setCreateAdminEmail("");
    setCreateAdminPassword("");
    setCreateError(null);
    setCreateSuccess(false);
  };

  const handleCreateTenant = () => {
    const name = createName.trim();
    const slug = createSlug.trim().toLowerCase().replace(/\s+/g, "-") || name.toLowerCase().replace(/\s+/g, "-");
    if (!name) {
      setCreateError("Nome é obrigatório.");
      return;
    }
    setCreating(true);
    setCreateError(null);
    const payload: TenantCreateBody = {
      name,
      slug: slug || name.toLowerCase().replace(/\s+/g, "-"),
      plan_key: createPlanKey || "starter",
    };
    if (createAdminEmail.trim()) {
      payload.admin_email = createAdminEmail.trim().toLowerCase();
      payload.admin_password = createAdminPassword;
      if (!payload.admin_password) {
        setCreateError("Senha do admin é obrigatória quando e-mail é informado.");
        setCreating(false);
        return;
      }
    }
    createTenant(payload)
      .then(() => {
        setShowCreateModal(false);
        setCreateSuccess(true);
        refetch();
        setTimeout(() => setCreateSuccess(false), 5000);
      })
      .catch((e: Error) => {
        const msg = e?.message || "";
        setCreateError(msg.trim() || "Erro ao criar tenant. Verifique nome, slug e e-mail e tente novamente.");
      })
      .finally(() => setCreating(false));
  };

  if (loading) {
    return (
      <div className="internal-page">
        <p style={{ color: "var(--muted)" }}>Carregando...</p>
      </div>
    );
  }

  if (error) {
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
          {is403 ? "Acesso negado. Apenas administrador pode acessar." : error}
        </div>
        <button
          type="button"
          className="btn soft"
          style={{ marginTop: 16 }}
          onClick={() => (is403 ? navigate("/profile") : setError(null))}
        >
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
      <h1 className="internal-page-title">Workspaces (tenants)</h1>
      <p className="internal-page-subtitle" style={{ marginBottom: 20 }}>
        Selecione um workspace para editar módulos, plano e configurações de operação.
      </p>
      <div style={{ marginBottom: 16, display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        <button type="button" className="btn primary" onClick={openCreateModal} disabled={creating}>
          {creating ? "Criando…" : "Criar tenant"}
        </button>
        {createSuccess && (
          <span style={{ color: "var(--primary-color)", fontSize: 14, fontWeight: 500 }}>Tenant criado com sucesso.</span>
        )}
      </div>
      {showCreateModal && (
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
          onClick={() => !creating && setShowCreateModal(false)}
        >
          <div
            style={{
              background: "var(--panel)",
              borderRadius: 12,
              padding: 24,
              maxWidth: 420,
              width: "100%",
              border: "1px solid var(--border)",
              boxShadow: "0 8px 24px rgba(0,0,0,0.15)",
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <h2 style={{ margin: "0 0 16px", fontSize: 18 }}>Criar tenant</h2>
            {createError && (
              <p style={{ color: "var(--danger)", marginBottom: 12, fontSize: 14 }}>{createError}</p>
            )}
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <label>
                <span style={{ display: "block", marginBottom: 4, fontSize: 14 }}>Nome do workspace</span>
                <input
                  type="text"
                  value={createName}
                  onChange={(e) => setCreateName(e.target.value)}
                  placeholder="Nome do tenant"
                  style={{ width: "100%", padding: 8, borderRadius: 8, border: "1px solid var(--border)" }}
                />
              </label>
              <label>
                <span style={{ display: "block", marginBottom: 4, fontSize: 14 }}>
                  Slug{" "}
                  <HelpTooltip text="Identificador único do workspace. Usado internamente e em URLs. Use apenas letras minúsculas, números e hífen." />
                </span>
                <input
                  type="text"
                  value={createSlug}
                  onChange={(e) => setCreateSlug(e.target.value)}
                  placeholder="slug-unico"
                  style={{ width: "100%", padding: 8, borderRadius: 8, border: "1px solid var(--border)" }}
                />
              </label>
              <label>
                <span style={{ display: "block", marginBottom: 4, fontSize: 14 }}>Plano</span>
                <select
                  value={createPlanKey}
                  onChange={(e) => setCreatePlanKey(e.target.value)}
                  style={{ width: "100%", padding: 8, borderRadius: 8, border: "1px solid var(--border)" }}
                >
                  {plans.map((p) => (
                    <option key={p.id} value={p.key}>
                      {p.name} ({p.key})
                    </option>
                  ))}
                  {plans.length === 0 && <option value="starter">Starter</option>}
                </select>
              </label>
              <label>
                <span style={{ display: "block", marginBottom: 4, fontSize: 14 }}>E-mail do admin (opcional)</span>
                <input
                  type="email"
                  value={createAdminEmail}
                  onChange={(e) => setCreateAdminEmail(e.target.value)}
                  placeholder="admin@empresa.com"
                  style={{ width: "100%", padding: 8, borderRadius: 8, border: "1px solid var(--border)" }}
                />
              </label>
              <label>
                <span style={{ display: "block", marginBottom: 4, fontSize: 14 }}>Senha do admin (se informar e-mail)</span>
                <input
                  type="password"
                  value={createAdminPassword}
                  onChange={(e) => setCreateAdminPassword(e.target.value)}
                  placeholder="••••••••"
                  style={{ width: "100%", padding: 8, borderRadius: 8, border: "1px solid var(--border)" }}
                />
              </label>
            </div>
            <div style={{ marginTop: 20, display: "flex", gap: 8, justifyContent: "flex-end" }}>
              <button
                type="button"
                className="btn soft"
                onClick={() => !creating && setShowCreateModal(false)}
                disabled={creating}
              >
                Cancelar
              </button>
              <button type="button" className="btn primary" onClick={handleCreateTenant} disabled={creating}>
                {creating ? "Criando…" : "Criar"}
              </button>
            </div>
          </div>
        </div>
      )}
      <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: 8 }}>
        {tenants.map((t) => (
          <li key={t.id}>
            <Link
              to={`/admin/tenants/${t.id}`}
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
              <span style={{ marginRight: 8 }}>{t.name}</span>
              <span style={{ color: "var(--muted)", fontWeight: 500, fontSize: 14 }}>({t.slug})</span>
            </Link>
          </li>
        ))}
      </ul>
      {tenants.length === 0 && (
        <p style={{ color: "var(--muted)", marginTop: 16 }}>Nenhum tenant encontrado.</p>
      )}
    </div>
  );
}
