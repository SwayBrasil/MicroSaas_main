/**
 * Polyfill defensivo: i18n.detectLanguage pode ser esperado por alguma dependência
 * (ex.: Recharts, libs de a11y) ou por extensões do navegador. Se não existir,
 * fornecemos um fallback baseado em navigator.language para evitar
 * "TypeError: u().i18n.detectLanguage is not a function".
 */
function applyI18nDetectLanguageFallback() {
  if (typeof window === "undefined") return;
  const locale = navigator.language || (navigator as any).userLanguage || "pt-BR";
  const safeDetect = () =>
    Promise.resolve({ isReliable: true, languages: [{ language: locale, percentage: 100 }] });
  try {
    (window as any).__SWAY_i18n_fallback = {
      detectLanguage: safeDetect,
      locale,
    };
  } catch (_) {}
}

applyI18nDetectLanguageFallback();

/**
 * Evita que rejeições não tratadas quebrem a UI quando o erro for
 * exatamente "detectLanguage is not a function" (possível extensão ou dependência).
 */
if (typeof window !== "undefined") {
  window.addEventListener("unhandledrejection", (ev) => {
    const msg = ev.reason?.message ?? String(ev.reason);
    if (typeof msg === "string" && msg.includes("detectLanguage") && msg.includes("is not a function")) {
      ev.preventDefault();
      console.warn("[SWAY] i18n.detectLanguage não disponível (ignorado):", msg);
    } else {
      console.error("[SWAY FRONTEND ERROR] Unhandled rejection:", ev.reason);
      import("./lib/api").then(({ reportFrontendError }) => {
        reportFrontendError({
          message: String(msg),
          stack: ev.reason?.stack,
          url: window.location.href,
          user_agent: navigator.userAgent,
        });
      }).catch(() => {});
    }
  });
  window.onerror = (message, source, lineno, colno, error) => {
    console.error("[SWAY FRONTEND ERROR]", message, source, lineno, colno, error);
    import("./lib/api").then(({ reportFrontendError }) => {
      reportFrontendError({
        message: [message, source, lineno, colno].filter(Boolean).join(" "),
        stack: error?.stack,
        url: window.location.href,
        user_agent: navigator.userAgent,
      });
    }).catch(() => {});
    return false;
  };
}

import React from "react";
import ReactDOM from "react-dom/client";
import {
  HashRouter as Router,
  Routes,
  Route,
  Navigate,
} from "react-router-dom";

import { AuthProvider, useAuth } from "./auth";
import { ProtectedRoute } from "./ProtectedRoute";

/** Redireciona / para dashboard (se stats ativo) ou chat — alinhado ao pós-login */
function HomeRedirect() {
  const { features } = useAuth();
  const to = features?.stats ? "/dashboard" : "/chat";
  return <Navigate to={to} replace />;
}
import Chat from "./pages/Chat";
import Contacts from "./pages/Contacts";
import ContactDetail from "./pages/ContactDetail";
import Kanban from "./pages/Kanban";
import Tasks from "./pages/Tasks";
import Profile from "./pages/Profile";
import Login from "./pages/Login";
import InvitePage from "./pages/Invite";
import AdminTenantsPage from "./pages/AdminTenants";
import AdminTenantDetailPage from "./pages/AdminTenantDetail";
import AdminDashboardPage from "./pages/AdminDashboard";
import AdminPlansPage from "./pages/AdminPlans";
import AdminPlanDetailPage from "./pages/AdminPlanDetail";
import BillingPage from "./pages/Billing";
import NotificationsPage from "./pages/Notifications";
import Dashboard from "./pages/Dashboard";
import Settings from "./pages/Settings";
import Analytics from "./pages/Analytics";
import AdminAuditPage from "./pages/AdminAudit";
import AdminTenantAuditPage from "./pages/AdminTenantAudit";
import AppHeader from "./components/AppHeader";
import { FeatureGuard } from "./components/FeatureGuard";
import { PlatformAdminGuard } from "./components/PlatformAdminGuard";
import { TenantDetailGuard } from "./components/TenantDetailGuard";
import { useDarkMode } from "./hooks/useDarkMode";
import "./styles.css";

// Componente wrapper para inicializar o tema
function ThemeInitializer({ children }: { children: React.ReactNode }) {
  useDarkMode(); // Inicializa o tema (aplica no mount)
  return <>{children}</>;
}

/* ===========================
   Shell principal da aplicação
   =========================== */
function AppShell() {
  return (
    <ThemeInitializer>
      <div
        style={{
          minHeight: "100vh",
          height: "100vh",
          display: "grid",
          gridTemplateRows: "56px minmax(0, 1fr)",
          overflow: "hidden",
        }}
      >
        <AppHeader />
        <div
          style={{
            minHeight: 0,
            height: "100%",
            overflowY: "auto",
            overflowX: "hidden",
            WebkitOverflowScrolling: "touch",
          }}
        >
      <Routes>
        {/* Rotas públicas */}
        <Route path="/login" element={<Login />} />
        <Route path="/invite/:token" element={<InvitePage />} />

        {/* Rotas protegidas */}
        <Route
          path="/"
          element={
            <ProtectedRoute>
              <HomeRedirect />
            </ProtectedRoute>
          }
        />
        <Route
          path="/chat"
          element={
            <ProtectedRoute>
              <Chat />
            </ProtectedRoute>
          }
        />
        <Route
          path="/contacts"
          element={
            <ProtectedRoute>
              <FeatureGuard featureKey="crm">
                <Contacts />
              </FeatureGuard>
            </ProtectedRoute>
          }
        />
        <Route
          path="/contacts/:threadId"
          element={
            <ProtectedRoute>
              <FeatureGuard featureKey="crm">
                <ContactDetail />
              </FeatureGuard>
            </ProtectedRoute>
          }
        />
        <Route
          path="/kanban"
          element={
            <ProtectedRoute>
              <FeatureGuard featureKey="kanban">
                <Kanban />
              </FeatureGuard>
            </ProtectedRoute>
          }
        />
        <Route
          path="/tasks"
          element={
            <ProtectedRoute>
              <FeatureGuard featureKey="tasks">
                <Tasks />
              </FeatureGuard>
            </ProtectedRoute>
          }
        />
        <Route
          path="/profile"
          element={
            <ProtectedRoute>
              <Profile />
            </ProtectedRoute>
          }
        />
        <Route
          path="/billing"
          element={
            <ProtectedRoute>
              <BillingPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/notifications"
          element={
            <ProtectedRoute>
              <NotificationsPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/dashboard"
          element={
            <ProtectedRoute>
              <FeatureGuard featureKey="stats" fallback="/chat">
                <Dashboard />
              </FeatureGuard>
            </ProtectedRoute>
          }
        />
        <Route
          path="/settings"
          element={
            <ProtectedRoute>
              <Settings />
            </ProtectedRoute>
          }
        />
        <Route
          path="/analytics"
          element={
            <ProtectedRoute>
              <FeatureGuard featureKey="stats" fallback="/chat">
                <Analytics />
              </FeatureGuard>
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/dashboard"
          element={
            <ProtectedRoute>
              <PlatformAdminGuard>
                <AdminDashboardPage />
              </PlatformAdminGuard>
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/tenants"
          element={
            <ProtectedRoute>
              <PlatformAdminGuard>
                <AdminTenantsPage />
              </PlatformAdminGuard>
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/tenants/:id/audit"
          element={
            <ProtectedRoute>
              <TenantDetailGuard>
                <AdminTenantAuditPage />
              </TenantDetailGuard>
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/tenants/:id"
          element={
            <ProtectedRoute>
              <TenantDetailGuard>
                <AdminTenantDetailPage />
              </TenantDetailGuard>
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/audit"
          element={
            <ProtectedRoute>
              <PlatformAdminGuard>
                <AdminAuditPage />
              </PlatformAdminGuard>
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/plans"
          element={
            <ProtectedRoute>
              <PlatformAdminGuard>
                <AdminPlansPage />
              </PlatformAdminGuard>
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/plans/:id"
          element={
            <ProtectedRoute>
              <PlatformAdminGuard>
                <AdminPlanDetailPage />
              </PlatformAdminGuard>
            </ProtectedRoute>
          }
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
        </div>
    </div>
    </ThemeInitializer>
  );
}

/* ===========================
   Render principal
   =========================== */
ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <Router>
      <AuthProvider>
        <AppShell />
      </AuthProvider>
    </Router>
  </React.StrictMode>
);
