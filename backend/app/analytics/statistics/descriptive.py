"""Descriptive statistics generated from the DuckDB column profiles."""
from __future__ import annotations

from typing import Any

from app.analytics.common import label_of, numeric_columns, rnd, to_jsonable


def describe_columns(schema: list[dict[str, Any]], row_count: int) -> dict[str, Any]:
    numeric: list[dict[str, Any]] = []
    categorical: list[dict[str, Any]] = []
    for p in numeric_columns(schema):
        stats = p.get("stats", {}) or {}
        numeric.append(
            {
                "column": p["name"],
                "label": label_of(p),
                "semantic": p.get("semantic"),
                "currency": p.get("currency"),
                "dtype": p.get("dtype"),
                "count": int(stats.get("count") or 0),
                "missing": int(p.get("missing") or 0),
                "missing_pct": p.get("missing_pct", 0),
                "sum": rnd(stats.get("sum")),
                "mean": rnd(stats.get("mean")),
                "median": rnd(stats.get("median")),
                "mode": to_jsonable(stats.get("mode")),
                "min": rnd(stats.get("min")),
                "max": rnd(stats.get("max")),
                "std_dev": rnd(stats.get("std_dev")),
                "variance": rnd(stats.get("variance")),
                "p25": rnd(stats.get("p25")),
                "p50": rnd(stats.get("median")),
                "p75": rnd(stats.get("p75")),
                "p90": rnd(stats.get("p90")),
                "p95": rnd(stats.get("p95")),
                "unique": int(p.get("unique") or 0),
            }
        )
    for p in schema:
        if p.get("dtype") in ("string", "boolean") and p.get("role") != "identifier":
            stats = p.get("stats", {}) or {}
            categorical.append(
                {
                    "column": p["name"],
                    "label": label_of(p),
                    "semantic": p.get("semantic"),
                    "dtype": p.get("dtype"),
                    "count": int(stats.get("count") or 0),
                    "missing": int(p.get("missing") or 0),
                    "missing_pct": p.get("missing_pct", 0),
                    "unique": int(p.get("unique") or 0),
                    "mode": to_jsonable(stats.get("mode")),
                    "top_values": to_jsonable(stats.get("top_values", [])[:5]),
                }
            )
    return {
        "row_count": row_count,
        "column_count": len(schema),
        "numeric": numeric,
        "categorical": categorical,
    }
