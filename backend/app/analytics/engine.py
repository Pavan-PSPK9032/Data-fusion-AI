"""One-call automatic analysis bundle used by the API, reports and the visualization engine."""
from __future__ import annotations

from typing import Any

import pandas as pd

from app.analytics.anomaly_detection.detector import correlation_matrix, outlier_summary
from app.analytics.business_metrics.metrics import compute_business_metrics
from app.analytics.common import load_frame, schema_columns, to_jsonable
from app.analytics.statistics.descriptive import describe_columns


def analyze_dataframe(df: pd.DataFrame, schema: list[dict[str, Any]], total_rows: int | None = None, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    descriptive = describe_columns(schema, total_rows if total_rows is not None else len(df))
    business = compute_business_metrics(df, schema, total_rows=total_rows)
    outliers = outlier_summary(df, schema)
    correlations = correlation_matrix(df, schema)
    return to_jsonable(
        {
            "meta": {**(meta or {}), "row_count": total_rows if total_rows is not None else len(df), "column_count": len(schema)},
            "descriptive": descriptive,
            "business": business,
            "outliers": outliers,
            "correlations": correlations,
        }
    )


def run_analysis(dataset) -> dict[str, Any]:
    """Load the dataset and run the full automatic analysis bundle."""
    df, load_meta = load_frame(dataset)
    schema = load_meta["columns"] or schema_columns(dataset)
    analysis = analyze_dataframe(df, schema, total_rows=int(load_meta["total_rows"]), meta={"dataset_id": dataset.id, "dataset_name": dataset.name, "sampled": load_meta["sampled"], "rows_analysed": load_meta["rows_analysed"], "sample_limit": load_meta["sample_limit"]})
    if load_meta["sampled"]:
        analysis["business"]["notes"].append(f"The dataset has {load_meta['total_rows']} rows. Analysis used the first {load_meta['rows_analysed']} rows (MAX_ANALYSIS_ROWS); totals for wide datasets may be approximate.")
    return analysis
