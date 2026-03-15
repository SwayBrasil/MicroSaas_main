import React, { useState } from "react";

type Props = {
  label?: string;
  text: string;
};

export function HelpTooltip({ label, text }: Props) {
  const [open, setOpen] = useState(false);

  const content = (
    <>
      {label && <span style={{ marginRight: 4 }}>{label}</span>}
      <button
        type="button"
        aria-label="Ajuda"
        onClick={() => setOpen((v) => !v)}
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        style={{
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          width: 16,
          height: 16,
          borderRadius: "999px",
          border: "1px solid var(--border)",
          background: "transparent",
          color: "var(--muted)",
          fontSize: 11,
          cursor: "pointer",
          padding: 0,
        }}
      >
        ?
      </button>
    </>
  );

  return (
    <span style={{ position: "relative", display: "inline-flex", alignItems: "center", gap: 4 }}>
      {content}
      {open && (
        <span
          role="tooltip"
          style={{
            position: "absolute",
            top: "100%",
            left: 0,
            marginTop: 6,
            zIndex: 20,
            maxWidth: 260,
            padding: "8px 10px",
            borderRadius: 8,
            background: "var(--tooltip-bg, #020617)",
            color: "var(--tooltip-fg, #e5e7eb)",
            fontSize: 11,
            boxShadow: "0 8px 18px rgba(0,0,0,0.35)",
            lineHeight: 1.4,
          }}
        >
          {text}
        </span>
      )}
    </span>
  );
}

