import React, { useEffect } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useAuth } from "../auth";

type Props = {
  fallback?: string;
  children: React.ReactNode;
};

/**
 * Permite platform_admin ou tenant_admin acessando o próprio tenant (id do path === user.tenant_id).
 * Usado em /admin/tenants/:id e /admin/tenants/:id/audit.
 */
export function TenantDetailGuard({ fallback = "/dashboard", children }: Props) {
  const { is_platform_admin, is_tenant_admin, tenant, loading } = useAuth();
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();

  const tenantId = id != null ? parseInt(id, 10) : NaN;
  const isOwnTenant = !Number.isNaN(tenantId) && tenant?.id === tenantId;
  const allowed = is_platform_admin || (is_tenant_admin && isOwnTenant);

  useEffect(() => {
    if (!loading && !allowed) {
      navigate(fallback, { replace: true });
    }
  }, [loading, allowed, fallback, navigate]);

  if (loading) {
    return <div style={{ padding: 24, color: "var(--muted)" }}>Carregando...</div>;
  }
  if (!allowed) {
    return null;
  }
  return <>{children}</>;
}
