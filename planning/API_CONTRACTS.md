# Phase 1 — Draft API Contracts (`/api/v1`)

> Draft contracts for Phases 2–9. All long-running operations return `202 Accepted` with a `job_id` polled via `GET /api/v1/jobs/{job_id}` (or streamed via SSE).

## Health & System
| Method | Path | Response Summary |
|---|---|---|
| `GET` | `/health` | `{ status, version, ffmpeg_ok, ffprobe_ok, whisper_model_present, remotion_ready, free_ram_mb }` |

## Projects & Media (Engine 3 Storage)
| Method | Path | Body / Params | Response |
|---|---|---|---|
| `POST` | `/api/v1/projects` | `{ name, aspect_ratio, fps, resolution }` | `201` Project record |
| `GET` | `/api/v1/projects` | `?limit=50` | `{ projects: [...] }` |
| `GET` | `/api/v1/projects/{project_id}` | — | Project + assets + timeline summary |
| `DELETE` | `/api/v1/projects/{project_id}` | — | Soft/explicit delete (never auto-triggered) |
| `POST` | `/api/v1/projects/{project_id}/media` | `multipart/form-data` (`role=raw\|reference\|audio\|image`) | `201` Asset ID + `ffprobe` metadata |
| `GET` | `/api/v1/projects/{project_id}/media/{asset_id}/stream` | Range header supported | Media file stream |

## Engine 1 — Reference Video Intelligence
| Method | Path | Body / Params | Response |
|---|---|---|---|
| `POST` | `/api/v1/reference/analyse` | `{ project_id, asset_ids[], profile_name? }` | `202` `{ job_id }` |
| `GET` | `/api/v1/reference/profiles` | — | `{ profiles: [...] }` |
| `GET` | `/api/v1/reference/profiles/{profile_id}` | — | Full `ReferenceStyleProfile` JSON |
| `PATCH` | `/api/v1/reference/profiles/{profile_id}` | Partial style overrides | Updated profile |

## Engine 2 — AI Editing Decision
| Method | Path | Body / Params | Response |
|---|---|---|---|
| `POST` | `/api/v1/decisions/plan` | `{ project_id, raw_asset_ids[], profile_id?, instruction, mode, transcribe_opt_in? }` | `202` `{ job_id }` |
| `GET` | `/api/v1/decisions/plans/{plan_id}` | — | Editable `EditDecisionPlan` JSON |
| `POST` | `/api/v1/decisions/plans/{plan_id}/approve` | Optional user segment edits | Converts approved plan → Project Timeline |

## Engine 3 — Professional Timeline & History
| Method | Path | Body / Params | Response |
|---|---|---|---|
| `GET` | `/api/v1/projects/{project_id}/timeline` | — | Tracks `V1–V3`, `A1–A3`, `T1–T2` + clips + keyframes |
| `PUT` | `/api/v1/projects/{project_id}/timeline` | Full validated timeline JSON | Saves + pushes Undo snapshot |
| `POST` | `/api/v1/projects/{project_id}/timeline/undo` | — | Restores previous timeline state |
| `POST` | `/api/v1/projects/{project_id}/timeline/redo` | — | Reapplies undone timeline state |
| `POST` | `/api/v1/projects/{project_id}/subtitles/import-srt` | `{ srt_text, track }` | Parsed & added caption clips |
| `GET` | `/api/v1/projects/{project_id}/subtitles/export-srt` | — | UTF-8 `.srt` download |

## Engine 4 — Rendering & Engine 5 — Quality Assurance
| Method | Path | Body / Params | Response |
|---|---|---|---|
| `POST` | `/api/v1/render/jobs` | `{ project_id, resolution, aspect_ratio, fps, use_remotion_overlays }` | `202` `{ job_id }` |
| `GET` | `/api/v1/jobs/{job_id}` | — | `{ job_id, type, status, progress, stage, error, result_id }` |
| `GET` | `/api/v1/render/{render_id}/preview` | Range supported | Verified MP4 stream |
| `GET` | `/api/v1/render/{render_id}/download` | — | MP4 attachment download |
| `GET` | `/api/v1/qa/{render_id}/report` | — | `QualityReport` (`status: pass\|warn\|fail`, sync drift, black frames, audio LUFS, frame grabs) |

