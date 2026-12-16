"""ETL pipeline orchestration: Extract -> Transform -> Validate/Profile -> Load -> Publish."""
from __future__ import annotations

import shutil
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.core.errors import ETLException, JobCancelled, NoTabularDataError
from app.etl.detect import SUPPORTED_FORMATS
from app.etl.extractors import factory
from app.etl.loaders.parquet_loader import load_parquet, read_parquet_rows
from app.etl.profiling.profiler import build_quality, profile_parquet
from app.etl.transformers.engine import transform
from app.etl.types import ExtractionResult
from app.storage import storage


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def raw_parts_key(user_id: str, dataset_id: str) -> str:
    return f"artifacts/{user_id}/{dataset_id}/raw_parts"


def final_parquet_key(user_id: str, dataset_id: str) -> str:
    return f"artifacts/{user_id}/{dataset_id}/data.parquet"


def run_pipeline(
    *,
    dataset_id: str,
    user_id: str,
    storage_key: str,
    fmt: str,
    options: dict[str, Any],
    progress: Callable[..., None],
    check_cancel: Callable[[], None],
    job_id: str | None = None,
) -> dict[str, Any]:
    """Run the complete ETL pipeline for one uploaded file and return a result summary.

    The caller (background worker) persists the summary to the database.
    """
    started = time.perf_counter()
    work_root = Path(settings.tmp_dir) / f"etl_{job_id or dataset_id}"
    raw_dir = work_root / "raw"
    staging_dir = work_root / "staging"
    final_local = work_root / "data.parquet"
    if work_root.exists():
        shutil.rmtree(work_root, ignore_errors=True)
    raw_dir.mkdir(parents=True, exist_ok=True)
    staging_dir.mkdir(parents=True, exist_ok=True)
    logs: list[dict[str, Any]] = []

    def log(step: str, detail: str) -> None:
        logs.append({"step": step, "detail": detail, "at": _now_iso()})

    try:
        if fmt not in SUPPORTED_FORMATS:
            raise ETLException(f"The detected format '{fmt}' is not supported.")
        check_cancel()
        progress(stage="extracting", progress=8, message="Reading the file and extracting tables")
        log("extract_start", f"Starting extraction with the '{fmt}' adapter.")
        local_input = storage.local_copy_path(storage_key)
        extraction: ExtractionResult = factory.extract(local_input, fmt, options, raw_dir)
        check_cancel()
        total_extracted = sum(t.rows for t in extraction.tables)
        progress(stage="transforming", progress=32, rows_extracted=total_extracted, message="Cleaning data and inferring column types")
        log("extract_done", f"Extraction produced {len(extraction.tables)} table(s) and {total_extracted} row(s) using the {extraction.label} adapter.")

        # Transform (includes per-chunk cleaning, type conversion, validation, staging to Parquet).
        transform_result, table_meta = transform(extraction, options, staging_dir, {"format": extraction.format, "label": extraction.label, **extraction.metadata}, check_cancel=check_cancel)
        check_cancel()
        raw_rows = int(transform_result.stats.get("raw_rows", transform_result.staged_rows))
        progress(stage="loading", progress=62, rows_extracted=raw_rows, invalid_records=transform_result.invalid_records, message="Loading cleaned data into Parquet with global de-duplication")
        log("transform_done", f"Transform staged {transform_result.staged_rows} row(s) from {raw_rows} extracted row(s). Total columns: {len(transform_result.columns)}.")

        # Load to analytical storage (DuckDB distinct + ZSTD Parquet).
        load_result = load_parquet(transform_result.staged_parts, final_local, transform_result.columns)
        check_cancel()
        progress(stage="profiling", progress=80, rows_loaded=load_result.row_count, message="Profiling columns and computing data quality")
        log("load_done", f"Loaded {load_result.row_count} unique row(s) into analytical Parquet. Removed {load_result.duplicate_records} duplicate row(s) globally.")
        duplicate_records = max(0, raw_rows - load_result.row_count)

        # Profile and quality.
        schema, _ = profile_parquet(final_local, transform_result.schema, transform_result.columns)
        quality = build_quality(
            schema=schema,
            row_count=load_result.row_count,
            raw_rows=raw_rows,
            invalid_records=transform_result.invalid_records,
            duplicate_records=duplicate_records,
            consistency_issues=transform_result.stats.get("consistency_issues", []),
            missing_by_column=transform_result.stats.get("missing_by_column"),
            invalid_by_column=transform_result.stats.get("invalid_by_column"),
        )
        preview = read_parquet_rows(final_local, limit=30)

        check_cancel()
        progress(stage="publishing", progress=92, message="Saving analytical artifacts")
        storage.save_directory(raw_parts_key(user_id, dataset_id), raw_dir)
        storage.save_file(final_parquet_key(user_id, dataset_id), final_local)

        duration_ms = int((time.perf_counter() - started) * 1000)
        log("publish_done", "Original file, raw Parquet parts and cleaned Parquet dataset were stored. Data lineage references are saved.")
        extraction_meta = {
            **table_meta,
            "format_label": extraction.label,
            "extraction_warnings": extraction.warnings,
            "raw_columns": transform_result.source_columns,
            "raw_parquet_parts": len(transform_result.staged_parts),
            "table_choices": {"table_name": options.get("table_name"), "sheet_name": options.get("sheet_name"), "table_index": options.get("table_index")},
        }
        return {
            "status": "completed",
            "duration_ms": duration_ms,
            "rows_extracted": raw_rows,
            "rows_loaded": load_result.row_count,
            "invalid_records": transform_result.invalid_records,
            "duplicate_records": duplicate_records,
            "parquet_key": final_parquet_key(user_id, dataset_id),
            "raw_parquet_key": raw_parts_key(user_id, dataset_id),
            "schema": {"columns": schema, "raw_columns": transform_result.source_columns, "transform_version": "1.0"},
            "quality": quality,
            "preview": preview,
            "document_text": (extraction.text or "")[:200_000],
            "extraction_meta": extraction_meta,
            "transform_log": transform_result.transform_log,
            "logs": logs,
            "limitations": transform_result.limitations,
            "table_name": transform_result.stats.get("table_name") or table_meta.get("name"),
        }
    finally:
        shutil.rmtree(work_root, ignore_errors=True)
