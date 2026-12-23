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

- `index.html`, `styles.css`, `app.js`, `auto_edit.js`, `multitrack.js`, `assistant.js`, and `cloud.js` implement the frontend (including the Phase H Cloud Projects dashboard & Auth UI).
- `backend/app/api/` exposes FastAPI routes (`auth`, `editable_projects`, `video_creation`, `style_editing`, `multitrack_editor`, `auto_editing`, `editing_assistant`).
- `backend/app/services/` validates inputs, enforces ownership, manages Supabase clients, performs temporary-file cleanup, analyzes media, persists projects, and runs FFmpeg or Motion Educator processing.
- `supabase/migrations/` stores the PostgreSQL schema, strict RLS policies, and private Storage bucket definitions.
- `desktop/` contains the Electron main/preload processes, backend lifecycle, Windows packaging configuration, and runtime tests. Installer build details are in [desktop/INSTALLER.md](desktop/INSTALLER.md).
- `workspace/motion-educator/` is the local rendering engine checkout and is intentionally separate from the FrameLab application source.

## Cloud Platform & Supabase Setup (Phase 9)

FrameLab supports **two explicit operating modes**:
- **Local Mode (default / Windows Electron Desktop):** Active when Supabase environment variables are absent. All projects, timelines, and editable manifests stay on the local device; no login is required.
- **Cloud Mode (Browser / Web):** Active when `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` are configured. Users authenticate via Supabase Auth, and editable project manifests and versions are isolated per user under PostgreSQL RLS and private Storage buckets.

### Dedicated Supabase Project
Use a **dedicated** Supabase project for FrameLab (for example `framelab-ai`, region `ap-south-1`). Do not share tables or buckets with unrelated apps.

### Environment Variables
Copy `.env.example` to `.env` (never commit `.env` or real keys):

```env
SUPABASE_URL=https://your-project-ref.supabase.co
SUPABASE_PUBLISHABLE_KEY=sb_publishable_your_publishable_key_here
# Server-side ONLY — NEVER expose to browser assets or public config responses
SUPABASE_SECRET_KEY=sb_secret_your_server_only_secret_key_here

# Optional AI providers (server-side only)
GEMINI_API_KEY=
OPENAI_API_KEY=

# Optional runtime overrides
FRAMELAB_DATA_DIR=
FRAMELAB_MOTION_ENGINE_DIR=
FRAMELAB_MOTION_WORKSPACE_DIR=
FRAMELAB_CORS_ORIGINS=http://127.0.0.1:8000,http://localhost:8000
FRAMELAB_TEMP_RETENTION_HOURS=24
```

The pinned backend SDK version in `backend/requirements.txt` is `supabase==2.34.3`.

### Database Migrations & Tables
Apply [supabase/migrations/20261223000100_phase9_schema_and_storage.sql](supabase/migrations/20261223000100_phase9_schema_and_storage.sql) via the Supabase Dashboard SQL Editor, Supabase CLI (`supabase db push`), or Supabase MCP.

Tables created in `public` (all with **Row Level Security enabled**, `anon` revoked, owner-only `SELECT`/`INSERT`/`UPDATE`/`DELETE` policies for `TO authenticated` using `(select auth.uid())`, and `USING` + `WITH CHECK` on `UPDATE`):
1. `profiles` (linked to `auth.users(id)` with automatic signup trigger in private schema)
2. `projects`
3. `project_assets` (composite FK `(project_id, user_id) -> projects(id, user_id)`)
4. `generation_jobs` (composite FK `(project_id, user_id) -> projects(id, user_id)`)
5. `project_versions` (composite FK `(project_id, user_id) -> projects(id, user_id)`, unique `(project_id, version_number)`)

### Private Storage Buckets
All five buckets are **private (`public = false`)** and use the owner-scoped path format `{user_id}/{project_id}/{asset_id}/{filename}` enforced by `private.owns_storage_object(name)`:
- `reference-files` (reference videos/images, 50 MB max per object)
- `source-media` (raw videos/images/audio, 50 MB max per object)
- `editable-projects` (versioned JSON manifests & editable sources, 50 MB max per object)
- `generated-videos` (final exported MP4s & thumbnails, 50 MB max per object)
- `temporary-renders` (intermediate render artifacts eligible for post-export cleanup, 50 MB max per object)

> **Storage size limit note:** Supabase Free tier enforces a **50 MB per-object upload limit**. Chunked/resumable uploads do not bypass the per-object plan limit. Larger raw/exported video storage requires upgrading the Supabase plan or using an external S3-compatible object store (e.g., Cloudflare R2 / AWS S3).

### Editable AI Video Projects & Versioning
`/api/editable-projects` stores validated JSON manifests (`manifest_version: "1.0"`) containing storyboard JSON, narration/voice settings, allowlisted template IDs/settings, linked media/reference asset IDs, audio/music/caption settings, and render settings.
- **No arbitrary code execution:** Manifests reject forbidden keys (`html`, `javascript`, `python_code`, `supabase_secret_key`, `service_role`, tokens, passwords) and `<script>` / `eval(` / `exec(` patterns. Re-rendering reconstructs jobs solely from validated templates and structured manifest fields.
- **Non-destructive versioning:** Restoring an older version appends a new version (`max_version + 1`) so newer versions are never destroyed.
- **Duplication:** Clones the latest manifest into a new independent project (`v1`) preserving asset ID references.

### Permanent vs. Temporary Files & Cleanup Policy
`backend/app/services/cleanup.py` enforces strict allowlisted cleanup:
- **Permanent (never auto-deleted):** `job.json`, `storyboard.json`, `index.html`, `film.css`, `film.js`, `media/*`, final audio under `voice/`, `out/final.mp4`, `out/export.mp4`, and all `editable_projects/` manifests & `versions/`.
- **Temporary (eligible after verification):** `out/picture.mp4`, `out/frames/`, `.tmp/`, `.txt/`, and `*.tmp` / `*.part` / `*.partial` / `*.temp.mp4` / `*.temp.wav` files.
- Completed jobs are cleaned **only after `ffprobe` verifies** the final MP4 exists, is non-empty, has a valid video stream, and has positive duration.
- Failed, queued, running, and interrupted jobs preserve temporary files for recovery; abandoned failed jobs older than `FRAMELAB_TEMP_RETENTION_HOURS` (default `24`) have **only** allowlisted temporary artifacts removed.
- Cloud cleanup is strictly restricted to bucket `temporary-renders` after server-side ownership verification. Repeated runs are idempotent and logged to `.cleanup_log.jsonl`.

### Security Summary
- **JWT verification:** Cloud mode requires `Authorization: Bearer <token>` verified server-side via Supabase Auth (`/api/auth/me`, `/api/editable-projects/*`). Missing, invalid, or expired tokens return `401`.
- **Public configuration:** `GET /api/config/public` returns only non-secret fields (`mode`, `supabase_enabled`, `supabase_url`, `supabase_publishable_key`, `buckets`, `max_file_bytes`, `cloud_rendering_worker_required`). `SUPABASE_SECRET_KEY` is never exposed to frontend code.
- **No unimplemented bypasses:** The Cloud Projects UI does not expose a project Delete button (no delete API exists) and honestly notes that direct browser-to-Supabase Storage upload/signed-download endpoints are not yet wired.

### Cloud Deployment & Dedicated Rendering Worker
- Deploy the FastAPI backend with `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY` (server-side only), and `FRAMELAB_CORS_ORIGINS` set to your production web origin(s).
- Serve the static frontend (`index.html`, `styles.css`, `*.js`) either from FastAPI or a static host pointing to the backend API.
- **Important limitation:** Long-running FFmpeg and Motion Educator renders must **not** run inside Supabase Edge Functions or depend on a user's local Windows desktop. Cloud website rendering requires a **dedicated containerized cloud rendering worker** wired to a job queue (not yet deployed in Phase 9).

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
