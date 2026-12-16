"""Automatic visualization engine. Each chart is selected from the data shape and analytical purpose."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.analytics.common import label_of, numeric_columns, rnd, to_jsonable
from app.analytics.engine import analyze_dataframe
from app.analytics.common import load_frame, schema_columns


def _fmt_short(value: float) -> str:
    try:
        value = float(value)
    except Exception:
        return ""
    for divisor, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if abs(value) >= divisor:
            return f"{value / divisor:.1f}{suffix}"
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _breakdown_chart(breakdown: dict[str, Any], chart_id: str, semantic: str) -> dict[str, Any]:
    rows = breakdown["rows"]
    metric_key = breakdown["metric_key"]
    metric_label = breakdown["metric_label"]
    label = breakdown["label"]
    # Keep "Other" only when it is not the largest slice; charts are clearer with top groups.
    data = [{"name": r["name"], "value": r["metric_value"], "records": r["count"], "share_pct": r["share_pct"]} for r in rows]
    chart_type = "hbar" if len(data) > 7 or breakdown["total_groups"] > 8 or semantic in ("product", "customer") else "bar"
    if metric_key == "count":
        title = f"Records by {label}"
    elif semantic == "product":
        title = f"Top products by {metric_label.lower()}"
    elif semantic == "customer":
        title = f"Top customers by {metric_label.lower()}"
    elif semantic == "region":
        title = f"{metric_label} by region"
    else:
        title = f"{metric_label} by {label.lower()}"
    return {
        "id": chart_id,
        "type": chart_type,
        "title": title,
        "subtitle": f"Top {min(len(rows), 10)} of {breakdown['total_groups']} groups in '{breakdown['column']}'.",
        "x_key": "name",
        "y_key": "value",
        "series": [{"key": "value", "label": metric_label}],
        "data": data,
        "format": "currency" if metric_key in ("revenue", "expenses") else "number",
        "currency": None,
        "x_label": label,
        "y_label": metric_label,
        "category_column": breakdown["column"],
        "semantic": semantic,
    }


def _histogram(df: pd.DataFrame, profile: dict[str, Any]) -> dict[str, Any] | None:
    values = pd.to_numeric(df[profile["name"]], errors="coerce").dropna()
    if len(values) < 3 or values.nunique() < 2:
        return None
    sample = values if len(values) <= 200_000 else values.sample(200_000, random_state=42)
    bins = int(min(20, max(6, np.sqrt(len(sample)))))
    counts, edges = np.histogram(sample.to_numpy(dtype=float), bins=bins)
    data = []
    for i, count in enumerate(counts):
        lower, upper = float(edges[i]), float(edges[i + 1])
        data.append({"bin": f"{_fmt_short(lower)} – {_fmt_short(upper)}", "lower": rnd(lower), "upper": rnd(upper), "count": int(count)})
    return {
        "id": "distribution",
        "type": "histogram",
        "title": f"Distribution of {label_of(profile).lower()}",
        "subtitle": f"Frequency of '{profile['name']}' values in {bins} equal-width bins.",
        "x_key": "bin",
        "y_key": "count",
        "series": [{"key": "count", "label": "Records"}],
        "data": data,
        "format": "number",
        "currency": None,
        "x_label": label_of(profile),
        "y_label": "Records",
        "source_column": profile["name"],
    }


def _box_stats(values: pd.Series) -> dict[str, Any] | None:
    arr = pd.to_numeric(values, errors="coerce").dropna().to_numpy(dtype=float)
    if len(arr) < 3:
        return None
    q1, median, q3 = np.percentile(arr, [25, 50, 75])
    iqr = q3 - q1
    lower_fence, upper_fence = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    inliers = arr[(arr >= lower_fence) & (arr <= upper_fence)]
    whisker_low = float(inliers.min()) if len(inliers) else float(q1)
    whisker_high = float(inliers.max()) if len(inliers) else float(q3)
    return {
        "min": rnd(whisker_low),
        "q1": rnd(q1),
        "median": rnd(median),
        "q3": rnd(q3),
        "max": rnd(whisker_high),
        "outliers": int(((arr < lower_fence) | (arr > upper_fence)).sum()),
    }


def _box_chart(df: pd.DataFrame, profile: dict[str, Any], business: dict[str, Any]) -> dict[str, Any] | None:
    overall = _box_stats(df[profile["name"]])
    if overall is None:
        return None
    data = [{"name": "All records", **overall}]
    dim_col = None
    for key in ("categories", "products", "regions"):
        breakdown = business.get(key)
        if breakdown and breakdown.get("column") in df.columns:
            dim_col = breakdown["column"]
            break
    if dim_col:
        working = pd.DataFrame({"group": df[dim_col].astype("string"), "value": pd.to_numeric(df[profile["name"]], errors="coerce")}).dropna()
        working = working[working["group"].str.strip() != ""]
        top_groups = working["group"].value_counts().head(6).index.tolist()
        grouped_rows = []
        for group in top_groups:
            stats = _box_stats(working.loc[working["group"] == group, "value"])
            if stats is not None:
                grouped_rows.append({"name": str(group), **stats})
        if len(grouped_rows) >= 2:
            data = grouped_rows
            title_suffix = f" by {label_of(next((p for p in business.get('_schema', []) if p['name'] == dim_col), {'name': dim_col, 'semantic_label': dim_col}))}"
        else:
            title_suffix = ""
    else:
        title_suffix = ""
    return {
        "id": "box_plot",
        "type": "box",
        "title": f"Spread of {label_of(profile).lower()}{title_suffix}",
        "subtitle": "Box shows the interquartile range and median; whiskers reach 1.5 × IQR. Dots are outliers.",
        "x_key": "name",
        "y_key": "median",
        "series": [{"key": "median", "label": profile.get("semantic_label", "Value")}],
        "data": data,
        "format": "currency" if profile.get("semantic") in ("revenue", "cost", "profit", "price") else "number",
        "currency": profile.get("currency"),
        "x_label": dim_col or "Dataset",
        "y_label": label_of(profile),
        "source_column": profile["name"],
    }


def _scatter_chart(df: pd.DataFrame, schema: list[dict[str, Any]], business: dict[str, Any]) -> dict[str, Any] | None:
    numeric = [p for p in numeric_columns(schema, df) if p.get("semantic") not in ("identifier", "date_part", "percent")]
    if len(numeric) < 2:
        return None
    # Prefer a revenue/quantity, revenue/expenses or price/quantity pair, otherwise the first two measures.
    pairs = []
    for i in range(len(numeric)):
        for j in range(i + 1, len(numeric)):
            a, b = numeric[i], numeric[j]
            sems = {a.get("semantic"), b.get("semantic")}
            score = 0
            if "revenue" in sems:
                score += 2
            if "quantity" in sems:
                score += 1
            if "expenses" in sems or "cost" in sems:
                score += 1
            pairs.append((score, a, b))
    pairs.sort(key=lambda item: item[0], reverse=True)
    _, a, b = pairs[0]
    working = pd.DataFrame({"x": pd.to_numeric(df[a["name"]], errors="coerce"), "y": pd.to_numeric(df[b["name"]], errors="coerce")}).dropna()
    if len(working) < 5:
        return None
    if len(working) > 500:
        working = working.sample(500, random_state=42)
    data = [{"x": rnd(row.x), "y": rnd(row.y)} for row in working.itertuples(index=False)]
    return {
        "id": "scatter",
        "type": "scatter",
        "title": f"{label_of(b)} vs {label_of(a)}",
        "subtitle": f"Each point is one record ({len(data)} of {len(working)} points shown).",
        "x_key": "x",
        "y_key": "y",
        "series": [{"key": "y", "label": label_of(b)}],
        "data": data,
        "format": "number",
        "currency": None,
        "x_label": f"{label_of(a)} ({a['name']})",
        "y_label": f"{label_of(b)} ({b['name']})",
        "x_profile": {"column": a["name"], "format": "currency" if a.get("semantic") in ("revenue", "cost", "price", "profit") else "number", "currency": a.get("currency")},
        "y_profile": {"column": b["name"], "format": "currency" if b.get("semantic") in ("revenue", "cost", "price", "profit") else "number", "currency": b.get("currency")},
    }


def _pivot_chart(df: pd.DataFrame, schema: list[dict[str, Any]], business: dict[str, Any]) -> dict[str, Any] | None:
    date_col = business.get("date_column")
    if not date_col:
        return None
    dim_col = None
    for key in ("categories", "regions", "products"):
        b = business.get(key)
        if b and b.get("column") in df.columns and len(b.get("rows", [])) >= 2:
            dim_col = b["column"]
            break
    if not dim_col:
        return None
    primary = business["primary_metric"]
    working = pd.DataFrame({"date": pd.to_datetime(df[date_col], errors="coerce"), "dim": df[dim_col].astype("string")})
    working["value"] = pd.to_numeric(df[primary["column"]], errors="coerce") if primary.get("column") else 1.0
    working = working.dropna(subset=["date", "value", "dim"])
    if working.empty:
        return None
    working["period"] = working["date"].dt.strftime("%Y-%m")
    top_dims = working.groupby("dim")["value"].sum().sort_values(ascending=False).head(6).index.tolist()
    working = working[working["dim"].isin(top_dims)]
    pivot = working.pivot_table(index="period", columns="dim", values="value", aggfunc="sum", fill_value=0).sort_index().tail(12)
    if pivot.empty:
        return None
    pivot = pivot.reindex(columns=[d for d in top_dims if d in pivot.columns])
    data = []
    for period, row in pivot.iterrows():
        entry: dict[str, Any] = {"period": str(period)}
        for dim in pivot.columns:
            entry[str(dim)] = rnd(row[dim])
        data.append(entry)
    dim_profile = next((p for p in schema if p["name"] == dim_col), {"semantic_label": dim_col})
    return {
        "id": "pivot",
        "type": "pivot",
        "title": f"{primary['label']} by month and {label_of(dim_profile).lower()}",
        "subtitle": f"Last {len(data)} month(s); {len(pivot.columns)} largest groups in '{dim_col}'. Values are sums of '{primary['column'] or 'records'}'.",
        "x_key": "period",
        "y_key": pivot.columns[0] if len(pivot.columns) else "value",
        "series": [{"key": str(c), "label": str(c)} for c in pivot.columns],
        "columns": [{"key": "period", "label": "Month"}] + [{"key": str(c), "label": str(c)} for c in pivot.columns],
        "data": data,
        "format": "currency" if primary["key"] in ("revenue", "expenses") else "number",
        "currency": primary.get("currency"),
        "x_label": "Month",
        "y_label": primary["label"],
    }


def build_charts(df: pd.DataFrame, schema: list[dict[str, Any]], analysis: dict[str, Any]) -> dict[str, Any]:
    """Return KPI cards and chart specifications generated from the analysis bundle."""
    business = analysis["business"]
    primary = business["primary_metric"]
    charts: list[dict[str, Any]] = []

    # 1) Time series (line or area) -- only when at least two periods exist.
    if len(business.get("time_series", [])) >= 2:
        if business.get("revenue") and business.get("expenses"):
            series = [
                {"key": "revenue", "label": "Revenue"},
                {"key": "expenses", "label": "Expenses"},
                {"key": "profit", "label": "Profit"},
            ]
            charts.append(
                {
                    "id": "trend_revenue_expenses",
                    "type": "line",
                    "title": "Revenue, expenses and profit over time",
                    "subtitle": f"Monthly totals based on '{business['date_column']}'. Profit is revenue minus expenses when currencies match.",
                    "x_key": "period",
                    "y_key": "revenue",
                    "series": series,
                    "data": business["time_series"],
                    "format": "currency",
                    "currency": business["revenue"].get("currency"),
                    "x_label": "Month",
                    "y_label": "Amount",
                    "time_series": True,
                }
            )
        else:
            fmt = "currency" if primary["key"] in ("revenue", "expenses", "profit") else "number"
            charts.append(
                {
                    "id": "trend_primary",
                    "type": "line",
                    "title": f"{primary['label']} over time",
                    "subtitle": f"Monthly totals based on '{business['date_column']}'.",
                    "x_key": "period",
                    "y_key": "value",
                    "series": [{"key": "value", "label": primary["label"]}],
                    "data": business["time_series"],
                    "format": fmt,
                    "currency": primary.get("currency"),
                    "x_label": "Month",
                    "y_label": primary["label"],
                    "time_series": True,
                }
            )
        # Area chart: cumulative value helps show the run rate.
        cumulative = []
        running = 0.0
        for point in business["time_series"]:
            running += float(point.get("value") or 0)
            cumulative.append({"period": point["period"], "cumulative": rnd(running)})
        charts.append(
            {
                "id": "cumulative_primary",
                "type": "area",
                "title": f"Cumulative {primary['label'].lower()}",
                "subtitle": "Running total of the monthly values across the available period.",
                "x_key": "period",
                "y_key": "cumulative",
                "series": [{"key": "cumulative", "label": f"Cumulative {primary['label'].lower()}"}],
                "data": cumulative,
                "format": "currency" if primary["key"] in ("revenue", "expenses", "profit") else "number",
                "currency": primary.get("currency"),
                "x_label": "Month",
                "y_label": f"Cumulative {primary['label'].lower()}",
                "time_series": True,
            }
        )

    # 2) Dimension breakdown bar / horizontal bar charts.
    for semantic, chart_id in (("categories", "breakdown_category"), ("products", "breakdown_product"), ("regions", "breakdown_region"), ("customers", "breakdown_customer")):
        breakdown = business.get(semantic)
        if breakdown and breakdown.get("rows"):
            chart = _breakdown_chart(breakdown, chart_id, semantic.rstrip("s") if semantic != "categories" else "category")
            charts.append(chart)

    # 3) Share donut for category (or the first available non-count breakdown with positive values).
    d = business.get("categories") or business.get("regions") or business.get("products")
    if d and d.get("metric_key") in ("revenue", "expenses", "quantity"):
        rows = [r for r in d["rows"] if not r.get("is_other") and (r.get("metric_value") or 0) > 0][:7]
        if len(rows) >= 2:
            charts.append(
                {
                    "id": "share_donut",
                    "type": "donut",
                    "title": f"{d['metric_label']} share by {d['label'].lower()}",
                    "subtitle": f"Share of total {d['metric_label'].lower()} for the largest groups in '{d['column']}'.",
                    "x_key": "name",
                    "y_key": "value",
                    "series": [{"key": "value", "label": d["metric_label"]}],
                    "data": [{"name": r["name"], "value": r["metric_value"], "share_pct": r["share_pct"]} for r in rows],
                    "format": "currency" if d["metric_key"] in ("revenue", "expenses") else "number",
                    "currency": None,
                    "x_label": d["label"],
                    "y_label": d["metric_label"],
                    "category_column": d["column"],
                    "semantic": "donut",
                }
            )

    # 4) Expense distribution (when expenses exist and a dimension differs from the revenue donut).
    exp = business.get("expense_distribution")
    if exp and exp.get("rows"):
        charts.append(
            {
                "id": "expense_distribution",
                "type": "bar",
                "title": f"Expense distribution by {exp['label'].lower()}",
                "subtitle": f"Sum of '{business['expenses']['column']}' for each group.",
                "x_key": "name",
                "y_key": "value",
                "series": [{"key": "value", "label": "Expenses"}],
                "data": [{"name": r["name"], "value": r["metric_value"], "share_pct": r["share_pct"]} for r in exp["rows"] if (r.get("metric_value") or 0) >= 0],
                "format": "currency",
                "currency": business["expenses"].get("currency"),
                "x_label": exp["label"],
                "y_label": "Expenses",
                "category_column": exp["column"],
                "semantic": "expenses",
                "hide_zero": True,
            }
        )

    # 5) Seasonality bar (calendar months).
    monthly = [m for m in business.get("monthly_comparison", []) if m.get("value") is not None]
    if len(monthly) >= 2:
        charts.append(
            {
                "id": "seasonality",
                "type": "bar",
                "title": f"{primary['label']} by calendar month",
                "subtitle": "All years combined for each calendar month.",
                "x_key": "month",
                "y_key": "value",
                "series": [{"key": "value", "label": primary["label"]}],
                "data": [{"name": m["month"], "value": m["value"]} for m in monthly],
                "format": "currency" if primary["key"] in ("revenue", "expenses", "profit") else "number",
                "currency": primary.get("currency"),
                "x_label": "Calendar month",
                "y_label": primary["label"],
            }
        )

    # 6) Yearly comparison.
    yearly = [y for y in business.get("yearly_comparison", []) if y.get("value") is not None]
    if len(yearly) >= 2:
        charts.append(
            {
                "id": "yearly_comparison",
                "type": "bar",
                "title": f"{primary['label']} by year",
                "subtitle": "Year-over-year totals.",
                "x_key": "year",
                "y_key": "value",
                "series": [{"key": "value", "label": primary["label"]}],
                "data": [{"name": str(y["year"]), "value": y["value"]} for y in yearly],
                "format": "currency" if primary["key"] in ("revenue", "expenses", "profit") else "number",
                "currency": primary.get("currency"),
                "x_label": "Year",
                "y_label": primary["label"],
            }
        )

    # 7) Distribution & box plot for the primary numeric measure.
    primary_profile = None
    if primary.get("column"):
        primary_profile = next((p for p in schema if p["name"] == primary["column"]), None)
    if primary_profile is None:
        nums = numeric_columns(schema, df)
        primary_profile = nums[0] if nums else None
    if primary_profile is not None:
        hist = _histogram(df, primary_profile)
        if hist:
            charts.append(hist)
        box = _box_chart(df, primary_profile, {**business, "_schema": schema})
        if box:
            charts.append(box)

    # 8) Scatter of two numeric measures.
    scatter = _scatter_chart(df, schema, business)
    if scatter:
        charts.append(scatter)

    # 9) Correlation heatmap.
    corr = analysis.get("correlations")
    if corr:
        charts.append(
            {
                "id": "correlation_heatmap",
                "type": "heatmap",
                "title": "Correlation heatmap",
                "subtitle": "Pearson correlation between numeric measures. Values near +1 or -1 show a strong linear relation; correlation is not causation.",
                "data": {"columns": corr["columns"], "labels": corr["labels"], "matrix": corr["matrix"]},
                "format": "decimal",
                "currency": None,
            }
        )

    # 10) Pivot table.
    pivot = _pivot_chart(df, schema, business)
    if pivot:
        charts.append(pivot)

    # Customer segmentation table.
    seg = business.get("customer_segmentation")
    if seg and seg.get("rows"):
        charts.append(
            {
                "id": "customer_segments",
                "type": "table",
                "title": "Customer value segments",
                "subtitle": seg.get("method", ""),
                "columns": [
                    {"key": "segment", "label": "Segment"},
                    {"key": "customers", "label": "Customers"},
                    {"key": "revenue", "label": "Revenue", "format": "currency"},
                    {"key": "avg_revenue", "label": "Avg. revenue", "format": "currency"},
                    {"key": "share_pct", "label": "Share", "format": "percent"},
                ],
                "data": seg["rows"],
            }
        )

    # Filters for the UI (category values for client-side filtering).
    filters: dict[str, Any] = {"date_range": business.get("date_range"), "dimensions": {}}
    for key, b in (("category", business.get("categories")), ("product", business.get("products")), ("region", business.get("regions")), ("customer", business.get("customers"))):
        if b:
            filters["dimensions"][b["column"]] = [r["name"] for r in b["rows"] if not r.get("is_other")][:30]

    return to_jsonable({"kpis": business.get("kpis", []), "charts": charts, "filters": filters})


def build_visualizations(dataset) -> dict[str, Any]:
    """Load the dataset, analyze it and return KPIs, charts and analysis in one bundle."""
    df, load_meta = load_frame(dataset)
    schema = load_meta["columns"] or schema_columns(dataset)
    analysis = analyze_dataframe(df, schema, total_rows=int(load_meta["total_rows"]), meta={"dataset_id": dataset.id, "dataset_name": dataset.name, "sampled": load_meta["sampled"], "rows_analysed": load_meta["rows_analysed"], "sample_limit": load_meta["sample_limit"]})
    if load_meta["sampled"]:
        analysis["business"]["notes"].append(f"The dataset has {load_meta['total_rows']} rows. Analysis used the first {load_meta['rows_analysed']} rows (MAX_ANALYSIS_ROWS); totals for wide datasets may be approximate.")
    visual = build_charts(df, schema, analysis)
    return {"analysis": analysis, "kpis": visual["kpis"], "charts": visual["charts"], "filters": visual["filters"], "meta": analysis["meta"]}
