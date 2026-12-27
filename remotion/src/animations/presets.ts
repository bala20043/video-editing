import { Easing, interpolate } from "remotion";
import type { AnimationPreset } from "../schemas/overlay";

export interface AnimTransform {
  opacity: number;
  translateX: number;
  translateY: number;
  scale: number;
  underlinePct: number;
  clipWidthPct: number;
}

export function computePresetTransform(
  preset: AnimationPreset,
  frame: number,
  totalFrames: number,
  isExit: boolean = false
): AnimTransform {
  const animFrames = Math.max(6, Math.min(20, Math.floor(totalFrames * 0.25)));
  const rawProgress = isExit
    ? interpolate(frame, [Math.max(0, totalFrames - animFrames), totalFrames], [1, 0], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
        easing: Easing.in(Easing.cubic),
      })
    : interpolate(frame, [0, animFrames], [0, 1], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
        easing: Easing.out(Easing.cubic),
      });

  const base: AnimTransform = {
    opacity: 1,
    translateX: 0,
    translateY: 0,
    scale: 1,
    underlinePct: 100,
    clipWidthPct: 100,
  };

  switch (preset) {
    case "none":
      return base;
    case "fade_in":
    case "fade_out":
    case "fade_in_out":
      return { ...base, opacity: rawProgress };
    case "slide_left":
      return { ...base, opacity: rawProgress, translateX: (1 - rawProgress) * -90 };
    case "slide_right":
      return { ...base, opacity: rawProgress, translateX: (1 - rawProgress) * 90 };
    case "slide_top":
      return { ...base, opacity: rawProgress, translateY: (1 - rawProgress) * -60 };
    case "slide_bottom":
      return { ...base, opacity: rawProgress, translateY: (1 - rawProgress) * 60 };
    case "scale_in":
      return { ...base, opacity: rawProgress, scale: 0.8 + rawProgress * 0.2 };
    case "zoom_in":
      return { ...base, opacity: rawProgress, scale: 0.65 + rawProgress * 0.35 };
    case "underline":
      return { ...base, opacity: Math.min(1, rawProgress * 1.4), underlinePct: rawProgress * 100 };
    case "expand_bg":
      return { ...base, opacity: Math.min(1, rawProgress * 1.2), clipWidthPct: rawProgress * 100 };
    case "kinetic":
      return {
        ...base,
        opacity: rawProgress,
        translateY: (1 - rawProgress) * 28,
        scale: 0.94 + rawProgress * 0.06,
      };
    default:
      return { ...base, opacity: rawProgress };
  }
}

export function combineEntranceExit(
  entrance: AnimationPreset,
  exit: AnimationPreset,
  frame: number,
  totalFrames: number
): AnimTransform {
  const ent = computePresetTransform(entrance, frame, totalFrames, false);
  if (exit === "none") return ent;
  const ex = computePresetTransform(exit, frame, totalFrames, true);
  return {
    opacity: ent.opacity * ex.opacity,
    translateX: ent.translateX + ex.translateX,
    translateY: ent.translateY + ex.translateY,
    scale: ent.scale * ex.scale,
    underlinePct: Math.min(ent.underlinePct, ex.underlinePct),
    clipWidthPct: Math.min(ent.clipWidthPct, ex.clipWidthPct),
  };
}

