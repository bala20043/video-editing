"""FastAPI routes for Phase E: Editable AI Video Projects & Versioning."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from app.services import editable_projects as svc
from app.services import supabase_client as sc

router = APIRouter(prefix="/api/editable-projects", tags=["Editable AI Video Projects"])


class DuplicateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=160)


class VersionRequest(BaseModel):
    description: str = Field(default="Updated version", max_length=240)
    manifest: dict[str, Any]


def _resolve_actor(authorization: str | None) -> tuple[str, Any | None]:
    """Resolve authenticated user ID and RLS-scoped client.

    - In Cloud mode (Supabase configured): requires a valid Bearer JWT verified via Auth API.
    - In Local mode (Windows desktop offline fallback): uses local desktop identity cleanly.
    """
    cfg = sc.load_supabase_config()
    if cfg.is_configured:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(status_code=401, detail="Authentication required.")
        token = authorization.split(" ", 1)[1].strip()
        try:
            user = sc.verify_user_jwt(token, cfg)
        except PermissionError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        client = sc.get_publishable_client(cfg)
        if client is not None and hasattr(client, "postgrest"):
            client.postgrest.auth(token)
        return user["id"], client
    return svc.LOCAL_DESKTOP_USER_ID, None


@router.get("")
def list_editable_projects(authorization: str | None = Header(default=None)):
    uid, client = _resolve_actor(authorization)
    return {"projects": svc.list_projects(uid, cloud_client=client)}


@router.post("", status_code=201)
def save_new_editable_project(payload: dict[str, Any], authorization: str | None = Header(default=None)):
    uid, client = _resolve_actor(authorization)
    try:
        return svc.create_project(uid, payload, cloud_client=client)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/from-job/{job_id}", status_code=201)
def create_project_from_job(job_id: str, authorization: str | None = Header(default=None)):
    uid, client = _resolve_actor(authorization)
    try:
        return svc.create_manifest_from_job(uid, job_id, cloud_client=client)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{project_id}")
def open_editable_project(project_id: str, authorization: str | None = Header(default=None)):
    uid, client = _resolve_actor(authorization)
    try:
        return svc.open_project(uid, project_id, cloud_client=client)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/{project_id}")
def save_editable_project(project_id: str, payload: dict[str, Any], authorization: str | None = Header(default=None)):
    uid, client = _resolve_actor(authorization)
    try:
        return svc.create_version(uid, project_id, payload, cloud_client=client, description="Saved edit")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{project_id}/versions")
def get_project_versions(project_id: str, authorization: str | None = Header(default=None)):
    uid, client = _resolve_actor(authorization)
    try:
        return {"versions": svc.list_versions(uid, project_id, cloud_client=client)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{project_id}/versions", status_code=201)
def create_project_version(project_id: str, body: VersionRequest, authorization: str | None = Header(default=None)):
    uid, client = _resolve_actor(authorization)
    try:
        return svc.create_version(uid, project_id, body.manifest, cloud_client=client, description=body.description)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{project_id}/versions/{version_number}/restore", status_code=201)
def restore_project_version(project_id: str, version_number: int, authorization: str | None = Header(default=None)):
    uid, client = _resolve_actor(authorization)
    try:
        return svc.restore_version(uid, project_id, version_number, cloud_client=client)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (PermissionError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{project_id}/duplicate", status_code=201)
def duplicate_editable_project(
    project_id: str,
    body: DuplicateRequest | None = None,
    authorization: str | None = Header(default=None),
):
    uid, client = _resolve_actor(authorization)
    try:
        return svc.duplicate_project(
            uid,
            project_id,
            new_title=(body.title if body else None),
            cloud_client=client,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (PermissionError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{project_id}/rerender", status_code=202)
def rerender_editable_project(project_id: str, authorization: str | None = Header(default=None)):
    uid, client = _resolve_actor(authorization)
    try:
        return svc.rerender_project(uid, project_id, cloud_client=client, enqueue=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (PermissionError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

