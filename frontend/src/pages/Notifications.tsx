import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getNotificationsMe, markNotificationRead, type InternalNotificationOut } from "../lib/api";

export default function NotificationsPage() {
  const [list, setList] = useState<InternalNotificationOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = () => {
    setError(null);
    getNotificationsMe(20)
      .then(setList)
      .catch((e: Error) => setError(e?.message || "Erro ao carregar"))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
  }, []);

  const handleMarkRead = (id: number) => {
    markNotificationRead(id)
      .then(() => setList((prev) => prev.map((n) => (n.id === id ? { ...n, read: true } : n))))
      .catch((e: Error) => setError(e?.message || "Erro ao marcar como lida"));
  };

  const formatDate = (s: string) => {
    try {
      return new Date(s).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
    } catch {
      return s;
    }
  };

  const levelBg = (level: string) => {
    if (level === "critical") return "var(--danger-soft)";
    if (level === "warning") return "var(--warning-soft, #fef3c7)";
    return "var(--primary-soft)";
  };

  const levelLabel = (level: string) => {
    if (level === "critical") return "Crítico";
    if (level === "warning") return "Atenção";
    if (level === "info") return "Informativo";
    return level;
  };

  if (loading) {
    return <div className="internal-page"><p style={{ color: "var(--muted)" }}>Carregando...</p></div>;
  }

  return (
    <div className="internal-page">
      <div className="internal-page-header">
        <Link to="/profile">← Minha conta</Link>
      </div>
      <h1 className="internal-page-title">Notificações</h1>
      <p className="internal-page-subtitle" style={{ marginBottom: 24 }}>
        Alertas operacionais do seu workspace (limites, falhas de envio, avisos importantes).
      </p>

      {error && (
        <div role="alert" style={{ marginBottom: 16, padding: 12, borderRadius: 10, background: "var(--danger-soft)", color: "var(--danger)" }}>
          {error}
        </div>
      )}

      {list.length === 0 ? (
        <p style={{ color: "var(--muted)" }}>
          Nenhuma notificação por enquanto. Quando houver alertas ou eventos importantes, eles aparecerão aqui.
        </p>
      ) : (
        <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: 12 }}>
          {list
            .slice()
            .sort((a, b) => Number(a.read) - Number(b.read))
            .map((n) => (
            <li
              key={n.id}
              style={{
                padding: 14,
                borderRadius: 10,
                border: "1px solid var(--border)",
                background: n.read ? "var(--panel)" : levelBg(n.level),
                borderLeftWidth: 4,
                borderLeftColor: n.level === "critical" ? "var(--danger)" : n.level === "warning" ? "var(--warning, #b45309)" : "var(--primary-color)",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
                <div>
                  <span style={{ fontSize: 11, textTransform: "uppercase", opacity: 0.9 }}>
                    <strong>{levelLabel(n.level)}</strong>
                    {!n.read && (
                      <span style={{ marginLeft: 6, fontSize: 10, color: "var(--warning, #b45309)" }}>· Não lida</span>
                    )}
                  </span>
                  <h3 style={{ margin: "4px 0 6px", fontSize: 15, fontWeight: 600 }}>{n.title}</h3>
                  <p style={{ margin: 0, fontSize: 14, color: "var(--text)", whiteSpace: "pre-wrap" }}>{n.message}</p>
                  <p style={{ margin: "8px 0 0", fontSize: 12, color: "var(--muted)" }}>{formatDate(n.created_at)}</p>
                </div>
                {!n.read && (
                  <button
                    type="button"
                    className="btn soft"
                    onClick={() => handleMarkRead(n.id)}
                    style={{ padding: "6px 10px", fontSize: 12, flexShrink: 0 }}
                  >
                    Marcar lida
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
