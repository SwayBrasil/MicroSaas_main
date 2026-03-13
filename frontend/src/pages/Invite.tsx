import React, { useEffect, useState } from "react";
import { useParams, useNavigate } from "react-router-dom";
import { getInviteByToken, acceptInvite, getMe } from "../lib/api";

export default function InvitePage() {
  const { token } = useParams<{ token: string }>();
  const navigate = useNavigate();
  const [data, setData] = useState<{ tenant_name: string; email: string; role: string; valid: boolean } | null>(null);
  const [loading, setLoading] = useState(true);
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) {
      setLoading(false);
      setData(null);
      return;
    }
    getInviteByToken(token)
      .then((res) => setData({ tenant_name: res.tenant_name, email: res.email, role: res.role, valid: res.valid }))
      .catch(() => setData(null))
      .finally(() => setLoading(false));
  }, [token]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!token || !password.trim() || submitting) return;
    setError(null);
    setSubmitting(true);
    try {
      const res = await acceptInvite(token, { password: password.trim() });
      if (res.token) {
        localStorage.setItem("token", res.token);
        const me = await getMe();
        const hasStats = me?.features?.stats === true;
        navigate(hasStats ? "/dashboard" : "/chat", { replace: true });
        window.location.reload();
      }
    } catch (e: any) {
      setError(e?.message || "Erro ao criar conta. Tente novamente.");
    } finally {
      setSubmitting(false);
    }
  }

  if (loading) {
    return (
      <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", background: "var(--bg)", color: "var(--text)" }}>
        <p>Carregando convite...</p>
      </div>
    );
  }

  if (!data || !data.valid) {
    return (
      <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 24, background: "var(--bg)", color: "var(--text)" }}>
        <div style={{ maxWidth: 400, textAlign: "center" }}>
          <h1 style={{ fontSize: 20, marginBottom: 12 }}>Convite inválido ou expirado</h1>
          <p style={{ color: "var(--muted)", marginBottom: 24 }}>Este link já foi utilizado ou passou do prazo. Peça um novo convite ao administrador.</p>
          <a href="/#/login" style={{ color: "var(--brand)", textDecoration: "none" }}>Ir para o login</a>
        </div>
      </div>
    );
  }

  return (
    <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 24, background: "var(--bg)", color: "var(--text)" }}>
      <div className="card" style={{ width: "100%", maxWidth: 400, padding: 24, borderRadius: 16 }}>
        <h1 style={{ fontSize: 20, marginBottom: 8 }}>Aceitar convite</h1>
        <p style={{ color: "var(--muted)", marginBottom: 20 }}>
          Você foi convidado para <strong>{data.tenant_name || "o tenant"}</strong> como <strong>{data.role}</strong>.
        </p>
        <p style={{ fontSize: 14, marginBottom: 16 }}>E-mail: <strong>{data.email}</strong></p>
        <form onSubmit={handleSubmit}>
          <label style={{ display: "block", marginBottom: 8, fontSize: 14 }}>Defina sua senha</label>
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Senha"
            required
            minLength={6}
            style={{
              width: "100%",
              padding: "10px 12px",
              borderRadius: 8,
              border: "1px solid var(--border)",
              background: "var(--panel)",
              color: "var(--text)",
              marginBottom: 16,
              boxSizing: "border-box",
            }}
          />
          {error && <p style={{ color: "var(--danger)", fontSize: 13, marginBottom: 12 }}>{error}</p>}
          <button type="submit" className="btn" disabled={submitting || !password.trim()} style={{ width: "100%", padding: "10px 16px" }}>
            {submitting ? "Criando conta..." : "Criar conta e entrar"}
          </button>
        </form>
      </div>
    </div>
  );
}
