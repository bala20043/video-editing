"""Explainable 0–100 quality scorer with critical-failure override."""

from __future__ import annotations

from app.engines.quality_assurance.models import CategoryScore, QACategory, QAFinding, QAStatus

DEFAULT_WEIGHTS: dict[QACategory, float] = {
    "video_integrity": 3.0,
    "visual_quality": 1.5,
    "audio_quality": 1.5,
    "synchronization": 1.5,
    "export_configuration": 1.5,
    "overlay_integrity": 1.0,
}

_PENALTIES = {"info": 0.0, "warning": 12.0, "error": 40.0}


def score_qa_findings(
    findings: list[QAFinding],
    skipped_categories: set[QACategory] | None = None,
    inconclusive_categories: set[QACategory] | None = None,
    weights: dict[QACategory, float] | None = None,
    critical_failure: bool = False,
) -> tuple[float | None, QAStatus, list[CategoryScore]]:
    skipped = skipped_categories or set()
    inconclusive = inconclusive_categories or set()
    wmap = weights or DEFAULT_WEIGHTS

    by_cat: dict[QACategory, list[QAFinding]] = {c: [] for c in wmap}
    for f in findings:
        by_cat.setdefault(f.category, []).append(f)

    cat_scores: list[CategoryScore] = []
    weighted_sum = 0.0
    weight_total = 0.0

    for cat, weight in wmap.items():
        if cat in skipped:
            cat_scores.append(CategoryScore(category=cat, score=None, weight=weight, status="skipped", explanation="Check skipped."))
            continue
        if cat in inconclusive and not by_cat.get(cat):
            cat_scores.append(CategoryScore(category=cat, score=None, weight=weight, status="inconclusive", explanation="Insufficient data to score."))
            continue

        cat_findings = by_cat.get(cat) or []
        penalty = sum(_PENALTIES.get(f.severity, 0.0) for f in cat_findings)
        raw = max(0.0, round(100.0 - penalty, 1))
        warns = sum(1 for f in cat_findings if f.severity == "warning")
        errs = sum(1 for f in cat_findings if f.severity == "error")
        expl = (
            "No issues detected."
            if (warns == 0 and errs == 0)
            else f"{errs} error(s), {warns} warning(s) deducted {penalty:.0f} point(s)."
        )
        cat_scores.append(CategoryScore(category=cat, score=raw, weight=weight, status="scored", explanation=expl))
        weighted_sum += raw * weight
        weight_total += weight

    overall_score = round(weighted_sum / weight_total, 1) if weight_total > 0 else None

    has_error = critical_failure or any(f.severity == "error" for f in findings)
    has_warning = any(f.severity == "warning" for f in findings)
    if has_error:
        status: QAStatus = "failed"
    elif has_warning:
        status = "passed_with_warnings"
    elif overall_score is None:
        status = "inconclusive"
    else:
        status = "passed"

    return overall_score, status, cat_scores

