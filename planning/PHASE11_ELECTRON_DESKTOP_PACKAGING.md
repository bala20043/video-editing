# FrameLab — Phase 11: Electron Desktop Packaging

## Architecture Overview
```text
FrameLab.exe (Electron 33, Single Instance)
├── Main Process (`desktop/main.cjs`)
│   ├── Enforces single-instance lock
│   ├── Resolves writable Windows AppData (`%APPDATA%\FrameLab\`)
│   ├── Starts Python FastAPI backend (`desktop/backend-lifecycle.cjs`)
│   ├── Polls `GET /health` before showing the main UI
│   └── Gracefully terminates backend process tree on quit
├── Secure Preload (`desktop/preload.cjs`)
│   ├── `contextIsolation: true`
│   ├── `nodeIntegration: false`
│   ├── `sandbox: true`
│   └── Exposes only read-only metadata (`platform`, `appVersion`, `backendUrl`, `userDataPath`)
└── Renderer Window (same-origin `http://127.0.0.1:8000`)
    └── Serves built React Studio UI (`frontend/dist`) directly from FastAPI
```

## Writable User Data vs Read-Only App Resources
- **Read-only packaged resources:** `app/` (or PyInstaller `FrameLabBackend.exe`), `frontend/dist/`, `remotion/`, optional bundled `ffmpeg.exe`/`ffprobe.exe`.
- **Writable user data (`%APPDATA%\FrameLab\`):**
  - `data/editor.sqlite` (SQLite schema v8)
  - `data/projects/{project_id}/{raw,refs,audio,images,profiles,footage_profiles,editing_plans,exports,versions}/`
  - `data/waveform_cache/`
  - `data/overlay_cache/`
  - `data/tmp/{job_id}/`
  - `logs/backend.log`
- **Uninstall policy:** NSIS installer has `deleteAppDataOnUninstall: false` so user projects, uploaded media, and exported MP4s are preserved by default.

## Development Startup
```powershell
# Terminal 1 — FastAPI Backend
.\.venv\Scripts\python.exe desktop_entry.py

# Terminal 2 — Vite Dev Server (optional hot reload)
cd frontend; npm run dev

# Terminal 3 — Electron Shell (attaches to backend or spawns it)
cd desktop; npm start
```

## Production Build & Installer
1. Build frontend: `cd frontend && npm run build`
2. *(Optional)* Package Python backend with PyInstaller:
   ```powershell
   .\.venv\Scripts\pip.exe install pyinstaller
   .\.venv\Scripts\pyinstaller.exe --noconfirm --onedir --name FrameLabBackend desktop_entry.py
   ```
3. Build Windows NSIS installer:
   ```powershell
   cd desktop
   npm install
   npm run dist:win
   ```

## FFmpeg & Remotion Resolution
- Backend checks `FRAMELAB_FFMPEG_PATH` / `FRAMELAB_FFPROBE_PATH` first (for bundled binaries inside `resources/bin/`), then falls back cleanly to system `PATH`.
- Remotion spawns Node directly against `remotion/node_modules/@remotion/cli/remotion-cli.js` with `shell: false`, avoiding spaces-in-path failures on Windows.

## Known Limitations
- Code signing is **not** configured (no EV/OV certificate available). Windows SmartScreen will display an "Unknown publisher" warning for unsigned builds.
- `PyInstaller` and `electron` / `electron-builder` are NOT pre-installed in this checkout; run the commands above to produce a distributable `.exe` installer.
- Bundling full Chromium + FFmpeg + Whisper models in a single installer significantly increases download size; FFmpeg/Node fall back to system PATH when unbundled.

