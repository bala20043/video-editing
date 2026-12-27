# FrameLab Phase 6 — FFmpeg Rendering Pipeline

## Architecture Overview
`app/engines/rendering/` converts real Phase 5 timelines and EDLs into validated, playable MP4 files using low-RAM CPU FFmpeg encoding (`-threads 2`, `libx264`, `yuv420p`, `aac`, `+faststart`).

### Pipeline
`Timeline / EDL` → `Validation` → `Media Resolution (FFprobe)` → `FFmpeg Command Planning` → `Streaming CPU Render (-progress pipe:1)` → `Export Validation (FFprobe + full decode)` → `Output Persistence & Temp Cleanup`

### Modules
- `models.py` — `RenderProfile`, presets (`preview`, `standard`, `high_quality`, `custom`), `StartRenderRequest`, `ResolvedClipMedia`, `ValidationReport`, `RenderOutputRecord`.
- `media_resolver.py` — Resolves stored media asset IDs safely via SQLite + storage root + FFprobe.
- `filter_builder.py` — Integer-ms-to-seconds formatting, chained `atempo` (`0.25x`–`4.0x`), video trim/speed/scale/pad/fade filters.
- `video_renderer.py` — Composes visible video/image tracks in `order_index` order onto a black canvas.
- `audio_mixer.py` — Multitrack audio mix with standard NLE mute/solo rules, clip volume, speed, fades, `alimiter=limit=0.95`, and optional `loudnorm`.
- `command_builder.py` — Builds safe list-based FFmpeg CLI args (no `shell=True`) with `-filter_complex_script`.
- `progress_tracker.py` — Parses real FFmpeg `-progress pipe:1` (`out_time_us` / `out_time_ms`) into percentages and ETA.
- `ffmpeg_runner.py` — `subprocess.Popen` runner with cooperative cancellation (`terminate()` → `kill()`) and timeouts.
- `render_validator.py` — Verifies existence, non-zero size, video stream, expected audio stream, duration tolerance, exact resolution, valid FPS, codecs, and full `ffmpeg -v error -f null -` decode check.
- `cleanup_manager.py` — Removes only `data/tmp/{job_id}/` after successful validation (preserves failed-job diagnostics).
- `render_manager.py` — End-to-end orchestrator persisting metadata in SQLite `render_outputs` and unique MP4s in `data/projects/{project_id}/exports/`.
- `preview_renderer.py` & `export_renderer.py` — Preset/override helpers.

## Database Migration (v4 → v5)
Additive migration adding `render_outputs` table and indexes (`idx_render_outputs_project_id`, `idx_render_outputs_job_id`). All Phase 2–5 tables and rows preserved.

## Render Profiles
| Preset | Resolution | FPS | Video Codec | Audio Codec | Encoder Preset | Threads |
|---|---|---|---|---|---|---|
| `preview` | 640×360 | 24 | `libx264` | `aac` (96k) | `ultrafast` (CRF 28) | 2 |
| `standard` | 1280×720 | 30 | `libx264` | `aac` (128k) | `veryfast` (CRF 23) | 2 |
| `high_quality` | 1920×1080 | 30 | `libx264` | `aac` (192k) | `fast` (CRF 18) | 2 |

## API Endpoints (`/api/v1/render`)
- `POST /{project_id}` — start export render (`202 Accepted`)
- `POST /{project_id}/preview` — start preview render (`202 Accepted`)
- `GET /{project_id}/jobs` — list project render jobs
- `GET /jobs/{job_id}` — render job + output details
- `GET /jobs/{job_id}/progress` — real progress percentage & stage
- `POST /jobs/{job_id}/cancel` — cancel render job
- `GET /jobs/{job_id}/output` — output metadata & validation report

## AI Agent Integration
Allowlisted tools added to `app/agent/tool_registry.py`:
- Read-only: `get_render_status`, `get_render_progress`, `inspect_render_output`
- State-modifying (require approval): `render_preview`, `start_video_export`, `cancel_render`

## Known Limitations
- CPU encoding only (no GPU hardware acceleration assumed for ~6 GB RAM integrated AMD graphics).
- Basic `fade_in_ms`/`fade_out_ms` and track overlay composition implemented; stylized transitions and Remotion kinetic overlays belong to later phases.
- Text track (`T1`) rendering and subtitle burn-in are reserved for subsequent phases.
- No React frontend or QA engine yet (Phases 7–9).

