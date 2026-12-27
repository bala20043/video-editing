# FrameLab Phase 7 — Remotion Kinetic Overlay Integration

## Architecture Overview
FrameLab integrates a dedicated **Remotion 4.0.242** React/TypeScript project (`remotion/`) that consumes validated JSON `OverlaySpec` configurations from the Python FastAPI backend (`app/engines/overlays/`) and outputs transparent WebM (`libvpx` / `yuva420p`) overlay assets. FFmpeg remains the final composition and audio-mixing engine.

### Pipeline
`Timeline + OverlaySpec JSON` → `Pydantic Validation` → `Remotion Render (VP8 yuva420p, --concurrency=1)` → `Alpha Verification (FFprobe)` → `FFmpeg Overlay Composition (audio copied)` → `Existing Export Validation` → `Final MP4`

When a project has zero overlays, Phase 6 rendering runs identically without invoking Remotion.

## Remotion Project (`remotion/`)
- `src/schemas/overlay.ts` — TypeScript mirror of `OverlaySpec`
- `src/animations/presets.ts` — Deterministic entrance/exit transforms (`fade_in`, `fade_out`, `fade_in_out`, `slide_left`, `slide_right`, `slide_top`, `slide_bottom`, `scale_in`, `zoom_in`, `underline`, `expand_bg`, `kinetic`, plus `typewriter`, `word_reveal`, `letter_reveal` inside `AnimatedTitle`)
- `src/components/` — `AnimatedTitle.tsx`, `LowerThird.tsx`, `MotionGraphic.tsx` (`rect`, `line`, `circle`, `progress_bar`, `divider`, `callout`, `highlight`, `counter`), `CaptionOverlay.tsx`
- `src/compositions/OverlayComposition.tsx` — Transparent root composition (`backgroundColor: "transparent"`)
- `src/render/render_cli.mjs` — Controlled CLI entry point (`--codec=vp8`, `--pixel-format=yuva420p`, `--concurrency=1`)

## Templates (11 JSON-configurable presets)
`minimal_title`, `cinematic_title`, `documentary_title`, `news_headline`, `youtube_title`, `educational_title`, `chapter_heading`, `lower_third`, `quote_card`, `subtitle_style`, `section_transition`.

## Tamil & English Unicode Support
- Uses Windows system Tamil font fallback stack (`'Nirmala UI', 'Latha', 'Noto Sans Tamil', sans-serif`) rendered through Chromium's HarfBuzz shaping engine.
- UTF-8 SRT parser (`app/engines/overlays/srt_parser.py`) preserves full Tamil/English text and never invents word timings when absent.

## Database Migration (v5 → v6)
Additive migration adding `overlays` table (`id`, `project_id` FK, `overlay_type`, `template`, `start_ms`, `duration_ms`, `layer_index`, `spec_json`, timestamps) and `idx_overlays_project_id`. All Phase 2–6 tables preserved.

## API Endpoints (`/api/v1/overlays`)
- `GET /templates` — list available JSON templates
- `GET /{project_id}` — list project overlays
- `POST /{project_id}` — create overlay (supports `srt_text` import)
- `PATCH /{project_id}/{overlay_id}` — update overlay
- `DELETE /{project_id}/{overlay_id}` — delete overlay
- `POST /{project_id}/preview` — queue low-resolution preview render (`202 Accepted`)
- `GET /jobs/{job_id}` — poll overlay preview job status

## AI Agent Tools
7 allowlisted tools added (`state_modifying`, requiring explicit approval):
`create_title_overlay`, `create_lower_third`, `create_motion_graphic`, `create_caption_overlay`, `update_overlay`, `remove_overlay`, `preview_overlay`.

## Caching & Low-RAM Optimization
- Cache key is SHA-256 over full `OverlaySpec` + `width` + `height` + `fps` + `codec`; any edit automatically invalidates stale assets.
- Chromium/Remotion runs strictly with `--concurrency=1` and CPU rendering.

## Known Limitations
- Remotion renders overlays on CPU (`--concurrency=1`), so first-time headless browser launch and multi-overlay exports take longer on 6 GB RAM laptops.
- Word-level caption highlighting activates only when explicit word timestamps are supplied; plain SRT files show cue-level captions honestly.
- No React Studio UI yet (Phase 9).

