"""Multi-file data integration: detect compatible keys, preview joins and materialise joined datasets."""
from __future__ import annotations

import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from app.analytics.common import rnd, to_jsonable
from app.core.config import settings
from app.etl.loaders.parquet_loader import read_parquet_rows
from app.etl.profiling.profiler import build_quality, profile_parquet
from app.etl.transformers.engine import infer_types
from app.models import Dataset, ETLJob, Integration, new_id
from app.storage import storage

ALLOWED_KEY_ROLES = {"identifier", "dimension", "geo", "date"}


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _sql_path(path: Path | str) -> str:
    return str(path).replace("'", "''")


def _local_path(dataset: Dataset) -> Path:
    if dataset.status != "ready" or not dataset.parquet_path:
        raise ValueError(f"Dataset '{dataset.name}' is not ready for integration.")
    path = storage.local_copy_path(dataset.parquet_path)
    if not Path(path).exists():
        raise ValueError(f"The analytical file for dataset '{dataset.name}' is missing. Reprocess the dataset.")
    return Path(path)


def _type_family(profile: dict[str, Any]) -> str:
    dtype = profile.get("dtype")
    if dtype in ("integer", "float"):
        return "numeric"
    if dtype == "datetime":
        return "datetime"
    if dtype == "boolean":
        return "boolean"
    return "string"


def _distinct_values(path: Path, column: str, limit: int = 5000) -> set[str]:
    import duckdb

    con = duckdb.connect(database=":memory:")
    try:
        glob = f"read_parquet('{_sql_path(path)}')"
        rows = con.execute(f"SELECT DISTINCT CAST({_q(column)} AS VARCHAR) FROM {glob} WHERE {_q(column)} IS NOT NULL LIMIT {int(limit)}").fetchall()
        return {str(r[0]) for r in rows if r[0] is not None}
    except Exception:
        return set()
    finally:
        con.close()


def suggest_integrations(datasets: list[Dataset]) -> list[dict[str, Any]]:
    """Suggest join or union operations between the user's ready datasets."""
    ready = [d for d in datasets if d.status == "ready" and d.parquet_path]
    suggestions: list[dict[str, Any]] = []
    paths: dict[str, Path] = {}
    for d in ready:
        try:
            paths[d.id] = storage.local_copy_path(d.parquet_path)
        except Exception:
            continue
    for i in range(len(ready)):
        for j in range(i + 1, len(ready)):
            a, b = ready[i], ready[j]
            if a.id not in paths or b.id not in paths:
                continue
            cols_a = {p["name"]: p for p in (a.schema_json or {}).get("columns", [])}
            cols_b = {p["name"]: p for p in (b.schema_json or {}).get("columns", [])}
            common = sorted(set(cols_a) & set(cols_b))
            # Make the dataset with more rows the left (base) side.
            left, right = (a, b) if (a.row_count or 0) >= (b.row_count or 0) else (b, a)
            left_cols, right_cols = cols_a, cols_b
            if left.id != a.id:
                left_cols, right_cols = cols_b, cols_a
            left_path, right_path = paths[left.id], paths[right.id]

            # Union suggestion when schemas match closely.
            if set(cols_a) == set(cols_b) and len(common) >= 1:
                type_ok = all(_type_family(cols_a[c]) == _type_family(cols_b[c]) for c in common)
                key_like = sum(1 for c in common if cols_a[c].get("role") in ALLOWED_KEY_ROLES and cols_a[c].get("semantic") not in ("revenue", "cost", "profit", "quantity", "price"))
                if type_ok and key_like >= max(1, len(common) // 2):
                    suggestions.append(
                        {
                            "id": f"union:{left.id}:{right.id}",
                            "how": "union",
                            "left_dataset_id": left.id,
                            "right_dataset_id": right.id,
                            "left_dataset_name": left.name,
                            "right_dataset_name": right.name,
                            "left_key": None,
                            "right_key": None,
                            "confidence": round(min(0.97, 0.75 + 0.03 * len(common)), 2),
                            "confidence_label": "High" if len(common) >= 3 else "Medium",
                            "overlap_pct": 100.0,
                            "reasons": [f"Both datasets have the same {len(common)} columns with compatible types.", "Appending rows (UNION ALL) keeps every record from both files."],
                            "warnings": ["Union appends records; it does not remove duplicates across files."],
                            "recommended": True,
                        }
                    )

            seen_pairs: set[tuple[str, str]] = set()
            for col in common:
                pa, pb = left_cols.get(col), right_cols.get(col)
                if not pa or not pb:
                    continue
                if pa.get("dtype") in ("integer", "float") and pa.get("semantic") in ("revenue", "cost", "profit", "quantity", "price"):
                    continue
                if _type_family(pa) != _type_family(pb):
                    continue
                if pa.get("role") not in ALLOWED_KEY_ROLES and pb.get("role") not in ALLOWED_KEY_ROLES:
                    continue
                if _type_family(pa) == "boolean":
                    continue
                if _type_family(pa) == "string" and (int(pa.get("unique") or 0) > 5000 or int(pb.get("unique") or 0) > 5000):
                    continue
                if (col, col) in seen_pairs:
                    continue
                seen_pairs.add((col, col))
                vals_left = _distinct_values(left_path, col)
                vals_right = _distinct_values(right_path, col)
                if not vals_left or not vals_right:
                    continue
                common_vals = vals_left & vals_right
                overlap = len(common_vals) / max(1, min(len(vals_left), len(vals_right))) * 100
                same_semantic = pa.get("semantic") == pb.get("semantic") and pa.get("semantic") not in (None, "text", "numeric")
                left_unique_pct = float(pa.get("unique_pct") or 0)
                right_unique_pct = float(pb.get("unique_pct") or 0)
                right_key_profile = pb
                unique_bonus = 0.2 if right_unique_pct >= 80 else (0.08 if right_unique_pct >= 40 else 0.0)
                semantic_bonus = 0.15 if same_semantic else 0.0
                overlap_score = 0.45 * min(1.0, overlap / 60.0)
                confidence = round(min(0.97, overlap_score + unique_bonus + semantic_bonus + 0.1), 2)
                reasons = [f"Both datasets have the column '{col}' with compatible {_type_family(pa)} values.", f"{overlap:.1f}% of the smaller key set matches the other dataset ({len(common_vals)} shared value(s) in up to 5,000 sampled distinct values)."]
                warnings: list[str] = []
                if same_semantic:
                    reasons.append(f"Both columns represent {pa.get('semantic_label', pa.get('semantic'))}, so their meaning is consistent.")
                else:
                    warnings.append("Column names match, but their business meanings were inferred differently. Inspect the preview before joining.")
                if right_unique_pct >= 80:
                    reasons.append(f"The right key is {right_unique_pct:.0f}% unique, so a LEFT join will not multiply rows.")
                else:
                    warnings.append(f"The right key is only {right_unique_pct:.0f}% unique; a join can multiply rows (fan-out).")
                if overlap < 10:
                    warnings.append("Very few key values match. The join may return mostly empty right-side columns.")
                if left_unique_pct >= 80 and right_unique_pct >= 80:
                    how = "inner"
                    join_note = "Both keys are highly unique, so an INNER join matches records one-to-one."
                elif right_unique_pct >= 60:
                    how = "left"
                    join_note = "A LEFT join keeps every row of the larger dataset and adds matching columns from the other dataset."
                else:
                    how = "inner"
                    join_note = "An INNER join is suggested because the right key repeats values and a LEFT join could multiply rows."
                reasons.append(join_note)
                label = "High" if confidence >= 0.75 else ("Medium" if confidence >= 0.5 else "Low")
                suggestions.append(
                    {
                        "id": f"join:{left.id}:{right.id}:{col}",
                        "how": how,
                        "left_dataset_id": left.id,
                        "right_dataset_id": right.id,
                        "left_dataset_name": left.name,
                        "right_dataset_name": right.name,
                        "left_key": col,
                        "right_key": col,
                        "confidence": confidence,
                        "confidence_label": label,
                        "overlap_pct": round(overlap, 1),
                        "right_key_unique_pct": round(right_unique_pct, 1),
                        "left_rows": left.row_count,
                        "right_rows": right.row_count,
                        "reasons": reasons,
                        "warnings": warnings,
                        "recommended": confidence >= 0.65 and label != "Low",
                    }
                )
    suggestions.sort(key=lambda s: (s["recommended"], s["confidence"]), reverse=True)
    return to_jsonable(suggestions[:40])


def _build_select(left: Dataset, right: Dataset, left_path: Path, right_path: Path, how: str, left_key: str | None, right_key: str | None, limit: int | None = None) -> tuple[str, list[str]]:
    """Validate the operation and return (SQL, output column names)."""
    left_cols = [p["name"] for p in (left.schema_json or {}).get("columns", [])]
    right_cols = [p["name"] for p in (right.schema_json or {}).get("columns", [])]
    left_profiles = {p["name"]: p for p in (left.schema_json or {}).get("columns", [])}
    right_profiles = {p["name"]: p for p in (right.schema_json or {}).get("columns", [])}
    left_glob = f"read_parquet('{_sql_path(left_path)}')"
    right_glob = f"read_parquet('{_sql_path(right_path)}')"
    lim = f" LIMIT {int(limit)}" if limit else ""

    if how == "union":
        if set(left_cols) != set(right_cols):
            only_left = sorted(set(left_cols) - set(right_cols))
            only_right = sorted(set(right_cols) - set(left_cols))
            raise ValueError(f"UNION needs the same columns in both datasets. Only in left: {only_left or 'none'}; only in right: {only_right or 'none'}. Use a join instead.")
        for col in left_cols:
            if _type_family(left_profiles[col]) != _type_family(right_profiles[col]):
                raise ValueError(f"Column '{col}' has incompatible types ({left_profiles[col].get('dtype')} vs {right_profiles[col].get('dtype')}). Convert one side before appending.")
        select_cols = ", ".join(_q(c) for c in left_cols)
        sql = f"SELECT {select_cols} FROM {left_glob} UNION ALL SELECT {select_cols} FROM {right_glob}{lim}"
        return sql, list(left_cols)

    if how not in ("inner", "left", "right", "full"):
        raise ValueError("Join type must be inner, left, right, full or union.")
    if not left_key or not right_key:
        raise ValueError("Both left_key and right_key are required for a join.")
    if left_key not in left_profiles:
        raise ValueError(f"Column '{left_key}' does not exist in '{left.name}'.")
    if right_key not in right_profiles:
        raise ValueError(f"Column '{right_key}' does not exist in '{right.name}'.")
    if _type_family(left_profiles[left_key]) != _type_family(right_profiles[right_key]):
        raise ValueError(f"Join keys have incompatible types: '{left_key}' is {left_profiles[left_key].get('dtype')} and '{right_key}' is {right_profiles[right_key].get('dtype')}. Cast one side or choose another key.")
    join_sql = {"inner": "INNER JOIN", "left": "LEFT JOIN", "right": "RIGHT JOIN", "full": "FULL OUTER JOIN"}[how]
    output: list[str] = []
    select_parts: list[str] = []
    for col in left_cols:
        alias = col
        select_parts.append(f"l.{_q(col)} AS {_q(alias)}")
        output.append(alias)
    used = set(output)
    for col in right_cols:
        if col == right_key:
            continue  # The right key duplicates the left key in the result.
        alias = col
        if alias in used:
            alias = f"{col}_right"
            idx = 2
            while alias in used:
                alias = f"{col}_right_{idx}"
                idx += 1
        used.add(alias)
        select_parts.append(f"r.{_q(col)} AS {_q(alias)}")
        output.append(alias)
    sql = f"SELECT {', '.join(select_parts)} FROM {left_glob} AS l {join_sql} {right_glob} AS r ON l.{_q(left_key)} = r.{_q(right_key)}{lim}"
    return sql, output


def _fetch_preview(sql: str, limit: int = 25) -> tuple[list[str], list[dict[str, Any]]]:
    import duckdb

    con = duckdb.connect(database=":memory:")
    try:
        rel = con.execute(sql)
        columns = [d[0] for d in rel.description or []]
        rows = rel.fetchmany(limit) if limit else rel.fetchall()
    finally:
        con.close()
    return columns, [{col: to_jsonable(val) for col, val in zip(columns, row)} for row in rows]


def preview_integration(left: Dataset, right: Dataset, how: str, left_key: str | None, right_key: str | None, limit: int = 25) -> dict[str, Any]:
    left_path, right_path = _local_path(left), _local_path(right)
    sql, output_cols = _build_select(left, right, left_path, right_path, how, left_key, right_key, limit=None)
    preview_sql = f"SELECT * FROM ({sql}) AS joined LIMIT {int(limit)}"
    columns, rows = _fetch_preview(preview_sql, limit=limit)
    # Counts for the full operation.
    import duckdb

    con = duckdb.connect(database=":memory:")
    try:
        con.execute("SET memory_limit='2GB'")
        count_sql = f"SELECT COUNT(*) FROM ({sql}) AS joined"
        total_rows = int(con.execute(count_sql).fetchone()[0])
        if how == "union":
            total_rows = int(left.row_count or 0) + int(right.row_count or 0)
    finally:
        con.close()
    warnings: list[str] = []
    if total_rows > max(int(left.row_count or 0), int(right.row_count or 0)) and how != "union":
        warnings.append(f"The result has {total_rows:,} rows, which is more than either input ({left.row_count:,} and {right.row_count:,}). A repeated key is multiplying rows.")
    return to_jsonable(
        {
            "how": how,
            "left_dataset_id": left.id,
            "right_dataset_id": right.id,
            "left_dataset_name": left.name,
            "right_dataset_name": right.name,
            "left_key": left_key,
            "right_key": right_key,
            "result_rows": total_rows,
            "columns": columns,
            "rows": rows,
            "warnings": warnings,
        }
    )


def execute_integration(db, user_id: str, *, left: Dataset, right: Dataset, how: str, left_key: str | None, right_key: str | None, name: str | None = None) -> tuple[Integration, Dataset]:
    """Create the integrated Parquet dataset and its metadata, profile and history entries."""
    started = time.perf_counter()
    left_path, right_path = _local_path(left), _local_path(right)
    sql, output_cols = _build_select(left, right, left_path, right_path, how, left_key, right_key, limit=None)
    dataset_id = new_id()
    work_root = Path(settings.tmp_dir) / f"integration_{dataset_id}"
    final_local = work_root / "data.parquet"
    work_root.mkdir(parents=True, exist_ok=True)
    import duckdb

    try:
        con = duckdb.connect(database=":memory:")
        try:
            con.execute("SET memory_limit='2GB'")
            con.execute(f"COPY ({sql}) TO '{_sql_path(final_local)}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)")
            row_count = int(con.execute(f"SELECT COUNT(*) FROM read_parquet('{_sql_path(final_local)}')").fetchone()[0])
            actual_cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{_sql_path(final_local)}')").fetchall()]
        finally:
            con.close()
        if row_count == 0:
            raise ValueError("The integration returned zero rows. Check the join keys or choose a different join type.")
        if actual_cols[: len(output_cols)] != output_cols:
            raise ValueError("The integrated dataset schema does not match the requested columns.")
        # Profile from a bounded sample, reusing the same inference rules as uploaded files.
        con = duckdb.connect(database=":memory:")
        try:
            sample = con.execute(f"SELECT * FROM read_parquet('{_sql_path(final_local)}') LIMIT 5000").df()
        finally:
            con.close()
        sample.columns = output_cols
        from app.etl.transformers.schema_inference import clean_text_series

        for col in sample.columns:
            if sample[col].dtype == object or str(sample[col].dtype).startswith("string"):
                sample[col] = clean_text_series(sample[col])
        schema = infer_types(sample, output_cols)
        schema, _ = profile_parquet(final_local, schema, output_cols)
        quality = build_quality(
            schema=schema,
            row_count=row_count,
            raw_rows=row_count,
            invalid_records=0,
            duplicate_records=0,
            consistency_issues=["Integrated dataset: missing values can come from unmatched records on the outer side of a join." if how in ("left", "right", "full") else "Integrated dataset: unmatched keys were dropped by the inner join."],
        )
        preview = read_parquet_rows(final_local, limit=30)
        final_key = f"artifacts/{user_id}/{dataset_id}/data.parquet"
        storage.save_file(final_key, final_local)
        duration_ms = int((time.perf_counter() - started) * 1000)
        display_name = (name or f"{left.name} + {right.name} ({how})")[:240]
        ds_profile_names = {p["name"] for p in schema}
        input_warnings: list[str] = []
        if how != "union":
            if right_key and not any(p.get("semantic") not in (None, "text") for p in schema if p["name"] == right_key):
                pass
            missing_from_join = [c for c in (p["name"] for p in (left.schema_json or {}).get("columns", [])) if c not in ds_profile_names]
            if missing_from_join:
                input_warnings.append(f"Columns missing from the result: {', '.join(missing_from_join)}.")
        limitations = [
            f"This dataset was created by integrating '{left.name}' ({left.row_count:,} rows) and '{right.name}' ({right.row_count:,} rows) with {how.upper()}{' JOIN' if how != 'union' else ' ALL'}.",
            "Column types and business meanings are inferred from a sample of up to 5,000 rows. Confirm ambiguous columns in Data Explorer.",
            "The right-side join key column is omitted from the result because it duplicates the left key. Duplicate non-key column names get a '_right' suffix.",
            "Relationships are based on matching key values. Verify that the key means the same thing in both source datasets.",
        ] + input_warnings
        dataset = Dataset(
            id=dataset_id,
            user_id=user_id,
            name=display_name,
            original_filename="",
            format="parquet",
            size_bytes=final_local.stat().st_size,
            sha256="",
            status="ready",
            source="integration",
            source_dataset_ids=[left.id, right.id],
            storage_key="",
            parquet_path=final_key,
            raw_parquet_dir="",
            row_count=row_count,
            column_count=len(schema),
            schema_json={"columns": schema, "raw_columns": {c: c for c in output_cols}, "transform_version": "integration-1.0"},
            quality_json=quality,
            preview_json=preview,
            extraction_meta={
                "derivation": {
                    "left_dataset_id": left.id,
                    "left_dataset_name": left.name,
                    "right_dataset_id": right.id,
                    "right_dataset_name": right.name,
                    "how": how,
                    "left_key": left_key,
                    "right_key": right_key,
                },
                "limitations": limitations,
                "format_label": "Integrated Parquet dataset",
            },
        )
        db.add(dataset)
        db.flush()
        job = ETLJob(
            user_id=user_id,
            dataset_id=dataset_id,
            status="completed",
            stage="completed",
            progress=100,
            rows_extracted=row_count,
            rows_loaded=row_count,
            invalid_records=0,
            duplicate_records=0,
            duration_ms=duration_ms,
            logs_json=[
                {"step": "integrate", "detail": f"Integrated '{left.name}' and '{right.name}' using {how}.", "at": datetime.now(timezone.utc).isoformat()},
                {"step": "load", "detail": f"Wrote {row_count} rows and {len(schema)} columns to analytical Parquet.", "at": datetime.now(timezone.utc).isoformat()},
            ],
            started_at=datetime.now(timezone.utc),
            finished_at=datetime.now(timezone.utc),
        )
        db.add(job)
        integration = Integration(
            user_id=user_id,
            name=display_name,
            left_dataset_id=left.id,
            right_dataset_id=right.id,
            how=how,
            left_key=left_key,
            right_key=right_key,
            result_dataset_id=dataset_id,
            stats_json={"rows": row_count, "columns": len(schema), "duration_ms": duration_ms, "warnings": input_warnings},
        )
        db.add(integration)
        db.commit()
        db.refresh(integration)
        db.refresh(dataset)
        return integration, dataset
    finally:
        shutil.rmtree(work_root, ignore_errors=True)
