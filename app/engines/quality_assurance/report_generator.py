"""Human-readable summary generator for QAReport."""

from __future__ import annotations

from app.engines.quality_assurance.models import QAFinding, QAStatus


def build_qa_summary(
    status: QAStatus,
    score: float | None,
    findings: list[QAFinding],
    checks_performed: list[str],
    checks_skipped: list[str],
) -> str:
    errs = sum(1 for f in findings if f.severity == "error")
    warns = sum(1 for f in findings if f.severity == "warning")
    score_str = f"{score:.1f}/100" if score is not None else "n/a"
    lines = [
        f"QA Status: {status.upper()} (score={score_str}). "
        f"{errs} error(s), {warns} warning(s). "
        f"Performed: {len(checks_performed)}, Skipped: {len(checks_skipped)}."
    ]
    for f in findings:
        if f.severity in ("error", "warning"):
            ts = f" [{f.start_ms}–{f.end_ms} ms]" if f.start_ms is not None and f.end_ms is not None else ""
            lines.append(f"- [{f.severity.upper()}] {f.code}{ts}: {f.message}")
    return "\n".join(lines)

