"""FastAPI routes for Phase G: Supabase Authentication & Public Configuration.

Security invariants:
- GET /api/config/public NEVER returns SUPABASE_SECRET_KEY or any server-side secret.
- Cloud mode requires server-side JWT verification via Supabase Auth API.
- Local mode (Windows Electron desktop offline fallback) is explicit and never fakes a cloud session.
- Passwords are never logged or echoed back in API responses.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from app.services import supabase_client as sc

router = APIRouter(prefix="/api", tags=["Auth & Config"])

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class SignupRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=8, max_length=128)
    display_name: str = Field(default="", max_length=80)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=128)


def _normalize_email(raw: str) -> str:
    email = raw.strip().lower()
    if not _EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    return email


def _extract_bearer(authorization: str | None) -> str:
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization Bearer token.")
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(status_code=401, detail="Invalid Authorization header format.")
    return parts[1].strip()


def _sanitize_auth_response(resp: Any) -> dict[str, Any]:
    user = getattr(resp, "user", None)
    session = getattr(resp, "session", None)
    user_data = None
    if user is not None and getattr(user, "id", None):
        meta = getattr(user, "user_metadata", None) or {}
        user_data = {
            "id": str(user.id),
            "email": getattr(user, "email", None),
            "display_name": str(meta.get("display_name") or ""),
        }
    session_data = None
    if session is not None and getattr(session, "access_token", None):
        session_data = {
            "access_token": session.access_token,
            "refresh_token": getattr(session, "refresh_token", None),
            "expires_at": getattr(session, "expires_at", None),
            "token_type": getattr(session, "token_type", "bearer") or "bearer",
        }
    return {
        "mode": "cloud",
        "user": user_data,
        "session": session_data,
        "email_confirmation_required": bool(user_data and not session_data),
    }


@router.get("/config/public")
def get_public_config():
    cfg = sc.load_supabase_config()
    payload = cfg.public_dict()
    payload["cloud_rendering_worker_required"] = True
    return payload


@router.get("/auth/me")
def get_current_user(authorization: str | None = Header(default=None)):
    cfg = sc.load_supabase_config()
    if not cfg.is_configured:
        return {
            "mode": "local",
            "authenticated": False,
            "user": None,
        }
    token = _extract_bearer(authorization)
    try:
        user = sc.verify_user_jwt(token, cfg)
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired authentication token.") from exc
    return {
        "mode": "cloud",
        "authenticated": True,
        "user": user,
    }


@router.post("/auth/signup", status_code=201)
def signup(body: SignupRequest):
    cfg = sc.load_supabase_config()
    if not cfg.is_configured:
        raise HTTPException(status_code=503, detail="Supabase Auth is not configured (running in local mode).")
    email = _normalize_email(body.email)
    client = sc.get_publishable_client(cfg)
    assert client is not None
    try:
        resp = client.auth.sign_up({
            "email": email,
            "password": body.password,
            "options": {"data": {"display_name": body.display_name.strip()}},
        })
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Signup failed: {exc}") from exc
    return _sanitize_auth_response(resp)


@router.post("/auth/login")
def login(body: LoginRequest):
    cfg = sc.load_supabase_config()
    if not cfg.is_configured:
        raise HTTPException(status_code=503, detail="Supabase Auth is not configured (running in local mode).")
    email = _normalize_email(body.email)
    client = sc.get_publishable_client(cfg)
    assert client is not None
    try:
        resp = client.auth.sign_in_with_password({
            "email": email,
            "password": body.password,
        })
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid email or password.") from exc
    data = _sanitize_auth_response(resp)
    if not data["user"] or not data["session"]:
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    return data


@router.post("/auth/logout")
def logout(authorization: str | None = Header(default=None)):
    cfg = sc.load_supabase_config()
    if not cfg.is_configured:
        return {"mode": "local", "status": "local_mode", "message": "No cloud session active."}
    token = _extract_bearer(authorization)
    try:
        sc.verify_user_jwt(token, cfg)
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired authentication token.") from exc
    client = sc.get_publishable_client(cfg)
    if client is not None:
        try:
            client.auth.sign_out()
        except Exception:
            pass
    return {"mode": "cloud", "status": "signed_out"}

