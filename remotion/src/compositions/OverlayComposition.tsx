import React from "react";
import { AbsoluteFill } from "remotion";
import { AnimatedTitle } from "../components/AnimatedTitle";
import { CaptionOverlay } from "../components/CaptionOverlay";
import { LowerThird } from "../components/LowerThird";
import { MotionGraphic } from "../components/MotionGraphic";
import type { OverlayCompositionProps } from "../schemas/overlay";

export const OverlayComposition: React.FC<OverlayCompositionProps> = ({ overlay }) => {
  return (
    <AbsoluteFill style={{ backgroundColor: "transparent" }}>
      {overlay.overlay_type === "title" && <AnimatedTitle overlay={overlay} />}
      {overlay.overlay_type === "lower_third" && <LowerThird overlay={overlay} />}
      {overlay.overlay_type === "motion_graphic" && <MotionGraphic overlay={overlay} />}
      {overlay.overlay_type === "caption" && <CaptionOverlay overlay={overlay} />}
    </AbsoluteFill>
  );
};

