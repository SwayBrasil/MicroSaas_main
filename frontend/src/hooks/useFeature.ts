import { useAuth } from "../auth";

/**
 * Retorna se a feature está habilitada para o tenant do usuário.
 * Fallback: true quando não houver registro (compatibilidade).
 */
export function useFeature(featureKey: string): boolean {
  const { features } = useAuth();
  if (features && typeof features[featureKey] === "boolean") {
    return features[featureKey];
  }
  return true;
}
