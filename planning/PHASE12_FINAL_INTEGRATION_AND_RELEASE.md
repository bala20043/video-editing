# FrameLab — Phase 12: Final Integration & Release Documentation

**Release version:** `11.0.0` (Desktop Shell) / `2.0.0-phase2` (Backend API, SQLite schema `v8`)
**Git branch:** `feature/framelab-new-ui` (base checkpoint `1558d10`)
**Installer artifact:** `desktop/release/FrameLab Setup 11.0.0.exe` (**252.76 MB**, `265,041,320` bytes)

---

## 1. Complete Architecture

```
FrameLab Electron Desktop (desktop/main.cjs, preload.cjs, backend-lifecycle.cjs)
  │  Security: contextIsolation=true, nodeIntegration=false, sandbox=true, single-instance lock
  ▼
Packaged FastAPI Backend (resources/backend/FrameLabBackend.exe — PyInstaller --onedir)
  ├── SQLite DB (schema v8, WAL/transactions): %APPDATA%\framelab-desktop\data\editor.sqlite
  ├── Persistent Job Queue Worker (concurrency=1 for ~6 GB RAM CPUs)
  ├── Static React/Vite Studio UI (resources/frontend/dist → mounted same-origin at /)
  ├── Reference Intelligence Engine (app/engines/reference_intel/)
  ├── Raw Footage Intelligence Engine (app/engines/footage_intel/)
  ├── AI Editing Decision Engine (app/engines/editing_decisions/)
  ├── FrameLab AI Agent + Approval Workflow (app/agent/)
  ├── Multitrack Timeline, EDL & Persistent Undo/Redo (app/engines/timeline/)
  ├── Audio Design, Waveform Cache & Music Ducking (app/engines/audio/)
  ├── FFmpeg Rendering Pipeline & Validation (app/engines/rendering/)
  ├── Remotion Kinetic Overlay Runtime (resources/remotion/ — offline Chromium headless shell)
  └── Automated Quality Assurance Engine (app/engines/quality_assurance/)
```

---

## 2. Installation & Runtime Dependencies

### End-user Windows install
1. Run `desktop/release/FrameLab Setup 11.0.0.exe` (default install path: `%LOCALAPPDATA%\Programs\FrameLab`).
2. Ensure **FFmpeg / FFprobe** are installed (e.g. `winget install Gyan.FFmpeg`) so `ffmpeg.exe` and `ffprobe.exe` are on `PATH`, **or** place licensed binaries in `resources/bin/`.
3. Ensure **Node.js** (e.g. `v20+` / `v24+`) is on `PATH` for Remotion kinetic overlay rendering, **or** place `node.exe` in `resources/bin/`.

### Binary resolution order (`app/utils/binaries.py`)
1. Explicit environment variable: `FRAMELAB_FFMPEG_PATH`, `FRAMELAB_FFPROBE_PATH`, `FRAMELAB_NODE_PATH`, `FRAMELAB_REMOTION_DIR`
2. Packaged app folder: `resources/bin/{ffmpeg,ffprobe,node}.exe`, `resources/remotion/`
3. System `PATH`

### Licensing note
- Standard Gyan.dev full FFmpeg builds are **GPLv3** and are intentionally **not** redistributed inside the default installer.
- Node.js (`v24.11.1`, MIT license) is resolved from host `PATH` by default (optional `resources/bin/node.exe` is supported).
- Remotion runtime + `.remotion/chrome-headless-shell` (`276.36 MB`, excluding dev-only `.cache/`, `typescript/`, `@types/`) **are** bundled for offline overlay rendering.

---

## 3. Offline Capabilities & Supported Workflows

Everything runs locally with **zero cloud requirement**:
- Project management, SQLite persistence, and media import (never modifies originals).
- Reference style analysis (scene cuts, color, motion, transitions, loudness, BPM via `librosa`).
- Raw footage analysis and editing decision plan generation.
- Rule-based FrameLab AI Agent inspection & approval workflow.
- Multitrack timeline editing (add, split, trim, move, reorder, mute/solo, Undo/Redo across restarts).
- Audio waveforms, volume automation, and music ducking.
- Offline Remotion English & Tamil kinetic overlays (`title_card`, `lower_third`, `caption`, `callout_badge`, etc.).
- Low-memory CPU FFmpeg rendering (`libx264`/`aac`, `-threads 2`, concurrency = 1) + FFprobe validation + automated QA scoring.

---

## 4. Phase 12 Verification Results

### Automated suites (all executed live)
| Suite | Result | Duration |
|---|---|---|
| Python `compileall` (`app`, `desktop_entry.py`) | **PASS** (`exit 0`) | — |
| Frontend TypeScript (`npx tsc --noEmit`) | **PASS** (`exit 0`) | — |
| Frontend unit tests (`frontend/tests/timelineMath.test.mjs`) | **3/3 PASS** | `235.94 ms` |
| Desktop lifecycle tests (`desktop/test/desktop-lifecycle.test.cjs`) | **4/4 PASS** | `201.19 ms` |
| Backend regression suite (`tests/test_phase*.py`, 23 modules) | **74/74 PASS** | `85.83 s` |

### Complete A-to-P E2E workflow on installed `FrameLab.exe`
Executed via `e2e_phase12_a_to_p.py` against `C:\Users\balam\AppData\Local\Programs\FrameLab\FrameLab.exe`:
- **Startup time:** `3.46 s` (to `/health` HTTP `200`).
- **Dependencies:** FFmpeg `True`, FFprobe `True`, Remotion `True`.
- **A. Project creation:** HTTP `201` (`041de7ca-17fa-4755-bd9c-a6ec988107df`).
- **B. Media import:** 5 assets (raw MP4, reference MP4, voice-over WAV, music WAV, PNG image).
- **C. Reference analysis:** `completed`.
- **D. Footage analysis:** `completed`.
- **E. Editing plan:** created (`d2dc8759-5c03-4956-9b02-012a7fffaf4a`).
- **F–G. AI Agent:** `completed` (`mode=rule_based`).
- **H. Timeline clip add:** `768f50e1-f663-4b04-aa0b-6d59b54e4a88`.
- **I. Split, trim, move, Undo, Redo:** `split=2`, `undo_start=1500`, `redo_start=1600`.
- **J. Overlays:** 4 created (`title_card`, `lower_third`, Tamil `caption` `"வணக்கம் FrameLab"`, `callout_badge`).
- **K–L. Audio & ducking:** waveform `120` peaks, ducking enabled (`-10 dB`, `150 ms` / `450 ms`).
- **M. Preview render:** `completed` (`86,139` bytes).
- **N. Final composite export:** `completed` (`97,763` bytes, `2,720 ms`).
- **O. Automated QA:** `completed` (**score `100.0`**, `1` informational finding).
- **P. Restart persistence & safety:** `ORIGINALS_UNMODIFIED: True` (SHA-256), `P_RESTART_PERSISTED: True` (`clips=4`, `overlays=4`, `qa_reports=1`), `CLOSE_1_ORPHANS: 0`, `CLOSE_2_ORPHANS: 0`.
- **Total E2E time:** `130.98 s`.

### Native Electron visual inspection (Phase 11.3)
- Verified Home, Reference/Add Media, Editing Workspace (live `"FrameLab Packaged"` overlay preview + multitrack timeline), Export & QA modal, and Audio Library & Music Ducking modal.
- Console errors: `0`, warnings: `0`, uncaught page errors: `0`, failed requests: `0`.

---

## 5. Build & Release Instructions

```powershell
# 1. Build React Studio UI
cd frontend; npm run build; cd ..

# 2. Build frozen FastAPI backend (PyInstaller)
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

# 3. Run desktop tests & build Windows NSIS installer
cd desktop
npm install
npm test
npm run dist:win
```

---

## 6. Troubleshooting, Backup & Recovery

- **Check dependencies:** `GET http://127.0.0.1:8000/health/dependencies` reports exact resolved paths and warnings for FFmpeg, FFprobe, Node.js, and Remotion.
- **Backend logs:** `%APPDATA%\framelab-desktop\logs\backend.log`.
- **IDE shell quirk:** If launching `FrameLab.exe` from VS Code / Antigravity integrated terminals, unset `ELECTRON_RUN_AS_NODE` first (`Remove-Item Env:ELECTRON_RUN_AS_NODE`).
- **Backup:** Copy `%APPDATA%\framelab-desktop\data\` (contains `editor.sqlite`, `projects/`, and `overlay_cache/`).
- **Uninstall safety:** `deleteAppDataOnUninstall: false` ensures uninstalling never deletes user projects, media, or exports.
- **Legacy isolation:** Legacy `%APPDATA%\FrameLab\data\` is untouched by the Phase 11/12 packaged app.

---

## 7. Known Limitations

- **Unsigned installer & default icon:** `signAndEditExecutable: false` (no Windows code-signing certificate configured).
- **External FFmpeg & Node.js:** Required on `PATH` unless placed in `resources/bin/`.
- **Low-RAM single-worker design:** Heavy processing runs sequentially (`queue_concurrency=1`) suited for ~6 GB RAM CPUs.
- **Backend bundle size:** `dist\FrameLabBackend` is `296.15 MB` primarily due to `llvmlite` (`114.79 MB`) / `scipy` (`67.41 MB`) required at runtime by `librosa.beat.beat_track`.
- **Automated Whisper transcription:** Deferred on low-RAM machines (`whisper_model_present: false` inside packaged app); Tamil and English captions are supported via Remotion overlays.
- **Destructive uninstall:** Verified via NSIS config (`deleteAppDataOnUninstall: false`) and unit test without uninstalling the live verified build.

