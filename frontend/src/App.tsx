// src/App.tsx
import React from "react";
import { Routes, Route, Navigate } from "react-router-dom";
import HeaderApp from "./components/AppHeader";
import { FeatureGuard } from "./components/FeatureGuard";
import { ProtectedRoute } from "./ProtectedRoute";
import Chat from "./pages/Chat";
import Contacts from "./pages/Contacts";
import Dashboard from "./pages/Dashboard";
import Kanban from "./pages/Kanban";
import Tasks from "./pages/Tasks";
import Profile from "./pages/Profile";
import Login from "./pages/Login";
import { useDarkMode } from "./hooks/useDarkMode";
import "./styles.css"; // ✅ garante que o CSS global está carregado

// Componente wrapper para inicializar o tema
function ThemeInitializer({ children }: { children: React.ReactNode }) {
  useDarkMode(); // Inicializa o tema (aplica no mount)
  return <>{children}</>;
}

export default function App() {
  return (
    <ThemeInitializer>
      <div className="layout" style={{ 
        minHeight: "100vh", 
        maxHeight: "100vh",
        maxWidth: "100vw",
        width: "100vw",
        height: "100vh",
        display: "flex", 
        flexDirection: "column",
        overflow: "hidden",
        boxSizing: "border-box",
        position: "relative",
      }}>
        <Routes>
          {/* Login público */}
          <Route path="/login" element={<Login />} />

          {/* Chat - sem header, layout próprio tipo WhatsApp */}
          <Route
            path="/"
            element={
              <ProtectedRoute>
                <Chat />
              </ProtectedRoute>
            }
          />

          {/* Conversas */}
          <Route
            path="/chat"
            element={
              <ProtectedRoute>
                <Chat />
              </ProtectedRoute>
            }
          />

          {/* Outras páginas - com header */}
          <Route
            path="/dashboard"
            element={
              <ProtectedRoute>
                <FeatureGuard featureKey="stats" fallback="/chat">
                  <>
                    <HeaderApp />
                    <div style={{ flex: 1, maxWidth: "100%", margin: "0 auto", width: "100%", padding: "14px", overflow: "auto", boxSizing: "border-box" }}>
                      <Dashboard />
                    </div>
                  </>
                </FeatureGuard>
              </ProtectedRoute>
            }
          />

          <Route
            path="/contacts"
            element={
              <ProtectedRoute>
                <FeatureGuard featureKey="crm">
                  <>
                    <HeaderApp />
                    <div style={{ flex: 1, maxWidth: 1100, margin: "0 auto", width: "100%", padding: 14 }}>
                      <Contacts />
                    </div>
                  </>
                </FeatureGuard>
              </ProtectedRoute>
            }
          />

          <Route
            path="/kanban"
            element={
              <ProtectedRoute>
                <FeatureGuard featureKey="kanban">
                  <>
                    <HeaderApp />
                    <div style={{ flex: 1, maxWidth: 1100, margin: "0 auto", width: "100%", padding: 14 }}>
                      <Kanban />
                    </div>
                  </>
                </FeatureGuard>
              </ProtectedRoute>
            }
          />

          <Route
            path="/tasks"
            element={
              <ProtectedRoute>
                <FeatureGuard featureKey="tasks">
                  <>
                    <HeaderApp />
                    <div style={{ flex: 1, maxWidth: 1100, margin: "0 auto", width: "100%", padding: 14 }}>
                      <Tasks />
                    </div>
                  </>
                </FeatureGuard>
              </ProtectedRoute>
            }
          />

          <Route
            path="/profile"
            element={
              <ProtectedRoute>
                <>
                  <HeaderApp />
                  <div style={{ flex: 1, maxWidth: 1100, margin: "0 auto", width: "100%", padding: 14 }}>
                    <Profile />
                  </div>
                </>
              </ProtectedRoute>
            }
          />

          {/* fallback */}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </div>
    </ThemeInitializer>
  );
}
