"""Phase 5: AI Editing Assistant service.

Converts natural-language editing instructions (English & Tamil) into
structured, validated operations on a Phase 3 Multi-Track Studio project.

Always previews proposed operations before applying them, never mutates
unrelated clips or tracks, and provides a reliable deterministic fallback
when no external LLM API key is configured.
"""

from __future__ import annotations

import copy
import json
import os
import re
import uuid
from typing import Any

import httpx

from app.services import multitrack_editor as mt

VALID_OPS = {
    "add_text",
    "trim",
    "split",
    "move",
    "change_track",
    "duplicate",
    "delete",
    "transition",
    "volume",
    "audio_fade",
    "add_music",
}
VALID_TRANSITIONS = {"none", "fade-in", "fade-out", "fade-in-out"}


def detect_provider() -> str | None:
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        return "gemini"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    return None


def get_options() -> dict[str, Any]:
    provider = detect_provider()
    return {
        "ai_provider": provider,
        "ai_configured": provider is not None,
        "mode": provider if provider else "deterministic-fallback",
        "supported_languages": ["en", "ta"],
        "supported_operations": sorted(VALID_OPS),
    }


def _resolve_target_clip(clips: list[dict[str, Any]], selected_clip_id: str | None, text: str) -> dict[str, Any] | None:
    if not clips:
        return None
    # Explicit clip index like "clip 2" or "கிளிப் 2"
    m = re.search(r"(?:clip|கிளிப்)\s*(\d+)", text, re.IGNORECASE)
    if m:
        idx = int(m.group(1)) - 1
        if 0 <= idx < len(clips):
            return clips[idx]
    # Explicit track like "V2" or "A1"
    tm = re.search(r"\b(V[1-3]|A[1-3]|T[1-2])\b", text, re.IGNORECASE)
    if tm:
        tr = tm.group(1).upper()
        found = next((c for c in clips if c["track"] == tr), None)
        if found:
            return found
    # Currently selected clip
    if selected_clip_id:
        found = next((c for c in clips if c["id"] == selected_clip_id), None)
        if found:
            return found
    # Default to first clip on V1, else first clip overall
    return next((c for c in clips if c["track"] == "V1"), clips[0])


def _extract_quoted_or_after(pattern: str, text: str) -> str:
    m = re.search(pattern, text, re.IGNORECASE)
    if not m:
        return ""
    val = m.group(1).strip().strip('"\'“”')
    return val[:200]


def _parse_deterministic(
    project: dict[str, Any],
    instruction: str,
    selected_clip_id: str | None = None,
    playhead: float = 0.0,
) -> tuple[list[dict[str, Any]], str, list[str]]:
    """Deterministic bilingual (English + Tamil) instruction parser."""
    text = (instruction or "").strip()
    lower = text.lower()
    clips = project.get("clips", [])
    assets = project.get("assets", [])
    ops: list[dict[str, Any]] = []
    warnings: list[str] = []

    if not text:
        return [], "Please enter an editing instruction.", ["Empty instruction."]

    # 1. Add Title (T2) — English & Tamil
    if any(k in lower for k in ("add title", "title ", "create title")) or "தலைப்பு" in text:
        title_txt = (
            _extract_quoted_or_after(r"(?:add\s+title|create\s+title|title|தலைப்பு)[:\s]+(.+)", text)
            or "FrameLab Title"
        )
        ops.append({
            "op": "add_text",
            "track": "T2",
            "text": title_txt,
            "timeline_start": round(max(0.0, playhead), 2),
            "duration": 3.0,
            "font_size": 46,
            "color": "#ffffff",
            "summary": f'Add title "{title_txt}" on T2 at {round(max(0.0, playhead), 2)}s',
        })
        return ops, f'Will add title "{title_txt}" on track T2.', warnings

    # 2. Add Caption / Subtitle (T1) — English & Tamil
    if any(k in lower for k in ("add caption", "caption ", "add subtitle", "subtitle ")) or any(k in text for k in ("வசனம்", "துணைத்தலைப்பு")):
        cap_txt = (
            _extract_quoted_or_after(r"(?:add\s+caption|add\s+subtitle|caption|subtitle|வசனம்|துணைத்தலைப்பு)[:\s]+(.+)", text)
            or "Sample caption"
        )
        ops.append({
            "op": "add_text",
            "track": "T1",
            "text": cap_txt,
            "timeline_start": round(max(0.0, playhead), 2),
            "duration": 3.0,
            "font_size": 30,
            "color": "#ffffff",
            "summary": f'Add caption "{cap_txt}" on T1 at {round(max(0.0, playhead), 2)}s',
        })
        return ops, f'Will add caption "{cap_txt}" on track T1.', warnings

    # 3. Add background music from Media Bin (A2)
    if any(k in lower for k in ("background music", "add music", "add audio")) or "இசை" in text:
        audio_asset = next((a for a in assets if a.get("kind") == "audio"), None)
        if not audio_asset:
            return [], "No audio file is imported in this project's Media Bin yet.", ["Import an MP3/WAV audio file first, then ask again."]
        total_dur = max(3.0, max((c["timeline_start"] + c["duration"] for c in clips), default=audio_asset["duration"]))
        mus_dur = round(min(total_dur, float(audio_asset["duration"])), 2)
        ops.append({
            "op": "add_music",
            "asset_id": audio_asset["id"],
            "track": "A2",
            "timeline_start": 0.0,
            "duration": mus_dur,
            "volume": 0.35,
            "fade_in": 0.4,
            "fade_out": 0.6,
            "summary": f'Add "{audio_asset["original_name"]}" on A2 (0s–{mus_dur}s, volume 35%, fades)',
        })
        return ops, f'Will add "{audio_asset["original_name"]}" as background music on A2.', warnings

    # Remaining operations target an existing clip
    target = _resolve_target_clip(clips, selected_clip_id, text)

    # 4. Delete clip — English & Tamil
    if any(k in lower for k in ("delete", "remove")) or "நீக்கு" in text:
        if not target:
            return [], "No clip found on the timeline to delete.", ["Timeline is empty."]
        ops.append({
            "op": "delete",
            "clip_id": target["id"],
            "summary": f'Delete [{target["track"]}] "{target["label"]}"',
        })
        return ops, f'Will delete [{target["track"]}] "{target["label"]}".', warnings

    # 5. Duplicate clip — English & Tamil
    if any(k in lower for k in ("duplicate", "copy")) or "நகலெடு" in text:
        if not target:
            return [], "No clip found on the timeline to duplicate.", ["Timeline is empty."]
        ops.append({
            "op": "duplicate",
            "clip_id": target["id"],
            "summary": f'Duplicate [{target["track"]}] "{target["label"]}"',
        })
        return ops, f'Will duplicate [{target["track"]}] "{target["label"]}".', warnings

    # 6. Split clip — English & Tamil
    if "split" in lower or "பிரி" in text:
        if not target:
            return [], "No clip found to split.", ["Timeline is empty."]
        num_m = re.search(r"at\s*([\d.]+)", lower) or re.search(r"([\d.]+)\s*s", lower)
        split_t = float(num_m.group(1)) if num_m else (playhead if target["timeline_start"] < playhead < target["timeline_start"] + target["duration"] else target["timeline_start"] + target["duration"] / 2.0)
        ops.append({
            "op": "split",
            "clip_id": target["id"],
            "at": round(split_t, 2),
            "summary": f'Split [{target["track"]}] "{target["label"]}" at {round(split_t, 2)}s',
        })
        return ops, f'Will split "{target["label"]}" at {round(split_t, 2)}s.', warnings

    # 7. Trim clip duration — English & Tamil
    if "trim" in lower or "shorten" in lower or "வெட்டு" in text:
        if not target:
            return [], "No clip found to trim.", ["Timeline is empty."]
        num_m = (
            re.search(r"to\s+([\d.]+)\s*(?:s|sec|seconds?)?", lower)
            or re.search(r"([\d.]+)\s*(?:s|sec|seconds?)\b", lower)
            or re.search(r"(?:வெட்டு|trim|shorten)\s+([\d.]+)", lower)
        )
        if not num_m:
            return [], "Specify the target duration in seconds (e.g. 'trim clip 1 to 2s').", ["Missing duration value."]
        new_dur = max(0.3, float(num_m.group(1)))
        ops.append({
            "op": "trim",
            "clip_id": target["id"],
            "duration": round(new_dur, 2),
            "summary": f'Trim [{target["track"]}] "{target["label"]}" to {round(new_dur, 2)}s',
        })
        return ops, f'Will trim "{target["label"]}" to {round(new_dur, 2)}s.', warnings

    # 8. Move clip to another track or time — English & Tamil
    if any(k in lower for k in ("move", "shift", "put ")) or "நகர்த்து" in text:
        if not target:
            return [], "No clip found to move.", ["Timeline is empty."]
        tr_m = re.search(r"\b(V[1-3]|A[1-3]|T[1-2])\b", text, re.IGNORECASE)
        if tr_m and ("track" in lower or "to v" in lower or "to a" in lower or "on v" in lower or "on a" in lower):
            new_tr = tr_m.group(1).upper()
            ops.append({
                "op": "change_track",
                "clip_id": target["id"],
                "track": new_tr,
                "summary": f'Move "{target["label"]}" from {target["track"]} to {new_tr}',
            })
            return ops, f'Will move "{target["label"]}" to track {new_tr}.', warnings
        t_m = (
            re.search(r"to\s+([\d.]+)\s*(?:s|sec|seconds?)?", lower)
            or re.search(r"([\d.]+)\s*(?:s|sec|seconds?)\b", lower)
            or re.search(r"(?:நகர்த்து|move|shift)\s+([\d.]+)", lower)
        )
        if t_m:
            new_start = max(0.0, float(t_m.group(1)))
            ops.append({
                "op": "move",
                "clip_id": target["id"],
                "timeline_start": round(new_start, 2),
                "summary": f'Move [{target["track"]}] "{target["label"]}" to {round(new_start, 2)}s',
            })
            return ops, f'Will move "{target["label"]}" to {round(new_start, 2)}s.', warnings
        return [], "Specify a target time (e.g. 'move clip 1 to 2s') or track (e.g. 'move clip 1 to V2').", ["Missing destination."]

    # 9. Volume / Mute — English & Tamil (prefer audio/video clips over text overlays)
    if any(k in lower for k in ("volume", "mute", "louder", "quieter", "sound")) or "ஒலி" in text:
        av_clips = [c for c in clips if not c["track"].startswith("T")]
        target = _resolve_target_clip(av_clips, selected_clip_id, text) if av_clips else None
        if not target:
            return [], "No video or audio clip found to adjust volume.", ["Add a video or audio clip first."]
        if "mute" in lower or "நிறுத்து" in text:
            vol = 0.0
        elif "louder" in lower or "increase" in lower:
            vol = min(2.0, round(float(target.get("volume", 1.0)) + 0.3, 2))
        elif "quieter" in lower or "lower" in lower or "reduce" in lower:
            vol = max(0.0, round(float(target.get("volume", 1.0)) - 0.3, 2))
        else:
            pct_m = re.search(r"([\d.]+)\s*%", text)
            dec_m = re.search(r"(?:volume|ஒலி)\s*(?:to\s*)?([\d.]+)", lower)
            if pct_m:
                vol = max(0.0, min(2.0, float(pct_m.group(1)) / 100.0))
            elif dec_m:
                raw = float(dec_m.group(1))
                vol = max(0.0, min(2.0, raw / 100.0 if raw > 2.0 else raw))
            else:
                return [], "Specify volume level (e.g. 'volume 50%' or 'mute').", ["Missing volume value."]
        ops.append({
            "op": "volume",
            "clip_id": target["id"],
            "volume": round(vol, 2),
            "summary": f'Set volume of [{target["track"]}] "{target["label"]}" to {int(round(vol * 100))}%',
        })
        return ops, f'Will set volume of "{target["label"]}" to {int(round(vol * 100))}%.', warnings

    # 10. Audio fade / Video transition — English & Tamil
    if any(k in lower for k in ("audio fade", "fade in", "fade out", "transition", "remove fade")) or "மங்கல்" in text:
        if not target:
            return [], "No clip found to apply fade/transition.", ["Timeline is empty."]
        dur_m = re.search(r"([\d.]+)\s*s", lower)
        fd = round(max(0.1, min(3.0, float(dur_m.group(1)))) if dur_m else 0.5, 2)
        if "audio fade" in lower or target["track"].startswith("A"):
            ops.append({
                "op": "audio_fade",
                "clip_id": target["id"],
                "fade_in": fd if ("in" in lower or "both" in lower or "மங்கல்" in text) else float(target.get("fade_in", 0.0)),
                "fade_out": fd if ("out" in lower or "both" in lower or "மங்கல்" in text) else float(target.get("fade_out", 0.0)),
                "summary": f'Apply audio fade ({fd}s) to [{target["track"]}] "{target["label"]}"',
            })
            return ops, f'Will apply {fd}s audio fade to "{target["label"]}".', warnings
        tr = "none" if "remove" in lower else ("fade-in-out" if ("both" in lower or ("in" in lower and "out" in lower) or "மங்கல்" in text) else ("fade-out" if "out" in lower else "fade-in"))
        ops.append({
            "op": "transition",
            "clip_id": target["id"],
            "transition": tr,
            "transition_duration": fd if tr != "none" else 0.0,
            "summary": f'Set transition "{tr}" ({fd}s) on [{target["track"]}] "{target["label"]}"',
        })
        return ops, f'Will set transition "{tr}" on "{target["label"]}".', warnings

    return (
        [],
        "I couldn't safely map that instruction to a supported timeline edit. Try: 'add title ...', 'add caption ...', 'trim clip 1 to 2s', 'split at 2s', 'move clip 1 to 3s', 'volume 50%', 'fade in out', 'duplicate clip 1', 'delete clip 1', or Tamil equivalents.",
        ["Ambiguous or unsupported editing instruction."],
    )


def _try_llm_parse(project: dict[str, Any], instruction: str, selected_clip_id: str | None) -> tuple[list[dict[str, Any]], str, str] | None:
    provider = detect_provider()
    if not provider:
        return None
    compact = {
        "clips": [{"id": c["id"], "track": c["track"], "label": c["label"], "start": c["timeline_start"], "duration": c["duration"], "volume": c.get("volume", 1.0)} for c in project.get("clips", [])],
        "assets": [{"id": a["id"], "kind": a["kind"], "name": a["original_name"], "duration": a["duration"]} for a in project.get("assets", [])],
        "selected_clip_id": selected_clip_id,
    }
    prompt = (
        "You are FrameLab's video timeline assistant. Convert the user's English or Tamil instruction into JSON ONLY: "
        '{"explanation":"short sentence","operations":[...]}. '
        "Allowed op values: add_text, trim, split, move, change_track, duplicate, delete, transition, volume, audio_fade, add_music. "
        "If impossible or ambiguous, return operations: []. "
        f"Project: {json.dumps(compact)} Instruction: {instruction}"
    )
    try:
        raw = ""
        if provider == "gemini":
            key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
            model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
            with httpx.Client(timeout=25.0) as client:
                r = client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": key},
                    json={"contents": [{"parts": [{"text": prompt}]}]},
                )
            if r.status_code < 400:
                cands = r.json().get("candidates") or []
                parts = (((cands[0].get("content") or {}).get("parts")) or []) if cands else []
                raw = "".join(p.get("text", "") for p in parts)
        else:
            key = os.environ.get("OPENAI_API_KEY")
            model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
            with httpx.Client(timeout=25.0) as client:
                r = client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json={"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 400},
                )
            if r.status_code < 400:
                choices = r.json().get("choices") or []
                raw = ((choices[0].get("message") or {}).get("content", "") if choices else "")
        m = re.search(r"\{[\s\S]*\}", raw)
        if not m:
            return None
        parsed = json.loads(m.group(0))
        ops = parsed.get("operations")
        if not isinstance(ops, list):
            return None
        # Validate every operation name
        valid = [op for op in ops if isinstance(op, dict) and op.get("op") in VALID_OPS]
        return valid, str(parsed.get("explanation") or "Proposed timeline edit."), provider
    except Exception:
        return None


def _apply_operations_to_clips(project: dict[str, Any], operations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Apply validated operations to a deep copy of project clips without touching unrelated clips."""
    clips = copy.deepcopy(project.get("clips", []))
    assets = {a["id"]: a for a in project.get("assets", [])}

    for op in operations:
        kind = op.get("op")
        if kind not in VALID_OPS:
            raise ValueError(f"Unsupported operation: {kind}")

        if kind == "add_text":
            tr = op.get("track", "T2")
            if tr not in {"T1", "T2"}:
                raise ValueError("Text overlays must use track T1 or T2.")
            clips.append({
                "id": f"ast-{uuid.uuid4().hex[:8]}",
                "asset_id": None,
                "label": str(op.get("text", "Text"))[:60],
                "kind": "text",
                "track": tr,
                "timeline_start": round(max(0.0, float(op.get("timeline_start", 0.0))), 2),
                "duration": round(max(0.2, float(op.get("duration", 3.0))), 2),
                "source_start": 0.0,
                "source_end": round(max(0.2, float(op.get("duration", 3.0))), 2),
                "volume": 0.0,
                "fade_in": 0.0,
                "fade_out": 0.0,
                "transition": "none",
                "transition_duration": 0.0,
                "text": str(op.get("text", ""))[:300],
                "font_size": int(max(16, min(140, int(op.get("font_size", 42))))),
                "color": str(op.get("color", "#ffffff"))[:16],
            })
        elif kind == "add_music":
            aid = op.get("asset_id")
            if aid not in assets:
                raise ValueError("Referenced audio asset not found in project.")
            asset = assets[aid]
            dur = round(max(0.2, min(float(asset["duration"]), float(op.get("duration", asset["duration"])))), 2)
            clips.append({
                "id": f"ast-{uuid.uuid4().hex[:8]}",
                "asset_id": aid,
                "label": asset["original_name"],
                "kind": "audio",
                "track": "A2",
                "timeline_start": round(max(0.0, float(op.get("timeline_start", 0.0))), 2),
                "duration": dur,
                "source_start": 0.0,
                "source_end": dur,
                "volume": round(max(0.0, min(2.0, float(op.get("volume", 0.35)))), 2),
                "fade_in": round(max(0.0, float(op.get("fade_in", 0.4))), 2),
                "fade_out": round(max(0.0, float(op.get("fade_out", 0.6))), 2),
                "transition": "none",
                "transition_duration": 0.0,
            })
        else:
            cid = op.get("clip_id")
            target = next((c for c in clips if c["id"] == cid), None)
            if not target:
                raise ValueError(f"Clip '{cid}' not found on timeline.")

            if kind == "delete":
                clips = [c for c in clips if c["id"] != cid]
            elif kind == "duplicate":
                dup = copy.deepcopy(target)
                dup["id"] = f"ast-{uuid.uuid4().hex[:8]}"
                dup["timeline_start"] = round(target["timeline_start"] + target["duration"], 2)
                clips.append(dup)
            elif kind == "trim":
                new_dur = max(0.2, float(op.get("duration", target["duration"])))
                target["duration"] = round(new_dur, 2)
                target["source_end"] = round(float(target.get("source_start", 0.0)) + new_dur, 2)
            elif kind == "move":
                target["timeline_start"] = round(max(0.0, float(op.get("timeline_start", 0.0))), 2)
            elif kind == "change_track":
                tr = str(op.get("track", target["track"])).upper()
                if tr not in mt.TRACK_IDS:
                    raise ValueError(f"Invalid track: {tr}")
                target["track"] = tr
            elif kind == "split":
                at = float(op.get("at", target["timeline_start"] + target["duration"] / 2.0))
                offset = at - target["timeline_start"]
                if offset <= 0.2 or offset >= target["duration"] - 0.2:
                    raise ValueError("Split point must fall inside the clip.")
                right = copy.deepcopy(target)
                right["id"] = f"ast-{uuid.uuid4().hex[:8]}"
                right["timeline_start"] = round(at, 2)
                right["duration"] = round(target["duration"] - offset, 2)
                right["source_start"] = round(float(target.get("source_start", 0.0)) + offset, 2)
                target["duration"] = round(offset, 2)
                target["source_end"] = round(float(target.get("source_start", 0.0)) + offset, 2)
                clips.append(right)
            elif kind == "volume":
                target["volume"] = round(max(0.0, min(2.0, float(op.get("volume", 1.0)))), 2)
            elif kind == "audio_fade":
                target["fade_in"] = round(max(0.0, min(5.0, float(op.get("fade_in", 0.0)))), 2)
                target["fade_out"] = round(max(0.0, min(5.0, float(op.get("fade_out", 0.0)))), 2)
            elif kind == "transition":
                tr = str(op.get("transition", "none"))
                if tr not in VALID_TRANSITIONS:
                    raise ValueError(f"Invalid transition: {tr}")
                target["transition"] = tr
                target["transition_duration"] = round(max(0.0, min(2.0, float(op.get("transition_duration", 0.35)))), 2)

    return clips


def plan_edit(
    project_id: str,
    instruction: str,
    *,
    selected_clip_id: str | None = None,
    playhead: float = 0.0,
) -> dict[str, Any]:
    """Generate a preview of proposed operations WITHOUT modifying the project."""
    project = mt.get_project(project_id)
    if not project:
        raise ValueError("Project not found.")

    llm = _try_llm_parse(project, instruction, selected_clip_id)
    if llm is not None:
        ops, explanation, mode = llm
        warnings: list[str] = []
    else:
        ops, explanation, warnings = _parse_deterministic(project, instruction, selected_clip_id, playhead)
        mode = "deterministic-fallback"

    if not ops:
        return {
            "project_id": project_id,
            "mode": mode,
            "instruction": instruction,
            "understood": False,
            "cannot_complete": True,
            "explanation": explanation,
            "warnings": warnings,
            "operations": [],
        }

    # Dry-run validate against a deep copy so invalid ops never reach Apply
    try:
        preview_clips = _apply_operations_to_clips(project, ops)
    except ValueError as exc:
        return {
            "project_id": project_id,
            "mode": mode,
            "instruction": instruction,
            "understood": False,
            "cannot_complete": True,
            "explanation": str(exc),
            "warnings": [str(exc)],
            "operations": [],
        }

    return {
        "project_id": project_id,
        "mode": mode,
        "instruction": instruction,
        "understood": True,
        "cannot_complete": False,
        "explanation": explanation,
        "warnings": warnings,
        "operations": ops,
        "preview_clip_count": len(preview_clips),
    }


def apply_edit(project_id: str, operations: list[dict[str, Any]]) -> dict[str, Any]:
    """Validate and apply approved operations to the project, saving project.json."""
    project = mt.get_project(project_id)
    if not project:
        raise ValueError("Project not found.")
    if not operations:
        raise ValueError("No operations provided to apply.")

    new_clips = _apply_operations_to_clips(project, operations)
    updated = mt.update_project(project_id, {"clips": new_clips})
    assert updated is not None
    return updated

