"""Persistence service for Agent conversations, runs, tool executions, approvals & cancellations."""

from __future__ import annotations

import json
import uuid
from typing import Any

from app.agent.event_manager import get_events, record_event
from app.agent.intent_parser import detect_execution_mode
from app.db.database import get_conn, utc_now
from app.queue import worker
from app.utils.files import validate_uuid


def _row_to_tool_exec(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "run_id": row["run_id"],
        "tool_name": row["tool_name"],
        "description": row["description"],
        "input_data": json.loads(row["input_json"] or "{}"),
        "output_summary": row["output_summary"],
        "status": row["status"],
        "progress": row["progress"],
        "error_message": row["error_message"],
        "started_at": row["started_at"],
        "completed_at": row["completed_at"],
        "created_at": row["created_at"],
    }


def _row_to_run(row: Any, include_tools: bool = True) -> dict[str, Any]:
    tools: list[dict[str, Any]] = []
    if include_tools:
        with get_conn() as conn:
            trows = conn.execute(
                "SELECT * FROM agent_tool_executions WHERE run_id = ? ORDER BY created_at ASC",
                (row["id"],),
            ).fetchall()
        tools = [_row_to_tool_exec(t) for t in trows]
    return {
        "id": row["id"],
        "conversation_id": row["conversation_id"],
        "project_id": row["project_id"],
        "job_id": row["job_id"],
        "instruction": row["instruction"],
        "execution_mode": row["execution_mode"],
        "status": row["status"],
        "plan": json.loads(row["plan_json"] or "[]"),
        "result_summary": row["result_summary"],
        "approval_required": bool(row["approval_required"]),
        "approval_status": row["approval_status"],
        "error_message": row["error_message"],
        "tool_executions": tools,
        "created_at": row["created_at"],
        "started_at": row["started_at"],
        "completed_at": row["completed_at"],
        "updated_at": row["updated_at"],
    }


def create_chat_run(
    project_id: str,
    instruction: str,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    """Create/reuse conversation, persist queued agent run, and enqueue into the shared FIFO queue."""
    pid = validate_uuid(project_id, "project_id")
    now = utc_now()
    mode = detect_execution_mode()

    with get_conn() as conn:
        proj = conn.execute("SELECT id FROM projects WHERE id = ?", (pid,)).fetchone()
        if not proj:
            raise ValueError("Project not found.")

        if conversation_id:
            cid = validate_uuid(conversation_id, "conversation_id")
            crow = conn.execute(
                "SELECT id FROM agent_conversations WHERE id = ? AND project_id = ?",
                (cid, pid),
            ).fetchone()
            if not crow:
                raise ValueError("Conversation not found in project.")
            conn.execute("UPDATE agent_conversations SET updated_at = ? WHERE id = ?", (now, cid))
        else:
            cid = str(uuid.uuid4())
            title = instruction.strip()[:80] or "Agent Conversation"
            conn.execute(
                "INSERT INTO agent_conversations (id, project_id, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (cid, pid, title, now, now),
            )

        run_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO agent_runs
              (id, conversation_id, project_id, instruction, execution_mode, status, plan_json, approval_required, approval_status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'queued', '[]', 0, 'not_required', ?, ?)
            """,
            (run_id, cid, pid, instruction.strip(), mode, now, now),
        )

    job = worker.enqueue_job(
        pid,
        "agent_run",
        {"run_id": run_id, "conversation_id": cid, "instruction": instruction.strip()},
    )
    with get_conn() as conn:
        conn.execute("UPDATE agent_runs SET job_id = ?, updated_at = ? WHERE id = ?", (job["id"], utc_now(), run_id))

    record_event(run_id, "queued", "queued", f"Agent run queued (job_id={job['id']}, mode={mode}).")
    return get_run(run_id)  # type: ignore[return-value]


def get_run(run_id: str) -> dict[str, Any] | None:
    rid = validate_uuid(run_id, "run_id")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM agent_runs WHERE id = ?", (rid,)).fetchone()
    return _row_to_run(row) if row else None


def get_run_events(run_id: str, after_id: int = 0) -> list[dict[str, Any]]:
    rid = validate_uuid(run_id, "run_id")
    return get_events(rid, after_id=after_id)


def list_conversations(project_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    bounded = max(1, min(200, int(limit)))
    with get_conn() as conn:
        if project_id:
            pid = validate_uuid(project_id, "project_id")
            rows = conn.execute(
                "SELECT * FROM agent_conversations WHERE project_id = ? ORDER BY updated_at DESC LIMIT ?",
                (pid, bounded),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM agent_conversations ORDER BY updated_at DESC LIMIT ?",
                (bounded,),
            ).fetchall()
    return [dict(r) for r in rows]


def get_conversation(conversation_id: str) -> dict[str, Any] | None:
    cid = validate_uuid(conversation_id, "conversation_id")
    with get_conn() as conn:
        crow = conn.execute("SELECT * FROM agent_conversations WHERE id = ?", (cid,)).fetchone()
        if not crow:
            return None
        rrows = conn.execute(
            "SELECT * FROM agent_runs WHERE conversation_id = ? ORDER BY created_at ASC",
            (cid,),
        ).fetchall()
    data = dict(crow)
    data["runs"] = [_row_to_run(r) for r in rrows]
    return data


def approve_run(run_id: str, decision: str, note: str = "") -> dict[str, Any] | None:
    rid = validate_uuid(run_id, "run_id")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM agent_runs WHERE id = ?", (rid,)).fetchone()
        if not row:
            return None
        current_status = row["status"]
        plan_steps = json.loads(row["plan_json"] or "[]")
        job_id = row["job_id"] or ""

    if decision != "approved":
        with get_conn() as conn:
            conn.execute(
                "UPDATE agent_runs SET approval_status = 'rejected', status = 'cancelled', completed_at = ?, updated_at = ? WHERE id = ?",
                (utc_now(), utc_now(), rid),
            )
        record_event(rid, "approval_decision", "cancelled", f"User rejected run. {note}".strip())
        return get_run(rid)

    # If the run was awaiting approval with planned steps, execute ONLY now after explicit approval
    if current_status == "awaiting_approval" and plan_steps:
        from app.agent.tool_executor import execute_registered_tool

        summaries: list[str] = []
        try:
            for step in plan_steps:
                tname = step.get("tool_name", "")
                desc = step.get("description", tname)
                args = step.get("arguments") or {}
                record_event(rid, "tool_started", tname, f"Executing approved tool '{tname}': {desc}")
                exec_id, out = execute_registered_tool(
                    run_id=rid,
                    tool_name=tname,
                    description=desc,
                    raw_arguments=args,
                    exec_ctx={"job_id": job_id},
                )
                summaries.append(str(out.get("summary") or f"Completed {tname}."))
                record_event(rid, "tool_completed", tname, summaries[-1], {"tool_execution_id": exec_id})

            final_summary = "Approved and applied: " + " | ".join(summaries)
            with get_conn() as conn:
                conn.execute(
                    "UPDATE agent_runs SET approval_status = 'approved', status = 'completed', result_summary = ?, completed_at = ?, updated_at = ? WHERE id = ?",
                    (final_summary, utc_now(), utc_now(), rid),
                )
            record_event(rid, "completed", "completed", final_summary)
        except Exception as exc:
            err = str(exc)[:1000]
            with get_conn() as conn:
                conn.execute(
                    "UPDATE agent_runs SET approval_status = 'approved', status = 'failed', error_message = ?, completed_at = ?, updated_at = ? WHERE id = ?",
                    (err, utc_now(), utc_now(), rid),
                )
            record_event(rid, "failed", "failed", f"Approved execution failed: {err}")
        return get_run(rid)

    with get_conn() as conn:
        conn.execute(
            "UPDATE agent_runs SET approval_status = 'approved', status = 'completed', updated_at = ? WHERE id = ?",
            (utc_now(), rid),
        )
    record_event(rid, "approval_decision", "completed", f"User marked run as 'approved'. {note}".strip())
    return get_run(rid)


def cancel_run(run_id: str) -> dict[str, Any] | None:
    rid = validate_uuid(run_id, "run_id")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM agent_runs WHERE id = ?", (rid,)).fetchone()
        if not row:
            return None
        job_id = row["job_id"]
        status = row["status"]
        if status in ("queued", "awaiting_approval"):
            conn.execute(
                "UPDATE agent_runs SET status = 'cancelled', error_message = 'Cancelled by user.', completed_at = ?, updated_at = ? WHERE id = ?",
                (utc_now(), utc_now(), rid),
            )
    if job_id:
        worker.cancel_job(job_id)
    record_event(rid, "cancelled", "cancelled", "Cancellation requested by user.")
    return get_run(rid)

