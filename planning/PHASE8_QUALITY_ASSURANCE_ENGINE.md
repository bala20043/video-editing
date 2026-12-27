# FrameLab Phase 8 — Quality Assurance Engine

## Architecture Overview
`app/engines/quality_assurance/` inspects **actual rendered MP4 exports** (never relying solely on FFmpeg exit codes or timeline metadata).

### Pipeline
`Rendered Export` → `FFprobe Metadata Inspection` → `Video Integrity & Full Decode` → `Resolution/FPS Check` → `Black-Frame Detection` → `Freeze Detection` → `Audio Quality (ebur128/clipping/silence)` → `AV Sync Check` → `Overlay/Subtitle Bounds Check` → `Explainable 0–100 Quality Score` → `Persisted QAReport + QAFindings`

### Modules
- `models.py` — `QAThresholds`, `QAFinding`, `CategoryScore`, `QAReport`
- `media_inspector.py` — FFprobe inspection & tool version capture
- `video_integrity.py` — Missing/empty/unreadable checks, full `ffmpeg -v error -f null -` decode check, resolution/FPS validation
- `black_frame_detector.py` — `blackdetect` distinguishing short boundary fades (`info`) from extended black intervals (`warning`)
- `freeze_detector.py` — `freezedetect` distinguishing intentional still-image clips (`info`) from unexpected freezes (`warning`)
- `audio_quality.py` — `ebur128` loudness/true peak clipping risk + `silencedetect`
- `av_sync.py` — Stream start-time & duration mismatch checks with honest `inconclusive` fallback
- `overlay_visibility.py` — Overlay/subtitle bounds & empty-text checks (honestly flags `VISUAL_OCR_LIMITED` because OCR is disabled)
- `quality_scorer.py` — Weighted 0–100 category scorer with critical-failure override
- `report_generator.py` — Human-readable report summary
- `qa_manager.py` — Orchestrator & SQLite persistence

## Database Migration (v6 → v7)
Additive migration creating `qa_reports` and `qa_findings` tables and indexes. All Phase 2–7 tables preserved.

## API Endpoints (`/api/v1/qa`)
- `POST /{project_id}/exports/{export_id}` — queue QA check (`202 Accepted`)
- `GET /{project_id}` — list project QA reports
- `GET /reports/{report_id}` — full report JSON
- `GET /reports/{report_id}/findings` — list findings
- `POST /reports/{report_id}/rerun` — rerun QA on the export (`202 Accepted`)

## AI Agent Tools
Allowlisted tools in `app/agent/tool_registry.py`:
- Read-only: `get_qa_report`, `inspect_qa_findings`, `explain_quality_issue`
- Analysis: `run_export_quality_check`, `rerun_qa_check`

## Known Limitations
- Automated OCR glyph readability checks for Tamil/English overlays are not enabled in Phase 8 (`VISUAL_OCR_LIMITED`).
- Audio/video sync measures container stream start times and durations rather than acoustic/lip-sync correlation.
- CPU-only analysis via the single-concurrency FIFO queue.

