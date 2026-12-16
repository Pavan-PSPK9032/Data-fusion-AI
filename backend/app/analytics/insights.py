"""Evidence-based business insights. Every number comes from a verified calculation.

An optional OpenAI-compatible LLM can rephrase the findings, but it may not add new numbers.
The deterministic findings always work without an API key.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from app.analytics.common import find_columns, label_of, load_frame, pick_best, rnd, to_jsonable
from app.analytics.engine import analyze_dataframe
from app.core.config import settings

SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£", "INR": "₹", "JPY": "¥", "CAD": "C$", "AUD": "A$", "CHF": "CHF"}


def _money(value: Any, currency: str | None = None) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "n/a"
    suffix = f" {currency}" if currency else " (currency not specified)"
    if currency:
        symbol = SYMBOLS.get(currency)
        if symbol:
            return f"{symbol}{number:,.2f}"
    return f"{number:,.2f}{suffix}"


def _num(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "n/a"
    if abs(number - round(number)) < 1e-9:
        return f"{int(round(number)):,}"
    return f"{number:,.2f}"


def _pct(value: Any) -> str:
    try:
        return f"{float(value):+.1f}%"
    except (TypeError, ValueError):
        return "n/a"


def _half_period_change(df: pd.DataFrame, date_col: str, dim_col: str, value_col: str) -> list[dict[str, Any]]:
    """Compare average monthly value per group between the first and second half of the timeline."""
    if not {date_col, dim_col, value_col}.issubset(df.columns):
        return []
    work = pd.DataFrame(
        {
            "period": pd.to_datetime(df[date_col], errors="coerce").dt.to_period("M"),
            "group": df[dim_col].astype("string"),
            "value": pd.to_numeric(df[value_col], errors="coerce"),
        }
    ).dropna()
    work = work[work["group"].str.strip() != ""]
    if work.empty:
        return []
    periods = sorted(work["period"].dropna().unique())
    if len(periods) < 4:
        return []
    mid = len(periods) // 2
    first_periods, second_periods = periods[:mid], periods[mid:]
    first = work[work["period"].isin(first_periods)].groupby("group")["value"].sum() / len(first_periods)
    second = work[work["period"].isin(second_periods)].groupby("group")["value"].sum() / len(second_periods)
    joined = pd.DataFrame({"first": first, "second": second}).dropna()
    joined = joined[joined["first"] > 0]
    results = []
    for group, row in joined.iterrows():
        change = (float(row["second"]) - float(row["first"])) / float(row["first"]) * 100
        results.append({"group": str(group), "first_monthly": float(row["first"]), "second_monthly": float(row["second"]), "change_pct": change, "first_periods": len(first_periods), "second_periods": len(second_periods)})
    return results


def _breakdown_insight(business: dict[str, Any], key: str, id_: str, noun: str, currency: str | None) -> dict[str, Any] | None:
    b = business.get(key)
    if not b or not b.get("rows"):
        return None
    top = b["rows"][0]
    if top.get("is_other"):
        return None
    metric_key = b["metric_key"]
    metric_label = b["metric_label"]
    share = top.get("share_pct")
    if metric_key == "count":
        body = f"'{top['name']}' has the most records: {_num(top['count'])} records ({share:.1f}% of all records)." if share is not None else f"'{top['name']}' has the most records: {_num(top['count'])}."
        value_text = f"{_num(top['count'])} records"
    elif metric_key in ("revenue", "expenses"):
        body = f"'{top['name']}' is the top {noun} by {metric_label.lower()}, with {_money(top['metric_value'], currency)} ({share:.1f}% of total {metric_label.lower()})." if share is not None else f"'{top['name']}' is the top {noun} by {metric_label.lower()}, with {_money(top['metric_value'], currency)}."
        value_text = _money(top["metric_value"], currency)
    else:
        body = f"'{top['name']}' is the top {noun} by {metric_label.lower()}, with {_num(top['metric_value'])} {metric_label.lower()} ({share:.1f}% of the total)." if share is not None else f"'{top['name']}' is the top {noun} by {metric_label.lower()}, with {_num(top['metric_value'])}."
        value_text = _num(top["metric_value"])
    return {
        "id": id_,
        "category": "summary",
        "title": f"Top {noun}: {top['name']}",
        "body": body,
        "evidence": [f"{metric_label} for '{top['name']}': {value_text}", f"Share: {share:.1f}%" if share is not None else f"Groups analysed: {b['total_groups']}", f"Source column: {b['column']}"],
        "confidence": "high",
    }


def build_deterministic_insights(dataset, df: pd.DataFrame, schema: list[dict[str, Any]], analysis: dict[str, Any]) -> list[dict[str, Any]]:
    business = analysis["business"]
    descriptive = analysis["descriptive"]
    quality = dataset.quality_json or {}
    insights: list[dict[str, Any]] = []

    revenue = business.get("revenue")
    expenses = business.get("expenses")
    profit = business.get("profit")
    products = business.get("products")
    primary = business["primary_metric"]
    rev_cur = revenue.get("currency") if revenue else None
    primary_fmt = "money" if primary["key"] in ("revenue", "expenses", "profit") else "number"
    primary_currency = primary.get("currency") if primary_fmt == "money" else None

    def primary_text(value: Any) -> str:
        return _money(value, primary_currency) if primary_fmt == "money" else _num(value)

    # ---- overview ----
    row_count = business.get("row_count", 0)
    overview = f"The dataset contains {_num(row_count)} cleaned records and {len(schema)} columns. "
    if primary.get("column"):
        overview += f"The main measure is '{primary['column']}' ({primary['label'].lower()})."
    else:
        overview += "No confirmed money measure was found, so the analysis focuses on record counts and distributions."
    evidence = [f"Rows analysed: {_num(row_count)}", f"Columns: {len(schema)}", f"Quality score: {quality.get('score', 'n/a')} / 100 ({quality.get('grade', 'n/a')})"]
    if business.get("date_range"):
        evidence.append(f"Date range: {business['date_range']['start'][:10]} to {business['date_range']['end'][:10]}")
    insights.append({"id": "overview", "category": "summary", "title": "Dataset overview", "body": overview, "evidence": evidence, "confidence": "high"})

    # ---- breakdowns ----
    for key, noun, id_ in (("categories", "category", "top_category"), ("products", "product", "top_product"), ("regions", "region", "top_region"), ("customers", "customer", "top_customer")):
        insight = _breakdown_insight(business, key, id_, noun, rev_cur)
        if insight:
            insights.append(insight)

    # ---- growth / time trend ----
    growth = business.get("growth")
    if growth and growth.get("overall_growth_pct") is not None:
        overall = growth["overall_growth_pct"]
        latest = growth.get("latest_growth_pct")
        label = primary["label"].lower()
        direction = "grew" if overall > 0 else ("declined" if overall < 0 else "stayed flat")
        body = f"{primary['label']} {direction} {_pct(overall)} from {growth['first_period']} to {growth['last_period']}"
        body += f", moving from {primary_text(growth['first_value'])} to {primary_text(growth['last_value'])}."
        if latest is not None:
            body += f" In the latest month ({growth['last_period']}), it changed {_pct(latest)} versus the previous month."
        peak, lowest = growth["peak"], growth["lowest"]
        body += f" The strongest month was {peak['period']} ({primary_text(peak['value'])}) and the weakest was {lowest['period']} ({primary_text(lowest['value'])})."
        insights.append(
            {
                "id": "growth",
                "category": "positive" if overall > 0 else ("negative" if overall < 0 else "summary"),
                "title": f"{primary['label']} {'grew' if overall > 0 else ('declined' if overall < 0 else 'was flat')} over the period",
                "body": body,
                "evidence": [
                    f"First period {growth['first_period']}: {primary_text(growth['first_value'])}",
                    f"Last period {growth['last_period']}: {primary_text(growth['last_value'])}",
                    f"Overall change: {_pct(overall)}",
                    f"Latest month-over-month change: {_pct(latest) if latest is not None else 'n/a'}",
                ],
                "confidence": "high" if len(business.get("time_series", [])) >= 4 else "medium",
            }
        )
        if latest is not None and latest < 0:
            insights.append(
                {
                    "id": "latest_downturn",
                    "category": "negative",
                    "title": f"Latest month softened: {primary['label'].lower()} fell {_pct(latest)}",
                    "body": f"In {growth['last_period']}, {primary['label'].lower()} was {primary_text(growth['last_value'])}, {_pct(latest)} lower than the previous month. Check whether this is a seasonal pattern or a real slowdown before acting.",
                    "evidence": [f"Latest value ({growth['last_period']}): {primary_text(growth['last_value'])}", f"Previous value: {primary_text(business['time_series'][-2]['value'])}", f"Change: {_pct(latest)}"],
                    "confidence": "medium",
                }
            )

    # ---- profit & margin ----
    if profit is not None:
        value = profit.get("value")
        cur = profit.get("currency")
        if value is not None and value < 0:
            title = "The business is loss-making on the available data"
            cat = "negative"
        else:
            title = "Profitability looks positive"
            cat = "positive"
        body = f"Total profit is {_money(value, cur)}"
        evidence = [f"Profit: {_money(value, cur)}", f"Formula: {profit.get('formula', 'n/a')}"]
        if revenue is not None:
            evidence.append(f"Revenue: {_money(revenue['total'], revenue.get('currency'))}")
        if expenses is not None:
            evidence.append(f"Expenses: {_money(expenses['total'], expenses.get('currency'))}")
        if business.get("profit_margin") is not None:
            body += f", a profit margin of {business['profit_margin']:.1f}% of revenue"
            evidence.append(f"Profit margin: {business['profit_margin']:.1f}%")
        body += "."
        insights.append({"id": "profit", "category": cat, "title": title, "body": body, "evidence": evidence, "confidence": "high" if profit.get("source") == "derived" else "medium"})

    # ---- expenses ----
    exp = business.get("expense_distribution")
    if expenses is not None and exp and exp.get("rows"):
        top = exp["rows"][0]
        if not top.get("is_other"):
            share = top.get("share_pct")
            body = f"'{top['name']}' is the largest expense group, with {_money(top['metric_value'], expenses.get('currency'))}"
            body += f" ({share:.1f}% of total expenses)." if share is not None else "."
            insights.append(
                {
                    "id": "expense_top",
                    "category": "summary",
                    "title": f"Largest expense group: {top['name']}",
                    "body": body,
                    "evidence": [f"Total expenses: {_money(expenses['total'], expenses.get('currency'))}", f"Expenses for '{top['name']}': {_money(top['metric_value'], expenses.get('currency'))}", f"Share: {share:.1f}%" if share is not None else "Share: n/a"],
                    "confidence": "high",
                }
            )

    date_col = business.get("date_column")
    dims = business.get("dimensions", {}) or {}
    # ---- rising expenses by category ----
    if date_col and expenses is not None and dims.get("category") and dims["category"] in df.columns:
        changes = _half_period_change(df, date_col, dims["category"], expenses["column"])
        rising = [c for c in changes if c["change_pct"] > 5]
        if rising:
            item = max(rising, key=lambda c: c["change_pct"])
            insights.append(
                {
                    "id": "expense_trend",
                    "category": "negative",
                    "title": f"Expenses are rising for {item['group']}",
                    "body": f"Average monthly expenses for '{item['group']}' increased {_pct(item['change_pct'])}, from {_money(item['first_monthly'], expenses.get('currency'))} per month in the first half of the period to {_money(item['second_monthly'], expenses.get('currency'))} per month in the second half.",
                    "evidence": [f"First-half monthly average: {_money(item['first_monthly'], expenses.get('currency'))} ({item['first_periods']} months)", f"Second-half monthly average: {_money(item['second_monthly'], expenses.get('currency'))} ({item['second_periods']} months)", f"Change: {_pct(item['change_pct'])}", f"Group column: {dims['category']}"],
                    "confidence": "medium",
                }
            )

    # ---- declining products / segments ----
    if date_col and revenue is not None:
        dim_col = dims.get("product") or dims.get("category")
        if dim_col and dim_col in df.columns:
            changes = _half_period_change(df, date_col, dim_col, revenue["column"])
            declining = [c for c in changes if c["change_pct"] < -5]
            if declining:
                item = min(declining, key=lambda c: c["change_pct"])
                insights.append(
                    {
                        "id": "product_decline",
                        "category": "negative",
                        "title": f"Sales are declining for {item['group']}",
                        "body": f"Average monthly revenue for '{item['group']}' fell {_pct(item['change_pct'])}, from {_money(item['first_monthly'], rev_cur)} per month in the first half of the period to {_money(item['second_monthly'], rev_cur)} per month in the second half.",
                        "evidence": [f"First-half monthly average: {_money(item['first_monthly'], rev_cur)} ({item['first_periods']} months)", f"Second-half monthly average: {_money(item['second_monthly'], rev_cur)} ({item['second_periods']} months)", f"Change: {_pct(item['change_pct'])}", f"Group column: {dim_col}"],
                        "confidence": "medium",
                    }
                )

    # ---- anomalies in time series ----
    anomalies = business.get("anomalies") or []
    if anomalies:
        parts = []
        for a in anomalies[:4]:
            parts.append(f"{a['period']} was a {a['direction']} at {primary_text(a['value'])} (z-score {a['z_score']:+.1f}, typical range {primary_text(a['expected_range'][0])} to {primary_text(a['expected_range'][1])})")
        insights.append(
            {
                "id": "anomalies",
                "category": "anomaly",
                "title": f"{len(anomalies)} unusual month(s) detected in {primary['label'].lower()}",
                "body": "Unusual changes were detected: " + "; ".join(parts) + ". Check promotions, one-off orders, data entry errors or supply issues for these periods.",
                "evidence": parts,
                "confidence": "medium",
            }
        )

    # ---- correlations ----
    corr = analysis.get("correlations")
    if corr and corr.get("strong_pairs"):
        pair = corr["strong_pairs"][0]
        direction = "rise together" if pair["correlation"] > 0 else "move in opposite directions"
        insights.append(
            {
                "id": "correlation",
                "category": "summary",
                "title": f"{pair['label_a']} and {pair['label_b']} {direction}",
                "body": f"'{pair['label_a']}' and '{pair['label_b']}' have a Pearson correlation of {pair['correlation']:+.2f}. This shows a linear association, not proof that one causes the other.",
                "evidence": [f"Correlation: {pair['correlation']:+.2f}", f"Columns: {pair['a']}, {pair['b']}", f"Method: {corr['method']}"],
                "confidence": "medium",
            }
        )

    # ---- customer concentration ----
    customers = business.get("customers")
    if customers and customers.get("rows"):
        top = customers["rows"][0]
        share = top.get("share_pct")
        if not top.get("is_other") and share is not None and customers.get("metric_key") == "revenue" and share >= 40:
            insights.append(
                {
                    "id": "customer_concentration",
                    "category": "opportunity",
                    "title": f"Revenue is concentrated in {top['name']}",
                    "body": f"'{top['name']}' contributes {share:.1f}% of total revenue ({_money(top['metric_value'], rev_cur)}). Losing this customer would materially affect the business, so building revenue from other customers is a priority.",
                    "evidence": [f"Top customer: {top['name']}", f"Top customer revenue: {_money(top['metric_value'], rev_cur)}", f"Share of total revenue: {share:.1f}%", f"Customers analysed: {customers['total_groups']}"],
                    "confidence": "high",
                }
            )

    seg = business.get("customer_segmentation")
    if seg and seg.get("rows"):
        high = next((r for r in seg["rows"] if "High" in r["segment"]), None)
        if high is not None and high.get("share_pct") is not None:
            insights.append(
                {
                    "id": "customer_segments",
                    "category": "opportunity",
                    "title": "High-value customers drive a large share of revenue",
                    "body": f"The {high['customers']} customer(s) in the high-value tier generate {_money(high['revenue'], rev_cur)} ({high['share_pct']:.1f}% of revenue analysed). Retention offers and account reviews for this tier are likely to have the highest return.",
                    "evidence": [f"High-value customers: {high['customers']} of {seg['total_customers']}", f"Revenue from the tier: {_money(high['revenue'], rev_cur)}", f"Share of revenue: {high['share_pct']:.1f}%", f"Method: {seg['method']}"],
                    "confidence": "medium",
                }
            )

    # ---- inventory ----
    inventory = business.get("inventory")
    if inventory is not None:
        if inventory.get("negative_values", 0) > 0:
            insights.append(
                {
                    "id": "inventory",
                    "category": "anomaly",
                    "title": "Negative stock quantities found",
                    "body": f"{inventory['negative_values']} record(s) in '{inventory['column']}' have a negative value. Negative stock usually means data entry errors, unrecorded returns or overselling. Check these records before relying on inventory totals.",
                    "evidence": [f"Negative values: {inventory['negative_values']}", f"Zero values: {inventory['zero_values']}", f"Total quantity: {_num(inventory['total_quantity'])}"],
                    "confidence": "high",
                }
            )

    # ---- data quality ----
    issues = quality.get("issues", []) if isinstance(quality, dict) else []
    score = quality.get("score") if isinstance(quality, dict) else None
    missing_issues = [i for i in issues if i.get("type") == "missing_values" and i.get("severity") == "high"]
    if score is not None and (score < 80 or missing_issues):
        body = f"The data-quality score is {score}/100 ({quality.get('grade', 'n/a')})."
        if missing_issues:
            body += " High missing-value rates were found: " + "; ".join(i["message"] for i in missing_issues[:3])
        body += " Clean or complete these fields before making decisions that depend on them."
        insights.append(
            {
                "id": "data_quality",
                "category": "recommendation",
                "title": "Data quality needs attention before high-stakes decisions",
                "body": body,
                "evidence": [f"Quality score: {score}/100", f"Missing cells: {_num(quality.get('missing_cells', 0))} of {_num(quality.get('total_cells', 0))}", f"Duplicates removed: {_num(quality.get('duplicate_records', 0))}", f"Invalid records: {_num(quality.get('invalid_records', 0))}"],
                "confidence": "high",
            }
        )
    ambiguous = [p for p in schema if p.get("ambiguous") and not p.get("confirmed")]
    if ambiguous:
        names = ", ".join(p["name"] for p in ambiguous)
        insights.append(
            {
                "id": "ambiguous_columns",
                "category": "recommendation",
                "title": "Confirm ambiguous columns to unlock more metrics",
                "body": f"Column(s) {names} may be amounts, but their meaning or unit is not clear. They were left out of money metrics. Open Data Explorer and confirm whether each is revenue, cost, quantity or another type.",
                "evidence": [f"Ambiguous columns: {names}", "Business metrics exclude ambiguous columns until the user confirms them."],
                "confidence": "high",
            }
        )

    # ---- missing capability hints ----
    capabilities: list[str] = []
    if revenue is None:
        capabilities.append("No confirmed revenue column was found. Upload data with a 'revenue' or 'sales' column, or confirm an amount column, to unlock revenue, profit and customer-value metrics.")
    if profit is None and revenue is not None and expenses is None:
        capabilities.append("No confirmed cost or expense column was found, so profit and margin cannot be calculated.")
    if business.get("date_column") is None:
        capabilities.append("No date column was recognized, so trend, seasonality and forecasting are unavailable. Add a column such as order_date in YYYY-MM-DD format.")
    if not business.get("dimensions", {}).get("category") and not business.get("dimensions", {}).get("product") and not business.get("dimensions", {}).get("region"):
        capabilities.append("No categorical dimension (category, product, region or customer) was recognized, so breakdown analysis is limited.")
    if capabilities:
        insights.append({"id": "data_opportunities", "category": "opportunity", "title": "Add a few fields to unlock more analysis", "body": " ".join(capabilities), "evidence": capabilities, "confidence": "high"})

    # ---- practical recommendations ----
    if transport := business.get("growth"):
        peak, lowest = transport.get("peak"), transport.get("lowest")
        if lowest and len(business.get("time_series", [])) >= 4:
            insights.append(
                {
                    "id": "recommendation_seasonality",
                    "category": "recommendation",
                    "title": f"Plan around the weak month: {lowest['period']}",
                    "body": f"{lowest['period']} had the lowest {primary['label'].lower()} ({primary_text(lowest['value'])}), while {peak['period']} was the strongest ({primary_text(peak['value'])}). Check whether this repeats each year. If it does, schedule campaigns, collections and stock planning before the weak month.",
                    "evidence": [f"Weakest month: {lowest['period']} = {primary_text(lowest['value'])}", f"Strongest month: {peak['period']} = {primary_text(peak['value'])}", f"Periods analysed: {len(business['time_series'])}"],
                    "confidence": "medium",
                }
            )
    if exp and exp.get("rows") and expenses is not None:
        top = exp["rows"][0]
        if not top.get("is_other") and top.get("metric_value") and expenses.get("total") and float(top["metric_value"]) / float(expenses["total"]) >= 0.4:
            insights.append(
                {
                    "id": "recommendation_expenses",
                    "category": "recommendation",
                    "title": f"Review the largest expense group: {top['name']}",
                    "body": f"'{top['name']}' accounts for {top['share_pct']:.1f}% of expenses ({_money(top['metric_value'], expenses.get('currency'))}). Reviewing contracts, usage or wastage in this group has the largest potential effect on profit.",
                    "evidence": [f"Expense group: {top['name']}", f"Group expenses: {_money(top['metric_value'], expenses.get('currency'))}", f"Share of total expenses: {top['share_pct']:.1f}%"],
                    "confidence": "medium",
                }
            )
    if products and products.get("rows") and revenue is not None:
        top = products["rows"][0]
        if not top.get("is_other") and top.get("share_pct") is not None and top["share_pct"] >= 30:
            insights.append(
                {
                    "id": "recommendation_top_product",
                    "category": "recommendation",
                    "title": f"Protect supply and margins for {top['name']}",
                    "body": f"'{top['name']}' generates {top['share_pct']:.1f}% of product revenue. Keep stock and service levels reliable for it, and test bundles with lower-ranked products to widen revenue.",
                    "evidence": [f"Top product: {top['name']}", f"Product revenue: {_money(top['metric_value'], rev_cur)}", f"Share of product revenue: {top['share_pct']:.1f}%"],
                    "confidence": "medium",
                }
            )
    return insights


def _numbers_in(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)*", text or ""))


def _llm_rewrite(insights: list[dict[str, Any]]) -> tuple[list[dict[str, Any]] | None, str]:
    """Ask an OpenAI-compatible model to rewrite insight bodies. Returns (rewrites, note)."""
    if not settings.openai_api_key:
        return None, "No LLM API key is configured. Showing deterministic insights. Set OPENAI_API_KEY to enable AI wording."
    try:
        import httpx
    except ImportError:
        return None, "The HTTP client is not installed. Showing deterministic insights."
    payload = [{"id": i["id"], "category": i["category"], "title": i["title"], "body": i["body"], "evidence": i["evidence"]} for i in insights]
    system = (
        "You are a careful business analyst. Rewrite each finding body in clear, simple English for a business owner. "
        "Use ONLY facts and numbers that already appear in the finding body or evidence. Do not add, estimate or infer any new number, cause or claim. "
        "Keep every number exactly as written. Keep each body under 90 words. Return ONLY a JSON array of objects with keys 'id' and 'body'."
    )
    url = settings.openai_base_url.rstrip("/") + "/chat/completions"
    try:
        response = httpx.post(
            url,
            headers={"Authorization": f"Bearer {settings.openai_api_key}", "Content-Type": "application/json"},
            json={"model": settings.openai_model, "temperature": 0.2, "messages": [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]},
            timeout=settings.ai_timeout_seconds,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"].strip()
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.S)
        parsed = json.loads(content)
        if not isinstance(parsed, list):
            return None, "The AI response was not a list. Showing deterministic insights."
        allowed = {i["id"]: i for i in insights}
        accepted: list[dict[str, Any]] = []
        rejected = 0
        for item in parsed:
            if not isinstance(item, dict):
                continue
            id_ = item.get("id")
            body = item.get("body")
            original = allowed.get(id_)
            if not original or not isinstance(body, str) or not body.strip():
                continue
            allowed_numbers = _numbers_in(original["body"] + " " + " ".join(original["evidence"]))
            new_numbers = _numbers_in(body)
            if not new_numbers.issubset(allowed_numbers) or len(body) > 900:
                rejected += 1
                continue
            accepted.append({"id": id_, "body": body.strip()})
        if not accepted:
            return None, "The AI wording added numbers that were not in the verified evidence, so it was discarded. Showing deterministic insights."
        note = "AI wording was applied. It may only rephrase the verified numbers; every number is checked against the computed evidence."
        if rejected:
            note += f" {rejected} rewritten finding(s) were rejected because they introduced numbers not present in the evidence."
        return accepted, note
    except Exception as exc:  # noqa: BLE001 - optional AI must never break the core result
        return None, f"AI wording was unavailable ({exc.__class__.__name__}). Showing deterministic insights."


def generate_insights(dataset, use_llm: bool = False) -> dict[str, Any]:
    df, load_meta = load_frame(dataset)
    schema = load_meta["columns"]
    analysis = analyze_dataframe(df, schema, total_rows=int(load_meta["total_rows"]), meta={"dataset_id": dataset.id, "dataset_name": dataset.name, "sampled": load_meta["sampled"], "rows_analysed": load_meta["rows_analysed"], "sample_limit": load_meta["sample_limit"]})
    insights = build_deterministic_insights(dataset, df, schema, analysis)
    llm_used = False
    ai_note = "Deterministic insights were generated from verified calculations. No LLM was requested."
    if use_llm:
        rewrites, ai_note = _llm_rewrite(insights)
        if rewrites:
            by_id = {r["id"]: r["body"] for r in rewrites}
            for insight in insights:
                if insight["id"] in by_id:
                    insight["body"] = by_id[insight["id"]]
                    insight["llm_rewritten"] = True
            llm_used = True
    if load_meta["sampled"]:
        ai_note += f" Analysis used the first {load_meta['rows_analysed']} of {load_meta['total_rows']} rows."
    counts: dict[str, int] = {}
    for insight in insights:
        counts[insight["category"]] = counts.get(insight["category"], 0) + 1
    return to_jsonable(
        {
            "insights": insights,
            "counts": counts,
            "ai": {
                "requested": use_llm,
                "used": llm_used,
                "provider": "OpenAI-compatible" if settings.openai_api_key else None,
                "model": settings.openai_model if llm_used else None,
                "note": ai_note,
            },
            "meta": analysis["meta"],
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
    )
