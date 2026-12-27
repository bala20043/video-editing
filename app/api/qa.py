"""Quality Assurance API endpoints (`/api/v1/qa`)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.engines.quality_assurance.models import QAReport, QAThresholds
from app.engines.quality_assurance.qa_manager import (
    list_qa_reports,
    load_qa_report,
    run_export_qa,
)
from app.queue import worker
from app.utils.files import validate_uuid

router = APIRouter(prefix="/api/v1/qa", tags=["Quality Assurance"])


@router.post("/{project_id}/exports/{export_id}", status_code=202)
def start_qa_job(project_id: str, export_id: str, body: QAThresholds | None = None):
    try:
        pid = validate_uuid(project_id, "project_id")
        eid = validate_uuid(export_id, "export_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    job = worker.enqueue_job(
        pid,
        "qa_check",
        {
            "export_id": eid,
            "thresholds": body.model_dump() if body else None,
        },
    )
    return {"job": job}


@router.get("/{project_id}", response_model=dict[str, list[QAReport]])
def get_project_qa_reports(project_id: str, limit: int = 50):
    try:
        return {"reports": list_qa_reports(project_id, limit=limit)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/reports/{report_id}", response_model=QAReport)
def get_qa_report_detail(report_id: str):
    try:
        rep = load_qa_report(report_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not rep:
        raise HTTPException(status_code=404, detail="QA report not found.")
    return rep


@router.get("/reports/{report_id}/findings")
def get_qa_report_findings(report_id: str):
    try:
        rep = load_qa_report(report_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not rep:
        raise HTTPException(status_code=404, detail="QA report not found.")
    return {"report_id": rep.report_id, "findings": [f.model_dump() for f in rep.findings]}


@router.post("/reports/{report_id}/rerun", status_code=202)
def rerun_qa_report(report_id: str):
    try:
        rep = load_qa_report(report_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not rep:
        raise HTTPException(status_code=404, detail="QA report not found.")
    job = worker.enqueue_job(rep.project_id, "qa_check", {"export_id": rep.export_id, "thresholds": None})
    return {"job": job}

