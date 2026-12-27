"""FrameLab Phase 2 FastAPI Application Entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__, config
from app.api import agent, editing, footage, health, jobs, media, projects
from app.db.database import init_db
from app.queue import worker


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    worker.recover_stale_jobs()
    worker.start_worker()
    yield
    worker.stop_worker()


app = FastAPI(
    title="FrameLab AI Video Editor API",
    version=__version__,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.get_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(projects.router)
app.include_router(media.router)
app.include_router(jobs.router)
app.include_router(footage.router)
app.include_router(editing.router)
app.include_router(agent.router)

