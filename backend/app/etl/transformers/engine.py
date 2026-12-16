"""Automated transform engine: clean, type, validate and stage rows as Parquet parts."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from app.core.config import settings
from app.core.errors import NoTabularDataError
from app.etl.transformers.schema_inference import (
    MISSING_TOKENS,
    SEMANTIC_LABELS,
    clean_text_series,
    detect_currency,
    infer_column_type,
    infer_semantic,
    make_unique_columns,
    parse_datetime_series,
    parse_numeric_series,
)
from app.etl.types import ExtractedTable, ExtractionResult, TransformResult

TRANSFORM_VERSION = "1.0"


def _log(logs: list[dict], step: str, detail: str, **extra: Any) -> None:
    logs.append({"step": step, "detail": detail, "at": datetime.now(timezone.utc).isoformat(), **extra})


def choose_table(extraction: ExtractionResult, options: dict) -> ExtractedTable:
    tables = [t for t in extraction.tables if t.rows > 0 or t.dataframe is not None]
    if not tables:
        raise NoTabularDataError("No tables with rows were extracted from the file.")
    name = options.get("table_name")
    if name:
        for table in tables:
            if table.name == name:
                return table
        raise NoTabularDataError(f"Table '{name}' was not found. Available tables: {', '.join(t.name for t in tables)}.")
    if len(tables) == 1:
        return tables[0]
    return max(tables, key=lambda t: t.rows)


def _sample_frame(table: ExtractedTable, limit: int = 5000) -> pd.DataFrame:
    if table.parquet_parts:
        df = pd.read_parquet(table.parquet_parts[0])
        return df.head(limit)
    if table.dataframe is not None:
        return table.dataframe.head(limit)
    raise NoTabularDataError("The extracted table has no readable data.")


def _prepare_sample(sample: pd.DataFrame, clean_columns: list[str]) -> pd.DataFrame:
    out = sample.copy()
    out.columns = clean_columns[: len(out.columns)]
    for col in out.columns:
        out[col] = clean_text_series(out[col])
    return out


def infer_types(sample: pd.DataFrame, clean_columns: list[str]) -> list[dict[str, Any]]:
    profiles: list[dict[str, Any]] = []
    for col in clean_columns:
        series = sample[col] if col in sample.columns else pd.Series([], dtype="object")
        dtype, confidence, currency = infer_column_type(series, col)
        semantic, role, ambiguous, semantic_conf = infer_semantic(col, dtype)
        profiles.append(
            {
                "name": col,
                "dtype": dtype,
                "type_confidence": confidence,
                "currency": currency,
                "unit": "percent" if semantic == "percent" else None,
                "semantic": semantic,
                "semantic_label": SEMANTIC_LABELS.get(semantic, semantic),
                "role": role,
                "ambiguous": ambiguous,
                "confirmed": False,
                "semantic_confidence": semantic_conf,
            }
        )
    return profiles


def _iter_chunks(table: ExtractedTable, clean_columns: list[str]):
    if table.parquet_parts:
        for part in table.parquet_parts:
            yield pd.read_parquet(part)
    elif table.dataframe is not None:
        df = table.dataframe
        step = max(1000, settings.csv_chunk_rows)
        for start in range(0, len(df), step):
            yield df.iloc[start : start + step].copy()


def transform(
    extraction: ExtractionResult,
    options: dict | None,
    staging_dir: str | Path,
    extraction_meta: dict | None = None,
    check_cancel: Any = None,
) -> tuple[TransformResult, dict[str, Any]]:
    """Transform the selected table. Returns (TransformResult, table_meta)."""
    options = options or {}
    staging_dir = Path(staging_dir)
    staging_dir.mkdir(parents=True, exist_ok=True)
    table = choose_table(extraction, options)
    logs: list[dict] = []
    warnings: list[str] = list(extraction.warnings)

    source_columns = [str(c) for c in table.columns]
    clean_columns, name_map = make_unique_columns(source_columns)
    _log(logs, "select_table", f"Selected table '{table.name}' with {table.rows} raw rows and {len(clean_columns)} columns.", table=table.name)
    renamed = {orig: clean for orig, clean in zip(source_columns, clean_columns) if orig != clean}
    if renamed:
        _log(logs, "standardize_columns", f"{len(renamed)} column names were standardized to safe identifiers. Original names are kept in the schema.", renamed=renamed)

    sample = _prepare_sample(_sample_frame(table), clean_columns)
    profiles = infer_types(sample, clean_columns)
    profile_by_name = {p["name"]: p for p in profiles}
    ambiguous = [p["name"] for p in profiles if p["ambiguous"]]
    if ambiguous:
        _log(logs, "schema_inference", f"Ambiguous column(s) need confirmation before use in business metrics: {', '.join(ambiguous)}.", ambiguous=ambiguous)
    _log(logs, "type_inference", "Data types were inferred from a sample of up to 5,000 rows. Unparseable values are nulled and counted, not guessed.")

    missing_counts = {c: 0 for c in clean_columns}
    invalid_counts = {c: 0 for c in clean_columns}
    negative_counts = {c: 0 for c in clean_columns}
    currencies: dict[str, set[str]] = {c: set() for c in clean_columns}
    out_of_range_dates = {c: 0 for c in clean_columns}
    percent_over_100 = {c: 0 for c in clean_columns}

    staged_parts: list[str] = []
    staged_rows = 0
    raw_rows = 0
    within_dupes = 0
    invalid_rows = 0
    sample_rows: list[dict[str, Any]] = []
    skipped_chunks = 0
    numeric_or_date_semantics = {"revenue", "cost", "profit", "quantity", "price", "percent"}

    for chunk in _iter_chunks(table, clean_columns):
        if check_cancel is not None:
            check_cancel()
        if chunk is None or len(chunk) == 0:
            continue
        if len(chunk.columns) != len(clean_columns):
            # Different width than the first chunk: skip and report.
            skipped_chunks += 1
            continue
        raw_rows += len(chunk)
        work = pd.DataFrame(index=chunk.index)
        chunk.columns = clean_columns
        invalid_mask = pd.Series(False, index=chunk.index)

        for col in clean_columns:
            profile = profile_by_name[col]
            dtype = profile["dtype"]
            cleaned = clean_text_series(chunk[col])
            missing_counts[col] += int(cleaned.isna().sum())

            if dtype in ("integer", "float"):
                native_numeric = pd.api.types.is_numeric_dtype(cleaned) and not pd.api.types.is_bool_dtype(cleaned)
                if native_numeric:
                    values = pd.to_numeric(cleaned, errors="coerce").astype("float64")
                    # Track currency symbols only for text-like values; native numbers have no symbol.
                    failure = cleaned.notna() & values.isna()
                else:
                    values, failure, currency = parse_numeric_series(cleaned)
                    if currency:
                        currencies[col].add(currency)
                    elif not native_numeric:
                        # Detect currency per chunk even if the sample had none.
                        found = detect_currency(cleaned)
                        if found:
                            currencies[col].add(found)
                failure = failure.fillna(False)
                values = values.mask(failure, float("nan"))
                invalid_counts[col] += int(failure.sum())
                invalid_mask = invalid_mask | failure
                if profile["semantic"] in numeric_or_date_semantics:
                    negative_counts[col] += int((values < 0).sum())
                if profile["semantic"] == "percent":
                    percent_over_100[col] += int((values > 100).sum())
                work[col] = values
            elif dtype == "datetime":
                values, failure = parse_datetime_series(cleaned)
                failure = failure.fillna(False)
                out_of_range = values.notna() & ((values.dt.year < 1900) | (values.dt.year > 2100))
                if out_of_range.any():
                    out_of_range_dates[col] += int(out_of_range.sum())
                    failure = failure | out_of_range
                values = values.mask(failure, pd.NaT)
                invalid_counts[col] += int(failure.sum())
                invalid_mask = invalid_mask | failure
                work[col] = values
            elif dtype == "boolean":
                lowered = cleaned.astype("string").str.strip().str.lower()
                mapped = lowered.map(
                    lambda v: True if v in {"true", "yes", "y", "t", "1"} else (False if v in {"false", "no", "n", "f", "0"} else pd.NA)
                ).astype("boolean")
                failure = (cleaned.notna() & mapped.isna()).fillna(False)
                invalid_counts[col] += int(failure.sum())
                invalid_mask = invalid_mask | failure
                work[col] = mapped.mask(failure, pd.NA)
            else:
                work[col] = cleaned.astype("string")

        invalid_rows += int(invalid_mask.sum())
        before = len(work)
        work = work.drop_duplicates(keep="first")
        removed = before - len(work)
        within_dupes += removed
        if len(work) == 0:
            continue
        if len(sample_rows) < 20:
            head = work.head(20 - len(sample_rows))
            sample_rows.extend(_jsonable_records(head))
        # Write staged Parquet part. Extension arrays are handled by Arrow.
        part = staging_dir / f"staged_{len(staged_parts):05d}.parquet"
        try:
            arrow_table = pa.Table.from_pandas(work, preserve_index=False)
        except Exception:
            safe = work.copy()
            for col in safe.columns:
                if safe[col].dtype == object or str(safe[col].dtype).startswith("string"):
                    safe[col] = safe[col].astype("string")
            arrow_table = pa.Table.from_pandas(safe, preserve_index=False)
        pq.write_table(arrow_table, part, compression="zstd")
        staged_parts.append(part.as_posix())
        staged_rows += len(work)

    if raw_rows == 0 or staged_rows == 0:
        raise NoTabularDataError("No usable rows remained after extraction and cleaning.")

    if skipped_chunks:
        warnings.append(f"{skipped_chunks} chunk(s) with an unexpected column count were skipped.")
    if within_dupes:
        _log(logs, "drop_duplicates", f"{within_dupes} exact duplicate row(s) within chunks were removed from the analytical dataset. Raw data is preserved in the original file.", removed=within_dupes)

    # Consistency checks and final semantic hints based on parsed currency and names.
    consistency_issues: list[str] = []
    for profile in profiles:
        col = profile["name"]
        found_currencies = sorted(currencies.get(col, set()))
        if len(found_currencies) > 1:
            profile["currency"] = None
            profile["mixed_currencies"] = found_currencies
            consistency_issues.append(f"Column '{col}' contains multiple currencies ({', '.join(found_currencies)}). Values were not converted.")
            profile["ambiguous"] = True
        elif len(found_currencies) == 1:
            profile["currency"] = found_currencies[0]
        if negative_counts.get(col, 0) > 0 and profile["semantic"] in numeric_or_date_semantics:
            consistency_issues.append(f"Column '{col}' contains {negative_counts[col]} negative value(s). Check if these are refunds, credits or errors.")
        if out_of_range_dates.get(col, 0) > 0:
            consistency_issues.append(f"Column '{col}' contains {out_of_range_dates[col]} date(s) outside 1900-2100; these were treated as invalid.")
        if percent_over_100.get(col, 0) > 0:
            consistency_issues.append(f"Column '{col}' contains {percent_over_100[col]} percentage value(s) above 100. Check the unit (fraction vs percent).")
    if consistency_issues:
        _log(logs, "consistency_check", f"{len(consistency_issues)} consistency issue(s) were found and recorded.", issues=consistency_issues)
    if invalid_rows:
        _log(logs, "validate_values", f"{invalid_rows} row(s) had at least one unparseable typed value. Unparseable cells were set to NULL and counted; no rows were invented.", invalid_rows=invalid_rows)

    limitations = [
        "Column types and business meanings are inferred from names and a sample of up to 5,000 rows. Confirm ambiguous columns in Data Explorer.",
        "Unparseable values in typed columns are set to NULL and counted as invalid; numeric and date assumptions may need review.",
        "Currency conversion is not applied. Amounts in different currencies are never added together automatically.",
        "Global duplicate removal uses exact row equality after cleaning. Near-duplicates are not removed.",
    ]
    stats = {
        "raw_rows": raw_rows,
        "staged_rows": staged_rows,
        "within_chunk_duplicates": within_dupes,
        "invalid_records": invalid_rows,
        "rows_extracted": table.rows,
        "missing_by_column": missing_counts,
        "invalid_by_column": invalid_counts,
        "negative_by_column": {k: v for k, v in negative_counts.items() if v},
        "out_of_range_dates": {k: v for k, v in out_of_range_dates.items() if v},
        "currencies_by_column": {k: sorted(v) for k, v in currencies.items() if v},
        "consistency_issues": consistency_issues,
    }
    result = TransformResult(
        columns=clean_columns,
        source_columns=name_map,
        schema=profiles,
        stats=stats,
        transform_log=logs,
        staged_parts=staged_parts,
        staged_rows=staged_rows,
        within_chunk_duplicates=within_dupes,
        invalid_records=invalid_rows,
        sample_rows=sample_rows,
        currency_codes=sorted({c for values in currencies.values() for c in values}),
        limitations=limitations,
    )
    table_meta = {"name": table.name, "rows": table.rows, "meta": table.meta, **{k: v for k, v in (extraction_meta or {}).items() if k not in {"name", "rows", "meta"}}}
    return result, table_meta


def _jsonable_value(value: Any) -> Any:
    if value is None:
        return None
    try:
        if pd.isna(value) is True:
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            pass
    return value


def _jsonable_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for row in df.to_dict(orient="records"):
        records.append({str(k): _jsonable_value(v) for k, v in row.items()})
    return records
