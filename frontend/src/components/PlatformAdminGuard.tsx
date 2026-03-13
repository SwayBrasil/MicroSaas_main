import React, { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth";

type Props = {
  fallback?: string;
  children: React.ReactNode;
};

/**
 * Redireciona para fallback (ex.: /chat) quando o usuário não é platform_admin.
 * Usado nas rotas /admin/tenants, /admin/plans, /admin/audit.
 */
export function PlatformAdminGuard({ fallback = "/dashboard", children }: Props) {
  const { is_platform_admin, loading } = useAuth();
  const navigate = useNavigate();

  useEffect(() => {
    if (!loading && !is_platform_admin) {
      navigate(fallback, { replace: true });
    }
  }, [loading, is_platform_admin, fallback, navigate]);

  if (loading) {
    return <div style={{ padding: 24, color: "var(--muted)" }}>Carregando...</div>;
  }
  if (!is_platform_admin) {
    return null;
  }
  return <>{children}</>;
}
