from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import JSONResponse
from sqlalchemy import asc, desc, func, or_
from sqlalchemy.orm import Session

from app.api.access import get_owned_dataset, get_owned_job
from app.api.utils import dataset_detail, dataset_summary, job_dict, paginated
from app.background_jobs.queue import job_queue
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import audit, get_current_user
from app.core.errors import ETLException
from app.etl.detect import EXTENSION_LABELS, IMAGE_FORMATS, SUPPORTED_FORMATS, count_pdf_tables, detect_format, list_sheets, list_sql_tables
from app.etl.extractors.factory import supported_formats
from app.etl.loaders.parquet_loader import duckdb_query
from app.etl.transformers.schema_inference import SEMANTIC_LABELS
from app.models import Dataset, ETLJob, Report, User, new_id
from app.schemas import ReprocessRequest, SchemaUpdateRequest
from app.storage import storage

router = APIRouter(tags=["Datasets and ETL"])

EXCEL_FORMATS = {"xlsx", "xls", "xlsb", "ods"}
EXT_MAP = {
    "csv": "csv", "tsv": "tsv", "xlsx": "xlsx", "xls": "xls", "xlsb": "xlsb", "ods": "ods",
    "json": "json", "jsonl": "jsonl", "ndjson": "jsonl", "xml": "xml", "html": "html", "htm": "html",
    "pdf": "pdf", "docx": "docx", "txt": "txt", "parquet": "parquet", "avro": "avro", "orc": "orc",
    "sql": "sql", "sqlite": "sqlite", "db": "sqlite", "png": "png", "jpg": "jpg", "jpeg": "jpg",
    "tif": "tiff", "tiff": "tiff", "gif": "gif",
}


def _safe_filename(filename: str) -> str:
    base = (filename or "upload").replace("\\", "/").split("/")[-1]
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip(" .") or "upload"
    return base[:160]


def _safe_dataset_name(name: str | None, filename: str) -> str:
    candidate = (name or "").strip()
    if not candidate:
        candidate = Path(_safe_filename(filename)).stem or "Dataset"
    candidate = re.sub(r"\s+", " ", candidate).strip()
    return candidate[:200] or "Dataset"


def _ext_mismatch_warning(filename: str, fmt: str) -> str | None:
    ext = Path(filename).suffix.lower().lstrip(".")
    ext_fmt = EXT_MAP.get(ext)
    if not ext_fmt or fmt in ("txt", "unknown", "unsupported", "empty"):
        return None
    if ext_fmt != fmt:
        return f"The file extension '.{ext}' suggests {EXTENSION_LABELS.get(ext_fmt, ext_fmt)}, but the content was detected as {EXTENSION_LABELS.get(fmt, fmt.upper())}. The content-based detection was used."
    return None


def _filter_options(fmt: str, raw: dict[str, Any]) -> dict[str, Any]:
    options: dict[str, Any] = {}
    if fmt in EXCEL_FORMATS and raw.get("sheet_name"):
        options["sheet_name"] = str(raw["sheet_name"])
    if fmt in ("pdf", "docx", "html") and raw.get("table_index") not in (None, ""):
        try:
            idx = int(raw["table_index"])
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="table_index must be a non-negative integer.") from exc
        if idx < 0:
            raise HTTPException(status_code=422, detail="table_index must be a non-negative integer.")
        options["table_index"] = idx
    if fmt in ("json", "xml", "sql", "sqlite") and raw.get("table_name"):
        options["table_name"] = str(raw["table_name"])
    return options


async def _save_upload_to_temp(file: UploadFile) -> tuple[Path, int, str]:
    """Stream an upload to a temporary file with a size limit; return (path, size, sha256)."""
    settings.ensure_dirs()
    # Keep a safe suffix so libraries that inspect the file extension (openpyxl, xlrd, etc.) can open the temp file.
    raw_suffix = Path(_safe_filename(file.filename or "")).suffix.lower()
    suffix = raw_suffix if re.fullmatch(r"\.[a-z0-9]{1,8}", raw_suffix) else ".bin"
    temp_path = Path(settings.tmp_dir) / f"upload_{uuid.uuid4().hex}{suffix}"
    size = 0
    digest = hashlib.sha256()
    try:
        with temp_path.open("wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail=f"The file is larger than the {settings.max_upload_mb} MB upload limit. Increase MAX_UPLOAD_MB or split the file.",
                    )
                digest.update(chunk)
                out.write(chunk)
    except HTTPException:
        temp_path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        temp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"The upload could not be saved: {exc}") from exc
    finally:
        await file.close()
    return temp_path, size, digest.hexdigest()


def _find_duplicate(db: Session, user_id: str, sha256: str, exclude_id: str | None = None) -> Dataset | None:
    query = db.query(Dataset).filter(Dataset.user_id == user_id, Dataset.sha256 == sha256, Dataset.status.in_(["queued", "processing", "ready"]))
    if exclude_id:
        query = query.filter(Dataset.id != exclude_id)
    return query.order_by(Dataset.created_at.desc()).first()


def _inspect_extra(path: Path, fmt: str) -> tuple[list[str], list[str], int | None, list[str]]:
    """Return (sheets, tables, table_count, warnings) for the inspect endpoint."""
    sheets: list[str] = []
    tables: list[str] = []
    table_count: int | None = None
    warnings: list[str] = []
    try:
        if fmt in EXCEL_FORMATS:
            sheets = list_sheets(path, fmt)
            if not sheets:
                warnings.append("No non-empty worksheets were found in this workbook.")
        elif fmt == "pdf":
            table_count = count_pdf_tables(path)
        elif fmt in ("sql", "sqlite"):
            tables = list_sql_tables(path, fmt)
        elif fmt == "json":
            from app.etl.extractors.tabular import _json_tables

            payload = __import__("json").loads(path.read_text(encoding="utf-8-sig", errors="replace"))
            tables = [name for name, records in _json_tables(payload) if records][:20]
            table_count = len(tables)
        elif fmt == "xml":
            from lxml import etree

            parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=True)
            root = etree.parse(str(path), parser).getroot()
            groups: dict[str, int] = {}
            for child in root:
                tag = child.tag.split("}")[-1] if isinstance(child.tag, str) else str(child.tag)
                groups[tag] = groups.get(tag, 0) + 1
            tables = [tag for tag, count in sorted(groups.items(), key=lambda item: item[1], reverse=True) if count >= 2][:20]
            table_count = len(tables)
        elif fmt == "html":
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(path.read_text(encoding="utf-8-sig", errors="replace"), "lxml")
            table_count = len(soup.find_all("table"))
    except Exception as exc:
        warnings.append(f"Optional detail inspection failed ({exc}). The file can still be uploaded; the ETL step will report any problem clearly.")
    return sheets, tables, table_count, warnings


@router.post("/api/files/inspect", summary="Inspect an upload before processing (format, sheets, tables)")
async def inspect_file(file: UploadFile = File(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    filename = _safe_filename(file.filename or "upload")
    temp_path, size, sha = await _save_upload_to_temp(file)
    try:
        if size == 0:
            return {"filename": filename, "size_bytes": 0, "supported": False, "format": "empty", "format_label": "Empty file", "message": "The file is empty (0 bytes).", "sha256": sha, "duplicate_dataset_id": None, "warnings": [], "sheets": [], "tables": [], "table_count": None, "reason": "The file is empty."}
        detection = detect_format(temp_path, filename)
        supported = detection.format in SUPPORTED_FORMATS
        warnings = list(detection.warnings)
        mismatch = _ext_mismatch_warning(filename, detection.format)
        if mismatch:
            warnings.append(mismatch)
        sheets, tables, table_count, extra_warnings = ([], [], None, [])
        if supported:
            sheets, tables, table_count, extra_warnings = _inspect_extra(temp_path, detection.format)
        warnings.extend(extra_warnings)
        dup = _find_duplicate(db, user.id, sha)
        message = None
        if not supported:
            message = f"This file cannot be read as a supported data source. {detection.reason}" if detection.reason else "Unsupported format."
        return {
            "filename": filename,
            "size_bytes": size,
            "supported": supported,
            "format": detection.format,
            "format_label": detection.label,
            "reason": detection.reason,
            "message": message,
            "sha256": sha,
            "duplicate_dataset_id": dup.id if dup else None,
            "duplicate_dataset_name": dup.name if dup else None,
            "warnings": warnings,
            "sheets": sheets,
            "tables": tables,
            "table_count": table_count,
        }
    finally:
        temp_path.unlink(missing_ok=True)


@router.post("/api/datasets/upload", status_code=status.HTTP_202_ACCEPTED, summary="Upload a file and start the automatic ETL pipeline")
async def upload_dataset(
    request: Request,
    file: UploadFile = File(...),
    name: str | None = Form(None),
    sheet_name: str | None = Form(None),
    table_index: str | None = Form(None),
    table_name: str | None = Form(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    original = _safe_filename(file.filename or "upload")
    temp_path, size, sha = await _save_upload_to_temp(file)
    try:
        if size == 0:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The file is empty (0 bytes).")
        detection = detect_format(temp_path, original)
        fmt = detection.format
        if fmt not in SUPPORTED_FORMATS:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"The file cannot be processed: {detection.reason} Supported formats: {', '.join(supported_formats())}.",
            )
        duplicate = _find_duplicate(db, user.id, sha)
        if duplicate is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"This file is already uploaded as '{duplicate.name}' (status: {duplicate.status}). Delete the existing dataset or upload a different file.",
            )
        raw_options = {"sheet_name": sheet_name, "table_index": table_index, "table_name": table_name}
        options = _filter_options(fmt, raw_options)
        dataset_id = new_id()
        dataset_name = _safe_dataset_name(name, original)
        storage_key = f"uploads/{user.id}/{dataset_id}/original/{original}"
        storage.save_file(storage_key, temp_path)
        dataset = Dataset(
            id=dataset_id,
            user_id=user.id,
            name=dataset_name,
            original_filename=original,
            format=fmt,
            size_bytes=size,
            sha256=sha,
            status="queued",
            storage_key=storage_key,
            extraction_options=options,
            source="upload",
        )
        db.add(dataset)
        db.flush()
        job = ETLJob(user_id=user.id, dataset_id=dataset_id, status="queued", stage="queued", progress=0)
        db.add(job)
        audit(db, request, "dataset.upload", "dataset", dataset_id, user_id=user.id, details={"filename": original, "format": fmt, "size_bytes": size})
        db.commit()
        db.refresh(job)
        db.refresh(dataset)
        job_queue.submit(job.id, dataset.id, user.id)
        return {"dataset": dataset_summary(dataset, job), "job": job_dict(job, dataset.name), "warnings": ([_ext_mismatch_warning(original, fmt)] if _ext_mismatch_warning(original, fmt) else []) + detection.warnings}
    finally:
        temp_path.unlink(missing_ok=True)


@router.get("/api/datasets", summary="List the current user's datasets")
def list_datasets(
    search: str | None = Query(None, max_length=100),
    status_filter: str | None = Query(None, alias="status", max_length=24),
    source: str | None = Query(None, max_length=24),
    format_filter: str | None = Query(None, alias="format", max_length=24),
    sort: str = Query("created_at"),
    order: str = Query("desc"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Dataset).filter(Dataset.user_id == user.id)
    if search:
        pattern = f"%{search.strip().lower()}%"
        query = query.filter(or_(func.lower(Dataset.name).like(pattern), func.lower(Dataset.original_filename).like(pattern)))
    if status_filter:
        query = query.filter(Dataset.status == status_filter)
    if source:
        query = query.filter(Dataset.source == source)
    if format_filter:
        query = query.filter(Dataset.format == format_filter)
    total = query.count()
    sort_col = {"created_at": Dataset.created_at, "updated_at": Dataset.updated_at, "name": Dataset.name, "row_count": Dataset.row_count, "size_bytes": Dataset.size_bytes}.get(sort, Dataset.created_at)
    query = query.order_by(desc(sort_col) if order == "desc" else asc(sort_col))
    rows = query.offset((page - 1) * page_size).limit(page_size).all()
    items = []
    for ds in rows:
        latest = db.query(ETLJob).filter(ETLJob.dataset_id == ds.id).order_by(desc(ETLJob.created_at)).first()
        items.append(dataset_summary(ds, latest))
    return paginated(items, total, page, page_size)


@router.get("/api/datasets/{dataset_id}", summary="Dataset details, schema and quality")
def get_dataset(dataset_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ds = get_owned_dataset(db, user, dataset_id)
    latest = db.query(ETLJob).filter(ETLJob.dataset_id == ds.id).order_by(desc(ETLJob.created_at)).first()
    return dataset_detail(ds, latest)


@router.delete("/api/datasets/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a dataset and its files")
def delete_dataset(dataset_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ds = get_owned_dataset(db, user, dataset_id)
    # Cancel any active job for this dataset first.
    active_jobs = db.query(ETLJob).filter(ETLJob.dataset_id == ds.id, ETLJob.status.in_(["queued", "running"])).all()
    for job in active_jobs:
        job_queue.cancel(job.id)
        if job.status == "queued":
            job.status = "cancelled"
            job.stage = "cancelled"
            job.error = "Cancelled because the dataset was deleted."
    reports = db.query(Report).filter(Report.dataset_id == ds.id, Report.user_id == user.id).all()
    for report in reports:
        storage.delete_prefix(report.storage_path)
        db.delete(report)
    storage.delete_prefix(f"artifacts/{user.id}/{ds.id}")
    storage.delete_prefix(f"uploads/{user.id}/{ds.id}")
    audit(db, request, "dataset.delete", "dataset", ds.id, user_id=user.id, details={"name": ds.name})
    db.delete(ds)
    db.commit()
    return None


@router.post("/api/datasets/{dataset_id}/reprocess", status_code=status.HTTP_202_ACCEPTED, summary="Run the ETL pipeline again with new sheet/table options")
def reprocess_dataset(dataset_id: str, payload: ReprocessRequest, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ds = get_owned_dataset(db, user, dataset_id)
    if ds.source != "upload":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Integrated datasets are created by the integration engine and cannot be reprocessed.")
    active = db.query(ETLJob).filter(ETLJob.dataset_id == ds.id, ETLJob.status.in_(["queued", "running"])).first()
    if active is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This dataset is already queued or processing. Wait for the current job to finish or cancel it first.")
    if not storage.exists(ds.storage_key):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The original uploaded file is no longer stored. Upload the file again.")
    current_options = dict(ds.extraction_options or {})
    for field in payload.model_fields_set:
        value = getattr(payload, field)
        if value is None:
            current_options.pop(field, None)
        else:
            current_options[field] = value
    ds.extraction_options = _filter_options(ds.format, current_options)
    ds.status = "queued"
    ds.error = None
    job = ETLJob(user_id=user.id, dataset_id=ds.id, status="queued", stage="queued", progress=0)
    db.add(job)
    audit(db, request, "dataset.reprocess", "dataset", ds.id, user_id=user.id, details={"options": ds.extraction_options})
    db.commit()
    db.refresh(job)
    db.refresh(ds)
    job_queue.submit(job.id, ds.id, user.id)
    return {"dataset": dataset_summary(ds, job), "job": job_dict(job, ds.name)}


@router.get("/api/datasets/{dataset_id}/rows", summary="Paginated, searchable and sortable rows for Data Explorer")
def dataset_rows(
    dataset_id: str,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    search: str | None = Query(None, max_length=120),
    sort_by: str | None = Query(None, max_length=120),
    order: str = Query("asc", pattern="^(asc|desc)$"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ds = get_owned_dataset(db, user, dataset_id)
    if ds.status != "ready" or not ds.parquet_path:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The dataset is not ready. Wait for ETL processing to finish.")
    schema = (ds.schema_json or {}).get("columns", [])
    col_names = [p["name"] for p in schema]
    if sort_by and sort_by not in col_names:
        raise HTTPException(status_code=422, detail="sort_by must be a column in the dataset.")

    def q(name: str) -> str:
        return '"' + name.replace('"', '""') + '"'

    parquet_local = storage.local_copy_path(ds.parquet_path).as_posix()
    where_sql = ""
    params: list[Any] = []
    total = int(duckdb_query(parquet_local, "SELECT COUNT(*) FROM dataset")[1][0][0])
    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        search_cols = [c for c in col_names[:40]]
        clauses = [f"LOWER(CAST({q(c)} AS VARCHAR)) LIKE ?" for c in search_cols]
        where_sql = " WHERE " + " OR ".join(clauses)
        params = [term] * len(clauses)
    filtered_total = total
    if where_sql:
        filtered_total = int(duckdb_query(parquet_local, f"SELECT COUNT(*) FROM dataset{where_sql}", params)[1][0][0])
    order_sql = f" ORDER BY {q(sort_by)} {'DESC' if order == 'desc' else 'ASC'} NULLS LAST" if sort_by else ""
    sql = f"SELECT * FROM dataset{where_sql}{order_sql} LIMIT ? OFFSET ?"
    columns, rows = duckdb_query(parquet_local, sql, params + [limit, offset])
    from app.analytics.common import to_jsonable

    records = [{col: to_jsonable(val) for col, val in zip(columns, row)} for row in rows]
    return {
        "columns": [{"name": p["name"], "label": p.get("semantic_label", p["name"]), "dtype": p.get("dtype"), "role": p.get("role"), "semantic": p.get("semantic")} for p in schema if p["name"] in columns],
        "rows": records,
        "total": total,
        "filtered_total": filtered_total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/api/datasets/{dataset_id}/quality", summary="Data-quality report, column gaps and transformation log")
def dataset_quality(dataset_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ds = get_owned_dataset(db, user, dataset_id)
    if ds.status != "ready":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Data quality is available after the ETL job completes successfully.")
    latest = db.query(ETLJob).filter(ETLJob.dataset_id == ds.id, ETLJob.status == "completed").order_by(desc(ETLJob.finished_at)).first()
    schema = (ds.schema_json or {}).get("columns", [])
    return {
        "dataset_id": ds.id,
        "dataset_name": ds.name,
        "quality": ds.quality_json or {},
        "columns": [
            {"name": p["name"], "dtype": p.get("dtype"), "semantic_label": p.get("semantic_label"), "missing": p.get("missing", 0), "missing_pct": p.get("missing_pct", 0), "unique": p.get("unique", 0), "unique_pct": p.get("unique_pct", 0), "ambiguous": p.get("ambiguous", False), "confirmed": p.get("confirmed", False), "currency": p.get("currency")}
            for p in schema
        ],
        "transform_version": (ds.schema_json or {}).get("transform_version"),
        "transform_log": (latest.logs_json if latest else []) or [],
        "extraction_meta": ds.extraction_meta or {},
    }


@router.get("/api/datasets/{dataset_id}/profile", summary="Column profile and detected business meanings")
def dataset_profile(dataset_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ds = get_owned_dataset(db, user, dataset_id)
    schema = ds.schema_json or {}
    return {"dataset_id": ds.id, "columns": schema.get("columns", []), "raw_columns": schema.get("raw_columns", {}), "extraction_meta": ds.extraction_meta or {}, "transform_version": schema.get("transform_version")}


@router.patch("/api/datasets/{dataset_id}/schema", summary="Confirm or override a column's business meaning")
def update_schema(dataset_id: str, payload: SchemaUpdateRequest, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ds = get_owned_dataset(db, user, dataset_id)
    if ds.status != "ready":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The schema can be confirmed after the dataset is ready.")
    schema_json = dict(ds.schema_json or {})
    columns = [dict(p) for p in schema_json.get("columns", [])]
    by_name = {p["name"]: p for p in columns}
    allowed_semantics = set(SEMANTIC_LABELS.keys()) - {"date_part"}
    measure_semantics = {"revenue", "cost", "profit", "quantity", "price", "percent"}
    allowed_roles = {"measure", "dimension", "date", "identifier", "geo", "text"}
    for col, override in payload.overrides.items():
        if col not in by_name:
            raise HTTPException(status_code=422, detail=f"Column '{col}' does not exist in this dataset.")
        profile = by_name[col]
        semantic = override.semantic or profile.get("semantic") or "numeric"
        if semantic not in allowed_semantics:
            raise HTTPException(status_code=422, detail=f"Unsupported semantic type '{semantic}'. Allowed: {', '.join(sorted(allowed_semantics))}.")
        if semantic in measure_semantics and profile.get("dtype") not in ("integer", "float"):
            raise HTTPException(status_code=422, detail=f"Column '{col}' has type {profile.get('dtype')}; '{semantic}' needs a numeric column.")
        if semantic == "date" and profile.get("dtype") != "datetime":
            raise HTTPException(status_code=422, detail=f"Column '{col}' has type {profile.get('dtype')}; 'date' needs a datetime column.")
        role = override.role
        if role and role not in allowed_roles:
            raise HTTPException(status_code=422, detail=f"Unsupported role '{role}'.")
        if role is None:
            if semantic in measure_semantics:
                role = "measure"
            elif semantic == "date":
                role = "date"
            elif semantic in ("identifier",):
                role = "identifier"
            elif semantic == "region":
                role = "geo"
            else:
                role = "dimension"
        if role == "measure" and profile.get("dtype") not in ("integer", "float"):
            raise HTTPException(status_code=422, detail=f"Column '{col}' is not numeric and cannot be a measure.")
        profile.update({"semantic": semantic, "semantic_label": SEMANTIC_LABELS.get(semantic, semantic), "role": role, "ambiguous": False, "confirmed": bool(override.confirmed), "semantic_confidence": 1.0 if override.confirmed else profile.get("semantic_confidence", 0.5), "unit": "percent" if semantic == "percent" else profile.get("unit")})
    schema_json["columns"] = columns
    ds.schema_json = schema_json
    quality = dict(ds.quality_json or {})
    confirmed_cols = set(payload.overrides.keys())
    quality["issues"] = [i for i in quality.get("issues", []) if not (i.get("type") == "ambiguous_semantic" and i.get("column") in confirmed_cols)]
    ds.quality_json = quality
    audit(db, request, "dataset.schema_confirm", "dataset", ds.id, user_id=user.id, details={"columns": list(confirmed_cols)})
    db.commit()
    db.refresh(ds)
    latest = db.query(ETLJob).filter(ETLJob.dataset_id == ds.id).order_by(desc(ETLJob.created_at)).first()
    return dataset_detail(ds, latest)


@router.get("/api/jobs", summary="List ETL jobs for the current user")
def list_jobs(
    status_filter: str | None = Query(None, alias="status", max_length=24),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(ETLJob, Dataset.name).join(Dataset, ETLJob.dataset_id == Dataset.id).filter(ETLJob.user_id == user.id)
    if status_filter:
        query = query.filter(ETLJob.status == status_filter)
    total = query.count()
    rows = query.order_by(desc(ETLJob.created_at)).offset((page - 1) * page_size).limit(page_size).all()
    return paginated([job_dict(job, name) for job, name in rows], total, page, page_size)


@router.get("/api/jobs/{job_id}", summary="Get ETL job status and progress")
def get_job(job_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = get_owned_job(db, user, job_id)
    ds = db.get(Dataset, job.dataset_id)
    return job_dict(job, ds.name if ds else None)


@router.post("/api/jobs/{job_id}/cancel", summary="Cancel a queued or running ETL job")
def cancel_job(job_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = get_owned_job(db, user, job_id)
    ds = db.get(Dataset, job.dataset_id)
    if job.status not in ("queued", "running"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"This job is already {job.status} and cannot be cancelled.")
    if job.status == "queued":
        # Mark immediately; the worker ignores jobs that are no longer queued.
        job.status = "cancelled"
        job.stage = "cancelled"
        job.error = "Cancelled by the user before processing started."
        job.finished_at = datetime.now(timezone.utc)
        if ds is not None:
            ds.status = "cancelled"
            ds.error = job.error
        job_queue.cancel(job.id)
        message = "Job cancelled."
    else:
        job_queue.cancel(job.id)
        job.stage = "cancelling"
        message = "Cancellation requested. The job stops at the next checkpoint."
    audit(db, request, "job.cancel", "job", job.id, user_id=user.id)
    db.commit()
    db.refresh(job)
    return {"message": message, "job": job_dict(job, ds.name if ds else None)}


@router.post("/api/jobs/{job_id}/retry", status_code=status.HTTP_202_ACCEPTED, summary="Retry a failed or cancelled job")
def retry_job(job_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = get_owned_job(db, user, job_id)
    ds = db.get(Dataset, job.dataset_id)
    if ds is None or ds.user_id != user.id:
        raise HTTPException(status_code=404, detail="Dataset not found.")
    if job.status not in ("failed", "cancelled"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only failed or cancelled jobs can be retried.")
    if ds.source != "upload":
        raise HTTPException(status_code=400, detail="Integrated datasets cannot be retried.")
    active = db.query(ETLJob).filter(ETLJob.dataset_id == ds.id, ETLJob.status.in_(["queued", "running"])).first()
    if active is not None:
        raise HTTPException(status_code=409, detail="A job is already queued or running for this dataset.")
    if not storage.exists(ds.storage_key):
        raise HTTPException(status_code=409, detail="The original stored file is missing. Upload the file again.")
    new_job = ETLJob(user_id=user.id, dataset_id=ds.id, status="queued", stage="queued", progress=0)
    ds.status = "queued"
    ds.error = None
    db.add(new_job)
    audit(db, request, "job.retry", "job", job.id, user_id=user.id)
    db.commit()
    db.refresh(new_job)
    job_queue.submit(new_job.id, ds.id, user.id)
    return {"dataset": dataset_summary(ds, new_job), "job": job_dict(new_job, ds.name)}
