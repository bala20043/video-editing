# FrameLab — AI Video Editor

A dark, responsive hybrid online/local AI video editing workspace built with HTML/CSS/JS, a FastAPI backend, Edge TTS narration, FFmpeg, and Motion Educator.

## Project structure

```text
editing/
├── index.html                  # FrameLab UI (Editor + AI Video Creation)
├── styles.css
├── app.js
├── backend/
│   ├── app/
│   │   ├── main.py             # FastAPI app, CORS, static frontend routes
│   │   ├── api/video_creation.py
│   │   └── services/video_creation.py
│   ├── tests/test_video_creation.py
│   ├── requirements.txt
│   └── requirements-skills.txt
└── workspace/motion-educator/  # Local engine (not committed; see setup)
```

## Setup (fresh checkout)

### 1. System tools
- **Python 3.10+**
- **Node.js 20+**
- **FFmpeg & ffprobe** on `PATH`

### 2. Python backend
```powershell
python -m venv .venv
.venv\Scripts\pip install -r backend\requirements.txt
```

### 3. Motion Educator engine (local)
Clone the official [zeative/motion-educator](https://github.com/zeative/motion-educator) repository into `workspace/motion-educator/`, then install Node dependencies and Chromium:
```powershell
git clone https://github.com/zeative/motion-educator.git workspace\motion-educator
cd workspace\motion-educator
npm install
npx playwright install chromium
```
*(Optional background music: `bash kit/audio/fetch.sh` or place tracks under `kit/audio/lib/music/`.)*

### 4. Optional AI script generation provider
Without an API key, FrameLab honestly informs you and lets you enter/edit your narration script manually (real Edge TTS + Motion Educator rendering still work).

To enable **Draft with AI** (topic → script), set one environment variable before starting the backend:
- Gemini: `$env:GEMINI_API_KEY="your-key"` (or `GOOGLE_API_KEY`; optional `GEMINI_MODEL`)
- OpenAI: `$env:OPENAI_API_KEY="your-key"` (optional `OPENAI_MODEL`)

## Running FrameLab

Start the FastAPI backend (serves both API and frontend):
```powershell
cd backend
..\.venv\Scripts\uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Open `http://127.0.0.1:8000` in your browser.

If you open `index.html` with **VS Code Live Server** (`http://127.0.0.1:5500`) or directly from disk (`file://`), `app.js` automatically targets `http://127.0.0.1:8000` (CORS is configured for `:8000`, `:5500`, `:5173`, and `null`). You can also override it with `window.FRAMELAB_API_BASE`.

## AI Video Creation API

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/video-creation/options` | Engine health, AI provider status, aspect ratios, languages, voices, templates |
| `POST` | `/api/video-creation/draft-script` | Generates a script from a topic when Gemini/OpenAI key is set (`503` otherwise) |
| `POST` | `/api/video-creation/jobs` | Validates & streams uploads, queues a job (`concurrency = 1`, `202 Accepted`) |
| `GET` | `/api/video-creation/jobs` | Lists recent jobs and status |
| `GET` | `/api/video-creation/jobs/{job_id}` | Poll live status, queue position, progress, logs, error, output metadata |
| `GET` | `/api/video-creation/jobs/{job_id}/preview` | Streams finished MP4 inline |
| `GET` | `/api/video-creation/jobs/{job_id}/download` | Downloads finished MP4 as attachment |

## Testing

### Automated unit & API tests (mocked TTS/render/FFmpeg)
These verify validation, error handling, upload limits, job state/recovery, AI script endpoint, and API routes without running heavy rendering:
```powershell
cd backend
..\.venv\Scripts\python -m unittest tests\test_video_creation.py -v
```

### Real end-to-end rendering verification
End-to-end rendering (actual Edge TTS narration + Motion Educator Chromium rendering + FFmpeg muxing) is verified separately against the running server at `http://127.0.0.1:8000` via the GUI.
