"""Media upload, listing, HTTP Range video streaming & reference analysis trigger."""

from __future__ import annotations

import json
import re
from typing import Iterator

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse

from app.api.projects import _require_project, _row_to_asset
from app.db.database import get_conn, utc_now
from app.engines.reference_intel.models import ReferenceStyleProfile, ReferenceStyleProfilePatch
from app.engines.reference_intel.profile_builder import list_profiles, load_profile, update_profile
from app.queue import worker
from app.schemas.models import JobResponse, MediaAssetResponse, ReferenceAnalyseRequest
from app.services.storage import resolve_stored_media, save_uploaded_media
from app.utils.files import validate_uuid

router = APIRouter(prefix="/api/v1", tags=["Media & Reference"])

_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


@router.post("/projects/{project_id}/media", response_model=MediaAssetResponse, status_code=201)
async def upload_media(
    project_id: str,
    role: str = Form(...),
    file: UploadFile = File(...),
):
    with get_conn() as conn:
        proj = _require_project(conn, project_id)
        pid = proj["id"]
    try:
        saved = await save_uploaded_media(pid, role.strip().lower(), file)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    now = utc_now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, role, original_filename, stored_filename, storage_path, mime_type, file_size, metadata_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                saved["id"], saved["project_id"], saved["role"],
                saved["original_filename"], saved["stored_filename"], saved["storage_path"],
                saved["mime_type"], saved["file_size"], json.dumps(saved["metadata"]), now,
            ),
        )
        # Auto-select the first raw video for the Home preview monitor
        if saved["role"] == "raw":
            conn.execute(
                "UPDATE projects SET selected_video_asset_id = COALESCE(selected_video_asset_id, ?), updated_at = ? WHERE id = ?",
                (saved["id"], now, pid),
            )
        row = conn.execute("SELECT * FROM media_assets WHERE id = ?", (saved["id"],)).fetchone()
    return _row_to_asset(row)


@router.get("/projects/{project_id}/media", response_model=dict[str, list[MediaAssetResponse]])
def list_media(project_id: str, role: str | None = None):
    with get_conn() as conn:
        proj = _require_project(conn, project_id)
        if role:
            rows = conn.execute(
                "SELECT * FROM media_assets WHERE project_id = ? AND role = ? ORDER BY created_at DESC",
                (proj["id"], role.strip().lower()),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM media_assets WHERE project_id = ? ORDER BY created_at DESC",
                (proj["id"],),
            ).fetchall()
    return {"assets": [_row_to_asset(r) for r in rows]}


@router.get("/projects/{project_id}/media/{asset_id}/stream")
def stream_media(project_id: str, asset_id: str, request: Request):
    try:
        aid = validate_uuid(asset_id, "asset_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with get_conn() as conn:
        proj = _require_project(conn, project_id)
        row = conn.execute("SELECT * FROM media_assets WHERE id = ? AND project_id = ?", (aid, proj["id"])).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Media asset not found.")

    file_path = resolve_stored_media(row["storage_path"])
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Stored media file is missing on disk.")

    file_size = file_path.stat().st_size
    range_header = request.headers.get("range")
    start, end = 0, file_size - 1
    status_code = 200
    headers = {"Accept-Ranges": "bytes"}

    if range_header:
        m = _RANGE_RE.match(range_header.strip())
        if m:
            s_str, e_str = m.groups()
            start = int(s_str) if s_str else 0
            end = int(e_str) if e_str else file_size - 1
            if start >= file_size or end < start:
                raise HTTPException(status_code=416, detail="Requested Range Not Satisfiable.")
            end = min(end, file_size - 1)
            status_code = 206
            headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"

    content_length = end - start + 1
    headers["Content-Length"] = str(content_length)

    def _iter_file() -> Iterator[bytes]:
        remaining = content_length
        with file_path.open("rb") as fh:
            fh.seek(start)
            while remaining > 0:
                chunk = fh.read(min(256 * 1024, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(_iter_file(), status_code=status_code, media_type=row["mime_type"], headers=headers)


@router.post("/reference/analyse", response_model=JobResponse, status_code=202)
def start_reference_analysis(body: ReferenceAnalyseRequest):
    with get_conn() as conn:
        proj = _require_project(conn, body.project_id)
        pid = proj["id"]
        valid_ids = []
        for raw_aid in body.asset_ids:
            try:
                aid = validate_uuid(raw_aid, "asset_id")
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            exists = conn.execute(
                "SELECT id FROM media_assets WHERE id = ? AND project_id = ? AND role = 'reference'",
                (aid, pid),
            ).fetchone()
            if not exists:
                raise HTTPException(status_code=404, detail=f"Reference asset '{aid}' not found in project.")
            valid_ids.append(aid)

    return worker.enqueue_job(
        pid,
        "reference_analysis",
        {"asset_ids": valid_ids, "profile_name": body.profile_name.strip()},
    )


@router.get("/reference/profiles", response_model=dict[str, list[ReferenceStyleProfile]])
def get_reference_profiles(project_id: str | None = None, limit: int = 50):
    pid = None
    if project_id:
        try:
            pid = validate_uuid(project_id, "project_id")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"profiles": list_profiles(project_id=pid, limit=limit)}


@router.get("/reference/profiles/{profile_id}", response_model=ReferenceStyleProfile)
def get_reference_profile(profile_id: str):
    try:
        prof = load_profile(profile_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not prof:
        raise HTTPException(status_code=404, detail="Reference profile not found.")
    return prof


@router.patch("/reference/profiles/{profile_id}", response_model=ReferenceStyleProfile)
def patch_reference_profile(profile_id: str, patch: ReferenceStyleProfilePatch):
    try:
        updated = update_profile(profile_id, patch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Invalid profile update: {exc}") from exc
    if not updated:
        raise HTTPException(status_code=404, detail="Reference profile not found.")
    return updated

