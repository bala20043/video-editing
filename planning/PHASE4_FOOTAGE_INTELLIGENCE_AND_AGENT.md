# FrameLab Phase 4 — Raw Footage Intelligence & AI Editing Agent

## Architecture Overview
Phase 4 adds three modular layers on top of the Phase 2 FastAPI/SQLite foundation and Phase 3 Reference Video Intelligence Engine:

1. **Raw Footage Intelligence Engine (`app/engines/footage_intel/`)**
   - `video_probe.py` — FFprobe container/stream metadata (duration, resolution, aspect ratio, rotation, FPS, codecs, streaming SHA-256).
   - `scene_analysis.py` — Reuses Phase 3 FFmpeg `scdet` scene detection to build `ShotInfo` descriptors.
   - `quality_analysis.py` — FFmpeg `blackdetect`/`freezedetect`, BT.709 brightness/contrast, exposure flags, and NumPy Laplacian variance blur indicator (no OpenCV required).
   - `audio_analysis.py` — Reuses Phase 3 `ebur128`/`silencedetect` and adds peak clipping warning, noise-floor indicator, and silence-based speech activity ratio.
   - `duplicate_detection.py` — Exact SHA-256 duplicates + compact 8×8 average-hash near-duplicate detection (never deletes files).
   - `speech_analysis.py` — Explicitly opt-in Whisper gate (`enable_whisper=False` by default to protect RAM).
   - `footage_analyzer.py` — Sequential orchestrator persisting `FootageAnalysisProfile` to `data/projects/{project_id}/footage_profiles/{profile_id}.json` and SQLite `footage_profiles`.

2. **AI Editing Decision Engine (`app/engines/editing_decisions/`)**
   - `shot_selector.py`, `pacing_engine.py`, `story_structure.py`, `audio_decisions.py`, `reference_matcher.py`, `decision_explainer.py`, `decision_engine.py`.
   - Converts real `FootageAnalysisProfile`, optional Phase 3 `ReferenceStyleProfile`, and user instructions into a validated, explainable `EditingDecisionPlan` persisted to `data/projects/{project_id}/editing_plans/{plan_id}.json` and SQLite `editing_plans`.
   - **Plan only:** never modifies, trims, deletes, or renders original footage.

3. **Antigravity-Style FrameLab AI Agent (`app/agent/`)**
   - `intent_parser.py` — Deterministic rule-based intent parser with honest `execution_mode` (`rule_based` vs `cloud_llm`).
   - `context_manager.py` — Loads real project assets, profiles, and plans from SQLite.
   - `planner.py` — Dynamically generates multi-step execution plans from project context.
   - `tool_registry.py` — Strict allowlist of 8 tools (`list_project_assets`, `inspect_video_metadata`, `analyse_raw_footage`, `get_footage_profile`, `analyse_reference_video`, `get_reference_profile`, `generate_editing_plan`, `explain_editing_decisions`).
   - `tool_executor.py` — Pydantic input validation + persistent `agent_tool_executions` records.
   - `approval_manager.py` — Separates read-only/analysis/plan tasks from state-modifying/destructive operations.
   - `event_manager.py` — Structured `agent_activity_events` for the Activity tab and SSE stream.
   - `orchestrator.py` & `service.py` — Executes runs through the existing single-concurrency FIFO queue.

## Database Migration (v2 → v3)
Additive transactional migration in `app/db/database.py` (preserving all Phase 2 & 3 tables and rows):
- `footage_profiles`
- `editing_plans`
- `agent_conversations`
- `agent_runs`
- `agent_tool_executions`
- `agent_activity_events`

## API Endpoints (`/api/v1`)
- Footage: `POST /footage/analyse`, `GET /footage/profiles`, `GET /footage/profiles/{profile_id}`
- Editing Decisions: `POST /editing/plan`, `GET /editing/plans`, `GET /editing/plans/{plan_id}`
- Agent: `POST /agent/chat`, `GET /agent/conversations`, `GET /agent/conversations/{conversation_id}`, `GET /agent/runs/{run_id}`, `GET /agent/runs/{run_id}/events`, `GET /agent/runs/{run_id}/stream` (SSE), `GET /agent/tools`, `POST /agent/runs/{run_id}/approve`, `POST /agent/runs/{run_id}/cancel`

## Performance & Hardware Decisions
Designed for ~5.85 GB RAM, integrated Radeon (no CUDA):
- Zero large local LLM downloads; Whisper is never loaded automatically.
- Bounded frame sampling (`≤320px` wide) and single-worker FIFO queue concurrency (`1`).
- Temporary analysis frames cleaned only after successful persistence; failed-job artifacts retained for debugging.

## Running Locally
```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## Known Limitations
- No OCR or automatic Whisper transcription enabled in Phase 4.
- Quality/blur/near-duplicate metrics are lightweight heuristics, not optical-flow QC.
- Cloud LLM integration is gated behind explicit opt-in (`FRAMELAB_ENABLE_CLOUD_LLM=true` + API key); default mode is `rule_based`.
- No React frontend, timeline rendering, or FFmpeg export is implemented yet (later phases).

