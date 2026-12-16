"""Business metric computation. A metric is produced only when its inputs are reliably identified."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.analytics.anomaly_detection.detector import detect_anomalies
from app.analytics.common import find_columns, label_of, pct_change, pick_best, rnd, to_jsonable

MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _num(df: pd.DataFrame, col: str) -> pd.Series:
    return pd.to_numeric(df[col], errors="coerce")


def _sum(df: pd.DataFrame, col: str | None) -> float:
    if not col or col not in df.columns:
        return 0.0
    series = _num(df, col).dropna()
    return float(series.sum()) if len(series) else 0.0


def _monthly_series(dates: pd.Series, values: pd.Series | None) -> pd.DataFrame:
    frame = pd.DataFrame({"date": pd.to_datetime(dates, errors="coerce")})
    if values is not None:
        frame["value"] = pd.to_numeric(values, errors="coerce")
        frame = frame.dropna(subset=["date", "value"])
    else:
        frame = frame.dropna(subset=["date"])
        frame["value"] = 1.0
    if frame.empty:
        return pd.DataFrame(columns=["period", "value", "count"])
    frame["period"] = frame["date"].dt.to_period("M").dt.to_timestamp()
    grouped = frame.groupby("period").agg(value=("value", "sum"), count=("value", "size")).reset_index().sort_values("period")
    return grouped


def _series_points(monthly: pd.DataFrame, key: str = "value", digits: int = 2) -> list[dict[str, Any]]:
    return [{"period": pd.Timestamp(row.period).strftime("%Y-%m"), "value": rnd(getattr(row, key), digits), "count": int(row.count)} for row in monthly.itertuples(index=False)]


def _category_breakdown(
    df: pd.DataFrame,
    profile: dict[str, Any],
    value_cols: dict[str, str | None],
    limit: int = 10,
) -> dict[str, Any] | None:
    col = profile["name"]
    if col not in df.columns:
        return None
    working = pd.DataFrame({"name": df[col]})
    working = working[working["name"].notna()].copy()
    if working.empty:
        return None
    working["name"] = working["name"].astype(str).str.strip()
    working = working[working["name"] != ""]
    if working.empty:
        return None
    index = working.index
    for key in ("revenue", "expenses", "quantity"):
        value_col = value_cols.get(key)
        working[key] = pd.to_numeric(df.loc[index, value_col], errors="coerce").fillna(0.0).to_numpy() if value_col else 0.0
    grouped = working.groupby("name", dropna=False).agg(
        count=("name", "size"),
        revenue=("revenue", "sum"),
        expenses=("expenses", "sum"),
        quantity=("quantity", "sum"),
    ).reset_index()
    total_groups = len(grouped)
    metric_key = "revenue" if value_cols.get("revenue") else ("expenses" if value_cols.get("expenses") else ("quantity" if value_cols.get("quantity") else "count"))
    metric_total = float(grouped[metric_key].sum()) if metric_key != "count" else float(grouped["count"].sum())
    grouped = grouped.sort_values(by=[metric_key, "name"], ascending=[False, True])
    top = grouped.head(limit).copy()
    rest = grouped.iloc[limit:]
    rows: list[dict[str, Any]] = []
    for row in top.itertuples(index=False):
        metric_value = float(getattr(row, metric_key))
        rows.append(
            {
                "name": row.name,
                "count": int(row.count),
                "revenue": rnd(row.revenue),
                "expenses": rnd(row.expenses),
                "quantity": rnd(row.quantity),
                "metric_value": rnd(metric_value),
                "share_pct": round(metric_value / metric_total * 100, 2) if metric_total else None,
            }
        )
    if len(rest) > 0:
        other_count = int(rest["count"].sum())
        other_metric = float(rest[metric_key].sum())
        rows.append(
            {
                "name": f"Other ({len(rest)} groups)",
                "count": other_count,
                "revenue": rnd(rest["revenue"].sum()),
                "expenses": rnd(rest["expenses"].sum()),
                "quantity": rnd(rest["quantity"].sum()),
                "metric_value": rnd(other_metric),
                "share_pct": round(other_metric / metric_total * 100, 2) if metric_total else None,
                "is_other": True,
            }
        )
    return {
        "column": col,
        "label": label_of(profile),
        "semantic": profile.get("semantic"),
        "role": profile.get("role"),
        "metric_key": metric_key,
        "metric_label": {"revenue": "Revenue", "expenses": "Expenses", "quantity": "Quantity", "count": "Records"}[metric_key],
        "metric_total": rnd(metric_total),
        "total_groups": total_groups,
        "rows": rows,
    }


def compute_business_metrics(df: pd.DataFrame, schema: list[dict[str, Any]], total_rows: int | None = None) -> dict[str, Any]:
    """Compute KPIs, time series, breakdowns and growth supported by the available fields."""
    row_count = total_rows if total_rows is not None else len(df)
    notes: list[str] = []
    available: list[str] = []

    rev_p = pick_best(find_columns(schema, {"revenue"}, roles=("measure",), dtypes=("integer", "float")), ("revenue", "sales", "total"))
    cost_p = pick_best(find_columns(schema, {"cost"}, roles=("measure",), dtypes=("integer", "float")), ("expense", "cost", "total"))
    profit_p = pick_best([p for p in find_columns(schema, {"profit"}, roles=("measure",), dtypes=("integer", "float")) if p.get("unit") != "percent" and "margin" not in p["name"]], ("profit", "net"))
    qty_p = pick_best(find_columns(schema, {"quantity"}, roles=("measure",), dtypes=("integer", "float")), ("quantity", "qty", "units"))
    price_p = pick_best(find_columns(schema, {"price"}, roles=("measure",), dtypes=("integer", "float")), ("price",))
    for p in (rev_p, cost_p, profit_p, qty_p, price_p):
        if p is not None and p["name"] not in df.columns:
            notes.append(f"Column '{p['name']}' is not present in the analytical file.")
    rev_p = rev_p if rev_p is not None and rev_p["name"] in df.columns else None
    cost_p = cost_p if cost_p is not None and cost_p["name"] in df.columns else None
    profit_p = profit_p if profit_p is not None and profit_p["name"] in df.columns else None
    qty_p = qty_p if qty_p is not None and qty_p["name"] in df.columns else None
    price_p = price_p if price_p is not None and price_p["name"] in df.columns else None

    ambiguous = [p for p in schema if p.get("ambiguous") and not p.get("confirmed")]
    if ambiguous:
        notes.append("Ambiguous column(s) were not used in business metrics until confirmed: " + ", ".join(p["name"] for p in ambiguous) + ".")

    # ---- dates ----
    date_candidates = [p for p in find_columns(schema, {"date"}, roles=("date",), dtypes=("datetime",), only_unambiguous=False) if p["name"] in df.columns]
    date_p = pick_best(date_candidates, ("order", "purchase", "invoice", "transaction", "sale", "created"))
    date_series = pd.to_datetime(df[date_p["name"]], errors="coerce") if date_p else None
    date_range = None
    if date_series is not None and date_series.notna().any():
        date_range = {"start": date_series.min().isoformat(), "end": date_series.max().isoformat()}
        available.append("time_series")
    date_p_name = date_p["name"] if date_series is not None and date_series.notna().any() else None

    # ---- revenue / expenses / profit ----
    revenue = None
    if rev_p is not None:
        total = _sum(df, rev_p["name"])
        valid_count = int(_num(df, rev_p["name"]).notna().sum())
        revenue = {"column": rev_p["name"], "label": label_of(rev_p), "total": rnd(total), "currency": rev_p.get("currency"), "count": valid_count, "mean": rnd(total / valid_count) if valid_count else None}
        available.append("revenue")

    expenses = None
    if cost_p is not None:
        total_cost = _sum(df, cost_p["name"])
        valid_count = int(_num(df, cost_p["name"]).notna().sum())
        expenses = {"column": cost_p["name"], "label": label_of(cost_p), "total": rnd(total_cost), "currency": cost_p.get("currency"), "count": valid_count, "mean": rnd(total_cost / valid_count) if valid_count else None}
        available.append("expenses")

    profit = None
    profit_margin = None
    if revenue is not None and expenses is not None:
        rev_cur, cost_cur = revenue.get("currency"), expenses.get("currency")
        if rev_cur and cost_cur and rev_cur != cost_cur:
            notes.append(f"Profit was not calculated because revenue is in {rev_cur} and expenses are in {cost_cur}. Mixed currencies are never combined automatically.")
            available.append("currency_mismatch")
        else:
            if (rev_cur and not cost_cur) or (cost_cur and not rev_cur):
                notes.append("Profit assumes the revenue and expense amounts use the same currency; only one column had an explicit currency marker.")
            value = float(revenue["total"] or 0) - float(expenses["total"] or 0)
            profit = {"value": rnd(value), "currency": rev_cur or cost_cur, "source": "derived", "formula": f"{revenue['label']} - {expenses['label']}"}
            if revenue["total"]:
                profit_margin = round(value / float(revenue["total"]) * 100, 2)
            available.append("profit")
    elif profit_p is not None:
        value = _sum(df, profit_p["name"])
        profit = {"value": rnd(value), "currency": profit_p.get("currency"), "source": "column", "column": profit_p["name"], "formula": label_of(profit_p)}
        if revenue is not None and revenue["total"]:
            profit_margin = round(value / float(revenue["total"]) * 100, 2)
        available.append("profit")

    quantity = None
    if qty_p is not None:
        quantity = {"column": qty_p["name"], "label": label_of(qty_p), "total": rnd(_sum(df, qty_p["name"])), "count": int(_num(df, qty_p["name"]).notna().sum())}
        available.append("quantity")

    price = None
    if price_p is not None:
        series = _num(df, price_p["name"]).dropna()
        if len(series):
            price = {"column": price_p["name"], "label": label_of(price_p), "mean": rnd(series.mean()), "min": rnd(series.min()), "max": rnd(series.max()), "currency": price_p.get("currency")}
            available.append("price")

    # ---- KPI cards ----
    kpis: list[dict[str, Any]] = []
    if revenue is not None:
        kpis.append({"key": "total_revenue", "label": "Total revenue", "value": revenue["total"], "format": "currency", "currency": revenue["currency"], "description": f"Sum of '{revenue['column']}' over {revenue['count']} non-null value(s)."})
    if expenses is not None:
        kpis.append({"key": "total_expenses", "label": "Total expenses", "value": expenses["total"], "format": "currency", "currency": expenses["currency"], "description": f"Sum of '{expenses['column']}' over {expenses['count']} non-null value(s)."})
    if profit is not None:
        kpis.append({"key": "profit", "label": "Profit" if profit["source"] == "derived" else "Reported profit", "value": profit["value"], "format": "currency", "currency": profit["currency"], "description": profit["formula"]})
    if profit_margin is not None:
        kpis.append({"key": "profit_margin", "label": "Profit margin", "value": profit_margin, "format": "percent", "currency": None, "description": "Profit divided by total revenue."})
    if quantity is not None:
        kpis.append({"key": "total_quantity", "label": f"Total {quantity['label'].lower()}", "value": quantity["total"], "format": "number", "currency": None, "description": f"Sum of '{quantity['column']}'."})
    if revenue is not None and revenue["count"]:
        avg = float(revenue["total"] or 0) / revenue["count"]
        kpis.append({"key": "average_value", "label": "Average value per record", "value": rnd(avg), "format": "currency", "currency": revenue["currency"], "description": "Total revenue divided by the number of records with a revenue value."})
    kpis.append({"key": "records", "label": "Records analysed", "value": row_count, "format": "number", "currency": None, "description": "Number of rows in the cleaned analytical dataset."})

    # ---- dimensions ----
    dims: dict[str, dict[str, Any] | None] = {"category": None, "product": None, "customer": None, "region": None}
    for semantic in dims:
        candidates = [p for p in schema if p.get("semantic") == semantic and p.get("dtype") in ("string",) and p["name"] in df.columns and p.get("unique", 0) > 0]
        ranked = sorted(candidates, key=lambda p: (0 if p.get("role") in ("dimension", "geo") else 1, int(p.get("unique") or 10**9)))
        dims[semantic] = ranked[0] if ranked else None

    value_cols = {
        "revenue": revenue["column"] if revenue else None,
        "expenses": expenses["column"] if expenses else None,
        "quantity": quantity["column"] if quantity else None,
    }
    breakdowns: dict[str, dict[str, Any]] = {}
    for semantic, profile in dims.items():
        if profile is not None:
            breakdown = _category_breakdown(df, profile, value_cols)
            if breakdown is not None:
                breakdowns[semantic] = breakdown
    products = breakdowns.get("product")
    customers = breakdowns.get("customer")
    regions = breakdowns.get("region")
    categories = breakdowns.get("category")
    if products:
        available.append("product_performance")
    if customers:
        available.append("customer_performance")
    if regions:
        available.append("regional_analysis")
    if categories:
        available.append("category_analysis")

    expense_distribution = None
    if expenses is not None:
        for semantic in ("category", "product", "region"):
            if semantic in breakdowns and breakdowns[semantic].get("metric_key") == "expenses":
                expense_distribution = breakdowns[semantic]
                break
        if expense_distribution is None:
            for semantic in ("category", "product", "region"):
                if semantic in breakdowns:
                    expense_distribution = _category_breakdown(df, dims[semantic], {"expenses": expenses["column"]})  # type: ignore[arg-type]
                    break
        if expense_distribution is not None:
            available.append("expense_distribution")

    # ---- primary metric & time series ----
    if revenue is not None:
        primary = {"key": "revenue", "label": "Revenue", "column": revenue["column"], "currency": revenue["currency"]}
    elif profit is not None and profit.get("source") == "column":
        primary = {"key": "profit", "label": "Profit", "column": profit.get("column"), "currency": profit.get("currency")}
    elif expenses is not None:
        primary = {"key": "expenses", "label": "Expenses", "column": expenses["column"], "currency": expenses["currency"]}
    elif quantity is not None:
        primary = {"key": "quantity", "label": "Quantity", "column": quantity["column"], "currency": None}
    else:
        primary = {"key": "records", "label": "Records", "column": None, "currency": None}

    time_points: list[dict[str, Any]] = []
    monthly_comparison: list[dict[str, Any]] = []
    yearly_comparison: list[dict[str, Any]] = []
    growth: dict[str, Any] | None = None
    anomalies: list[dict[str, Any]] = []
    if date_p_name is not None:
        valid_dates = pd.to_datetime(df[date_p_name], errors="coerce")
        monthly = _monthly_series(valid_dates, _num(df, primary["column"]) if primary["column"] else None)
        base_points = _series_points(monthly, "value")
        extra_series: dict[str, pd.DataFrame] = {}
        if revenue is not None and primary["key"] != "revenue":
            extra_series["revenue"] = _monthly_series(valid_dates, _num(df, revenue["column"]))
        if expenses is not None and primary["key"] != "expenses":
            extra_series["expenses"] = _monthly_series(valid_dates, _num(df, expenses["column"]))
        if quantity is not None and primary["key"] != "quantity":
            extra_series["quantity"] = _monthly_series(valid_dates, _num(df, quantity["column"]))
        all_counts = _monthly_series(valid_dates, None)
        count_map = {pd.Timestamp(r.period).strftime("%Y-%m"): int(r.count) for r in all_counts.itertuples(index=False)}
        for point in base_points:
            point["records"] = count_map.get(point["period"], 0)
            for key, series in extra_series.items():
                mapping = {pd.Timestamp(r.period).strftime("%Y-%m"): rnd(r.value) for r in series.itertuples(index=False)}
                point[key] = mapping.get(point["period"])
        # Combined series always carries revenue/expenses/profit when known.
        rev_map = {pd.Timestamp(r.period).strftime("%Y-%m"): float(r.value) for r in _monthly_series(valid_dates, _num(df, revenue["column"])).itertuples(index=False)} if revenue else {}
        cost_map = {pd.Timestamp(r.period).strftime("%Y-%m"): float(r.value) for r in _monthly_series(valid_dates, _num(df, expenses["column"])).itertuples(index=False)} if expenses else {}
        for point in base_points:
            if revenue is not None:
                point["revenue"] = rnd(rev_map.get(point["period"], 0.0))
            if expenses is not None:
                point["expenses"] = rnd(cost_map.get(point["period"], 0.0))
            if profit is not None and revenue is not None and expenses is not None:
                point["profit"] = rnd(float(point.get("revenue") or 0) - float(point.get("expenses") or 0))
        time_points = base_points
        anomalies = detect_anomalies(time_points, "value")

        if len(time_points) >= 2:
            first, last, previous = time_points[0]["value"], time_points[-1]["value"], time_points[-2]["value"]
            growth = {
                "period_type": "month",
                "first_period": time_points[0]["period"],
                "last_period": time_points[-1]["period"],
                "first_value": first,
                "last_value": last,
                "overall_growth_pct": pct_change(float(last or 0), float(first or 0)),
                "latest_growth_pct": pct_change(float(last or 0), float(previous or 0)),
                "peak": max(time_points, key=lambda p: p["value"] if p["value"] is not None else float("-inf")),
                "lowest": min(time_points, key=lambda p: p["value"] if p["value"] is not None else float("inf")),
            }
            available.append("growth")

        # Monthly seasonality (all years combined by calendar month).
        work = pd.DataFrame({"date": valid_dates}).dropna()
        if not work.empty:
            work["month"] = work["date"].dt.month
            if primary["column"]:
                work["v"] = pd.to_numeric(df.loc[work.index, primary["column"]], errors="coerce")
                work = work.dropna(subset=["v"])
            else:
                work["v"] = 1.0
            grouped = work.groupby("month").agg(value=("v", "sum")).reindex(range(1, 13))
            monthly_comparison = [{"month": MONTH_NAMES[m - 1], "month_number": m, "value": rnd(v) if pd.notna(v) else None} for m, v in grouped["value"].items()]

            work2 = pd.DataFrame({"date": valid_dates}).dropna()
            work2["year"] = work2["date"].dt.year
            work2["v"] = pd.to_numeric(df.loc[work2.index, primary["column"]], errors="coerce").fillna(0.0).values if primary["column"] else 1.0
            yg = work2.groupby("year").agg(value=("v", "sum")).reset_index().sort_values("year")
            yearly_comparison = [{"year": int(r.year), "value": rnd(r.value)} for r in yg.itertuples(index=False)]
            if len(yearly_comparison) >= 2:
                available.append("yearly_comparison")

    # ---- customer segmentation (simple revenue quantiles) ----
    customer_segmentation = None
    if customers is not None and revenue is not None:
        cust_col = customers["column"]
        work = pd.DataFrame({"customer": df[cust_col].astype("string"), "revenue": _num(df, revenue["column"])}).dropna(subset=["customer", "revenue"])
        work = work[work["customer"].str.strip() != ""]
        if len(work) >= 4:
            agg = work.groupby("customer").agg(revenue=("revenue", "sum"), records=("revenue", "size")).reset_index()
            try:
                agg["segment"] = pd.qcut(agg["revenue"].rank(method="first"), q=min(3, len(agg)), labels=["Low value", "Medium value", "High value"][-min(3, len(agg)):])
            except Exception:
                agg["segment"] = "All customers"
            seg = agg.groupby("segment", observed=True).agg(customers=("customer", "nunique"), revenue=("revenue", "sum"), avg_revenue=("revenue", "mean")).reset_index()
            total_cust_rev = float(agg["revenue"].sum())
            rows = []
            for r in seg.itertuples(index=False):
                rows.append({"segment": str(r.segment), "customers": int(r.customers), "revenue": rnd(r.revenue), "avg_revenue": rnd(r.avg_revenue), "share_pct": round(float(r.revenue) / total_cust_rev * 100, 2) if total_cust_rev else None})
            customer_segmentation = {"rows": rows, "total_customers": int(agg["customer"].nunique()), "method": "Customers are grouped into up to three equal-count revenue tiers (low, medium, high).", "top_customer_share_pct": rnd(customers["rows"][0]["share_pct"]) if customers.get("rows") else None}
            available.append("customer_segmentation")
    elif customers is not None:
        customer_segmentation = {"rows": [], "total_customers": int(df[customers["column"]].nunique()), "method": "Revenue segmentation requires a confirmed revenue column.", "top_customer_share_pct": rnd(customers["rows"][0]["share_pct"]) if customers.get("rows") else None}

    # ---- inventory ----
    inventory = None
    if quantity is not None:
        total_qty = float(quantity["total"] or 0)
        by_product = products if products is not None else None
        rows = []
        if by_product:
            rows = [{"product": r["name"], "quantity": r["quantity"], "share_pct": rnd((float(r["quantity"] or 0) / total_qty * 100) if total_qty else None)} for r in by_product["rows"] if not r.get("is_other")]
        qty_series = _num(df, quantity["column"]).dropna()
        inventory = {
            "column": quantity["column"],
            "total_quantity": rnd(total_qty),
            "negative_values": int((qty_series < 0).sum()),
            "zero_values": int((qty_series == 0).sum()),
            "distinct_products": int(df[by_product["column"]].nunique()) if by_product else None,
            "by_product": rows,
        }
        available.append("inventory")

    return {
        "available_metrics": sorted(set(available)),
        "notes": notes,
        "row_count": row_count,
        "date_column": date_p_name,
        "date_range": date_range,
        "primary_metric": primary,
        "kpis": kpis,
        "revenue": revenue,
        "expenses": expenses,
        "profit": profit,
        "profit_margin": profit_margin,
        "quantity": quantity,
        "price": price,
        "growth": growth,
        "time_series": time_points,
        "anomalies": anomalies,
        "monthly_comparison": monthly_comparison,
        "yearly_comparison": yearly_comparison,
        "categories": categories,
        "products": products,
        "customers": customers,
        "regions": regions,
        "expense_distribution": expense_distribution,
        "customer_segmentation": customer_segmentation,
        "inventory": inventory,
        "dimensions": {key: (profile["name"] if profile else None) for key, profile in dims.items()},
    }
