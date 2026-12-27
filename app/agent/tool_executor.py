"""Validated tool execution wrapper recording real `agent_tool_executions` records."""

from __future__ import annotations

import json
import uuid
from typing import Any

from pydantic import ValidationError

from app.agent.tool_registry import get_tool
from app.db.database import get_conn, utc_now


def execute_registered_tool(
    run_id: str,
    tool_name: str,
    description: str,
    raw_arguments: dict[str, Any],
    exec_ctx: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    """Validate tool name & Pydantic input schema, persist execution record, run handler."""
    tool = get_tool(tool_name)  # Rejects any disallowed/unknown tool name
    exec_id = str(uuid.uuid4())
    now = utc_now()

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO agent_tool_executions
              (id, run_id, tool_name, description, input_json, status, progress, started_at, created_at)
            VALUES (?, ?, ?, ?, ?, 'running', 10, ?, ?)
            """,
            (exec_id, run_id, tool.name, description, json.dumps(raw_arguments), now, now),
        )

    try:
        validated = tool.input_model.model_validate(raw_arguments)
        output = tool.handler(validated, exec_ctx)
        summary = str(output.get("summary") or f"Completed {tool.name}.")
        done_at = utc_now()
        with get_conn() as conn:
            conn.execute(
                """
                UPDATE agent_tool_executions
                SET status = 'completed', progress = 100, output_summary = ?, completed_at = ?
                WHERE id = ?
                """,
                (summary[:1000], done_at, exec_id),
            )
        return exec_id, output
    except ValidationError as exc:
        err = f"Input validation failed for tool '{tool.name}': {exc.errors()[0].get('msg', str(exc))}"
        _mark_failed(exec_id, err)
        raise ValueError(err) from exc
    except Exception as exc:
        err = str(exc)[:1000]
        _mark_failed(exec_id, err)
        raise


def _mark_failed(exec_id: str, error_message: str) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE agent_tool_executions
            SET status = 'failed', error_message = ?, completed_at = ?
            WHERE id = ?
            """,
            (error_message, utc_now(), exec_id),
        )

