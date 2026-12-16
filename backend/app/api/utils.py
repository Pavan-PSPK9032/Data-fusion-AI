from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from app.models import Analysis, Dataset, ETLJob, Report, User


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat()


def user_dict(user: User) -> dict[str, Any]:
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "organization": user.organization,
        "role": user.role,
        "is_active": user.is_active,
        "created_at": iso(user.created_at),
        "last_login_at": iso(user.last_login_at),
    }


def job_dict(job: ETLJob, dataset_name: str | None = None, user_email: str | None = None) -> dict[str, Any]:
    return {
        "id": job.id,
        "dataset_id": job.dataset_id,
        "dataset_name": dataset_name,
        "user_email": user_email,
        "status": job.status,
        "stage": job.stage,
        "progress": job.progress,
        "rows_extracted": job.rows_extracted,
        "rows_loaded": job.rows_loaded,
        "invalid_records": job.invalid_records,
        "duplicate_records": job.duplicate_records,
        "duration_ms": job.duration_ms,
        "error": job.error,
        "logs": job.logs_json or [],
        "started_at": iso(job.started_at),
        "finished_at": iso(job.finished_at),
        "created_at": iso(job.created_at),
    }


def dataset_summary(dataset: Dataset, latest_job: ETLJob | None = None) -> dict[str, Any]:
    quality = dataset.quality_json or {}
    return {
        "id": dataset.id,
        "name": dataset.name,
        "original_filename": dataset.original_filename,
        "format": dataset.format,
        "size_bytes": dataset.size_bytes,
        "status": dataset.status,
        "error": dataset.error,
        "source": dataset.source,
        "row_count": dataset.row_count,
        "column_count": dataset.column_count,
        "quality_score": quality.get("score"),
        "quality_grade": quality.get("grade"),
        "created_at": iso(dataset.created_at),
        "updated_at": iso(dataset.updated_at),
        "latest_job": {
            "id": latest_job.id,
            "status": latest_job.status,
            "stage": latest_job.stage,
            "progress": latest_job.progress,
            "error": latest_job.error,
        }
        if latest_job
        else None,
    }


def dataset_detail(dataset: Dataset, latest_job: ETLJob | None = None) -> dict[str, Any]:
    payload = dataset_summary(dataset, latest_job)
    schema = dataset.schema_json or {}
    payload.update(
        {
            "schema": schema.get("columns", []),
            "raw_columns": schema.get("raw_columns", {}),
            "quality": dataset.quality_json or {},
            "preview": dataset.preview_json or [],
            "extraction_meta": dataset.extraction_meta or {},
            "extraction_options": dataset.extraction_options or {},
            "source_dataset_ids": dataset.source_dataset_ids or [],
            "document_text_chars": len(dataset.document_text or ""),
        }
    )
    return payload


def report_dict(report: Report) -> dict[str, Any]:
    return {
        "id": report.id,
        "dataset_id": report.dataset_id,
        "dataset_name": report.dataset_name,
        "title": report.title,
        "format": report.format,
        "size_bytes": report.size_bytes,
        "created_at": iso(report.created_at),
        "download_url": f"/api/reports/{report.id}/download",
    }


def analysis_summary(item: Analysis) -> dict[str, Any]:
    return {
        "id": item.id,
        "dataset_id": item.dataset_id,
        "dataset_name": item.dataset_name,
        "kind": item.kind,
        "title": item.title,
        "params": item.params_json or {},
        "created_at": iso(item.created_at),
    }


def analysis_detail(item: Analysis) -> dict[str, Any]:
    payload = analysis_summary(item)
    payload["result"] = item.result_json or {}
    return payload


def page_count(total: int, page_size: int) -> int:
    return max(1, math.ceil(total / max(1, page_size))) if total else 1


def paginated(items: list[Any], total: int, page: int, page_size: int) -> dict[str, Any]:
    return {"items": items, "total": total, "page": page, "page_size": page_size, "pages": page_count(total, page_size)}
