// frontend/src/pages/Settings.tsx — Self-service do tenant (Fase 17)
import React, { useEffect, useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { useAuth } from "../auth";
import {
  getTenantSettings,
  updateTenantSettings,
  testTenantEmail,
  type TenantSettingsResponse,
} from "../lib/api";
import { HelpTooltip } from "../components/HelpTooltip";

export default function SettingsPage() {
  const { is_tenant_admin, is_platform_admin, refreshMe } = useAuth();
  const [settings, setSettings] = useState<TenantSettingsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testingEmail, setTestingEmail] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);
  const [testEmailResult, setTestEmailResult] = useState<"success" | "error" | null>(null);
  const [form, setForm] = useState<Partial<TenantSettingsResponse> & { smtp_password?: string }>({});

  useEffect(() => {
    if (!is_tenant_admin) {
      setLoading(false);
      return;
    }
    getTenantSettings()
      .then((data) => {
        setSettings(data);
        setForm({
          brand_name: data.brand_name ?? "",
          brand_logo_url: data.brand_logo_url ?? "",
          primary_color: data.primary_color ?? "",
          secondary_color: data.secondary_color ?? "",
          smtp_host: data.smtp_host ?? "",
          smtp_port: data.smtp_port ?? undefined,
          smtp_user: data.smtp_user ?? "",
          smtp_from: data.smtp_from ?? "",
          smtp_enabled: data.smtp_enabled ?? false,
          timezone: data.timezone ?? "",
          language: data.language ?? "",
          notifications_enabled: data.notifications_enabled ?? true,
          default_agent_prompt: data.default_agent_prompt ?? "",
          agent_response_style: data.agent_response_style ?? "",
          agent_temperature: data.agent_temperature ?? undefined,
        });
      })
      .catch((e: Error) => setError(e?.message || "Erro ao carregar"))
      .finally(() => setLoading(false));
  }, [is_tenant_admin]);

  const handleSave = () => {
    setSaving(true);
    setError(null);
    setSuccess(false);
    const payload: Record<string, unknown> = { ...form };
    if (payload.smtp_password === "") delete payload.smtp_password;
    updateTenantSettings(payload as Partial<TenantSettingsResponse> & { smtp_password?: string })
      .then((data) => {
        setSettings(data);
        setSuccess(true);
        refreshMe().catch(() => {}); // atualiza branding no header/título sem recarregar a página
      })
      .catch((e: Error) => setError(e?.message || "Erro ao salvar"))
      .finally(() => setSaving(false));
  };

  const handleTestEmail = () => {
    setTestingEmail(true);
    setError(null);
    setTestEmailResult(null);
    testTenantEmail()
      .then((res) => {
        if (res.success) setTestEmailResult("success");
        else {
          setError(res.error || "Falha no envio.");
          setTestEmailResult("error");
        }
      })
      .catch((e: Error) => {
        setError(e?.message || "Erro");
        setTestEmailResult("error");
      })
      .finally(() => setTestingEmail(false));
  };

  if (!is_tenant_admin && !is_platform_admin) {
    return <Navigate to="/dashboard" replace />;
  }
  if (!is_tenant_admin) {
    return (
      <div className="internal-page">
        <p style={{ color: "var(--muted)" }}>Acesso restrito a administradores do tenant.</p>
        <div className="internal-page-header">
          <Link to="/profile">← Minha conta</Link>
        </div>
      </div>
    );
  }

  if (loading) {
    return <div className="internal-page"><p style={{ color: "var(--muted)" }}>Carregando…</p></div>;
  }

  return (
    <div className="internal-page">
      <div className="internal-page-header">
        <Link to="/profile">← Minha conta</Link>
      </div>
      <h1 className="internal-page-title" style={{ marginBottom: 8 }}>Configurações do tenant</h1>
      <p className="small" style={{ color: "var(--muted)", marginBottom: 12 }}>
        As configurações de branding são aplicadas apenas ao <strong>tenant atual</strong>. Cada workspace possui seu próprio branding.
      </p>
      <p className="small" style={{ color: "var(--muted)", marginBottom: 24 }}>
        Branding e SMTP fazem parte da prontidão do workspace. Confira em <strong>Este tenant</strong> o checklist de go-live.
      </p>
      {error && <p style={{ color: "var(--danger)", marginBottom: 16 }}>{error}</p>}
      {success && <p style={{ color: "var(--primary-color)", marginBottom: 16 }}>Salvo com sucesso.</p>}

      <section style={{ marginBottom: 24 }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>Configurações de branding</h2>
        <p className="small" style={{ color: "var(--muted)", marginBottom: 12 }}>
          Nome da marca, logo e cores são usados no título da página, no header e no tema. As alterações aparecem ao salvar (sem recarregar).
        </p>
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <label style={{ fontSize: 13 }}>
            Nome da marca{" "}
            <HelpTooltip text="Nome que aparece no cabeçalho e em partes da interface. Use o nome pelo qual o cliente conhece sua empresa." />
            <input value={form.brand_name ?? ""} onChange={(e) => setForm({ ...form, brand_name: e.target.value })} style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }} />
          </label>
          <label style={{ fontSize: 13 }}>
            URL do logo{" "}
            <HelpTooltip text="Endereço da imagem do logo (https://...). Use uma imagem leve para carregar rápido." />
            <input value={form.brand_logo_url ?? ""} onChange={(e) => setForm({ ...form, brand_logo_url: e.target.value })} style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }} />
          </label>
          <label style={{ fontSize: 13 }}>
            Cor principal{" "}
            <HelpTooltip text="Cor usada em botões, destaques e elementos principais da interface. Ex.: #6366f1." />
            <input value={form.primary_color ?? ""} onChange={(e) => setForm({ ...form, primary_color: e.target.value })} placeholder="#6366f1" style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }} />
          </label>
          <label style={{ fontSize: 13 }}>
            Cor secundária{" "}
            <HelpTooltip text="Cor complementar usada em detalhes da interface. Opcional." />
            <input value={form.secondary_color ?? ""} onChange={(e) => setForm({ ...form, secondary_color: e.target.value })} style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }} />
          </label>
        </div>
      </section>

      <section style={{ marginBottom: 24 }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>Configurações de e-mail (SMTP)</h2>
        <p className="small" style={{ color: "var(--muted)", marginBottom: 12 }}>
          Usado para envio de convites por e-mail e notificações. Configure e teste antes de convidar usuários.
        </p>
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <label style={{ fontSize: 13 }}>
            Servidor SMTP{" "}
            <HelpTooltip text="Endereço do servidor de e-mail usado para enviar convites e notificações." />
            <input value={form.smtp_host ?? ""} onChange={(e) => setForm({ ...form, smtp_host: e.target.value })} style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }} />
          </label>
          <label style={{ fontSize: 13 }}>
            Porta
            <input type="number" value={form.smtp_port ?? 587} onChange={(e) => setForm({ ...form, smtp_port: parseInt(e.target.value, 10) || undefined })} style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }} />
          </label>
          <label style={{ fontSize: 13 }}>
            Usuário
            <input value={form.smtp_user ?? ""} onChange={(e) => setForm({ ...form, smtp_user: e.target.value })} style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }} />
          </label>
          <label style={{ fontSize: 13 }}>
            Senha (deixe em branco para manter)
            <input type="password" value={form.smtp_password ?? ""} onChange={(e) => setForm({ ...form, smtp_password: e.target.value })} placeholder="••••••••" style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }} />
          </label>
          <label style={{ fontSize: 13 }}>
            E-mail remetente{" "}
            <HelpTooltip text="Endereço que aparecerá como remetente nos e-mails enviados pela plataforma." />
            <input value={form.smtp_from ?? ""} onChange={(e) => setForm({ ...form, smtp_from: e.target.value })} style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }} />
          </label>
          <label style={{ fontSize: 13, display: "flex", alignItems: "center", gap: 8 }}>
            <input type="checkbox" checked={form.smtp_enabled ?? false} onChange={(e) => setForm({ ...form, smtp_enabled: e.target.checked })} />
            SMTP habilitado{" "}
            <span style={{ fontSize: 11, color: "var(--muted)" }}>(permite envio de convites e e-mails do workspace)</span>
          </label>
          <button type="button" className="btn soft" onClick={handleTestEmail} disabled={testingEmail} style={{ alignSelf: "flex-start" }}>{testingEmail ? "Enviando…" : "Testar envio de e-mail"}</button>
          {testEmailResult === "success" && <span style={{ fontSize: 13, color: "var(--primary-color)" }}>E-mail de teste enviado. Verifique a caixa de entrada.</span>}
        </div>
      </section>

      <section style={{ marginBottom: 24 }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>Preferências operacionais</h2>
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <label style={{ fontSize: 13 }}>Fuso horário <input value={form.timezone ?? ""} onChange={(e) => setForm({ ...form, timezone: e.target.value })} placeholder="America/Sao_Paulo" style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }} /></label>
          <label style={{ fontSize: 13 }}>Idioma <input value={form.language ?? ""} onChange={(e) => setForm({ ...form, language: e.target.value })} placeholder="pt" style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }} /></label>
          <label style={{ fontSize: 13, display: "flex", alignItems: "center", gap: 8 }}>
            <input type="checkbox" checked={form.notifications_enabled ?? true} onChange={(e) => setForm({ ...form, notifications_enabled: e.target.checked })} />
            Notificações habilitadas
          </label>
        </div>
      </section>

      <section style={{ marginBottom: 24 }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>Configurações do agente</h2>
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <label style={{ fontSize: 13 }}>
            Instruções padrão do agente{" "}
            <HelpTooltip text="Texto que orienta o comportamento do agente em todas as conversas deste workspace." />
            <textarea value={form.default_agent_prompt ?? ""} onChange={(e) => setForm({ ...form, default_agent_prompt: e.target.value })} rows={3} style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }} />
          </label>
          <label style={{ fontSize: 13 }}>
            Estilo de resposta
            <input value={form.agent_response_style ?? ""} onChange={(e) => setForm({ ...form, agent_response_style: e.target.value })} placeholder="ex.: formal, amigável" style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }} />
          </label>
          <label style={{ fontSize: 13 }}>
            Criatividade das respostas (0–100){" "}
            <HelpTooltip text="Quanto maior o valor, mais livres e variadas as respostas do agente. Valores baixos deixam o agente mais direto." />
            <input type="number" min={0} max={100} value={form.agent_temperature ?? ""} onChange={(e) => setForm({ ...form, agent_temperature: e.target.value ? parseInt(e.target.value, 10) : undefined })} style={{ display: "block", marginTop: 4, padding: 8, width: "100%", boxSizing: "border-box", borderRadius: 6, border: "1px solid var(--border)", background: "var(--panel)", color: "var(--text)" }} />
          </label>
        </div>
      </section>

      <button type="button" className="btn" onClick={handleSave} disabled={saving} style={{ padding: "10px 20px" }}>{saving ? "Salvando…" : "Salvar configurações"}</button>
    </div>
  );
}
