"""Outlier, correlation and time-series anomaly detection."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.analytics.common import label_of, numeric_columns, rnd


def outlier_summary(df: pd.DataFrame, schema: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """IQR-based outlier count per numeric measure."""
    results: list[dict[str, Any]] = []
    for p in numeric_columns(schema, df):
        series = pd.to_numeric(df[p["name"]], errors="coerce").dropna()
        if len(series) < 4:
            continue
        q1, q3 = series.quantile(0.25), series.quantile(0.75)
        iqr = q3 - q1
        if iqr == 0:
            continue
        lower, upper = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        mask = (series < lower) | (series > upper)
        count = int(mask.sum())
        if count == 0:
            continue
        results.append(
            {
                "column": p["name"],
                "label": label_of(p),
                "semantic": p.get("semantic"),
                "outlier_count": count,
                "outlier_pct": round(count / len(series) * 100, 2),
                "lower_bound": rnd(lower),
                "upper_bound": rnd(upper),
                "min_outlier": rnd(series[mask].min()),
                "max_outlier": rnd(series[mask].max()),
                "examples": [rnd(v) for v in series[mask].head(5).tolist()],
            }
        )
    return sorted(results, key=lambda x: x["outlier_pct"], reverse=True)


def correlation_matrix(df: pd.DataFrame, schema: list[dict[str, Any]], max_columns: int = 10) -> dict[str, Any] | None:
    cols = [p for p in numeric_columns(schema, df) if p.get("semantic") not in ("identifier", "date_part")]
    if len(cols) < 2:
        return None
    selected = cols[:max_columns]
    names = [p["name"] for p in selected]
    corr = df[names].apply(pd.to_numeric, errors="coerce").corr(method="pearson")
    matrix: list[list[float | None]] = []
    pairs: list[dict[str, Any]] = []
    for i, a in enumerate(names):
        row = []
        for j, b in enumerate(names):
            value = corr.iloc[i, j]
            row.append(rnd(value, 3))
            if j > i and not np.isnan(value) and abs(value) >= 0.5:
                pairs.append({"a": a, "b": b, "label_a": label_of(selected[i]), "label_b": label_of(selected[j]), "correlation": rnd(value, 3)})
        matrix.append(row)
    return {
        "columns": names,
        "labels": [label_of(p) for p in selected],
        "matrix": matrix,
        "strong_pairs": sorted(pairs, key=lambda x: abs(x["correlation"] or 0), reverse=True),
        "method": "Pearson correlation on pairwise-complete observations",
    }


def detect_anomalies(series_points: list[dict[str, Any]], value_key: str = "value", z_threshold: float = 2.5) -> list[dict[str, Any]]:
    """Flag periods whose value is more than z_threshold standard deviations from the mean."""
    values = [p.get(value_key) for p in series_points if isinstance(p.get(value_key), (int, float))]
    if len(values) < 4:
        return []
    arr = np.array(values, dtype=float)
    mean, std = float(arr.mean()), float(arr.std(ddof=1)) if len(arr) > 1 else 0.0
    if std == 0 or np.isnan(std):
        return []
    anomalies: list[dict[str, Any]] = []
    for point in series_points:
        value = point.get(value_key)
        if not isinstance(value, (int, float)):
            continue
        z = (value - mean) / std
        if abs(z) >= z_threshold:
            anomalies.append(
                {
                    "period": point.get("period"),
                    "value": rnd(value),
                    "z_score": rnd(z, 2),
                    "direction": "spike" if z > 0 else "drop",
                    "expected_range": [rnd(mean - z_threshold * std), rnd(mean + z_threshold * std)],
                }
            )
    return anomalies
