import React, { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { getAuditList, type AuditLogOut } from "../lib/api";

export default function AdminAuditPage() {
  const [searchParams] = useSearchParams();
  const tenantIdParam = searchParams.get("tenant_id");
  const [list, setList] = useState<AuditLogOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setError(null);
    const tenant_id = tenantIdParam ? parseInt(tenantIdParam, 10) : undefined;
    getAuditList({ tenant_id: Number.isNaN(tenant_id as number) ? undefined : tenant_id, limit: 100 })
      .then(setList)
      .catch((e: Error) => setError(e?.message || "Erro ao carregar"))
      .finally(() => setLoading(false));
  }, [tenantIdParam]);

  const formatDate = (s: string) => {
    try {
      return new Date(s).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
    } catch {
      return s;
    }
  };

  if (loading) {
    return <div className="internal-page"><p style={{ color: "var(--muted)" }}>Carregando...</p></div>;
  }

  const is403 = error?.includes("403") || error?.toLowerCase().includes("forbidden");

  return (
    <div className="internal-page">
      <div className="internal-page-header">
        <Link to="/profile">← Minha conta</Link>
      </div>
      <h1 className="internal-page-title">Auditoria</h1>
      <p className="internal-page-subtitle" style={{ marginBottom: 24 }}>
        Eventos administrativos e operacionais. Ordenado por data (mais recente primeiro).
      </p>

      {error && (
        <div role="alert" style={{ marginBottom: 16, padding: 12, borderRadius: 10, background: "var(--danger-soft)", color: "var(--danger)" }}>
          {is403 ? "Acesso negado." : error}
        </div>
      )}

      {!error && list.length === 0 && <p style={{ color: "var(--muted)" }}>Nenhum evento.</p>}

      {!error && list.length > 0 && (
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
            <thead>
              <tr style={{ borderBottom: "2px solid var(--border)", textAlign: "left" }}>
                <th style={{ padding: "8px 10px" }}>Data</th>
                <th style={{ padding: "8px 10px" }}>Action</th>
                <th style={{ padding: "8px 10px" }}>Resource</th>
                <th style={{ padding: "8px 10px" }}>Mensagem</th>
                <th style={{ padding: "8px 10px" }}>Payload</th>
              </tr>
            </thead>
            <tbody>
              {list.map((row) => (
                <tr key={row.id} style={{ borderBottom: "1px solid var(--border)" }}>
                  <td style={{ padding: "8px 10px", whiteSpace: "nowrap", color: "var(--muted)" }}>{formatDate(row.created_at)}</td>
                  <td style={{ padding: "8px 10px" }}><code style={{ background: "var(--panel)", padding: "2px 6px", borderRadius: 4 }}>{row.action}</code></td>
                  <td style={{ padding: "8px 10px" }}>{row.resource_type}{row.resource_id != null ? ` #${row.resource_id}` : ""}</td>
                  <td style={{ padding: "8px 10px", maxWidth: 280 }}>{row.message ?? "—"}</td>
                  <td style={{ padding: "8px 10px", maxWidth: 200 }}>
                    {row.payload ? <pre style={{ margin: 0, fontSize: 11, overflow: "auto", maxHeight: 60 }}>{JSON.stringify(row.payload)}</pre> : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

    </div>
  );
}
