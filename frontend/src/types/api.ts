export interface HealthResponse {
  status: string;
  version: string;
  schema_version: number;
  ffmpeg_available: boolean;
  ffprobe_available: boolean;
  whisper_model_present: boolean;
  queue_concurrency: number;
  phase: string;
}

export interface Project {
  id: string;
  name: string;
  description: string;
  aspect_ratio: string;
  resolution: string;
  fps: number;
  status: string;
  selected_video_asset_id: string | null;
  created_at: string;
  updated_at: string;
}

export type MediaRole = "raw" | "reference" | "audio" | "image";

export interface MediaAsset {
  id: string;
  project_id: string;
  role: MediaRole;
  original_filename: string;
  mime_type: string;
  file_size: number;
  metadata: {
    duration?: number;
    width?: number;
    height?: number;
    video_codec?: string;
    audio_codec?: string;
    fps?: string;
  };
  stream_url: string;
  created_at: string;
}

export interface Track {
  id: string;
  name: string;
  track_type: "video" | "audio" | "text";
  order_index: number;
  visible: boolean;
  muted: boolean;
  solo: boolean;
  locked: boolean;
  allow_overlap: boolean;
}

export interface TimelineClip {
  id: string;
  track_id: string;
  media_asset_id: string;
  clip_type: "video" | "audio" | "image" | "text";
  source_in_ms: number;
  source_out_ms: number;
  timeline_start_ms: number;
  duration_ms: number;
  playback_speed: number;
  label: string;
  effects: Record<string, unknown>;
  metadata: Record<string, unknown>;
}

export interface Timeline {
  timeline_id: string;
  project_id: string;
  version: number;
  history_cursor: number;
  tracks: Track[];
  clips: TimelineClip[];
  edl_entries: Array<Record<string, unknown>>;
  created_at: string;
  updated_at: string;
}

export interface TimelineHistory {
  timeline_id: string;
  project_id: string;
  version: number;
  history_cursor: number;
  can_undo: boolean;
  can_redo: boolean;
  entries: Array<{ seq_index: number; operation: string; created_at: string; is_current: boolean }>;
}

export interface JobRecord {
  id: string;
  project_id: string | null;
  job_type: string;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  progress: number;
  stage: string;
  result: Record<string, unknown> | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface RenderOutput {
  id: string;
  job_id: string;
  project_id: string;
  timeline_version: number;
  profile_name: string;
  storage_path: string | null;
  output_filename: string | null;
  file_size: number;
  duration_ms: number;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  validation: Record<string, unknown>;
  metadata: Record<string, unknown>;
  error_message: string | null;
  created_at: string;
}

export interface QAFinding {
  id: string;
  category: string;
  severity: "info" | "warning" | "error";
  code: string;
  message: string;
  start_ms: number | null;
  end_ms: number | null;
  recommended_action: string | null;
}

export interface QAReport {
  report_id: string;
  project_id: string;
  render_job_id: string;
  export_id: string;
  overall_status: "passed" | "passed_with_warnings" | "failed" | "inconclusive";
  overall_score: number | null;
  summary: string;
  findings: QAFinding[];
  checks_performed: string[];
  checks_skipped: string[];
  created_at?: string;
  analysis_timestamp?: string;
}

export interface AgentToolExec {
  id: string;
  tool_name: string;
  description: string;
  output_summary: string | null;
  status: "pending" | "running" | "completed" | "failed" | "skipped";
  progress: number;
  error_message: string | null;
}

export interface AgentActivityEvent {
  id: number;
  run_id: string;
  event_type: string;
  stage: string;
  message: string;
  created_at: string;
}

export interface AgentRun {
  id: string;
  conversation_id: string;
  project_id: string;
  job_id: string | null;
  instruction: string;
  execution_mode: "rule_based" | "cloud_llm";
  status: "queued" | "running" | "awaiting_approval" | "completed" | "failed" | "cancelled";
  result_summary: string | null;
  approval_required: boolean;
  approval_status: string;
  error_message: string | null;
  tool_executions: AgentToolExec[];
  created_at: string;
}

export interface OverlaySpec {
  id: string;
  project_id: string;
  overlay_type: "title" | "lower_third" | "motion_graphic" | "caption";
  template: string;
  start_ms: number;
  duration_ms: number;
  text: string;
}

export interface WaveformResponse {
  asset_id: string;
  bins: number;
  duration_ms: number;
  peaks: number[];
  cached: boolean;
}

export interface DuckingSettings {
  project_id: string;
  enabled: boolean;
  duck_amount_db: number;
  attack_ms: number;
  release_ms: number;
  regions: Array<{ start_ms: number; end_ms: number }>;
}

