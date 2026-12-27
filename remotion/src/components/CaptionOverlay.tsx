import React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import type { OverlaySpec } from "../schemas/overlay";

export const CaptionOverlay: React.FC<{ overlay: OverlaySpec }> = ({ overlay }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const currentMs = (frame / fps) * 1000;

  const cues = overlay.cues || [];
  const activeCue = cues.find((c) => currentMs >= c.start_ms && currentMs <= c.end_ms);

  if (!activeCue && cues.length > 0) {
    return null;
  }

  const text = activeCue ? activeCue.text : overlay.text;
  const bgAlpha = Math.round(Math.max(0.2, Math.min(1, overlay.background_opacity || 0.72)) * 255)
    .toString(16)
    .padStart(2, "0");

  return (
    <div
      style={{
        position: "absolute",
        left: `${overlay.position.x_pct}%`,
        top: `${overlay.position.y_pct}%`,
        transform: "translate(-50%, -50%)",
        maxWidth: `${overlay.width_pct}%`,
        padding: "10px 22px",
        borderRadius: 8,
        backgroundColor: `${overlay.background_color}${bgAlpha}`,
        fontFamily: `'${overlay.font.family}', 'Nirmala UI', 'Latha', 'Noto Sans Tamil', sans-serif`,
        fontSize: overlay.font.size_px,
        fontWeight: overlay.font.weight,
        color: overlay.text_color,
        textAlign: overlay.font.align || "center",
        lineHeight: overlay.font.line_height ?? 1.35,
        opacity: overlay.opacity,
        textShadow: "0 2px 8px rgba(0,0,0,0.7)",
        whiteSpace: "pre-wrap",
      }}
    >
      {activeCue && activeCue.words && activeCue.words.length > 0
        ? activeCue.words.map((w, idx) => {
            const isActive = currentMs >= w.start_ms && currentMs <= w.end_ms;
            return (
              <span
                key={idx}
                style={{
                  color: isActive ? overlay.accent_color : overlay.text_color,
                  fontWeight: isActive ? 700 : overlay.font.weight,
                  marginRight: 6,
                }}
              >
                {w.text}
              </span>
            );
          })
        : text}
    </div>
  );
};

