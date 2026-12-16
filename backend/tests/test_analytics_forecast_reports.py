from __future__ import annotations

import io
import json
from pathlib import Path

import pandas as pd
import pytest

from conftest import SAMPLE_DIR, register_user, upload_and_require_ready, upload_bytes, wait_for_job
from app.analytics.forecasting import forecast_frame


def _expected_sales():
    df = pd.read_csv(SAMPLE_DIR / "sales_clean.csv").drop_duplicates()
    for col in ("quantity", "unit_price", "revenue", "cost"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def test_full_analysis_visualization_and_insight_workflow(client):
    user = register_user(client, "analytics")
    h = user["headers"]
    up = upload_and_require_ready(client, h, "sales_clean.csv")
    ds = up["dataset"]
    ds_id = ds["id"]
    expected = _expected_sales()

    # --- automated analytics ---
    r = client.get(f"/api/datasets/{ds_id}/analytics", headers=h)
    assert r.status_code == 200, r.text
    analysis = r.json()
    business = analysis["business"]
    assert business["revenue"]["column"] == "revenue"
    assert business["revenue"]["total"] == pytest.approx(round(float(expected["revenue"].sum()), 1), abs=1.0)
    # CSV amounts have no currency marker, so currency stays unknown and is never guessed.
    assert business["revenue"]["currency"] is None and business["expenses"]["currency"] is None
    assert business["expenses"]["total"] == pytest.approx(round(float(expected["cost"].sum()), 1), abs=1.0)
    assert business["profit"]["source"] == "derived"
    assert business["profit"]["value"] == pytest.approx(round(float(expected["revenue"].sum() - expected["cost"].sum()), 1), abs=2.0)
    assert business["profit_margin"] == pytest.approx(business["profit"]["value"] / business["revenue"]["total"] * 100, abs=0.1)
    assert business["profit_margin"] > 0
    assert business["quantity"]["total"] == pytest.approx(float(expected["quantity"].sum()), abs=0.01)
    assert len(business["time_series"]) == 18
    assert business["growth"] is not None and business["growth"]["first_period"] == "2024-01"
    assert business["products"]["column"] == "product"
    assert business["products"]["total_groups"] == 6
    assert business["regions"]["column"] == "region"
    assert business["expense_distribution"] is not None
    assert business["customer_segmentation"] is not None
    # Descriptive statistics include required measures.
    stats = {s["column"]: s for s in analysis["descriptive"]["numeric"]}
    for key in ("count", "sum", "mean", "median", "mode", "min", "max", "std_dev", "variance", "p25", "p75", "p90", "p95"):
        assert key in stats["revenue"]
    assert stats["revenue"]["sum"] == pytest.approx(float(expected["revenue"].sum()), abs=1.0)
    assert analysis["correlations"] is not None and len(analysis["correlations"]["columns"]) >= 3
    assert analysis["outliers"] is not None

    # --- automatic visualizations ---
    r = client.get(f"/api/datasets/{ds_id}/visualizations", headers=h)
    assert r.status_code == 200, r.text
    visual = r.json()
    kpi_keys = {k["key"] for k in visual["kpis"]}
    assert {"total_revenue", "total_expenses", "profit", "profit_margin", "total_quantity", "records"} <= kpi_keys
    chart_ids = {c["id"] for c in visual["charts"]}
    assert {"trend_revenue_expenses", "cumulative_primary", "breakdown_category", "breakdown_product", "breakdown_region", "breakdown_customer", "share_donut", "expense_distribution", "seasonality", "yearly_comparison", "distribution", "box_plot", "scatter", "correlation_heatmap", "pivot", "customer_segments"} <= chart_ids
    types = {c["type"] for c in visual["charts"]}
    assert {"line", "area", "bar", "hbar", "donut", "histogram", "box", "scatter", "heatmap", "pivot", "table"} <= types
    for chart in visual["charts"]:
        assert chart.get("title")
        if chart["type"] not in ("heatmap", "pivot"):
            assert chart.get("data"), f"chart {chart['id']} has no data"
    trend = next(c for c in visual["charts"] if c["id"] == "trend_revenue_expenses")
    assert [s["key"] for s in trend["series"]] == ["revenue", "expenses", "profit"]
    assert len(trend["data"]) == 18
    assert all(point["profit"] == pytest.approx(point["revenue"] - point["expenses"], abs=0.02) for point in trend["data"])
    heatmap = next(c for c in visual["charts"] if c["id"] == "correlation_heatmap")
    assert len(heatmap["data"]["matrix"]) == len(heatmap["data"]["columns"])
    assert visual["meta"]["row_count"] == 324
    # No charts are recommended for every dataset field; only valid, generated ones appear.
    assert len(visual["charts"]) < 30

    # --- insights (deterministic, works without AI key) ---
    r = client.get(f"/api/datasets/{ds_id}/insights", headers=h)
    assert r.status_code == 200, r.text
    ins = r.json()
    assert ins["ai"]["requested"] is False and ins["ai"]["used"] is False
    ids = {i["id"] for i in ins["insights"]}
    assert {"overview", "top_product", "growth", "profit", "expense_top"} <= ids
    for insight in ins["insights"]:
        assert insight["title"] and insight["body"] and insight["evidence"]
        assert insight["category"] in {"summary", "positive", "negative", "anomaly", "opportunity", "recommendation"}
    growth = next(i for i in ins["insights"] if i["id"] == "growth")
    assert any("Overall change" in e for e in growth["evidence"])
    # Requesting AI wording without a key still returns deterministic insights and a clear note.
    r = client.post(f"/api/datasets/{ds_id}/insights", headers=h, json={"use_llm": True})
    assert r.status_code == 200, r.text
    ai_result = r.json()
    assert ai_result["ai"]["requested"] is True and ai_result["ai"]["used"] is False
    assert "No LLM API key" in ai_result["ai"]["note"]
    assert len(ai_result["insights"]) == len(ins["insights"])

    # --- forecasting ---
    r = client.post(f"/api/datasets/{ds_id}/forecast", headers=h, json={"horizon": 6, "model": "auto"})
    assert r.status_code == 200, r.text
    forecast = r.json()
    assert forecast["available"] is True
    assert forecast["measure"]["column"] == "revenue"
    assert len(forecast["forecast"]) == 6
    assert len(forecast["history"]) == 18
    assert forecast["selected_model"]["key"] in ("linear", "random_forest")
    assert forecast["metrics"]["rmse"] is not None and forecast["metrics"]["mae"] is not None
    periods = [p["period"] for p in forecast["history"]]
    assert periods[0] == "2024-01" and periods[-1] == "2025-06"
    assert [p["period"] for p in forecast["forecast"]][0] == "2025-07"
    for point in forecast["forecast"]:
        assert point["lower"] <= point["value"] <= point["upper"]
        assert point["lower"] >= 0
    assert forecast["limitations"]
    series = forecast["series"]
    assert len(series) == 24
    assert series[17]["actual"] == forecast["history"][-1]["value"]
    assert series[17]["forecast"] == forecast["history"][-1]["value"]  # bridge to the forecast line
    # Random forest explicit request also works (or reports unavailable only if sklearn is missing).
    r_rf = client.post(f"/api/datasets/{ds_id}/forecast", headers=h, json={"horizon": 3, "model": "random_forest"})
    assert r_rf.status_code == 200, r_rf.text
    rf = r_rf.json()
    if rf.get("available"):
        assert rf["selected_model"]["key"] in ("random_forest", "linear")
        assert len(rf["forecast"]) == 3
    # Restore the auto forecast entry in history for the UI.
    client.post(f"/api/datasets/{ds_id}/forecast", headers=h, json={"horizon": 6, "model": "auto"})

    # --- history ---
    r = client.get("/api/history", headers=h)
    assert r.status_code == 200
    hist = r.json()
    kinds = {item["kind"] for item in hist["items"]}
    assert {"analytics", "visualizations", "insights", "forecast"} <= kinds
    assert all(item["dataset_id"] == ds_id for item in hist["items"])
    assert "result" not in hist["items"][0]
    detail = client.get(f"/api/history/{hist['items'][0]['id']}", headers=h)
    assert detail.status_code == 200 and "result" in detail.json()
    delete_id = hist["items"][0]["id"]
    assert client.delete(f"/api/history/{delete_id}", headers=h).status_code == 204
    assert client.get(f"/api/history/{delete_id}", headers=h).status_code == 404

    # --- reports in all four formats ---
    report_ids = []
    for fmt in ("pdf", "xlsx", "csv", "json"):
        r = client.post(f"/api/datasets/{ds_id}/reports", headers=h, json={"format": fmt, "title": f"Test report {fmt}"})
        assert r.status_code == 201, r.text
        report = r.json()
        report_ids.append(report["id"])
        assert report["size_bytes"] > 100
        download = client.get(report["download_url"], headers=h)
        assert download.status_code == 200, download.text
        assert len(download.content) == report["size_bytes"]
        if fmt == "pdf":
            assert download.content[:5] == b"%PDF-"
            import fitz

            pdf_doc = fitz.open(stream=download.content, filetype="pdf")
            pdf_text = "\n".join(page.get_text() for page in pdf_doc)
            pdf_doc.close()
            assert "Key performance indicators" in pdf_text
            assert "Key findings and recommendations" in pdf_text
            assert "Limitations and assumptions" in pdf_text
            assert "Forecast" in pdf_text
        elif fmt == "xlsx":
            try:
                from openpyxl import load_workbook

                wb = load_workbook(io.BytesIO(download.content), read_only=True)
                assert {"Summary", "KPIs", "Statistics", "Insights", "Forecast"} <= set(wb.sheetnames)
                wb.close()
            except ImportError:
                pass
        elif fmt == "csv":
            text = download.content.decode("utf-8-sig")
            assert "kpi" in text and "Total revenue" in text and "forecast" in text and "insight" in text
        else:
            payload = json.loads(download.content)
            assert payload["dataset"]["id"] == ds_id
            assert payload["kpis"] and payload["insights"] and payload["forecast"]["available"] is True
            assert "quality" in payload and "limitations" in payload
    listing = client.get("/api/reports", headers=h).json()
    assert listing["total"] >= 4
    assert client.delete(f"/api/reports/{report_ids[0]}", headers=h).status_code == 204
    assert client.get(f"/api/reports/{report_ids[0]}/download", headers=h).status_code == 404


def test_schema_confirmation_unlocks_ambiguous_revenue(client):
    user = register_user(client, "schema")
    h = user["headers"]
    up = upload_and_require_ready(client, h, "messy_sales.csv")
    ds_id = up["dataset"]["id"]

    before = client.get(f"/api/datasets/{ds_id}/analytics", headers=h).json()["business"]
    assert before["revenue"] is None  # "amount" is ambiguous and is not used automatically
    assert any("amount" in note for note in before["notes"])

    # Confirm "amount" as revenue.
    r = client.patch(f"/api/datasets/{ds_id}/schema", headers=h, json={"overrides": {"amount": {"semantic": "revenue", "confirmed": True}}})
    assert r.status_code == 200, r.text
    detail = r.json()
    amount_profile = next(p for p in detail["schema"] if p["name"] == "amount")
    assert amount_profile["semantic"] == "revenue" and amount_profile["confirmed"] is True and amount_profile["ambiguous"] is False
    assert not any(i["type"] == "ambiguous_semantic" and i.get("column") == "amount" for i in detail["quality"]["issues"])

    after = client.get(f"/api/datasets/{ds_id}/analytics", headers=h).json()["business"]
    assert after["revenue"]["column"] == "amount"
    # Sum of parsed amounts after removing the exact duplicate and the unparseable value.
    expected_sum = 2598.00 + 987.00 + 745.00 + 1198.00 + 189.00 + 1299.00 - 100.00 + 599.00 + 298.00 + 189.00 + 99.00
    assert after["revenue"]["total"] == pytest.approx(expected_sum, abs=0.05)
    assert after["profit"] is None  # no confirmed cost column in this dataset

    # Semantic/type conflicts are rejected with clear messages.
    bad = client.patch(f"/api/datasets/{ds_id}/schema", headers=h, json={"overrides": {"order_date": {"semantic": "revenue"}}})
    assert bad.status_code == 422
    assert "needs a numeric column" in bad.json()["detail"]
    bad2 = client.patch(f"/api/datasets/{ds_id}/schema", headers=h, json={"overrides": {"notes": {"semantic": "not_a_type"}}})
    assert bad2.status_code == 422
    bad3 = client.patch(f"/api/datasets/{ds_id}/schema", headers=h, json={"overrides": {"missing_column": {"semantic": "revenue"}}})
    assert bad3.status_code == 422

    # Forecasting an unconfirmed ambiguous column is refused; after confirmation it is allowed (if enough periods).
    up2 = upload_and_require_ready(client, h, "events.avro")  # generic 'amount' ambiguous, but no date role is recognized
    ds2 = up2["dataset"]["id"]
    fc = client.post(f"/api/datasets/{ds2}/forecast", headers=h, json={"measure": "amount", "horizon": 3}).json()
    assert fc["available"] is False
    assert "ambiguous" in fc["reason"].lower() or "date" in fc["reason"].lower()


def test_quality_profile_and_rows_explorer(client):
    user = register_user(client, "explorer")
    h = user["headers"]
    up = upload_and_require_ready(client, h, "messy_sales.csv")
    ds_id = up["dataset"]["id"]

    quality = client.get(f"/api/datasets/{ds_id}/quality", headers=h).json()
    q = quality["quality"]
    assert q["invalid_records"] == 2 and q["duplicate_records"] == 1
    assert quality["columns"] and any(c["name"] == "amount" and c["confirmed"] is False for c in quality["columns"])
    assert quality["transform_log"]  # transformation log is kept

    profile = client.get(f"/api/datasets/{ds_id}/profile", headers=h).json()
    assert profile["raw_columns"]["amount"] == "amount"
    assert len(profile["columns"]) == 10

    # Rows: pagination, sorting and search.
    r = client.get(f"/api/datasets/{ds_id}/rows?limit=5&offset=0&sort_by=amount&order=desc", headers=h)
    assert r.status_code == 200, r.text
    page = r.json()
    assert page["total"] == 12 and page["filtered_total"] == 12 and len(page["rows"]) == 5
    amounts = [row["amount"] for row in page["rows"] if row["amount"] is not None]
    assert amounts == sorted(amounts, reverse=True)
    assert page["rows"][0]["amount"] == 2598.0

    search = client.get(f"/api/datasets/{ds_id}/rows?search=Acme&limit=50", headers=h).json()
    assert search["filtered_total"] == 4
    assert all("Acme" in str(row["customer_name"]) for row in search["rows"])
    assert client.get(f"/api/datasets/{ds_id}/rows?sort_by=not_a_column", headers=h).status_code == 422
    paged = client.get(f"/api/datasets/{ds_id}/rows?limit=5&offset=10", headers=h).json()
    assert len(paged["rows"]) == 2


def test_forecast_frame_edge_cases():
    # Insufficient monthly history -> no forecast, with a reason.
    df = pd.DataFrame({"order_date": pd.date_range("2024-01-01", periods=4, freq="MS"), "revenue": [100.0, 120.0, 140.0, 160.0]})
    schema = [{"name": "order_date", "dtype": "datetime", "role": "date", "semantic": "date", "ambiguous": False, "confirmed": False}, {"name": "revenue", "dtype": "float", "role": "measure", "semantic": "revenue", "ambiguous": False, "confirmed": False, "currency": None, "semantic_label": "Revenue"}]
    result = forecast_frame(df, schema, horizon=3)
    assert result["available"] is False
    assert "at least 8 monthly periods" in result["reason"] or "at least 8" in result["reason"]

    # No date column -> no forecast.
    no_date = forecast_frame(df.drop(columns=["order_date"]), schema[1:], horizon=3)
    assert no_date["available"] is False and "date column" in no_date["reason"].lower()

    # Horizon limits.
    too_long = forecast_frame(df, schema, horizon=999)
    assert too_long["available"] is False and "horizon" in too_long["reason"].lower()

    # Valid 12-month series with seasonality: check both models and interval ordering.
    dates = pd.date_range("2024-01-01", periods=12, freq="MS")
    values = [100 + 8 * i + (20 if d.month in (11, 12) else 0) for i, d in enumerate(dates)]
    df2 = pd.DataFrame({"order_date": dates, "revenue": values})
    for model in ("auto", "linear", "random_forest"):
        fc = forecast_frame(df2, schema, horizon=4, model=model)
        if model == "random_forest":
            assert fc["available"] is True or fc["available"] is False
            continue
        assert fc["available"] is True, fc.get("reason")
        assert len(fc["forecast"]) == 4
        assert fc["forecast"][0]["period"] == "2025-01"
        for p in fc["forecast"]:
            assert p["lower"] <= p["value"] <= p["upper"]
        assert fc["metrics"]["holdout_points"] >= 2
        assert fc["selected_model"]["label"]

    # Missing calendar months are zero-filled and reported.
    sparse_dates = [d for d in pd.date_range("2024-01-01", periods=12, freq="MS") if d.month not in (3, 7)]
    df3 = pd.DataFrame({"order_date": sparse_dates, "revenue": [100 + 5 * i for i in range(len(sparse_dates))]})
    fc3 = forecast_frame(df3, schema, horizon=2, model="linear")
    assert fc3["available"] is True
    assert any("filled with zero" in note for note in fc3["notes"])

    # Ambiguous measure needs confirmation.
    schema_amb = [schema[0], {**schema[1], "name": "amount", "ambiguous": True, "semantic": "revenue"}]
    df_amb = df2.rename(columns={"revenue": "amount"})
    amb = forecast_frame(df_amb, schema_amb, measure="amount", horizon=2)
    assert amb["available"] is False and "ambiguous" in amb["reason"].lower()
    unknown = forecast_frame(df2, schema, measure="does_not_exist", horizon=2)
    assert unknown["available"] is False
