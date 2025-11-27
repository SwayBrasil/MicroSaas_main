import React, { useState, useEffect } from "react";
import axios from "axios";

interface MediaRendererProps {
  mediaUrl: string;
  mediaType: "audio" | "image" | "document";
  mediaFilename?: string | null;
  mediaMimeType?: string | null;
  transcription?: string; // Para áudio, a transcrição já vem no content
  isMobile?: boolean;
}

export default function MediaRenderer({
  mediaUrl,
  mediaType,
  mediaFilename,
  mediaMimeType,
  transcription,
  isMobile = false,
}: MediaRendererProps) {
  const [imageError, setImageError] = useState(false);
  const [audioError, setAudioError] = useState(false);

  // Reset errors when URL changes
  useEffect(() => {
    setImageError(false);
    setAudioError(false);
  }, [mediaUrl]);

  // Função para obter URL autenticada via proxy do backend
  const getAuthenticatedUrl = (url: string, mimeType?: string | null): string => {
    // Se for URL do Twilio, usa o proxy do backend
    if (url.includes("twilio.com") || url.includes("twilio")) {
      const API_BASE = import.meta.env.VITE_API_BASE_URL || 
        (window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1"
          ? "http://localhost:8000"
          : "/api");
      const encodedUrl = encodeURIComponent(url);
      const mimeParam = mimeType ? `&mime_type=${encodeURIComponent(mimeType)}` : "";
      return `${API_BASE}/media/proxy?url=${encodedUrl}${mimeParam}`;
    }
    // Caso contrário, retorna a URL original
    return url;
  };

  const authenticatedUrl = getAuthenticatedUrl(mediaUrl, mediaMimeType);

  // Renderiza áudio
  if (mediaType === "audio") {
    return (
      <div
        style={{
          marginTop: isMobile ? 8 : 10,
          marginBottom: isMobile ? 8 : 10,
          display: "flex",
          flexDirection: "column",
          gap: isMobile ? 8 : 10,
          width: "100%",
          maxWidth: "100%",
        }}
      >
        {/* Player de áudio - estilo WhatsApp */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: isMobile ? 10 : 12,
            padding: isMobile ? "10px 14px" : "12px 16px",
            background: "var(--panel)",
            border: "1px solid var(--border)",
            borderRadius: isMobile ? 20 : 24,
            width: "100%",
            maxWidth: "100%",
            boxSizing: "border-box",
            minHeight: isMobile ? 50 : 56,
          }}
        >
          {!audioError ? (
            <>
              {/* Ícone de play */}
              <div
                style={{
                  width: isMobile ? 40 : 44,
                  height: isMobile ? 40 : 44,
                  borderRadius: "50%",
                  background: "var(--primary-color)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  flexShrink: 0,
                  fontSize: isMobile ? 18 : 20,
                  color: "white",
                }}
              >
                🎵
              </div>
              {/* Player de áudio */}
              <audio
                controls
                style={{
                  flex: 1,
                  minWidth: 0,
                  maxWidth: "100%",
                  height: isMobile ? 32 : 36,
                }}
                onError={() => setAudioError(true)}
              >
                <source src={authenticatedUrl} type={mediaMimeType || "audio/ogg"} />
                Seu navegador não suporta o elemento de áudio.
              </audio>
            </>
          ) : (
            <div
              style={{
                flex: 1,
                display: "flex",
                alignItems: "center",
                gap: 8,
                padding: "8px 12px",
                color: "var(--muted)",
                fontSize: isMobile ? 12 : 13,
              }}
            >
              <span>🔊</span>
              <span>Erro ao carregar áudio</span>
              <a
                href={authenticatedUrl}
                target="_blank"
                rel="noopener noreferrer"
                style={{
                  color: "var(--primary-color)",
                  textDecoration: "underline",
                  fontSize: isMobile ? 11 : 12,
                }}
              >
                Abrir em nova aba
              </a>
            </div>
          )}
        </div>

        {/* Transcrição */}
        {transcription && (
          <div
            style={{
              padding: isMobile ? "8px 12px" : "10px 14px",
              background: "var(--panel)",
              border: "1px solid var(--border)",
              borderRadius: isMobile ? 12 : 16,
              fontSize: isMobile ? 13 : 14,
              lineHeight: 1.5,
              color: "var(--text)",
            }}
          >
            <div
              style={{
                fontSize: isMobile ? 11 : 12,
                fontWeight: 600,
                color: "var(--muted)",
                marginBottom: isMobile ? 4 : 6,
                textTransform: "uppercase",
                letterSpacing: 0.5,
              }}
            >
              📝 Transcrição
            </div>
            <div style={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
              {transcription}
            </div>
          </div>
        )}
      </div>
    );
  }

  // Renderiza imagem
  if (mediaType === "image") {
    return (
      <div
        style={{
          marginTop: isMobile ? 6 : 8,
          marginBottom: isMobile ? 6 : 8,
          width: "100%",
          maxWidth: "100%",
          position: "relative",
        }}
      >
        {!imageError ? (
          <div
            style={{
              position: "relative",
              borderRadius: isMobile ? 8 : 12,
              overflow: "hidden",
              border: "1px solid var(--border)",
              background: "var(--panel)",
              cursor: "pointer",
              transition: "transform 0.2s ease",
            }}
            onClick={() => window.open(authenticatedUrl, "_blank")}
            onMouseEnter={(e) => {
              e.currentTarget.style.transform = "scale(1.02)";
            }}
            onMouseLeave={(e) => {
              e.currentTarget.style.transform = "scale(1)";
            }}
          >
            <img
              src={authenticatedUrl}
              alt={mediaFilename || "Imagem enviada"}
              onError={() => setImageError(true)}
              style={{
                width: "100%",
                maxWidth: "100%",
                height: "auto",
                display: "block",
                maxHeight: isMobile ? "400px" : "500px",
                objectFit: "contain",
              }}
              loading="lazy"
            />
          </div>
        ) : (
          <div
            style={{
              padding: isMobile ? "16px" : "20px",
              background: "var(--panel)",
              border: "1px solid var(--border)",
              borderRadius: isMobile ? 12 : 16,
              textAlign: "center",
              color: "var(--muted)",
              fontSize: isMobile ? 12 : 13,
            }}
          >
            <div style={{ marginBottom: 8, fontSize: isMobile ? 24 : 32 }}>🖼️</div>
            <div style={{ marginBottom: 8 }}>Erro ao carregar imagem</div>
            <a
              href={authenticatedUrl}
              target="_blank"
              rel="noopener noreferrer"
              style={{
                color: "var(--primary-color)",
                textDecoration: "underline",
                fontSize: isMobile ? 11 : 12,
              }}
            >
              Abrir em nova aba
            </a>
          </div>
        )}
      </div>
    );
  }

  // Renderiza documento
  if (mediaType === "document") {
    const getFileIcon = (mimeType?: string | null, filename?: string | null) => {
      if (!mimeType && !filename) return "📄";
      const type = mimeType?.toLowerCase() || "";
      const name = filename?.toLowerCase() || "";
      
      if (type.includes("pdf") || name.endsWith(".pdf")) return "📕";
      if (type.includes("word") || name.endsWith(".doc") || name.endsWith(".docx")) return "📘";
      if (type.includes("excel") || name.endsWith(".xls") || name.endsWith(".xlsx")) return "📗";
      if (type.includes("powerpoint") || name.endsWith(".ppt") || name.endsWith(".pptx")) return "📙";
      if (type.includes("text") || name.endsWith(".txt")) return "📝";
      return "📄";
    };

    const getFileTypeLabel = (mimeType?: string | null, filename?: string | null) => {
      if (!mimeType && !filename) return "Documento";
      const type = mimeType?.toLowerCase() || "";
      const name = filename?.toLowerCase() || "";
      
      if (type.includes("pdf") || name.endsWith(".pdf")) return "PDF";
      if (type.includes("word") || name.endsWith(".doc") || name.endsWith(".docx")) return "Word";
      if (type.includes("excel") || name.endsWith(".xls") || name.endsWith(".xlsx")) return "Excel";
      if (type.includes("powerpoint") || name.endsWith(".ppt") || name.endsWith(".pptx")) return "PowerPoint";
      if (type.includes("text") || name.endsWith(".txt")) return "Texto";
      return "Documento";
    };

    return (
      <div
        style={{
          marginTop: isMobile ? 8 : 10,
          marginBottom: isMobile ? 8 : 10,
          width: "100%",
          maxWidth: "100%",
        }}
      >
        <a
          href={authenticatedUrl}
          target="_blank"
          rel="noopener noreferrer"
          style={{
            display: "flex",
            alignItems: "center",
            gap: isMobile ? 10 : 12,
            padding: isMobile ? "12px 14px" : "14px 16px",
            background: "var(--bg)",
            border: "1px solid var(--border)",
            borderRadius: isMobile ? 12 : 16,
            textDecoration: "none",
            color: "var(--text)",
            transition: "background 0.2s ease",
            width: "100%",
            maxWidth: "100%",
            boxSizing: "border-box",
          }}
          onMouseEnter={(e) => {
            e.currentTarget.style.background = "var(--panel)";
          }}
          onMouseLeave={(e) => {
            e.currentTarget.style.background = "var(--bg)";
          }}
        >
          <div
            style={{
              fontSize: isMobile ? 32 : 40,
              flexShrink: 0,
            }}
          >
            {getFileIcon(mediaMimeType, mediaFilename)}
          </div>
          <div
            style={{
              flex: 1,
              minWidth: 0,
              overflow: "hidden",
            }}
          >
            <div
              style={{
                fontSize: isMobile ? 13 : 14,
                fontWeight: 600,
                marginBottom: isMobile ? 2 : 4,
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              }}
            >
              {mediaFilename || "Documento"}
            </div>
            <div
              style={{
                fontSize: isMobile ? 11 : 12,
                color: "var(--muted)",
              }}
            >
              {getFileTypeLabel(mediaMimeType, mediaFilename)} • Clique para abrir
            </div>
          </div>
          <div
            style={{
              fontSize: isMobile ? 18 : 20,
              color: "var(--muted)",
              flexShrink: 0,
            }}
          >
            ↗️
          </div>
        </a>
      </div>
    );
  }

  return null;
}

