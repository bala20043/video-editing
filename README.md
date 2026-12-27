# FrameLab — AI Video Editor

FrameLab is a local-first Windows desktop AI Video Editor built around a Figma-matched React Studio UI, a modular FastAPI backend, SQLite persistence, FFmpeg/FFprobe media processing, offline Remotion kinetic overlays, automated quality assurance, and a rule-based AI Editing Agent.

- **Current branch:** `feature/framelab-new-ui`
- **Desktop release:** `11.0.0` (`desktop/release/FrameLab Setup 11.0.0.exe`, **252.76 MB**)
- **Backend API:** `2.0.0-phase2` (SQLite schema version `8`, single-worker queue `concurrency=1`)

---

## Architecture

| Layer | Location | Technology |
|---|---|---|
| **Studio UI** | `frontend/` | React `18.3.1`, TypeScript `5.7.2`, Vite `5.4.11`, Tailwind CSS `3.4.15`, `lucide-react` `0.460.0` |
| **Desktop Shell** | `desktop/` | Electron `33.2.1`, `electron-builder` `25.1.8` (NSIS), `contextIsolation=true`, `nodeIntegration=false`, `sandbox=true` |
| **Backend API** | `app/` | Python `3.12`, FastAPI `0.168.4`, Uvicorn `0.58.0`, Pydantic `2.14.4`, `python-multipart` |
| **Database** | `data/editor.sqlite` (dev) / `%APPDATA%\framelab-desktop\data\editor.sqlite` (installed) | SQLite (schema `v8`, transactional migrations) |
| **Job Worker** | `app/queue/` | Persistent sequential queue (`concurrency=1` for ~6 GB RAM CPUs) |
| **Reference Intelligence** | `app/engines/reference_intel/` | FFmpeg scene/color/motion/transition + `ebur128` + `librosa` BPM analysis |
| **Footage Intelligence** | `app/engines/footage_intel/` | Shot segmentation, quality metrics & profile persistence |
| **Editing Decisions & Agent** | `app/engines/editing_decisions/`, `app/agent/` | Deterministic rule-based planner & approval-gated tool execution |
| **Multitrack Timeline** | `app/engines/timeline/` | Tracks, integer-ms clips, EDL generation, persistent Undo/Redo history |
| **Audio Design & SFX** | `app/engines/audio/` | Cached waveform peaks, volume automation keyframes, music ducking |
| **Video Rendering** | `app/engines/rendering/` | Low-memory CPU FFmpeg (`libx264`/`aac`, `-threads 2`), progress parsing & FFprobe validation |
| **Kinetic Overlays** | `remotion/`, `app/engines/overlays/` | Remotion `4.0.242` transparent WebM (`yuva420p`) + Tamil/English shaping + FFmpeg compositing |
| **Quality Assurance** | `app/engines/quality_assurance/` | Integrity/decode, black/freeze frames, loudness/silence, A/V sync, overlay bounds & scoring |

---

## Installation & Development Setup

### Prerequisites
- **Windows 10/11** (64-bit) for desktop installer builds.
- **Python 3.12**
- **Node.js** (`v20+` / `v24+`) and **npm**
- **FFmpeg & FFprobe** on `PATH` (e.g. `winget install Gyan.FFmpeg`)

### 1. Python Backend Environment
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install `
  fastapi==0.168.4 uvicorn==0.58.0 pydantic==2.14.4 python-multipart==0.0.37 `
  httpx==0.28.1 pillow==13.0.0 numpy==2.5.5 soundfile==0.14.0 librosa==1.0.1
```

### 2. Install Frontend, Remotion & Desktop Dependencies
```powershell
cd frontend; npm ci; cd ..
cd remotion; npm ci; cd ..
cd desktop; npm ci; cd ..
```

---

## Running in Development Mode

### Backend (FastAPI on `http://127.0.0.1:8000`)
```powershell
.\.venv\Scripts\python.exe desktop_entry.py
```

### Frontend (Vite dev server)
```powershell
cd frontend
npm run dev
```

### Electron Desktop Shell (dev mode)
```powershell
cd frontend; npm run build; cd ..
cd desktop; npm start
```
> **Note (VS Code / Antigravity integrated terminals):** If `ELECTRON_RUN_AS_NODE=1` is set in your shell, run `Remove-Item Env:ELECTRON_RUN_AS_NODE` before launching Electron from the terminal.

---

## Building the Windows Installer

```powershell
# 1. Build React Studio UI
cd frontend; npm run build; cd ..

# 2. Package FastAPI backend with PyInstaller (--onedir)
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\pyinstaller.exe --noconfirm --clean --onedir --console --name FrameLabBackend `
  --collect-submodules app --collect-submodules uvicorn `
  --hidden-import sqlite3 --hidden-import multipart --hidden-import email.mime.multipart `
  --hidden-import numpy --hidden-import soundfile --hidden-import librosa `
  --exclude-module pytest --exclude-module torch --exclude-module tensorflow `
  --exclude-module matplotlib --exclude-module tkinter --exclude-module pandas `
  --exclude-module cv2 --exclude-module IPython --exclude-module jupyter `
  --exclude-module playwright --exclude-module moviepy --exclude-module manim `
  --exclude-module whisper --exclude-module faster_whisper `
  --distpath dist --workpath build\pyinstaller --specpath build\pyinstaller desktop_entry.py

# 3. Build Windows NSIS installer
cd desktop
npm test
npm run dist:win
```
Output installer: `desktop/release/FrameLab Setup 11.0.0.exe` (**252.76 MB**).

---

## Verification Commands

```powershell
# Backend compile check
.\.venv\Scripts\python.exe -m compileall -q app desktop_entry.py

# Full backend regression suite (74 tests across 23 modules)
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_phase*.py" -v

# Frontend TypeScript check, unit tests & production build
cd frontend; npm run typecheck; npm run build; cd ..
node --test frontend\tests\timelineMath.test.mjs

# Electron desktop lifecycle tests
cd desktop; npm test; cd ..
```

---

## External Dependencies & Licensing

Resolved in order via `app/utils/binaries.py`:
1. Environment variables: `FRAMELAB_FFMPEG_PATH`, `FRAMELAB_FFPROBE_PATH`, `FRAMELAB_NODE_PATH`, `FRAMELAB_REMOTION_DIR`
2. Packaged app folder: `resources/bin/{ffmpeg,ffprobe,node}.exe`, `resources/remotion/`
3. System `PATH`

- **FFmpeg & FFprobe:** Standard full builds (e.g. Gyan.dev GPLv3) include GPL codecs like `libx264` and are **not** bundled inside the default installer. Install with `winget install Gyan.FFmpeg` or place licensed binaries in `resources/bin/`.
- **Node.js:** Expected on host `PATH` (or bundled in `resources/bin/node.exe`) to invoke packaged Remotion overlays.
- **Remotion runtime:** `remotion/src`, `remotion/package.json`, and `remotion/node_modules` (excluding `.cache/`, `typescript/`, `@types/`, keeping `.remotion/chrome-headless-shell`) are bundled inside `resources/remotion/` for offline rendering.
- **Diagnostics endpoint:** `GET http://127.0.0.1:8000/health/dependencies` reports resolved binary paths and actionable warnings.

---

## Offline Capabilities & Known Limitations

- **Fully offline core workflows:** Project management, media import, reference/footage analysis, rule-based agent, multitrack editing, Undo/Redo, audio waveforms/ducking, Remotion English & Tamil overlays, FFmpeg rendering, and QA run locally with zero internet required.
- **Low-RAM target (~6 GB RAM, integrated Radeon):** Background worker runs one heavy job at a time (`queue_concurrency=1`).
- **Whisper transcription:** Deferred on low-RAM systems (`whisper_model_present: false` inside packaged app). English and Tamil captions are supported via Remotion overlays.
- **Code signing & icon:** Installer is currently unsigned (`signAndEditExecutable: false`) and uses the default Electron icon.
- **Backend bundle size:** `dist/FrameLabBackend` is `296.15 MB` primarily because `librosa.beat.beat_track` requires `numba`/`llvmlite` (`114.79 MB`) and `scipy` (`67.41 MB`) at runtime.

---

## Data Storage, Backup & Troubleshooting

- **Installed app user data:** `%APPDATA%\framelab-desktop\data\` (`editor.sqlite`, `projects/`, `overlay_cache/`).
- **Backend logs:** `%APPDATA%\framelab-desktop\logs\backend.log`.
- **Uninstall safety:** `deleteAppDataOnUninstall: false` preserves all user projects, media, and exports on uninstall.
- **Backup:** Copy `%APPDATA%\framelab-desktop\data\` while FrameLab is closed.
- **Troubleshooting:** Check `GET /health/dependencies` for missing FFmpeg/Node/Remotion paths, and inspect `backend.log` for startup or render errors.

---

## Phase Documentation Index

- [`planning/PHASE1_ARCHITECTURE_AND_PLAN.md`](planning/PHASE1_ARCHITECTURE_AND_PLAN.md)
- [`planning/API_CONTRACTS.md`](planning/API_CONTRACTS.md)
- [`planning/PHASE4_FOOTAGE_INTELLIGENCE_AND_AGENT.md`](planning/PHASE4_FOOTAGE_INTELLIGENCE_AND_AGENT.md)
- [`planning/PHASE5_PROFESSIONAL_EDITING_ENGINE.md`](planning/PHASE5_PROFESSIONAL_EDITING_ENGINE.md)
- [`planning/PHASE6_FFMPEG_RENDERING_PIPELINE.md`](planning/PHASE6_FFMPEG_RENDERING_PIPELINE.md)
- [`planning/PHASE7_REMOTION_KINETIC_OVERLAYS.md`](planning/PHASE7_REMOTION_KINETIC_OVERLAYS.md)
- [`planning/PHASE8_QUALITY_ASSURANCE_ENGINE.md`](planning/PHASE8_QUALITY_ASSURANCE_ENGINE.md)
- [`planning/PHASE9_REACT_STUDIO_UI.md`](planning/PHASE9_REACT_STUDIO_UI.md)
- [`planning/PHASE10_AUDIO_DESIGN_AND_SFX.md`](planning/PHASE10_AUDIO_DESIGN_AND_SFX.md)
- [`planning/PHASE11_ELECTRON_DESKTOP_PACKAGING.md`](planning/PHASE11_ELECTRON_DESKTOP_PACKAGING.md)
- [`planning/PHASE12_FINAL_INTEGRATION_AND_RELEASE.md`](planning/PHASE12_FINAL_INTEGRATION_AND_RELEASE.md)
