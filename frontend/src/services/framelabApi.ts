import { apiFetch, apiUrl } from "./apiClient";
import type {
  AgentActivityEvent,
  AgentRun,
  DuckingSettings,
  HealthResponse,
  JobRecord,
  MediaAsset,
  MediaRole,
  OverlaySpec,
  Project,
  QAReport,
  RenderOutput,
  Timeline,
  TimelineHistory,
  WaveformResponse,
} from "../types/api";

export const framelabApi = {
  health: () => apiFetch<HealthResponse>("/health"),

  listProjects: () => apiFetch<{ projects: Project[] }>("/api/v1/projects"),
  createProject: (body: { name: string; description?: string; aspect_ratio?: string; resolution?: string; fps?: number }) =>
    apiFetch<Project>("/api/v1/projects", { method: "POST", body: JSON.stringify(body) }),
  getProject: (projectId: string) => apiFetch<Project>(`/api/v1/projects/${projectId}`),

  listMedia: (projectId: string, role?: MediaRole) =>
    apiFetch<{ assets: MediaAsset[] }>(
      `/api/v1/projects/${projectId}/media${role ? `?role=${role}` : ""}`
    ),
  uploadMedia: (projectId: string, role: MediaRole, file: File) => {
    const fd = new FormData();
    fd.append("role", role);
    fd.append("file", file);
    return apiFetch<MediaAsset>(`/api/v1/projects/${projectId}/media`, { method: "POST", body: fd });
  },
  mediaStreamUrl: (streamPath: string) => apiUrl(streamPath),

  analyseReference: (projectId: string, assetIds: string[], profileName = "") =>
    apiFetch<JobRecord>("/api/v1/reference/analyse", {
      method: "POST",
      body: JSON.stringify({ project_id: projectId, asset_ids: assetIds, profile_name: profileName }),
    }),
  analyseFootage: (projectId: string, assetIds?: string[]) =>
    apiFetch<JobRecord>("/api/v1/footage/analyse", {
      method: "POST",
      body: JSON.stringify({ project_id: projectId, asset_ids: assetIds ?? null }),
    }),

  getTimeline: (projectId: string) => apiFetch<Timeline>(`/api/v1/timeline/${projectId}`),
  getTimelineHistory: (projectId: string) => apiFetch<TimelineHistory>(`/api/v1/timeline/${projectId}/history`),
  addClip: (
    projectId: string,
    body: { track_id: string; media_asset_id: string; source_in_ms: number; source_out_ms: number; timeline_start_ms: number; playback_speed?: number }
  ) => apiFetch<{ timeline: Timeline }>(`/api/v1/timeline/${projectId}/clips`, { method: "POST", body: JSON.stringify(body) }),
  updateClip: (projectId: string, clipId: string, body: Record<string, unknown>) =>
    apiFetch<{ timeline: Timeline }>(`/api/v1/timeline/${projectId}/clips/${clipId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  splitClip: (projectId: string, clipId: string, splitAtMs: number) =>
    apiFetch<{ timeline: Timeline }>(`/api/v1/timeline/${projectId}/clips/${clipId}/split`, {
      method: "POST",
      body: JSON.stringify({ split_at_ms: splitAtMs }),
    }),
  deleteClip: (projectId: string, clipId: string) =>
    apiFetch<Timeline>(`/api/v1/timeline/${projectId}/clips/${clipId}`, { method: "DELETE" }),
  undoTimeline: (projectId: string) =>
    apiFetch<Timeline>(`/api/v1/timeline/${projectId}/undo`, { method: "POST" }),
  redoTimeline: (projectId: string) =>
    apiFetch<Timeline>(`/api/v1/timeline/${projectId}/redo`, { method: "POST" }),

  listOverlays: (projectId: string) => apiFetch<{ overlays: OverlaySpec[] }>(`/api/v1/overlays/${projectId}`),
  createOverlay: (projectId: string, body: { overlay_type: string; template: string; text: string; start_ms: number; duration_ms: number }) =>
    apiFetch<OverlaySpec>(`/api/v1/overlays/${projectId}`, { method: "POST", body: JSON.stringify(body) }),

  sendAgentChat: (projectId: string, instruction: string, conversationId?: string) =>
    apiFetch<AgentRun>("/api/v1/agent/chat", {
      method: "POST",
      body: JSON.stringify({ project_id: projectId, instruction, conversation_id: conversationId }),
    }),
  getAgentRun: (runId: string) => apiFetch<AgentRun>(`/api/v1/agent/runs/${runId}`),
  getAgentRunEvents: (runId: string) => apiFetch<{ events: AgentActivityEvent[] }>(`/api/v1/agent/runs/${runId}/events`),
  approveAgentRun: (runId: string, decision: "approved" | "rejected") =>
    apiFetch<AgentRun>(`/api/v1/agent/runs/${runId}/approve`, {
      method: "POST",
      body: JSON.stringify({ decision }),
    }),
  cancelAgentRun: (runId: string) =>
    apiFetch<AgentRun>(`/api/v1/agent/runs/${runId}/cancel`, { method: "POST" }),
  agentStreamUrl: (runId: string) => apiUrl(`/api/v1/agent/runs/${runId}/stream`),

  startPreviewRender: (projectId: string) =>
    apiFetch<{ job: JobRecord; render: RenderOutput }>(`/api/v1/render/${projectId}/preview`, { method: "POST" }),
  startExportRender: (projectId: string, preset: "preview" | "standard" | "high_quality") =>
    apiFetch<{ job: JobRecord; render: RenderOutput }>(`/api/v1/render/${projectId}`, {
      method: "POST",
      body: JSON.stringify({ preset }),
    }),
  listRenderJobs: (projectId: string) => apiFetch<{ renders: RenderOutput[] }>(`/api/v1/render/${projectId}/jobs`),
  getRenderJob: (jobId: string) => apiFetch<{ job: JobRecord; render: RenderOutput }>(`/api/v1/render/jobs/${jobId}`),
  cancelRenderJob: (jobId: string) => apiFetch<{ job: JobRecord }>(`/api/v1/render/jobs/${jobId}/cancel`, { method: "POST" }),

  startQA: (projectId: string, exportId: string) =>
    apiFetch<{ job: JobRecord }>(`/api/v1/qa/${projectId}/exports/${exportId}`, { method: "POST" }),
  listQAReports: (projectId: string) => apiFetch<{ reports: QAReport[] }>(`/api/v1/qa/${projectId}`),
  rerunQA: (reportId: string) => apiFetch<{ job: JobRecord }>(`/api/v1/qa/reports/${reportId}/rerun`, { method: "POST" }),

  getWaveform: (projectId: string, assetId: string, bins = 80) =>
    apiFetch<WaveformResponse>(`/api/v1/audio/${projectId}/assets/${assetId}/waveform?bins=${bins}`),
  getDucking: (projectId: string) => apiFetch<DuckingSettings>(`/api/v1/audio/${projectId}/ducking`),
  saveDucking: (projectId: string, body: Omit<DuckingSettings, "project_id">) =>
    apiFetch<DuckingSettings>(`/api/v1/audio/${projectId}/ducking`, { method: "PUT", body: JSON.stringify(body) }),
  updateClipAutomation: (
    projectId: string,
    clipId: string,
    body: {
      volume?: number;
      audio_fade_in_ms?: number;
      audio_fade_out_ms?: number;
      volume_keyframes?: Array<{ time_ms: number; volume: number }>;
    }
  ) =>
    apiFetch<{ timeline: Timeline }>(`/api/v1/audio/${projectId}/clips/${clipId}/automation`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
};

