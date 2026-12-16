from __future__ import annotations

import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.analytics.common import to_jsonable
from app.analytics.engine import run_analysis
from app.analytics.forecasting import forecast_dataset
from app.analytics.insights import generate_insights
from app.api.access import get_owned_dataset, get_owned_report, require_ready
from app.api.utils import analysis_detail, analysis_summary, dataset_summary, paginated, report_dict
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import audit, get_current_user
from app.integrations.engine import execute_integration, preview_integration, suggest_integrations
from app.models import Analysis, Dataset, ETLJob, Integration, Report, User, new_id
from app.reporting.generator import RENDERERS, build_report_data
from app.schemas import ForecastRequest, InsightRequest, IntegrationPreviewRequest, IntegrationRequest, ReportRequest
from app.storage import storage
from app.visualization.engine import build_visualizations

router = APIRouter(tags=["Analytics, Reports and Integrations"])

REPORT_MEDIA = {
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv",
    "json": "application/json",
}


def _save_analysis(db: Session, user: User, dataset: Dataset, kind: str, title: str, params: dict, result: dict) -> Analysis:
    """Keep one up-to-date history entry per dataset and analysis kind."""
    existing = (
        db.query(Analysis)
        .filter(Analysis.user_id == user.id, Analysis.dataset_id == dataset.id, Analysis.kind == kind)
        .order_by(desc(Analysis.created_at))
        .first()
    )
    if existing is None:
        existing = Analysis(user_id=user.id, dataset_id=dataset.id, dataset_name=dataset.name, kind=kind, title=title, params_json=params, result_json=result, created_at=datetime.now(timezone.utc))
        db.add(existing)
    else:
        existing.title = title
        existing.dataset_name = dataset.name
        existing.params_json = params
        existing.result_json = result
        existing.created_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(existing)
    return existing


@router.get("/api/datasets/{dataset_id}/analytics", summary="Automated statistical and business analysis")
def get_analytics(dataset_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ds = get_owned_dataset(db, user, dataset_id)
    require_ready(ds)
    analysis = run_analysis(ds)
    _save_analysis(db, user, ds, "analytics", f"Automated analytics — {ds.name}", {}, analysis)
    return analysis


@router.get("/api/datasets/{dataset_id}/visualizations", summary="Automatically recommended KPI cards and charts")
def get_visualizations(dataset_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ds = get_owned_dataset(db, user, dataset_id)
    require_ready(ds)
    bundle = build_visualizations(ds)
    _save_analysis(db, user, ds, "visualizations", f"Visual dashboard — {ds.name}", {}, {"kpis": bundle["kpis"], "charts": bundle["charts"], "filters": bundle["filters"], "meta": bundle["meta"]})
    return bundle


@router.get("/api/datasets/{dataset_id}/insights", summary="Evidence-based business insights")
def get_insights(dataset_id: str, use_llm: bool = Query(False), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ds = get_owned_dataset(db, user, dataset_id)
    require_ready(ds)
    result = generate_insights(ds, use_llm=use_llm)
    params = {"use_llm": use_llm}
    title = f"Business insights — {ds.name}" + (" (AI wording)" if result.get("ai", {}).get("used") else "")
    _save_analysis(db, user, ds, "insights", title, params, result)
    return result


@router.post("/api/datasets/{dataset_id}/insights", summary="Generate business insights, optionally with AI wording")
def post_insights(dataset_id: str, payload: InsightRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ds = get_owned_dataset(db, user, dataset_id)
    require_ready(ds)
    result = generate_insights(ds, use_llm=payload.use_llm)
    params = {"use_llm": payload.use_llm}
    title = f"Business insights — {ds.name}" + (" (AI wording)" if result.get("ai", {}).get("used") else "")
    _save_analysis(db, user, ds, "insights", title, params, result)
    return result


@router.post("/api/datasets/{dataset_id}/forecast", summary="Forecast a monthly business measure")
def post_forecast(dataset_id: str, payload: ForecastRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ds = get_owned_dataset(db, user, dataset_id)
    require_ready(ds)
    if payload.horizon > settings.max_forecast_horizon:
        raise HTTPException(status_code=422, detail=f"The forecast horizon cannot exceed {settings.max_forecast_horizon} months.")
    result = forecast_dataset(ds, measure=payload.measure, horizon=payload.horizon, model=payload.model)
    if result.get("available"):
        label = result.get("measure", {}).get("label", payload.measure or "measure")
        _save_analysis(db, user, ds, "forecast", f"Forecast: {label} ({payload.horizon} months) — {ds.name}", payload.model_dump(), result)
    return result


@router.get("/api/history", summary="Analysis history for the current user")
def list_history(
    kind: str | None = Query(None, max_length=40),
    dataset_id: str | None = Query(None, max_length=36),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Analysis).filter(Analysis.user_id == user.id)
    if kind:
        query = query.filter(Analysis.kind == kind)
    if dataset_id:
        query = query.filter(Analysis.dataset_id == dataset_id)
    total = query.count()
    rows = query.order_by(desc(Analysis.created_at)).offset((page - 1) * page_size).limit(page_size).all()
    return paginated([analysis_summary(item) for item in rows], total, page, page_size)


@router.get("/api/history/{analysis_id}", summary="Get a saved analysis")
def get_history_item(analysis_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    item = db.get(Analysis, analysis_id)
    if item is None or item.user_id != user.id:
        raise HTTPException(status_code=404, detail="Analysis not found.")
    return analysis_detail(item)


@router.delete("/api/history/{analysis_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a saved analysis")
def delete_history_item(analysis_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    item = db.get(Analysis, analysis_id)
    if item is None or item.user_id != user.id:
        raise HTTPException(status_code=404, detail="Analysis not found.")
    db.delete(item)
    db.commit()
    return None


# ----------------------------- Reports -----------------------------


@router.post("/api/datasets/{dataset_id}/reports", status_code=status.HTTP_201_CREATED, summary="Generate a PDF, Excel, CSV or JSON report")
def create_report(dataset_id: str, payload: ReportRequest, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ds = get_owned_dataset(db, user, dataset_id)
    require_ready(ds)
    latest = db.query(ETLJob).filter(ETLJob.dataset_id == ds.id, ETLJob.status == "completed").order_by(desc(ETLJob.finished_at)).first()
    etl = None
    if latest is not None:
        etl = {"job_id": latest.id, "status": latest.status, "stage": latest.stage, "rows_extracted": latest.rows_extracted, "rows_loaded": latest.rows_loaded, "duplicate_records": latest.duplicate_records, "invalid_records": latest.invalid_records, "duration_ms": latest.duration_ms, "finished_at": latest.finished_at.isoformat() if latest.finished_at else None}
    title = (payload.title or "").strip() or f"{ds.name} — Business Analysis Report"
    ext = payload.format
    report_id = new_id()
    settings.ensure_dirs()
    temp_path = Path(settings.tmp_dir) / f"report_{report_id}.{ext}"
    try:
        data = build_report_data(ds, etl, title)
        RENDERERS[ext](data, temp_path)
        if not temp_path.exists() or temp_path.stat().st_size == 0:
            raise RuntimeError("The renderer produced an empty file.")
        size_bytes = temp_path.stat().st_size
        report_key = f"artifacts/{user.id}/reports/{report_id}.{ext}"
        storage.save_file(report_key, temp_path)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Report generation failed: {exc}") from exc
    finally:
        temp_path.unlink(missing_ok=True)
    report = Report(id=report_id, user_id=user.id, dataset_id=ds.id, dataset_name=ds.name, title=title, format=ext, storage_path=report_key, size_bytes=size_bytes)
    db.add(report)
    audit(db, request, "report.generate", "report", report_id, user_id=user.id, details={"format": ext, "dataset_id": ds.id})
    db.commit()
    db.refresh(report)
    return report_dict(report)


@router.get("/api/reports", summary="List generated reports")
def list_reports(
    dataset_id: str | None = Query(None, max_length=36),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Report).filter(Report.user_id == user.id)
    if dataset_id:
        query = query.filter(Report.dataset_id == dataset_id)
    total = query.count()
    rows = query.order_by(desc(Report.created_at)).offset((page - 1) * page_size).limit(page_size).all()
    return paginated([report_dict(r) for r in rows], total, page, page_size)


@router.get("/api/reports/{report_id}/download", summary="Download a report")
def download_report(report_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    report = get_owned_report(db, user, report_id)
    if not report.storage_path or not storage.exists(report.storage_path):
        raise HTTPException(status_code=404, detail="The report file is no longer available. Generate it again.")
    local = storage.local_copy_path(report.storage_path)
    safe_title = "".join(ch if ch.isalnum() or ch in " ._-" else "_" for ch in report.title).strip()[:100] or "datafusion-report"
    media = REPORT_MEDIA.get(report.format, "application/octet-stream")
    return FileResponse(path=str(local), filename=f"{safe_title}.{report.format}", media_type=media)


@router.delete("/api/reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a report and its file")
def delete_report(report_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    report = get_owned_report(db, user, report_id)
    storage.delete_prefix(report.storage_path)
    db.delete(report)
    db.commit()
    return None


# ----------------------------- Integrations -----------------------------


@router.get("/api/integrations/suggestions", summary="Suggested joins and unions between the user's ready datasets")
def integration_suggestions(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    datasets = db.query(Dataset).filter(Dataset.user_id == user.id, Dataset.status == "ready").order_by(desc(Dataset.created_at)).all()
    return {"suggestions": suggest_integrations(datasets), "dataset_count": len([d for d in datasets if d.parquet_path])}


@router.get("/api/integrations", summary="Integration history for the current user")
def list_integrations(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(Integration).filter(Integration.user_id == user.id).order_by(desc(Integration.created_at)).limit(100).all()
    names: dict[str, str] = {}
    ids = {r.left_dataset_id for r in rows} | {r.right_dataset_id for r in rows if r.right_dataset_id} | {r.result_dataset_id for r in rows}
    for ds in db.query(Dataset).filter(Dataset.user_id == user.id, Dataset.id.in_(ids)).all():
        names[ds.id] = ds.name
    return {
        "items": [
            {
                "id": r.id,
                "name": r.name,
                "left_dataset_id": r.left_dataset_id,
                "left_dataset_name": names.get(r.left_dataset_id),
                "right_dataset_id": r.right_dataset_id,
                "right_dataset_name": names.get(r.right_dataset_id) if r.right_dataset_id else None,
                "how": r.how,
                "left_key": r.left_key,
                "right_key": r.right_key,
                "result_dataset_id": r.result_dataset_id,
                "result_dataset_name": names.get(r.result_dataset_id),
                "stats": r.stats_json or {},
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.post("/api/integrations/preview", summary="Preview the result of a join or union before saving it")
def integration_preview(payload: IntegrationPreviewRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.left_dataset_id == payload.right_dataset_id:
        raise HTTPException(status_code=422, detail="Choose two different datasets to integrate.")
    left = get_owned_dataset(db, user, payload.left_dataset_id)
    right = get_owned_dataset(db, user, payload.right_dataset_id)
    try:
        return preview_integration(left, right, payload.how, payload.left_key, payload.right_key, limit=25)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Preview failed: {exc}") from exc


@router.post("/api/integrations", status_code=status.HTTP_201_CREATED, summary="Run a join or union and save the integrated dataset")
def create_integration(payload: IntegrationRequest, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.left_dataset_id == payload.right_dataset_id:
        raise HTTPException(status_code=422, detail="Choose two different datasets to integrate.")
    left = get_owned_dataset(db, user, payload.left_dataset_id)
    right = get_owned_dataset(db, user, payload.right_dataset_id)
    try:
        integration, dataset = execute_integration(db, user.id, left=left, right=right, how=payload.how, left_key=payload.left_key, right_key=payload.right_key, name=payload.name)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Integration failed: {exc}") from exc
    audit(db, request, "integration.create", "dataset", dataset.id, user_id=user.id, details={"how": payload.how, "left_dataset_id": left.id, "right_dataset_id": right.id, "left_key": payload.left_key, "right_key": payload.right_key})
    db.commit()
    latest = db.query(ETLJob).filter(ETLJob.dataset_id == dataset.id).order_by(desc(ETLJob.created_at)).first()
    return {
        "integration": {
            "id": integration.id,
            "name": integration.name,
            "left_dataset_id": integration.left_dataset_id,
            "left_dataset_name": left.name,
            "right_dataset_id": integration.right_dataset_id,
            "right_dataset_name": right.name,
            "how": integration.how,
            "left_key": integration.left_key,
            "right_key": integration.right_key,
            "result_dataset_id": integration.result_dataset_id,
            "stats": integration.stats_json or {},
            "created_at": integration.created_at.isoformat() if integration.created_at else None,
        },
        "dataset": dataset_summary(dataset, latest),
    }
