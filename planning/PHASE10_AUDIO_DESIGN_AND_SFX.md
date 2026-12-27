# FrameLab Phase 10 — Professional Audio Design & SFX Workflows

## Architecture Overview
Phase 10 extends the existing Phase 5 timeline, Phase 6 FFmpeg audio mixer, Phase 9 Figma-matched React Studio UI, and FrameLab Agent with professional audio workflows (zero duplicate engines).

### New Engine (`app/engines/audio/`)
- `models.py` — `AudioCategory` (`voice_over`, `dialogue`, `music`, `sfx`, `ambient`), `VolumeKeyframe`, `WaveformResponse`, `DuckingRegion`, `DuckingSettings`, `ClipAutomationUpdateRequest`.
- `waveform.py` — FFmpeg mono `4000 Hz` s16le PCM peak extractor (capped at `600s`), cached by SHA-256 `(asset_id, file_size, mtime_ns, bins)` under `data/waveform_cache/`.
- `automation.py` — Validates/deduplicates integer-ms `VolumeKeyframe` points and generates FFmpeg `volume='<expr>':eval=frame` piecewise-linear automation expressions.
- `ducking.py` — Persists `audio_ducking_settings` per project in SQLite and builds smooth attack/release FFmpeg volume envelopes (`min(...)`) applied to music tracks.

### Phase 6 Mixer Extensions (`app/engines/rendering/audio_mixer.py`)
- Backward-compatible `Track.gain` (`default=1.0`) & `Track.category`.
- Dynamic clip-level `volume_keyframes` applied via `eval=frame`.
- Smooth background music ducking envelope applied after `adelay` positioning.
- Preserves mute/solo logic, fades, `alimiter=limit=0.95`, and optional `loudnorm`.

## Database Migration (v7 → v8)
Additive migration adding `audio_ducking_settings` (`project_id` PK/FK, `enabled`, `duck_amount_db`, `attack_ms`, `release_ms`, `regions_json`, `updated_at`). All Phase 2–9 tables preserved.

## API Endpoints (`/api/v1/audio`)
- `GET /{project_id}/assets/{asset_id}/waveform?bins=120`
- `GET /{project_id}/ducking`
- `PUT /{project_id}/ducking`
- `PATCH /{project_id}/clips/{clip_id}/automation`

## Agent Tools
- `list_audio_assets` (`read_only`)
- `configure_music_ducking` (`state_modifying`, approval-gated)

## Known Limitations
- Waveform generation decodes up to 10 minutes at 4 kHz mono to protect ~6 GB RAM machines.
- Automatic speech-triggered ducking requires explicit regions (or future Whisper/VAD region generation); manual ducking windows are fully supported and persisted.
- Audio Library UI sits inside the existing Editing Workspace without changing the approved Figma 3-screen layout.

