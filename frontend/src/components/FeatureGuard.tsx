import React, { useEffect } from "react";
import { useNavigate, useLocation } from "react-router-dom";
import { useAuth } from "../auth";

type Props = {
  featureKey: string;
  fallback?: string;
  children: React.ReactNode;
};

/**
 * Redireciona para fallback (ex.: /chat) quando a feature está desabilitada para o tenant.
 * Fallback de feature ausente: considera habilitada (true).
 */
export function FeatureGuard({ featureKey, fallback = "/chat", children }: Props) {
  const { features } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const enabled = features && typeof features[featureKey] === "boolean" ? features[featureKey] : true;

  useEffect(() => {
    if (!enabled) {
      navigate(fallback, { replace: true });
    }
  }, [enabled, fallback, navigate]);

  if (!enabled) {
    return null;
  }
  return <>{children}</>;
}
