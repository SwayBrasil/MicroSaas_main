// src/auth.tsx
import React, { createContext, useContext, useEffect, useMemo, useState } from "react";
import { getMe, loginRequest, logoutRequest, type MeResponse, type TenantMe } from "./lib/api";
import { useNavigate } from "react-router-dom";

type User = { id: number; email: string; name?: string; created_at?: string; plan?: string };

type AuthContext = {
  user: User | null;
  tenant: TenantMe | null;
  features: Record<string, boolean>;
  role: string | null;
  is_platform_admin: boolean;
  is_tenant_admin: boolean;
  isAuthenticated: boolean;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  /** Atualiza user/tenant/features/role a partir de /me (ex.: após salvar Settings para refletir branding). */
  refreshMe: () => Promise<void>;
};

const Ctx = createContext<AuthContext>({} as any);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [tenant, setTenant] = useState<TenantMe | null>(null);
  const [features, setFeatures] = useState<Record<string, boolean>>({});
  const [role, setRole] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const navigate = useNavigate();

  const token = typeof window !== "undefined" ? localStorage.getItem("token") : null;
  const isAuthenticated = !!token;

  const refreshMe = async () => {
    if (!token) return;
    try {
      const me: MeResponse = await getMe();
      setUser({ id: me.id, email: me.email });
      setTenant(me.tenant ?? null);
      setFeatures(me.features ?? {});
      setRole(me.role ?? null);
    } catch {
      // mantém estado atual em caso de falha
    }
  };

  useEffect(() => {
    (async () => {
      try {
        if (token) {
          const me: MeResponse = await getMe();
          setUser({ id: me.id, email: me.email });
          setTenant(me.tenant ?? null);
          setFeatures(me.features ?? {});
          setRole(me.role ?? null);
        } else {
          setUser(null);
          setTenant(null);
          setFeatures({});
          setRole(null);
        }
      } catch (error: any) {
        if (error?.message?.includes("401") || error?.message?.includes("Unauthorized")) {
          localStorage.removeItem("token");
          setUser(null);
          setTenant(null);
          setFeatures({});
          setRole(null);
        } else {
          console.warn("Erro ao verificar autenticação:", error);
          setUser(null);
          setTenant(null);
          setFeatures({});
          setRole(null);
        }
      } finally {
        setLoading(false);
      }
    })();
  }, [token]);

  // Aplica branding do tenant (title, favicon, cor principal)
  useEffect(() => {
    const b = tenant?.branding;
    if (b?.title) {
      document.title = b.title;
    } else {
      document.title = "SWAY · Atendimento com IAs Verticais";
    }
    let link: HTMLLinkElement | null = document.querySelector("link[rel='icon']");
    if (b?.favicon_url) {
      if (!link) {
        link = document.createElement("link");
        link.rel = "icon";
        document.head.appendChild(link);
      }
      link.href = b.favicon_url;
    } else if (link && link.getAttribute("data-default") !== "1") {
      link.href = "/img/sway_logo.jpeg";
    }
    const root = document.documentElement;
    if (b?.primary_color) {
      root.style.setProperty("--brand", b.primary_color);
      root.style.setProperty("--brand-2", b.primary_color);
      root.style.setProperty("--primary-color", b.primary_color);
    } else {
      root.style.removeProperty("--brand");
      root.style.removeProperty("--brand-2");
      root.style.removeProperty("--primary-color");
    }
  }, [tenant]);

  const login = async (email: string, password: string) => {
    const res = await loginRequest(email, password);
    const accessToken = res.token;

    if (!accessToken) throw new Error("Falha ao autenticar: token ausente.");

    localStorage.setItem("token", accessToken);
    setUser({ id: 0, email }); // /me will refill after redirect or next load
    setTenant(null);

    if (res.redirect_url) {
      window.location.href = res.redirect_url;
      return;
    }
    const me: MeResponse = await getMe();
    setUser({ id: me.id, email: me.email });
    setTenant(me.tenant ?? null);
    setFeatures(me.features ?? {});
    setRole(me.role ?? null);
    // Home inicial: dashboard se tiver stats, senão chat
    const hasStats = me.features && me.features.stats === true;
    navigate(hasStats ? "/dashboard" : "/chat", { replace: true });
  };

  const logout = () => {
    logoutRequest().catch(() => { /* backend pode já ter invalidado; limpar local de qualquer forma */ });
    localStorage.removeItem("token");
    setUser(null);
    setTenant(null);
    setFeatures({});
    setRole(null);
    navigate("/login", { replace: true });
  };

  const is_platform_admin = role === "platform_admin";
  const is_tenant_admin = role === "platform_admin" || role === "tenant_admin";

  const value = useMemo(
    () => ({ user, tenant, features, role, is_platform_admin, is_tenant_admin, isAuthenticated, loading, login, logout, refreshMe }),
    [user, tenant, features, role, isAuthenticated, loading]
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useAuth = () => useContext(Ctx);

export function useRole() {
  const { role } = useAuth();
  return role ?? "member";
}

export function useIsPlatformAdmin() {
  const { is_platform_admin } = useAuth();
  return !!is_platform_admin;
}

export function useIsTenantAdmin() {
  const { is_tenant_admin } = useAuth();
  return !!is_tenant_admin;
}
