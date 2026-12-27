import React from "react";
import { interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { combineEntranceExit } from "../animations/presets";
import type { OverlaySpec } from "../schemas/overlay";

function safeFontStack(family: string): string {
  return `'${family}', 'Nirmala UI', 'Latha', 'Noto Sans Tamil', sans-serif`;
}

export const AnimatedTitle: React.FC<{ overlay: OverlaySpec }> = ({ overlay }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();

  const tr = combineEntranceExit(
    overlay.entrance_animation || overlay.animation_preset,
    overlay.exit_animation,
    frame,
    durationInFrames
  );

  const text = overlay.text || "";
  const isTypewriter = overlay.animation_preset === "typewriter";
  const isWordReveal = overlay.animation_preset === "word_reveal";
  const isLetterReveal = overlay.animation_preset === "letter_reveal";

  const revealProgress = interpolate(
    frame,
    [0, Math.max(8, Math.floor(durationInFrames * 0.55))],
    [0, 1],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
  );

  const renderText = () => {
    if (isTypewriter) {
      // Split by Unicode code points / grapheme-safe chunks where available
      const chars = Array.from(text);
      const count = Math.ceil(chars.length * revealProgress);
      return chars.slice(0, count).join("");
    }
    if (isWordReveal) {
      const words = text.split(/\s+/);
      const count = Math.ceil(words.length * revealProgress);
      return words.slice(0, count).join(" ");
    }
    if (isLetterReveal) {
      const chars = Array.from(text);
      return chars.map((ch, i) => {
        const threshold = i / Math.max(1, chars.length);
        const op = revealProgress >= threshold ? 1 : 0;
        return (
          <span key={i} style={{ opacity: op }}>
            {ch}
          </span>
        );
      });
    }
    return text;
  };

  const bgAlpha = Math.round(Math.max(0, Math.min(1, overlay.background_opacity)) * 255)
    .toString(16)
    .padStart(2, "0");

  return (
    <div
      style={{
        position: "absolute",
        left: `${overlay.position.x_pct}%`,
        top: `${overlay.position.y_pct}%`,
        transform: `translate(-50%, -50%) translate(${tr.translateX}px, ${tr.translateY}px) scale(${tr.scale})`,
        opacity: overlay.opacity * tr.opacity,
        maxWidth: `${overlay.width_pct}%`,
        textAlign: overlay.font.align || "center",
        fontFamily: safeFontStack(overlay.font.family),
        fontSize: overlay.font.size_px,
        fontWeight: overlay.font.weight,
        letterSpacing: overlay.font.letter_spacing_px ?? 0,
        lineHeight: overlay.font.line_height ?? 1.25,
        color: overlay.text_color,
        padding: overlay.background_opacity > 0 ? "18px 34px" : "8px 16px",
        borderRadius: 12,
        backgroundColor:
          overlay.background_opacity > 0 ? `${overlay.background_color}${bgAlpha}` : "transparent",
        textShadow: overlay.shadow ? "0 4px 20px rgba(0,0,0,0.65)" : "none",
        WebkitTextStroke: overlay.outline_color ? `1.5px ${overlay.outline_color}` : undefined,
        whiteSpace: "pre-wrap",
      }}
    >
      <div>{renderText()}</div>
      {overlay.subtitle_text ? (
        <div
          style={{
            marginTop: 8,
            fontSize: Math.max(16, Math.round(overlay.font.size_px * 0.48)),
            fontWeight: 400,
            opacity: 0.9,
          }}
        >
          {overlay.subtitle_text}
        </div>
      ) : null}
      {overlay.animation_preset === "underline" ? (
        <div
          style={{
            height: 4,
            marginTop: 10,
            width: `${tr.underlinePct}%`,
            backgroundColor: overlay.accent_color,
            borderRadius: 2,
          }}
        />
      ) : null}
    </div>
  );
};

