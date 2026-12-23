import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.api.auto_editing import router as auto_edit_router
from app.api.editing_assistant import router as assistant_router
from app.api.multitrack_editor import router as multitrack_router
from app.api.style_editing import router as style_editing_router
from app.api.video_creation import router as video_creation_router

REPO_ROOT = Path(os.environ.get("FRAMELAB_FRONTEND_DIR", Path(__file__).resolve().parents[2])).resolve()

app = FastAPI(
    title="AI Video Editor API",
    description="Backend API for the FrameLab AI Video Editor",
    version="1.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://127.0.0.1:5500",
        "http://localhost:5500",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "null",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(video_creation_router)
app.include_router(style_editing_router)
app.include_router(multitrack_router)
app.include_router(auto_edit_router)
app.include_router(assistant_router)


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "AI Video Editor API",
    }


@app.get("/api")
def api_home():
    return {
        "message": "AI Video Editor Backend is running!",
    }


@app.get("/")
def serve_frontend():
    return FileResponse(REPO_ROOT / "index.html")


@app.get("/styles.css")
def serve_styles():
    return FileResponse(REPO_ROOT / "styles.css", media_type="text/css")


@app.get("/app.js")
def serve_app_js():
    return FileResponse(REPO_ROOT / "app.js", media_type="application/javascript")


@app.get("/multitrack.js")
def serve_multitrack_js():
    return FileResponse(REPO_ROOT / "multitrack.js", media_type="application/javascript")


@app.get("/auto_edit.js")
def serve_auto_edit_js():
    return FileResponse(REPO_ROOT / "auto_edit.js", media_type="application/javascript")


@app.get("/assistant.js")
def serve_assistant_js():
    return FileResponse(REPO_ROOT / "assistant.js", media_type="application/javascript")
