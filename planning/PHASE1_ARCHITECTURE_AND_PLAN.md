# Phase 1 — New AI Video Editor: Architecture & Planning Report

> **Status:** Planning Only (Phase 1) · **No application code written, no packages installed, no existing files modified.**  
> **Project Root:** `c:\Users\balam\Downloads\vs coding project\editing`  
> **Verified Backup:** `c:\Users\balam\Downloads\vs coding project\AI_VIDEO_RESOURCES` (`3.27 GB`)  
> **Primary Focus:** **Professional AI Video Editing FIRST.** (AI Video Creation is deferred until Editing + QA pass production verification.)

---

## 1. Final Technology Stack & Justification

| Layer | Choice | Actual Status on PC | Why Chosen |
|---|---|---|---|
| **Frontend UI** | React 19 + TypeScript + Vite + Tailwind CSS v4 | Node `v24.11.1`, npm `11.6.2` ready | Fast, modular, low runtime memory, easy Electron bundling |
| **Backend API** | Python `3.12.10` + FastAPI + Uvicorn + Pydantic | **Installed** in `.venv` | Async HTTP, typed contracts, seamless Python media tooling |
| **Primary Video Engine** | **FFmpeg 9.1 + FFprobe** (`libass`, `HarfBuzz-ng`, `xfade`, `libx264`, `aac`) | **Installed** in PATH | Fastest, lowest-RAM deterministic cutting, grading, audio ducking & Tamil shaping |
| **Motion / Typography Layer** | **Remotion** (kinetic titles/captions/overlays) + **GSAP** | GSAP in `motion-educator`; Remotion **to be installed locally** in Phase 7 | Crisp React-authored motion graphics rendered strictly at `--concurrency=1` |
| **Video & Audio Analysis** | FFprobe + FFmpeg filters (`scdet`, `blackdetect`, `silencedetect`, `ebur128`) + NumPy + SciPy + `librosa` + `Pillow` | **Installed** in `.venv` (`cv2` missing — optional `opencv-python-headless` later) | CPU-friendly, avoids loading whole videos into RAM |
| **Speech Recognition (ASR)** | OpenAI **Whisper `base.pt`** (local, **opt-in only**) | **Installed** (`models/whisper/base.pt`, 138.53 MB) | Works offline on CPU; opt-in to protect 5.85 GB RAM |
| **Text-to-Speech (TTS)** | **Edge TTS** (`edge-tts 7.4.2`) | **Installed** in `.venv` | Free, fast, high-quality English & Tamil (`Pallavi`, `Valluvar`) voices |
| **Database** | **SQLite** (local-first, stdlib `sqlite3`) + optional Supabase adapter later | **Built-in** (`sqlite3`) + `supabase 2.34.3` installed | Zero-config, single-file reliability, works offline |
| **Desktop Shell** | **Electron** (added in Phase 11) | Not installed in cleaned repo yet | Reuses exact React + FastAPI build for Windows 10/11 |

---

## 2. Complete System Architecture

The system is built as **five independent, contract-driven Python/Node engines** orchestrated by a thin FastAPI layer, with a single SQLite database and strict separation of **permanent user media** vs. **ephemeral render artifacts**.

### Architecture Diagram

```mermaid
flowchart TB
  subgraph Client["Client Layer"]
    UI["React + TS + Tailwind Studio"]
    EL["Electron Shell (Phase 11, Local Mode)"]
  end

  subgraph API["FastAPI Control Plane (127.0.0.1:8000)"]
    REST["Typed REST API + SSE Progress"]
    DB[("SQLite Project DB")]
    QM["Sequential Job Queue (concurrency = 1)"]
  end

  subgraph Engines["5 Independent Core Engines"]
    E1["1. Reference Intelligence Engine<br/>(FFprobe / FFmpeg / Pillow / librosa)"]
    E2["2. AI Editing Decision Engine<br/>(Scene / Speech / Cut Planner + optional LLM)"]
    E3["3. Professional Editing Engine<br/>(Multi-track EDL / Keyframes / Grade / Audio)"]
    E4["4. Professional Rendering Engine<br/>(FFmpeg Primary + Remotion Overlay Pass)"]
    E5["5. Quality Assurance Engine<br/>(FFprobe / Black / Silence / A-V Sync / Frames)"]
  end

  subgraph Store["Filesystem Storage (Safe Separation)"]
    PERM[("Permanent Media & Projects<br/>raw/ · refs/ · profiles/ · exports/")]
    TEMP[("Temp Render Workspace<br/>tmp/&lt;job_id&gt;/ (auto-cleaned after QA pass)")]
  end

  UI --> REST
  EL --> UI
  REST --> DB
  REST --> QM
  QM --> E1
  QM --> E2
  QM --> E3
  QM --> E4
  E4 --> E5
  E1 --> PERM
  E2 --> DB
  E3 --> DB
  E4 --> TEMP
  E4 --> PERM
  E5 --> PERM
```

---

## 3. Proposed Folder Structure (Future Phases — Not Created Yet)

```text
editing/
├── planning/                       # Phase 1 docs (this folder)
├── app/                            # Phase 2+ new FastAPI backend
│   ├── main.py
│   ├── config.py
│   ├── db/                         # SQLite schema & repositories
│   ├── api/                        # Thin HTTP routers
│   ├── queue/                      # Sequential single-worker job runner
│   └── engines/
│       ├── reference_intel/        # Engine 1
│       ├── editing_decisions/      # Engine 2
│       ├── pro_editor/             # Engine 3
│       ├── renderer/               # Engine 4 (FFmpeg + Remotion bridge)
│       └── qa/                     # Engine 5
├── web/                            # Phase 2+ new React + TS + Tailwind UI
│   └── src/
│       ├── api/
│       ├── components/
│       └── features/
├── remotion/                       # Phase 7 Remotion kinetic overlay compositions
├── desktop/                        # Phase 11 Electron wrapper
├── data/                           # Gitignored runtime data (SQLite + permanent media)
│   ├── editor.sqlite
│   ├── projects/<project_id>/{raw,refs,audio,exports,versions}/
│   └── tmp/<job_id>/               # Disposable render cache (post-QA cleanup)
├── tests/                          # Unit, FFmpeg, API & Playwright E2E tests
├── .agents/skills/                 # PRESERVED (10 project skills)
├── models/whisper/base.pt          # PRESERVED (Whisper Base ASR)
└── workspace/motion-educator/      # PRESERVED (engine + GPS English/Tamil projects)
```

---

## 4. Detailed Workflows for All Five Engines

### Engine 1 — Reference Video Intelligence Engine
- **Inputs:** 1–5 reference videos (MP4/MOV/WebM).
- **Steps:**
  1. `ffprobe` metadata (codec, fps, resolution, aspect ratio, duration, audio layout).
  2. FFmpeg `scdet` shot-boundary detection → compute average/median/P90 clip duration & cuts/min.
  3. Bounded frame sampling (1 frame per shot / max 12 frames per reference) saved as JPEG thumbnails.
  4. Colour palette & luminance analysis via `Pillow` + `NumPy` (dominant hex swatches, brightness, contrast, warm/cool bias, saturation).
  5. Transition & motion heuristics (frame-difference slope across cut boundaries for hard-cut vs. dissolve/fade; zoom/pan motion score).
  6. Typography/caption placement detection (bottom/center text-band contrast & edge density heuristics; optional OCR deferred).
  7. Audio & SFX profiling via `librosa`/`scipy` + FFmpeg `ebur128` (loudness LUFS, dynamic range, estimated tempo/BPM, silence ratio).
- **Output:** Reusable, user-editable **`ReferenceStyleProfile` JSON** stored in SQLite + preview thumbnails. *(Never claims to retrain an AI model.)*

### Engine 2 — AI Editing Decision Engine
- **Inputs:** Raw footage + optional `ReferenceStyleProfile` + user natural-language instruction (English or Tamil) + target mode (`full`, `highlight`, `shorts_9x16`).
- **Steps:**
  1. Raw footage analysis: `scdet` scenes, `blackdetect` black spans, `silencedetect` silence gaps, frame sharpness/activity score.
  2. Optional **Whisper `base.pt`** transcript with word/segment timestamps (only when user explicitly enables transcription).
  3. Decision planner (deterministic rule-based engine by default; optional Gemini/OpenAI planner via server-side env vars) combines reference pacing, cut rhythm, colour grade, transitions, caption style, and user prompt.
  4. Emits an **editable `EditDecisionPlan` JSON** (clips, source in/out, timeline placement, transitions, zoom cues, B-roll slots, caption cues, music/ducking levels, SFX markers) **for user review & approval before rendering**.

### Engine 3 — Professional Editing Engine
- **Capabilities:** Multi-track schema (`V1–V3`, `A1–A3`, `T1–T2`), trim/split/move/duplicate/delete, snapping, per-clip transforms & X/Y/scale/opacity keyframes, transitions (`cut`, `fade`, `dissolve`, `slide-left`, `slide-up`, `zoom-in`), colour grading (warm/cool/contrast/saturation), kinetic typography/SRT captions (UTF-8, Tamil-safe), audio volume/fade/ducking, and **non-destructive persistent Undo/Redo** in SQLite.
- **Invariant:** Never mutates original raw or reference files; all edits operate strictly on timeline JSON state.

### Engine 4 — Professional Rendering Engine
- **Strategy:** **FFmpeg-first, Remotion-on-demand** to respect low RAM:
  1. **FFmpeg pass:** Assembles cuts, transitions (`xfade`), colour grade, keyframed overlays (`overlay` + `geq` + `scale=eval=frame`), audio mixing (`amix` + `sidechaincompress` ducking + `loudnorm`).
  2. **Remotion pass (optional, Phase 7):** Renders only kinetic title/callout/caption PNG/WebM transparent overlays at `--concurrency=1` and composites them in FFmpeg.
  3. **Tamil captions:** Always routed through FFmpeg **`libass` (HarfBuzz-ng + DirectWrite)** with `Nirmala UI` / `Latha` fallback for accurate split-matra and conjunct shaping.
- **Outputs:** `1920×1080` (16:9), `1080×1920` (9:16), or `1080×1080` (1:1) H.264/AAC MP4 at 30/60 FPS with `+faststart`.

### Engine 5 — Quality Assurance Engine
- **Automated post-export checks (runs before marking job `completed` and before temp cleanup):**
  1. `ffprobe` validity: file exists, size > 0, valid video + audio streams, expected resolution/fps/duration.
  2. Black-frame scan (`blackdetect`) — flags unexpected black gaps > 0.5 s.
  3. Audio audit (`ebur128` / `silencedetect` / `volumedetect`) — checks clipping (`max_volume >= -0.2 dB`), dead silence, and LUFS range.
  4. A/V sync drift check (video stream duration vs. audio stream duration delta ≤ 0.15 s).
  5. Caption/visual frame grab (samples key moments including caption windows for visual verification).
- **Output:** Structured **`QualityReport` JSON** (`pass` / `warn` / `fail` + specific issues & suggested fixes).

---

## 5. Frontend/Backend Communication & Data Flow

```mermaid
sequenceDiagram
  participant User
  participant React as React UI
  participant API as FastAPI + SQLite
  participant Q as Sequential Worker
  participant Eng as 5 Engines

  User->>React: Upload Reference & Raw Videos
  React->>API: POST /api/v1/media/upload (streaming chunks)
  API-->>React: Asset IDs + ffprobe metadata
  User->>React: Analyse Reference
  React->>API: POST /api/v1/reference/analyse
  API->>Q: Enqueue job (concurrency=1)
  Q->>Eng: Engine 1 -> StyleProfile JSON
  React->>API: GET /api/v1/jobs/{id} (poll / SSE)
  User->>React: Generate Edit Plan & Approve
  React->>API: POST /api/v1/decisions/plan
  Q->>Eng: Engine 2 -> EditDecisionPlan JSON
  User->>React: Adjust Timeline & Click Export
  React->>API: PUT /api/v1/projects/{id}/timeline
  React->>API: POST /api/v1/render/jobs
  Q->>Eng: Engine 4 (FFmpeg/Remotion) -> Engine 5 (QA Report)
  API-->>React: Verified MP4 Preview + Download + QualityReport
```

---

## 6. Storage, Source Protection & Cleanup Policy

- **Permanent (NEVER auto-deleted):** `data/editor.sqlite`, `raw/*`, `refs/*`, `audio/*`, `profiles/*`, `versions/*`, and QA-passed `exports/*.mp4`.
- **Temporary (auto-cleaned ONLY after Engine 5 QA passes):** `data/tmp/<job_id>/*` (intermediate frames, proxy clips, filter files, partial encodes).
- **Failure recovery:** Failed/interrupted jobs retain temp artifacts for `TEMP_RETENTION_HOURS` (default `24h`).
- **Path safety:** All file paths are generated from validated UUIDs; user filenames are sanitized; traversal (`..`) is blocked.

---

## 7. Reusable Skills & Model Inventory (Preserved & Verified)

- **10 Project-level skills (`.agents/skills/`):** `motion-educator`, `ffmpeg`, `changelog-video`, `remotion-best-practices`, `real-sound`, `earshot`, `openverse-sfx`, `yt-dlp`, `captions-overlay`, `openai-whisper`.
- **23 Global skills (`C:\Users\balam\.gemini\config\skills\`):** All 10 above + 13 Remotion skills (`remotion-captions`, `remotion-create`, `remotion-docs`, `remotion-elements`, `remotion-interactivity`, `remotion-license`, `remotion-maps`, `remotion-markup`, `remotion-multimedia`, `remotion-render`, `remotion-saas`, `remotion-studio`, `remotion-upgrade`).
- **1 Local AI model:** `models/whisper/base.pt` (`145,262,807` B, SHA-256 verified in backup).
- **External CLIs:** `ffmpeg 9.1`, `ffprobe 9.1`, `node v24.11.1`, `npm 11.6.2`.
- **Verified backup:** `c:\Users\balam\Downloads\vs coding project\AI_VIDEO_RESOURCES` (`3.27 GB`).

---

## 8. Low-RAM Hardware & Performance Strategy

Measured host state: **5.85 GB total usable RAM** (`0.59 GB` free during audit), AMD Ryzen 5 5500U, integrated Radeon (no CUDA), **232.28 GB free disk**.
1. **Strict single-job sequential queue** (`max_concurrency = 1`) — never run two renders or analyses in parallel.
2. **Disk-streaming analysis** — FFmpeg reads frames/audio in bounded chunks; never load whole videos into NumPy arrays.
3. **FFmpeg-first rendering** — Remotion runs only for lightweight overlay tracks at `--concurrency=1`.
4. **Opt-in Whisper `base.pt`** — unloaded immediately after transcription; never loaded at server startup.
5. **No large local LLMs** — deterministic editing planner by default; optional cloud LLM API via env vars.

---

## 9. Testing & Quality Assurance Strategy

- **Unit tests (per engine):** Pure Python tests with synthetic FFmpeg fixtures (no huge media committed).
- **FFmpeg integration tests:** Real renders verifying transitions, colour shifts, X/Y/scale/opacity keyframes, audio ducking, and Tamil `libass` pixel visibility.
- **QA gate tests:** Intentionally broken inputs (0-byte MP4, silent track, black frame, A/V drift) must trigger `fail`/`warn`.
- **API contract tests:** FastAPI `TestClient` validation, path traversal rejection, job queue FIFO ordering.
- **Playwright E2E tests:** Upload → analyse → approve plan → timeline edit → undo/redo across reload → export → inspect QA report (`0` console/page errors).

---

## 10. Risks & Technical Limitations

| Risk / Limitation | Mitigation |
|---|---|
| Very tight RAM (`5.85 GB` total) | Enforce `concurrency=1`, stream via FFmpeg, unload Whisper, skip heavy local LLMs |
| `cv2` & `remotion` not currently installed | FFmpeg + Pillow + NumPy cover Phases 2–5 without `cv2`; install `remotion` locally only in Phase 7 |
| Free-tier cloud storage limit (50 MB on Supabase) | Local SQLite/disk first; optional S3/R2 adapter later for large cloud media |
| Tamil caption shaping in FFmpeg `drawtext` | Always use `libass` (`ass=` filter + HarfBuzz-ng + `Nirmala UI`/`Latha`) |
| LLM API keys absent locally | Build deterministic rule-based planner first; treat LLM APIs as optional accelerators |

---

## 11. Complete 12-Phase Development Roadmap

| Phase | Name | Primary Deliverable |
|---:|---|---|
| **1** | **Architecture & Planning** | *This report + `API_CONTRACTS.md` (complete)* |
| **2** | **Core Backend Skeleton & SQLite** | FastAPI app, SQLite schema, project CRUD, streaming media upload, sequential queue |
| **3** | **Reference Video Intelligence Engine** | `scdet` cuts, palette, transitions, audio LUFS/BPM → editable `ReferenceStyleProfile` |
| **4** | **Raw Footage Analysis & Decision Engine** | Scene/black/silence/activity scoring, optional Whisper opt-in, editable `EditDecisionPlan` |
| **5** | **Professional Editing Engine (EDL + History)** | Multi-track `V1–V3`/`A1–A3`/`T1–T2`, trim/split/move, keyframes, persistent Undo/Redo |
| **6** | **FFmpeg Rendering Pipeline** | Cuts, `xfade`, colour grade, X/Y/scale/opacity keyframes, audio ducking, Tamil `libass` |
| **7** | **Remotion Kinetic Overlay Integration** | Local Remotion project (`--concurrency=1`) for animated titles/callouts/captions |
| **8** | **Quality Assurance Engine** | Automated post-export checks (`ffprobe`, black frames, silence, sync drift, frame grabs) |
| **9** | **React + TS Studio UI** | Dark professional editor UI connected live to all 5 engines + plan review & QA report |
| **10** | **Audio Design & SFX Workflows** | Openverse/real-sound SFX placement, loudness mastering (`-16 LUFS`), music beat markers |
| **11** | **Electron Desktop Packaging** | Sandboxed Windows desktop shell, offline Local Mode, FFmpeg/FFprobe preflight |
| **12** | **End-to-End Verification & Release Prep** | Full regression, real reference→raw→export→QA verification, documentation & release |

---

## 12. Phase 1 Completion Checklist

- [x] Cleaned repository inspected (only preserved assets remain)
- [x] Verified backup confirmed (`AI_VIDEO_RESOURCES`, `3.27 GB`, SHA-256 match)
- [x] All 10 project skills + 23 global skills + Whisper `base.pt` inventoried
- [x] Installed vs. missing packages & real RAM/disk limits measured
- [x] 5-engine architecture, diagrams, folder structure & data flow designed
- [x] API contracts documented in `planning/API_CONTRACTS.md`
- [x] Low-RAM hardware strategy, QA gate, cleanup rules & 12-phase roadmap defined
- [x] Zero code written, zero packages installed, zero existing files modified

