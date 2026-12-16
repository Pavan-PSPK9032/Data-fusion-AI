"""Shared analytics helpers: loading cleaned Parquet, safe JSON conversion and schema lookup."""
from __future__ import annotations

import math
from datetime import date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.core.config import settings
from app.storage import storage


def schema_columns(dataset) -> list[dict[str, Any]]:
    return list((dataset.schema_json or {}).get("columns", []))


def resolve_parquet(dataset) -> Path:
    if not dataset.parquet_path:
        raise FileNotFoundError("The dataset has no analytical Parquet file. Reprocess the dataset first.")
    return storage.local_copy_path(dataset.parquet_path)


def load_frame(dataset, limit: int | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Load the cleaned dataset (up to MAX_ANALYSIS_ROWS) into pandas for automatic analysis."""
    import duckdb

    path = resolve_parquet(dataset)
    cap = limit or settings.max_analysis_rows
    con = duckdb.connect(database=":memory:")
    try:
        con.execute("SET memory_limit='2GB'")
        glob = f"read_parquet('{path.as_posix().replace(chr(39), chr(39) * 2)}')"
        total_rows = int(con.execute(f"SELECT COUNT(*) FROM {glob}").fetchone()[0])
        df = con.execute(f"SELECT * FROM {glob} LIMIT {int(cap)}").df()
    finally:
        con.close()
    meta = {
        "total_rows": total_rows,
        "rows_analysed": int(len(df)),
        "sampled": total_rows > len(df),
        "sample_limit": cap,
        "columns": schema_columns(dataset),
    }
    return df, meta


def to_jsonable(value: Any) -> Any:
    """Recursively convert numpy/pandas values and NaN to strict JSON-safe values."""
    if value is None:
        return None
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        number = float(value)
        return None if (math.isnan(number) or math.isinf(number)) else number
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_jsonable(v) for v in value]
    if value is pd.NA or value is pd.NaT:
        return None
    try:
        if pd.isna(value) is True:
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "item"):
        try:
            return to_jsonable(value.item())
        except Exception:
            pass
    return str(value)


def rnd(value: Any, digits: int = 2) -> float | None:
    number = to_jsonable(value)
    if number is None or not isinstance(number, (int, float)):
        return None
    return round(float(number), digits)


def label_of(profile: dict[str, Any]) -> str:
    return str(profile.get("semantic_label") or profile.get("name", "Value"))


def find_columns(
    schema: list[dict[str, Any]],
    semantics: set[str] | tuple[str, ...],
    *,
    roles: tuple[str, ...] | None = None,
    dtypes: tuple[str, ...] | None = None,
    only_unambiguous: bool = True,
) -> list[dict[str, Any]]:
    """Find columns by semantic meaning. By default excludes columns awaiting confirmation."""
    found = []
    for p in schema:
        if p.get("semantic") not in semantics:
            continue
        if only_unambiguous and p.get("ambiguous") and not p.get("confirmed"):
            continue
        if roles and p.get("role") not in roles:
            continue
        if dtypes and p.get("dtype") not in dtypes:
            continue
        found.append(p)
    return found


def pick_best(candidates: list[dict[str, Any]], name_hints: tuple[str, ...] = ()) -> dict[str, Any] | None:
    if not candidates:
        return None

    def score(p: dict[str, Any]) -> tuple[int, float]:
        bonus = sum(1 for hint in name_hints if hint in p.get("name", ""))
        return bonus, float(p.get("semantic_confidence", 0.5))

    return max(candidates, key=score)


def numeric_columns(schema: list[dict[str, Any]], df: pd.DataFrame | None = None) -> list[dict[str, Any]]:
    cols = [p for p in schema if p.get("dtype") in ("integer", "float") and p.get("role") != "identifier" and not p.get("semantic") == "date_part"]
    if df is not None:
        cols = [p for p in cols if p["name"] in df.columns]
    return cols


def get_series(df: pd.DataFrame, column: str, numeric: bool = False) -> pd.Series:
    series = df[column]
    if numeric:
        return pd.to_numeric(series, errors="coerce")
    return series


def pct_change(current: float, previous: float) -> float | None:
    if previous is None or current is None:
        return None
    if abs(previous) < 1e-12:
        return None
    return round((current - previous) / abs(previous) * 100, 2)


def human_period(period: Any) -> str:
    try:
        ts = pd.Timestamp(period)
        return ts.strftime("%Y-%m")
    except Exception:
        return str(period)
