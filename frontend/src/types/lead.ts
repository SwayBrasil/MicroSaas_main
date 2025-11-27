// frontend/src/types/lead.ts
export type LeadLevel = "frio" | "morno" | "quente" | "desconhecido";

export type UIMessage = {
  id: number | string;
  role: "user" | "assistant";
  content: string;
  created_at?: string;
  is_human?: boolean;
  // Campos de mídia (opcionais)
  media_url?: string | null;
  media_type?: "audio" | "image" | "document" | null;
  media_filename?: string | null;
  media_mime_type?: string | null;
};

