export type OverlayType = "title" | "lower_third" | "motion_graphic" | "caption";

export type AnimationPreset =
  | "none"
  | "fade_in"
  | "fade_out"
  | "fade_in_out"
  | "slide_left"
  | "slide_right"
  | "slide_top"
  | "slide_bottom"
  | "scale_in"
  | "zoom_in"
  | "typewriter"
  | "word_reveal"
  | "letter_reveal"
  | "underline"
  | "kinetic"
  | "expand_bg";

export interface OverlayPosition {
  x_pct: number;
  y_pct: number;
  anchor?: "center" | "top_left" | "bottom_left" | "bottom_center";
}

export interface FontConfig {
  family: string;
  size_px: number;
  weight: number;
  letter_spacing_px?: number;
  line_height?: number;
  align?: "left" | "center" | "right";
}

export interface CaptionCue {
  index: number;
  start_ms: number;
  end_ms: number;
  text: string;
  words?: Array<{ text: string; start_ms: number; end_ms: number }>;
}

export interface OverlaySpec {
  id: string;
  project_id: string;
  overlay_type: OverlayType;
  template: string;
  start_ms: number;
  duration_ms: number;
  layer_index: number;
  position: OverlayPosition;
  width_pct: number;
  height_pct: number;
  opacity: number;
  animation_preset: AnimationPreset;
  entrance_animation: AnimationPreset;
  exit_animation: AnimationPreset;
  text: string;
  subtitle_text?: string;
  organization?: string;
  location?: string;
  font: FontConfig;
  text_color: string;
  accent_color: string;
  background_color: string;
  background_opacity: number;
  outline_color?: string;
  shadow?: boolean;
  graphic_kind?:
    | "rect"
    | "line"
    | "circle"
    | "progress_bar"
    | "divider"
    | "callout"
    | "highlight"
    | "counter";
  counter_from?: number;
  counter_to?: number;
  cues?: CaptionCue[];
  style?: Record<string, unknown>;
}

export interface OverlayCompositionProps {
  [key: string]: unknown;
  width: number;
  height: number;
  fps: number;
  duration_ms: number;
  overlay: OverlaySpec;
}
