import React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import { combineEntranceExit } from "../animations/presets";
import type { OverlaySpec } from "../schemas/overlay";

export const LowerThird: React.FC<{ overlay: OverlaySpec }> = ({ overlay }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();

  const tr = combineEntranceExit(
    overlay.entrance_animation || "slide_left",
    overlay.exit_animation || "fade_out",
    frame,
    durationInFrames
  );

  const bgAlpha = Math.round(Math.max(0.1, Math.min(1, overlay.background_opacity || 0.85)) * 255)
    .toString(16)
    .padStart(2, "0");

  return (
    <div
      style={{
        position: "absolute",
        left: `${overlay.position.x_pct}%`,
        top: `${overlay.position.y_pct}%`,
        transform: `translate(0%, -100%) translate(${tr.translateX}px, ${tr.translateY}px)`,
        opacity: overlay.opacity * tr.opacity,
        display: "flex",
        alignItems: "stretch",
        borderRadius: 8,
        overflow: "hidden",
        maxWidth: `${overlay.width_pct}%`,
        boxShadow: overlay.shadow ? "0 8px 28px rgba(0,0,0,0.45)" : "none",
      }}
    >
      <div style={{ width: 8, backgroundColor: overlay.accent_color }} />
      <div
        style={{
          padding: "14px 26px",
          backgroundColor: `${overlay.background_color}${bgAlpha}`,
          fontFamily: `'${overlay.font.family}', 'Nirmala UI', 'Latha', 'Noto Sans Tamil', sans-serif`,
          color: overlay.text_color,
        }}
      >
        <div
          style={{
            fontSize: overlay.font.size_px,
            fontWeight: overlay.font.weight,
            lineHeight: 1.2,
          }}
        >
          {overlay.text}
        </div>
        {overlay.subtitle_text ? (
          <div
            style={{
              fontSize: Math.max(14, Math.round(overlay.font.size_px * 0.6)),
              fontWeight: 400,
              color: overlay.accent_color,
              marginTop: 4,
            }}
          >
            {overlay.subtitle_text}
          </div>
        ) : null}
        {overlay.organization || overlay.location ? (
          <div
            style={{
              fontSize: Math.max(12, Math.round(overlay.font.size_px * 0.45)),
              opacity: 0.8,
              marginTop: 2,
            }}
          >
            {[overlay.organization, overlay.location].filter(Boolean).join(" · ")}
          </div>
        ) : null}
      </div>
    </div>
  );
};

