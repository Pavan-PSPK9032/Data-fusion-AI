"""Column profiling and data-quality scoring over the loaded Parquet dataset."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np

from app.etl.transformers.schema_inference import SEMANTIC_LABELS


def _ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _f(value: Any) -> float | None:
    if value is None:
        return None
    try:
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        if hasattr(value, "item"):
            value = value.item()
        if isinstance(value, (int, float, np.integer, np.floating)):
            number = float(value)
            if math.isnan(number) or math.isinf(number):
                return None
            return number
    except Exception:
        return None
    return None


def _i(value: Any) -> int:
    try:
        return int(value or 0)
    except Exception:
        return 0


def profile_parquet(parquet_path: str | Path, schema: list[dict[str, Any]], columns: list[str]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Compute exact column statistics with DuckDB and enrich the schema.

    Returns (enriched_schema, profile_summary).
    """
    import duckdb

    path = Path(parquet_path)
    con = duckdb.connect(database=":memory:")
    enriched: list[dict[str, Any]] = []
    try:
        con.execute("SET memory_limit='2GB'")
        glob = f"read_parquet('{path.as_posix().replace(chr(39), chr(39) * 2)}')"
        row_count = int(con.execute(f"SELECT COUNT(*) FROM {glob}").fetchone()[0])
        dtype_map = {d[0]: d[1] for d in con.execute(f"DESCRIBE SELECT * FROM {glob}").fetchall()}
        profile_by_name = {p["name"]: dict(p) for p in schema}

        for col in columns:
            p = profile_by_name.get(col, {"name": col, "dtype": "string", "role": "dimension", "semantic": "text", "ambiguous": False, "confirmed": False})
            c = _ident(col)
            dtype = p.get("dtype", "string")
            count_non_null = _i(con.execute(f"SELECT COUNT({c}) FROM {glob}").fetchone()[0])
            unique_count = _i(con.execute(f"SELECT COUNT(DISTINCT {c}) FROM {glob}").fetchone()[0])
            missing = row_count - count_non_null
            stats: dict[str, Any] = {"count": count_non_null}
            try:
                if dtype in ("integer", "float"):
                    row = con.execute(
                        f"SELECT SUM({c}), AVG({c}), MEDIAN({c}), MIN({c}), MAX({c}), STDDEV_SAMP({c}), VARIANCE({c}), "
                        f"QUANTILE_CONT({c}, 0.25), QUANTILE_CONT({c}, 0.75), QUANTILE_CONT({c}, 0.90), QUANTILE_CONT({c}, 0.95) FROM {glob}"
                    ).fetchone()
                    keys = ["sum", "mean", "median", "min", "max", "std_dev", "variance", "p25", "p75", "p90", "p95"]
                    stats.update({k: _f(v) for k, v in zip(keys, row)})
                    if stats.get("min") is not None and stats.get("max") is not None:
                        is_int = dtype == "integer" or (float(stats["min"]).is_integer() and float(stats["max"]).is_integer())
                        p["dtype"] = "integer" if is_int else "float"
                elif dtype == "datetime":
                    row = con.execute(f"SELECT MIN({c}), MAX({c}) FROM {glob}").fetchone()
                    stats["min"] = row[0].isoformat() if row[0] is not None else None
                    stats["max"] = row[1].isoformat() if row[1] is not None else None
                else:
                    row = con.execute(f"SELECT MIN({c}), MAX({c}) FROM {glob}").fetchone()
                    stats["min"] = str(row[0]) if row[0] is not None else None
                    stats["max"] = str(row[1]) if row[1] is not None else None
                    if p.get("dtype") == "boolean":
                        stats["true_count"] = _i(con.execute(f"SELECT COUNT(*) FROM {glob} WHERE {c} = TRUE").fetchone()[0])
            except Exception:
                pass

            # Mode and frequent values (useful for categories, harmless for measures).
            top_values: list[dict[str, Any]] = []
            try:
                rows = con.execute(f"SELECT {c}, COUNT(*) AS n FROM {glob} WHERE {c} IS NOT NULL GROUP BY 1 ORDER BY n DESC, 1 LIMIT 8").fetchall()
                for value, n in rows:
                    if hasattr(value, "isoformat"):
                        value = value.isoformat()
                    elif hasattr(value, "item"):
                        value = value.item()
                    top_values.append({"value": value, "count": _i(n)})
            except Exception:
                pass
            stats["mode"] = top_values[0]["value"] if top_values else None
            stats["top_values"] = top_values
            stats["unique"] = unique_count
            stats["missing"] = missing
            stats["missing_pct"] = round(missing / row_count * 100, 2) if row_count else 0.0

            p["missing"] = missing
            p["missing_pct"] = stats["missing_pct"]
            p["unique"] = unique_count
            p["unique_pct"] = round(unique_count / row_count * 100, 2) if row_count else 0.0
            p["stats"] = stats
            p["parquet_type"] = dtype_map.get(col, "UNKNOWN")
            p["sample_values"] = [tv["value"] for tv in top_values[:5]]

            # Refine role after seeing real cardinality.
            semantic = p.get("semantic", "text")
            if p.get("role") not in ("identifier", "measure", "date") and dtype == "string":
                if semantic in ("category", "region", "customer", "product") or (unique_count <= max(20, int(row_count * 0.05)) and unique_count > 0):
                    p["role"] = "dimension" if p.get("role") != "geo" else "geo"
                    if semantic == "text" and unique_count <= max(20, int(row_count * 0.05)):
                        p["semantic"] = "category"
                else:
                    p["role"] = "text"
            p["semantic_label"] = SEMANTIC_LABELS.get(p.get("semantic", "text"), p.get("semantic", "Text"))
            enriched.append(p)
    finally:
        con.close()
    return enriched, {"row_count": row_count}


def build_quality(
    schema: list[dict[str, Any]],
    row_count: int,
    raw_rows: int,
    invalid_records: int,
    duplicate_records: int,
    consistency_issues: list[str],
    missing_by_column: dict[str, int] | None = None,
    invalid_by_column: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Build a transparent data-quality summary. All scores are percentages 0-100."""
    col_count = max(1, len(schema))
    total_cells = max(1, row_count * col_count)
    missing_cells = sum(int(p.get("missing", 0)) for p in schema)
    invalid_by_column = invalid_by_column or {}
    invalid_cells = sum(int(v) for v in invalid_by_column.values())

    completeness = max(0.0, 100.0 * (1 - missing_cells / total_cells))
    validity = max(0.0, 100.0 * (1 - min(invalid_cells, total_cells) / total_cells))
    uniqueness = max(0.0, 100.0 * (1 - (duplicate_records / raw_rows if raw_rows else 0)))
    # Consistency: penalties for negative measures, mixed currencies, outlier dates.
    issue_penalty = min(30.0, 4.0 * len(consistency_issues))
    consistency = max(0.0, 100.0 - issue_penalty)

    score = round(completeness * 0.35 + validity * 0.25 + uniqueness * 0.20 + consistency * 0.20, 1)
    grade = "A" if score >= 90 else "B" if score >= 80 else "C" if score >= 65 else "D" if score >= 50 else "F"

    issues: list[dict[str, Any]] = []
    for p in schema:
        if p.get("missing", 0) > 0:
            issues.append({"severity": "high" if p.get("missing_pct", 0) > 30 else "medium", "column": p["name"], "type": "missing_values", "message": f"{p['missing']} missing value(s) ({p.get('missing_pct', 0)}%) in column '{p['name']}'."})
    for col, count in invalid_by_column.items():
        if count:
            issues.append({"severity": "medium", "column": col, "type": "invalid_values", "message": f"{count} value(s) in '{col}' did not match the inferred type and were set to NULL."})
    if duplicate_records:
        issues.append({"severity": "medium", "column": None, "type": "duplicates", "message": f"{duplicate_records} exact duplicate row(s) were removed from the analytical dataset."})
    for issue in consistency_issues:
        issues.append({"severity": "low", "column": None, "type": "consistency", "message": issue})
    for p in schema:
        if p.get("ambiguous"):
            issues.append({"severity": "low", "column": p["name"], "type": "ambiguous_semantic", "message": f"Column '{p['name']}' has an ambiguous business meaning. Confirm its role in Data Explorer before it is used in business metrics."})
    if raw_rows and raw_rows != row_count:
        pass

    return {
        "score": score,
        "grade": grade,
        "dimensions": {
            "completeness": round(completeness, 1),
            "validity": round(validity, 1),
            "uniqueness": round(uniqueness, 1),
            "consistency": round(consistency, 1),
        },
        "weights": {"completeness": 0.35, "validity": 0.25, "uniqueness": 0.20, "consistency": 0.20},
        "rows_extracted": raw_rows,
        "rows_loaded": row_count,
        "columns": len(schema),
        "missing_cells": missing_cells,
        "total_cells": total_cells,
        "missing_pct": round(100 * missing_cells / total_cells, 2),
        "invalid_records": invalid_records,
        "invalid_cells": invalid_cells,
        "duplicate_records": duplicate_records,
        "consistency_issues_count": len(consistency_issues),
        "issues": issues,
        "method": "Score = 35% completeness + 25% validity + 20% uniqueness + 20% consistency. See individual issues for details.",
    }
