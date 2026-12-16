from __future__ import annotations

import shutil
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import desc, func, or_, text
from sqlalchemy.orm import Session

from app.api.utils import job_dict, paginated, user_dict
from app.background_jobs.queue import job_queue
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import audit, require_admin
from app.core.runtime import APP_STARTED_AT
from app.etl.extractors.factory import supported_formats
from app.models import AuditLog, Dataset, ErrorLog, ETLJob, Report, User
from app.schemas import AdminUserUpdate

router = APIRouter(prefix="/api/admin", tags=["Administration"])


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _admin_user(user: User, dataset_count: int, job_count: int, storage_bytes: int) -> dict:
    payload = user_dict(user)
    payload.update({"dataset_count": dataset_count, "job_count": job_count, "storage_bytes": storage_bytes})
    return payload


@router.get("/overview", summary="Platform overview, storage, API usage and system health")
def admin_overview(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    now = _utcnow()
    day_ago = now - timedelta(hours=24)
    week_ago = now - timedelta(days=7)
    month_ago = now - timedelta(days=30)

    users_total = db.query(func.count(User.id)).scalar() or 0
    users_active = db.query(func.count(User.id)).filter(User.is_active.is_(True)).scalar() or 0
    users_admins = db.query(func.count(User.id)).filter(User.role == "admin").scalar() or 0
    users_new_week = db.query(func.count(User.id)).filter(User.created_at >= week_ago).scalar() or 0
    users_recent_login = db.query(func.count(User.id)).filter(User.last_login_at >= month_ago).scalar() or 0

    datasets_total = db.query(func.count(Dataset.id)).scalar() or 0
    dataset_status_rows = db.query(Dataset.status, func.count(Dataset.id)).group_by(Dataset.status).all()
    dataset_status = {status: int(count) for status, count in dataset_status_rows}
    rows_processed = db.query(func.coalesce(func.sum(Dataset.row_count), 0)).scalar() or 0
    dataset_storage = db.query(func.coalesce(func.sum(Dataset.size_bytes), 0)).scalar() or 0

    jobs_total = db.query(func.count(ETLJob.id)).scalar() or 0
    job_status_rows = db.query(ETLJob.status, func.count(ETLJob.id)).group_by(ETLJob.status).all()
    job_status = {status: int(count) for status, count in job_status_rows}
    avg_duration = db.query(func.avg(ETLJob.duration_ms)).filter(ETLJob.status == "completed").scalar()
    jobs_rows_loaded = db.query(func.coalesce(func.sum(ETLJob.rows_loaded), 0)).scalar() or 0

    reports_total = db.query(func.count(Report.id)).scalar() or 0
    report_storage = db.query(func.coalesce(func.sum(Report.size_bytes), 0)).scalar() or 0

    audit_total = db.query(func.count(AuditLog.id)).scalar() or 0
    api_24h = db.query(func.count(AuditLog.id)).filter(AuditLog.created_at >= day_ago).scalar() or 0
    api_errors_24h = db.query(func.count(AuditLog.id)).filter(AuditLog.created_at >= day_ago, AuditLog.status_code >= 400).scalar() or 0
    avg_api_duration = db.query(func.avg(AuditLog.duration_ms)).filter(AuditLog.created_at >= day_ago).scalar()
    errors_total = db.query(func.count(ErrorLog.id)).scalar() or 0
    errors_24h = db.query(func.count(ErrorLog.id)).filter(ErrorLog.created_at >= day_ago).scalar() or 0
    failed_jobs_24h = db.query(func.count(ETLJob.id)).filter(ETLJob.status == "failed", ETLJob.finished_at >= day_ago).scalar() or 0

    try:
        disk = shutil.disk_usage(settings.data_dir)
        disk_info = {"total_bytes": disk.total, "used_bytes": disk.used, "free_bytes": disk.free}
    except Exception:
        disk_info = {"total_bytes": None, "used_bytes": None, "free_bytes": None}

    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False

    return {
        "generated_at": now.isoformat(),
        "users": {"total": int(users_total), "active": int(users_active), "admins": int(users_admins), "new_last_7_days": int(users_new_week), "logged_in_last_30_days": int(users_recent_login)},
        "datasets": {"total": int(datasets_total), "ready": dataset_status.get("ready", 0), "failed": dataset_status.get("failed", 0), "by_status": dataset_status, "rows_processed": int(rows_processed), "upload_storage_bytes": int(dataset_storage)},
        "jobs": {"total": int(jobs_total), "by_status": job_status, "completed": job_status.get("completed", 0), "failed": job_status.get("failed", 0), "running": job_status.get("running", 0), "queued": job_status.get("queued", 0), "cancelled": job_status.get("cancelled", 0), "avg_duration_ms": round(float(avg_duration), 1) if avg_duration is not None else None, "rows_loaded": int(jobs_rows_loaded), "failed_last_24h": int(failed_jobs_24h)},
        "storage": {"dataset_bytes": int(dataset_storage), "report_bytes": int(report_storage), "object_storage_bytes": int(dataset_storage) + int(report_storage), "disk": disk_info, "backend": settings.storage_backend},
        "api": {"requests_total": int(audit_total), "requests_last_24h": int(api_24h), "errors_last_24h": int(api_errors_24h), "avg_duration_ms_last_24h": round(float(avg_api_duration), 2) if avg_api_duration is not None else None, "rate_limit_per_minute": settings.rate_limit_per_minute},
        "reports_total": int(reports_total),
        "errors": {"total": int(errors_total), "last_24h": int(errors_24h)},
        "system": {
            "status": "ok" if db_ok else "degraded",
            "database": "connected" if db_ok else "unavailable",
            "uptime_seconds": int(time.time() - APP_STARTED_AT),
            "active_workers": job_queue.active_count(),
            "worker_threads": settings.worker_threads,
            "environment": settings.environment,
            "python_version": __import__("platform").python_version(),
        },
        "config": {
            "environment": settings.environment,
            "max_upload_mb": settings.max_upload_mb,
            "max_analysis_rows": settings.max_analysis_rows,
            "csv_chunk_rows": settings.csv_chunk_rows,
            "worker_threads": settings.worker_threads,
            "job_timeout_seconds": settings.job_timeout_seconds,
            "storage_backend": settings.storage_backend,
            "ai_configured": bool(settings.openai_api_key),
            "openai_model": settings.openai_model if settings.openai_api_key else None,
            "supported_formats": supported_formats(),
            "max_forecast_horizon": settings.max_forecast_horizon,
        },
    }


@router.get("/users", summary="List users with usage metadata (no dataset contents)")
def admin_users(
    search: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = db.query(User)
    if search:
        pattern = f"%{search.strip().lower()}%"
        query = query.filter(or_(func.lower(User.email).like(pattern), func.lower(User.full_name).like(pattern), func.lower(User.organization).like(pattern)))
    total = query.count()
    users = query.order_by(desc(User.created_at)).offset((page - 1) * page_size).limit(page_size).all()
    ids = [u.id for u in users]
    ds_stats = {uid: (int(count), int(size or 0)) for uid, count, size in db.query(Dataset.user_id, func.count(Dataset.id), func.coalesce(func.sum(Dataset.size_bytes), 0)).filter(Dataset.user_id.in_(ids)).group_by(Dataset.user_id).all()} if ids else {}
    job_stats = {uid: int(count) for uid, count in db.query(ETLJob.user_id, func.count(ETLJob.id)).filter(ETLJob.user_id.in_(ids)).group_by(ETLJob.user_id).all()} if ids else {}
    items = [_admin_user(u, ds_stats.get(u.id, (0, 0))[0], job_stats.get(u.id, 0), ds_stats.get(u.id, (0, 0))[1]) for u in users]
    return paginated(items, total, page, page_size)


@router.patch("/users/{user_id}", summary="Activate/deactivate a user or change a role")
def admin_update_user(user_id: str, payload: AdminUserUpdate, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="User not found.")
    if target.id == admin.id:
        if payload.is_active is False:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="You cannot deactivate your own administrator account.")
        if payload.role == "user":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="You cannot remove your own administrator role.")
    changing_admin = target.role == "admin" and (payload.role == "user" or payload.is_active is False)
    if changing_admin:
        other_admins = db.query(func.count(User.id)).filter(User.role == "admin", User.is_active.is_(True), User.id != target.id).scalar() or 0
        if other_admins == 0:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The platform must keep at least one active administrator.")
    changes: dict = {}
    if "is_active" in payload.model_fields_set and payload.is_active is not None:
        target.is_active = payload.is_active
        changes["is_active"] = payload.is_active
    if "role" in payload.model_fields_set and payload.role is not None:
        target.role = payload.role
        changes["role"] = payload.role
    audit(db, request, "admin.user_update", "user", target.id, user_id=admin.id, details=changes)
    db.commit()
    db.refresh(target)
    ds_count, ds_bytes = db.query(func.count(Dataset.id), func.coalesce(func.sum(Dataset.size_bytes), 0)).filter(Dataset.user_id == target.id).one()
    job_count = db.query(func.count(ETLJob.id)).filter(ETLJob.user_id == target.id).scalar() or 0
    return _admin_user(target, int(ds_count), int(job_count), int(ds_bytes or 0))


@router.get("/jobs", summary="All ETL jobs for monitoring")
def admin_jobs(
    status_filter: str | None = Query(None, alias="status", max_length=24),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = db.query(ETLJob, Dataset.name, User.email).join(Dataset, ETLJob.dataset_id == Dataset.id).join(User, ETLJob.user_id == User.id)
    if status_filter:
        query = query.filter(ETLJob.status == status_filter)
    total = query.count()
    rows = query.order_by(desc(ETLJob.created_at)).offset((page - 1) * page_size).limit(page_size).all()
    items = []
    for job, ds_name, email in rows:
        payload = job_dict(job, ds_name, email)
        payload.pop("logs", None)
        items.append(payload)
    return paginated(items, total, page, page_size)


@router.get("/errors", summary="Application and ETL error log")
def admin_errors(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    query = db.query(ErrorLog)
    total = query.count()
    rows = query.order_by(desc(ErrorLog.created_at)).offset((page - 1) * page_size).limit(page_size).all()
    emails = {u.id: u.email for u in db.query(User).filter(User.id.in_([r.user_id for r in rows if r.user_id])).all()} if rows else {}
    items = [
        {"id": r.id, "source": r.source, "message": r.message, "details": r.details_json or {}, "user_email": emails.get(r.user_id) if r.user_id else None, "created_at": r.created_at.isoformat() if r.created_at else None}
        for r in rows
    ]
    return paginated(items, total, page, page_size)


@router.get("/api-usage", summary="Recent API audit log (usage monitoring)")
def admin_api_usage(
    status_filter: str | None = Query(None, alias="status", pattern="^(success|error)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = db.query(AuditLog)
    if status_filter == "error":
        query = query.filter(AuditLog.status_code >= 400)
    elif status_filter == "success":
        query = query.filter(AuditLog.status_code < 400)
    total = query.count()
    rows = query.order_by(desc(AuditLog.created_at)).offset((page - 1) * page_size).limit(page_size).all()
    emails = {u.id: u.email for u in db.query(User).filter(User.id.in_([r.user_id for r in rows if r.user_id])).all()} if rows else {}
    items = [
        {"id": r.id, "action": r.action, "resource": r.resource, "resource_id": r.resource_id, "path": r.path, "status_code": r.status_code, "duration_ms": round(r.duration_ms or 0, 2), "user_email": emails.get(r.user_id) if r.user_id else None, "ip_address": r.ip_address, "created_at": r.created_at.isoformat() if r.created_at else None}
        for r in rows
    ]
    return paginated(items, total, page, page_size)


@router.get("/config", summary="Non-secret platform configuration")
def admin_config(admin: User = Depends(require_admin)):
    return {
        "environment": settings.environment,
        "max_upload_mb": settings.max_upload_mb,
        "max_analysis_rows": settings.max_analysis_rows,
        "csv_chunk_rows": settings.csv_chunk_rows,
        "worker_threads": settings.worker_threads,
        "job_timeout_seconds": settings.job_timeout_seconds,
        "rate_limit_per_minute": settings.rate_limit_per_minute,
        "login_rate_limit_per_minute": settings.login_rate_limit_per_minute,
        "storage_backend": settings.storage_backend,
        "ai_configured": bool(settings.openai_api_key),
        "openai_model": settings.openai_model if settings.openai_api_key else None,
        "supported_formats": supported_formats(),
        "max_forecast_horizon": settings.max_forecast_horizon,
        "min_forecast_periods": settings.min_forecast_periods,
        "secret_key_is_default": settings.secret_key == "change-me-in-production-use-a-long-random-string",
    }
