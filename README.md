# FrameLab

FrameLab is a Windows and web video editing application. It combines a browser interface, a FastAPI backend, FFmpeg media processing, an Electron desktop shell, and the Motion Educator rendering engine. FrameLab does not train its own AI model: optional external providers draft scripts or edit plans, deterministic code builds edit plans, and Motion Educator renders animated AI Video Creation scenes.

## Features

- AI Video Creation with English and Tamil narration, topic based script drafting when an API key is configured, templates, uploaded media, preview, progress, and MP4 download. Requested durations are 30 seconds, 1, 2, 3, 5, or 10 minutes, or a custom 15–600 seconds. Render length follows synthesized narration; FrameLab reports requested and actual lengths without stretching the audio.
- Reference based style analysis and editable clip plans.
- AI Auto Edit in three modes: edit the full source (retaining all footage except sustained black intervals), select a final duration (3–600 seconds), or edit a validated source range. The app analyzes visual changes, black frames, and silence and shows the resulting plan and preview before the user opens the editable project. Background music and title overlays can be included.
- Multi-Track Studio for video, image, audio, title, and caption tracks, with project persistence, timeline history, preview, and FFmpeg export.
- Editing Assistant and local project storage. AI planning providers are optional; deterministic editing and manual workflows remain available.
- Electron desktop application using the same frontend and FastAPI features. Desktop project data is stored in the user data directory.

## Architecture

- `index.html`, `styles.css`, `app.js`, `auto_edit.js`, `multitrack.js`, and `assistant.js` implement the frontend.
- `backend/app/api/` exposes FastAPI routes. Services under `backend/app/services/` validate, analyze, persist projects, and start FFmpeg or Motion Educator processing.
- `desktop/` contains the Electron main/preload processes, backend lifecycle, Windows packaging configuration, and runtime tests. Installer build details are in [desktop/INSTALLER.md](desktop/INSTALLER.md).
- `workspace/motion-educator/` is the local rendering engine checkout and is intentionally separate from the FrameLab application source.

## Requirements

- Windows 10/11, Python 3.10+, Node.js, FFmpeg, and FFprobe.
- Motion Educator and its required Node/Playwright dependencies for AI Video Creation.
- Internet access for Edge TTS narration and optional cloud AI provider calls. Editing and FFmpeg exports operate locally once the app and dependencies are installed.
- FFmpeg and FFprobe are external runtime dependencies. The installer does not claim to bundle them.

## Development setup (PowerShell)

Create an environment and install backend requirements:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

Provide the Motion Educator checkout and install its dependencies using that project's Windows instructions. Do not replace an existing `workspace` checkout with a fresh clone. Optional background music assets can be placed in Motion Educator's documented music folder.

To enable AI script drafting or cloud edit planning, set one of `GEMINI_API_KEY` / `GOOGLE_API_KEY` or `OPENAI_API_KEY` in the backend environment. These are optional. The app uses the configured external provider and does not expose those credentials to the renderer.

Start the web application:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. The Electron development shell can be run from `desktop` with `npm start`; the desktop shell starts its backend and supplies the chosen loopback API address.

## AI Video Creation

1. Enter a topic and write a narration script, or use **Draft with AI** when a provider key is configured.
2. Select language, voice, requested duration, aspect ratio, template, and optional uploaded media.
3. Generate. FrameLab synthesizes narration, builds scenes for the measured narration length, renders with Motion Educator, and muxes the MP4 with FFmpeg.
4. Preview or download the MP4. The result reports the requested duration, measured output duration, and difference. A duration mismatch reflects the script's actual spoken length; the renderer does not stretch short narration to meet a target.

## AI Auto Edit

- **Edit Full Video** analyzes each complete source sequentially in bounded 60-second visual-sampling chunks and keeps its footage, excluding only detected black intervals lasting at least one second. Valid non-black spans of at least 0.2 seconds are retained (the Multi-Track clip minimum). Silence is analyzed and reported but is retained to avoid removing meaningful pauses.
- **Edit to Selected Duration** ranks non-overlapping candidate windows and aims for the requested 3–600 second duration. A source shorter than the target can produce a shorter result.
- **Edit Custom Source Range** validates start/end against every uploaded video, then analyzes and edits that source span.

Each mode creates a normal editable Multi-Track project. An optional music file is placed on the audio track with lower gain when source clips contain audio; an optional opening title is placed on the title track. Export progress and errors come from the backend job.

## Tests

Run the backend regression suite from the repository root:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Run the Electron runtime tests:

```powershell
Set-Location desktop
npm test
```

These tests include real FFmpeg exports where noted by their test cases. They do not replace a GUI run with installed external dependencies. Report provider, network, FFmpeg, Playwright, and Motion Educator availability when performing end-to-end checks.

## Known limitations

- Cloud script drafting and edit planning require a user supplied provider key; output depends on the selected provider and network availability.
- AI Auto Edit uses deterministic FFmpeg and sampled visual heuristics when no planner is configured. It does not understand scene meaning. Full mode only removes sustained black intervals; detected silence is retained.
- Automatic Whisper transcription is deferred on low-RAM systems. Captions can be added manually in Multi-Track Studio.
- AI Video Creation needs network access for Edge TTS. Actual duration depends on the narration generated from the supplied script.
- Installer builds require the documented Windows packaging environment and external FFmpeg/FFprobe on the target system.
