# FrameLab Phase 5 — Professional Editing Engine

## Architecture Overview
`app/engines/timeline/` converts validated Phase 4 `EditingDecisionPlan` objects into an editable, persistent, multitrack timeline using **integer milliseconds (`*_ms`)** to avoid floating-point drift.

### Modules
- `models.py` — `EDLEntry`, `Track`, `TimelineClip`, `Timeline`, `TimelineHistoryEntry`, `TimelineHistoryResponse`, and API request schemas.
- `validation.py` — Validates track existence/locking, media asset ownership, source bounds, playback speed (`0.25x`–`4.0x`), non-negative positions, and non-overlap rules (enforced only when `allow_overlap=False`).
- `serialization.py` — JSON state serialization + Phase 2 Home summary sync.
- `history_manager.py` — Transactional SQLite Undo/Redo using monotonic `seq_index` and `history_cursor`.
- `track_manager.py` — Default tracks (`V1`, `V2`, `A1`, `A2`, `T1`), add/update/reorder/remove.
- `clip_manager.py` — Add, move, trim, speed, duration, track-change, split (strict integer ms), and remove.
- `edl_builder.py` — Builds validated `EDLEntry` items & clips from Phase 4 plans without inventing footage.
- `edit_operations.py` — `TimelineConflictError` and `HistoryBoundaryError`.
- `timeline_manager.py` — Orchestrates transactional mutations, optimistic concurrency (`expected_version`), EDL conversion, and Undo/Redo.

## Database Migration (v3 → v4)
Safe additive migration in `app/db/database.py` (all Phase 2–4 tables preserved):
- `timelines` (`id`, `project_id` UNIQUE FK, `version`, `history_cursor`, `timeline_json`, `edl_json`, timestamps)
- `timeline_history` (`id`, `timeline_id` FK, `seq_index`, `operation`, `snapshot_json`, `created_at`)

## API Endpoints (`/api/v1/timeline/{project_id}`)
- `GET /` · `PUT /`
- `GET /tracks` · `POST /tracks` · `PATCH /tracks/{track_id}` · `DELETE /tracks/{track_id}`
- `POST /clips` · `PATCH /clips/{clip_id}` · `DELETE /clips/{clip_id}` · `POST /clips/{clip_id}/split`
- `POST /undo` · `POST /redo` · `GET /history`
- `POST /generate-from-plan`
- Also wired Phase 2 contracts: `POST /api/v1/projects/{project_id}/timeline/undo` and `/redo`.

## Phase 4 AI Agent Integration
Allowlisted tools added to `app/agent/tool_registry.py`:
- Read-only: `get_timeline`, `inspect_timeline`
- State-modifying (require explicit user approval before executing): `generate_timeline_from_editing_plan`, `propose_clip_move`, `propose_clip_trim`, `propose_clip_split`, `propose_track_change`

When a user requests timeline mutations, the agent pauses at `awaiting_approval` until `POST /api/v1/agent/runs/{run_id}/approve` is called with `decision: "approved"`. Rejections cancel the run without modifying the timeline.

## Known Limitations
- Phase 5 manages timeline state and EDL only — no FFmpeg/Remotion rendering or MP4 export yet (later phases).
- No React frontend implemented yet.
- Audio/video waveform preview and keyframe curves are scheduled for subsequent phases.

