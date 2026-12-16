"""Automated report generation in PDF, Excel, CSV and JSON formats."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from app.analytics.common import to_jsonable
from app.analytics.forecasting import forecast_dataset
from app.analytics.insights import generate_insights
from app.visualization.engine import build_visualizations

PALETTE = ["#2563eb", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6", "#14b8a6", "#f97316"]


def build_report_data(dataset, etl_job: dict[str, Any] | None = None, title: str | None = None) -> dict[str, Any]:
    """Run the analyses needed for a report and return one JSON-serialisable bundle."""
    visual = build_visualizations(dataset)
    analysis = visual["analysis"]
    forecast = forecast_dataset(dataset, horizon=6, model="auto")
    insights = generate_insights(dataset, use_llm=False)
    report_title = title or f"{dataset.name} — Business Analysis Report"
    quality = dataset.quality_json or {}
    business = analysis["business"]
    limitations = list((dataset.extraction_meta or {}).get("limitations", []))
    limitations.extend(business.get("notes", []))
    limitations.extend(forecast.get("limitations", []) if forecast.get("available") else [])
    limitations.extend((dataset.extraction_meta or {}).get("extraction_warnings", []))
    limitations.append("This report is generated automatically from the uploaded data. Verify business decisions against source documents.")
    limitations.append("Statistical associations and forecasts do not prove causation.")
    return to_jsonable(
        {
            "title": report_title,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "dataset": {
                "id": dataset.id,
                "name": dataset.name,
                "original_filename": dataset.original_filename,
                "format": dataset.format,
                "rows": dataset.row_count,
                "columns": dataset.column_count,
                "size_bytes": dataset.size_bytes,
                "created_at": dataset.created_at,
                "source": dataset.source,
            },
            "etl": etl_job or {},
            "quality": quality,
            "kpis": visual["kpis"],
            "kpi_cards": visual["kpis"],
            "statistics": analysis["descriptive"],
            "business": business,
            "outliers": analysis["outliers"],
            "correlations": analysis["correlations"],
            "charts": visual["charts"],
            "insights": insights["insights"],
            "insights_meta": insights["ai"],
            "forecast": forecast,
            "assumptions": [
                "Column types and business meanings are inferred automatically; ambiguous columns are excluded until confirmed.",
                "Amounts are summed only when their currency markers are compatible.",
                "If the dataset is larger than MAX_ANALYSIS_ROWS, the analysis uses the first rows in the analytical file and states this in the limitations.",
            ],
            "limitations": list(dict.fromkeys(limitations)),
        }
    )


# ----------------------------- PDF -----------------------------


def _chart_png(chart: dict[str, Any], output_path: Path) -> bool:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return False
    try:
        ctype = chart.get("type")
        fig, ax = plt.subplots(figsize=(7.2, 3.0), dpi=130)
        if ctype in ("line", "area"):
            data = chart.get("data", [])
            x = list(range(len(data)))
            labels = [str(d.get(chart.get("x_key", "period"))) for d in data]
            if ctype == "area":
                key = chart.get("y_key", "cumulative")
                ax.fill_between(x, [float(d.get(key) or 0) for d in data], color=PALETTE[0], alpha=0.25)
                ax.plot(x, [float(d.get(key) or 0) for d in data], color=PALETTE[0], linewidth=2)
            else:
                for idx, series in enumerate(chart.get("series", [])[:4]):
                    key = series["key"]
                    ys = [d.get(key) for d in data]
                    if any(v is None for v in ys):
                        xs = [i for i, v in enumerate(ys) if v is not None]
                        yy = [float(ys[i]) for i in xs]
                        ax.plot(xs, yy, marker="o", markersize=3, linewidth=2, label=series.get("label", key), color=PALETTE[idx % len(PALETTE)])
                    else:
                        ax.plot(x, [float(v) for v in ys], marker="o", markersize=3, linewidth=2, label=series.get("label", key), color=PALETTE[idx % len(PALETTE)])
                if len(chart.get("series", [])) > 1:
                    ax.legend(frameon=False, fontsize=7)
            step = max(1, len(labels) // 10)
            ax.set_xticks(x[::step])
            ax.set_xticklabels(labels[::step], rotation=35, ha="right", fontsize=7)
        elif ctype in ("bar", "hbar", "donut", "pie"):
            data = sorted([d for d in chart.get("data", []) if isinstance(d.get(chart.get("y_key", "value")), (int, float))], key=lambda d: d.get("value") or 0, reverse=ctop_reverse(ctype))[:8]
            names = [str(d.get("name"))[:18] for d in data]
            values = [float(d.get("value") or 0) for d in data]
            if ctype == "donut" or ctype == "pie":
                ax.pie(values, labels=names, autopct="%1.0f%%", textprops={"fontsize": 7}, colors=PALETTE[: len(values)], wedgeprops={"width": 0.45} if ctype == "donut" else None)
            elif ctype == "hbar":
                data = sorted(data, key=lambda d: d.get("value") or 0)
                ax.barh([str(d.get("name"))[:24] for d in data], [float(d.get("value") or 0) for d in data], color=PALETTE[0])
                ax.tick_params(axis="y", labelsize=7)
            else:
                ax.bar(names, values, color=[PALETTE[i % len(PALETTE)] for i in range(len(values))])
                ax.tick_params(axis="x", labelsize=7, rotation=30)
            ax.grid(axis="y", alpha=0.2)
        else:
            plt.close(fig)
            return False
        ax.set_title(str(chart.get("title", ""))[:80], fontsize=10, loc="left", fontweight="bold")
        ax.spines[["top", "right"]].set_visible(False)
        fig.tight_layout()
        fig.savefig(output_path, bbox_inches="tight", facecolor="white")
        plt.close(fig)
        return True
    except Exception:
        try:
            plt.close("all")
        except Exception:
            pass
        return False


def ctop_reverse(ctype: str) -> bool:
    return ctype in ("bar", "hbar")


def render_pdf(data: dict[str, Any], output_path: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="DFTitle", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=22, leading=27, textColor=colors.HexColor("#0f172a"), alignment=TA_LEFT, spaceAfter=6))
    styles.add(ParagraphStyle(name="DFSub", parent=styles["Normal"], fontSize=10, textColor=colors.HexColor("#475569"), leading=14))
    styles.add(ParagraphStyle(name="DFH1", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=14, leading=18, textColor=colors.HexColor("#0f172a"), spaceBefore=14, spaceAfter=6))
    styles.add(ParagraphStyle(name="DFH2", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=colors.HexColor("#1e3a8a"), spaceBefore=8, spaceAfter=3))
    styles.add(ParagraphStyle(name="DFBody", parent=styles["Normal"], fontSize=9, leading=13, textColor=colors.HexColor("#1f2937"), spaceAfter=4))
    styles.add(ParagraphStyle(name="DFSmall", parent=styles["Normal"], fontSize=7.5, leading=10, textColor=colors.HexColor("#64748b")))
    styles.add(ParagraphStyle(name="DFCell", parent=styles["Normal"], fontSize=8, leading=10.5, textColor=colors.HexColor("#1f2937")))
    styles.add(ParagraphStyle(name="DFCellHead", parent=styles["Normal"], fontSize=8, leading=10.5, fontName="Helvetica-Bold", textColor=colors.white))

    def P(text: Any, style: str = "DFBody") -> Paragraph:
        return Paragraph(escape(str(text)), styles[style])

    def table(rows: list[list[Any]], widths: list[float] | None = None, header: bool = True) -> Table:
        built = []
        for r_idx, row in enumerate(rows):
            built.append([P(cell, "DFCellHead" if header and r_idx == 0 else "DFCell") for cell in row])
        t = Table(built, colWidths=widths, repeatRows=1 if header else 0, hAlign="LEFT")
        commands = [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#e2e8f0")),
        ]
        if header:
            commands.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")))
        if len(rows) > 1:
            commands.append(("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]))
        t.setStyle(TableStyle(commands))
        return t

    def fmt_value(kpi: dict[str, Any]) -> str:
        value = kpi.get("value")
        if value is None:
            return "n/a"
        if kpi.get("format") == "currency":
            return f"{kpi.get('currency') or ''} {float(value):,.2f}".strip()
        if kpi.get("format") == "percent":
            return f"{float(value):.2f}%"
        try:
            return f"{float(value):,.2f}" if abs(float(value) - round(float(value))) > 1e-9 else f"{int(round(float(value))):,}"
        except Exception:
            return str(value)

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.drawString(18 * mm, 10 * mm, "DataFusion AI — Automated Business Analysis Report")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(output_path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm, title=data.get("title", "DataFusion AI Report"), author="DataFusion AI")
    story: list[Any] = []
    ds = data["dataset"]
    story.append(P("DataFusion AI", "DFSub"))
    story.append(P(data.get("title", "Business Analysis Report"), "DFTitle"))
    story.append(P(f"Generated {str(data.get('generated_at', ''))[:19].replace('T', ' ')} UTC", "DFSub"))
    story.append(Spacer(1, 10))

    story.append(P("1. Dataset and processing summary", "DFH1"))
    etl = data.get("etl") or {}
    info_rows = [
        ["Attribute", "Value"],
        ["Dataset", ds["name"]],
        ["Source file", ds.get("original_filename") or "Generated dataset"],
        ["Detected format", str(ds.get("format", "")).upper()],
        ["Cleaned records", f"{int(ds.get('rows') or 0):,}"],
        ["Columns", str(ds.get("columns") or 0)],
        ["ETL status", etl.get("status", "n/a")],
        ["Rows extracted / loaded", f"{etl.get('rows_extracted', 'n/a')} / {etl.get('rows_loaded', 'n/a')}"],
        ["Duplicate records removed", str(etl.get("duplicate_records", "n/a"))],
        ["Invalid records (at least one invalid cell)", str(etl.get("invalid_records", "n/a"))],
        ["Processing time", f"{etl.get('duration_ms')} ms" if etl.get("duration_ms") is not None else "n/a"],
    ]
    story.append(table(info_rows, [150, 310]))
    story.append(Spacer(1, 6))

    story.append(P("2. Key performance indicators", "DFH1"))
    kpis = data.get("kpis", [])
    if kpis:
        kpi_rows = [["Indicator", "Value", "How it was calculated"]]
        for k in kpis:
            kpi_rows.append([k["label"], fmt_value(k), k.get("description", "")])
        story.append(table(kpi_rows, [130, 100, 230]))
    else:
        story.append(P("No KPI was calculated from the available columns."))

    story.append(P("3. Data quality", "DFH1"))
    q = data.get("quality", {})
    story.append(P(f"Quality score: {q.get('score', 'n/a')} / 100 (grade {q.get('grade', 'n/a')}). {q.get('method', '')}"))
    dims = q.get("dimensions", {})
    dim_rows = [["Dimension", "Score", "Weight"]]
    weights = q.get("weights", {})
    for name, value in dims.items():
        dim_rows.append([name.replace("_", " ").title(), f"{value}%", f"{int(weights.get(name, 0) * 100)}%"])
    story.append(table(dim_rows, [180, 100, 100]))
    issues = q.get("issues", [])
    if issues:
        story.append(Spacer(1, 6))
        story.append(P(f"Data-quality findings ({len(issues)})", "DFH2"))
        for issue in issues[:18]:
            story.append(P(f"• [{str(issue.get('severity', 'info')).upper()}] {issue.get('message', '')}", "DFBody"))
        if len(issues) > 18:
            story.append(P(f"…and {len(issues) - 18} more finding(s). See the Data Quality page in the application.", "DFSmall"))

    story.append(PageBreak())
    story.append(P("4. Statistical analysis", "DFH1"))
    numeric = data.get("statistics", {}).get("numeric", [])
    if numeric:
        stat_rows = [["Column", "Count", "Mean", "Median", "Min", "Max", "Std. dev.", "P90"]]
        for s in numeric[:14]:
            def n(v):
                return "n/a" if v is None else f"{float(v):,.2f}"
            stat_rows.append([s["column"], str(s["count"]), n(s["mean"]), n(s["median"]), n(s["min"]), n(s["max"]), n(s["std_dev"]), n(s["p90"])])
        story.append(table(stat_rows, [100, 40, 55, 55, 55, 55, 55, 55]))
        if len(numeric) > 14:
            story.append(P(f"{len(numeric) - 14} additional numeric column(s) are available in the Excel and JSON exports.", "DFSmall"))
        story.append(P("Missing values, unique counts and percentiles are listed in the Excel export (Statistics sheet).", "DFSmall"))
    else:
        story.append(P("No numeric columns were found for descriptive statistics."))
    outliers = data.get("outliers", [])
    if outliers:
        story.append(P("Outliers (IQR method)", "DFH2"))
        out_rows = [["Column", "Outliers", "Share", "Lower bound", "Upper bound"]]
        for o in outliers[:10]:
            out_rows.append([o["label"], str(o["outlier_count"]), f"{o['outlier_pct']}%", f"{o['lower_bound']:,.2f}", f"{o['upper_bound']:,.2f}"])
        story.append(table(out_rows, [140, 70, 60, 95, 95]))

    story.append(P("5. Business performance analysis", "DFH1"))
    business = data.get("business", {})
    lines: list[str] = []
    if business.get("revenue"):
        lines.append(f"• Revenue: {business['revenue']['label']} totals {business['revenue']['total']:,.2f} ({(business['revenue'].get('currency') or 'currency not specified')}) across {business['revenue']['count']} values.")
    if business.get("expenses"):
        lines.append(f"• Expenses: {business['expenses']['label']} totals {business['expenses']['total']:,.2f} ({(business['expenses'].get('currency') or 'currency not specified')}).")
    if business.get("profit"):
        lines.append(f"• Profit: {business['profit']['value']:,.2f} ({business['profit'].get('source')}; {business['profit'].get('formula', '')}).")
    if business.get("profit_margin") is not None:
        lines.append(f"• Profit margin: {business['profit_margin']:.2f}% of revenue.")
    if business.get("growth"):
        g = business["growth"]
        lines.append(f"• Growth: {g['overall_growth_pct']:+.2f}% from {g['first_period']} to {g['last_period']}; latest month change {g['latest_growth_pct'] if g['latest_growth_pct'] is not None else 'n/a'}%.")
    for note in business.get("notes", []):
        lines.append(f"• Note: {note}")
    if not lines:
        lines.append("• Only descriptive statistics could be calculated from the available fields.")
    for line in lines:
        story.append(P(line))
    for key, heading in (("products", "Product performance"), ("categories", "Category performance"), ("regions", "Regional performance"), ("customers", "Customer performance")):
        b = business.get(key)
        if not b or not b.get("rows"):
            continue
        story.append(P(heading, "DFH2"))
        metric_label = b["metric_label"]
        rows = [["Group", "Records", metric_label, "Share"]]
        for r in b["rows"][:8]:
            rows.append([str(r["name"])[:40], str(r["count"]), f"{float(r['metric_value'] or 0):,.2f}", f"{r['share_pct']:.1f}%" if r.get("share_pct") is not None else "n/a"])
        story.append(table(rows, [200, 70, 110, 70]))

    story.append(PageBreak())
    story.append(P("6. Visual analysis", "DFH1"))
    charts = [c for c in data.get("charts", []) if c.get("type") in ("line", "bar", "hbar", "donut", "area") and c.get("data")]
    if not charts:
        story.append(P("No chart could be generated for this dataset."))
    import tempfile

    temp_dir = Path(tempfile.mkdtemp(prefix="df_report_"))
    try:
        shown = 0
        for chart in charts[:5]:
            img_path = temp_dir / f"chart_{shown}.png"
            if _chart_png(chart, img_path) and img_path.exists() and img_path.stat().st_size > 1000:
                story.append(P(chart.get("title", "Chart"), "DFH2"))
                # Pass the PNG bytes in memory so the image survives temp-file cleanup after doc.build().
                img = Image(io.BytesIO(img_path.read_bytes()), width=165 * mm, height=69 * mm, kind="proportional")
                story.append(img)
                if chart.get("subtitle"):
                    story.append(P(chart["subtitle"], "DFSmall"))
                story.append(Spacer(1, 6))
                shown += 1
        if shown == 0:
            story.append(P("Chart images could not be rendered in this environment. The Excel and JSON exports include the complete chart data."))
    finally:
        import shutil

        shutil.rmtree(temp_dir, ignore_errors=True)

    story.append(PageBreak())
    story.append(P("7. Key findings and recommendations", "DFH1"))
    category_titles = {"summary": "Summary", "positive": "Positive trend", "negative": "Risk / negative trend", "anomaly": "Anomaly", "opportunity": "Opportunity", "recommendation": "Recommendation"}
    for insight in data.get("insights", []):
        story.append(P(f"[{category_titles.get(insight.get('category'), insight.get('category', 'Finding'))}] {insight.get('title', '')}", "DFH2"))
        story.append(P(insight.get("body", "")))
        if insight.get("evidence"):
            story.append(P("Evidence: " + " | ".join(str(e) for e in insight["evidence"]), "DFSmall"))
        story.append(Spacer(1, 2))

    story.append(P("8. Forecast (when sufficient history exists)", "DFH1"))
    forecast = data.get("forecast", {})
    if forecast.get("available"):
        measure = forecast["measure"]
        story.append(P(f"Measure: {measure['label']} ('{measure['column']}'), monthly sum, horizon {forecast['horizon']} month(s). Selected model: {forecast['selected_model']['label']}. {forecast['selected_model'].get('reason', '')}"))
        metrics = forecast.get("metrics", {})
        m_rows = [["MAE", "RMSE", "MAPE", "Holdout points"], [f"{metrics.get('mae')} ", f"{metrics.get('rmse')}", f"{metrics.get('mape')}%" if metrics.get("mape") is not None else "n/a", str(metrics.get("holdout_points", "n/a"))]]
        story.append(table(m_rows, [110, 110, 110, 120]))
        f_rows = [["Forecast period", "Predicted value", "Lower bound", "Upper bound"]]
        for point in forecast.get("forecast", []):
            f_rows.append([point["period"], f"{point['value']:,.2f}", f"{point['lower']:,.2f}", f"{point['upper']:,.2f}"])
        story.append(Spacer(1, 4))
        story.append(table(f_rows, [110, 110, 110, 120]))
        for note in forecast.get("notes", []):
            story.append(P(note, "DFSmall"))
    else:
        story.append(P(f"Forecast not generated: {forecast.get('reason', 'insufficient historical data')}"))

    story.append(P("9. Limitations and assumptions", "DFH1"))
    for item in data.get("limitations", []):
        story.append(P(f"• {item}", "DFBody"))
    for item in data.get("assumptions", []):
        story.append(P(f"• {item}", "DFBody"))

    doc.build(story, onFirstPage=footer, onLaterPages=footer)


# ----------------------------- Excel / CSV / JSON -----------------------------


def render_xlsx(data: dict[str, Any], output_path: Path) -> None:
    import pandas as pd
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        ds = data["dataset"]
        etl = data.get("etl") or {}
        q = data.get("quality", {})
        summary_rows = [
            ("Report title", data.get("title")),
            ("Generated at (UTC)", str(data.get("generated_at", ""))[:19].replace("T", " ")),
            ("Dataset", ds["name"]),
            ("Source file", ds.get("original_filename") or ""),
            ("Detected format", str(ds.get("format", "")).upper()),
            ("Cleaned records", ds.get("rows")),
            ("Columns", ds.get("columns")),
            ("ETL status", etl.get("status", "n/a")),
            ("Rows extracted", etl.get("rows_extracted", "n/a")),
            ("Rows loaded", etl.get("rows_loaded", "n/a")),
            ("Duplicate records removed", etl.get("duplicate_records", "n/a")),
            ("Invalid records", etl.get("invalid_records", "n/a")),
            ("Processing duration (ms)", etl.get("duration_ms", "n/a")),
            ("Quality score", q.get("score")),
            ("Quality grade", q.get("grade")),
            ("Completeness %", q.get("dimensions", {}).get("completeness")),
            ("Validity %", q.get("dimensions", {}).get("validity")),
            ("Uniqueness %", q.get("dimensions", {}).get("uniqueness")),
            ("Consistency %", q.get("dimensions", {}).get("consistency")),
            ("Forecast model", (data.get("forecast") or {}).get("selected_model", {}).get("label", "Not generated") if (data.get("forecast") or {}).get("available") else "Not generated"),
        ]
        pd.DataFrame(summary_rows, columns=["Attribute", "Value"]).to_excel(writer, sheet_name="Summary", index=False)
        pd.DataFrame(data.get("kpis", []), columns=["key", "label", "value", "format", "currency", "description"]).to_excel(writer, sheet_name="KPIs", index=False)
        stats = data.get("statistics", {})
        pd.DataFrame(stats.get("numeric", [])).to_excel(writer, sheet_name="Statistics", index=False)
        pd.DataFrame(stats.get("categorical", [])).to_excel(writer, sheet_name="Categories Stats", index=False)

        business = data.get("business", {})
        breakdown_rows = []
        for key in ("categories", "products", "regions", "customers", "expense_distribution"):
            b = business.get(key)
            if not b:
                continue
            for r in b.get("rows", []):
                breakdown_rows.append({"analysis": key, "column": b["column"], "metric": b["metric_label"], "group": r["name"], "records": r["count"], "metric_value": r["metric_value"], "revenue": r.get("revenue"), "expenses": r.get("expenses"), "quantity": r.get("quantity"), "share_pct": r.get("share_pct")})
        pd.DataFrame(breakdown_rows, columns=["analysis", "column", "metric", "group", "records", "metric_value", "revenue", "expenses", "quantity", "share_pct"]).to_excel(writer, sheet_name="Business Breakdowns", index=False)
        time_rows = business.get("time_series", [])
        pd.DataFrame(time_rows).to_excel(writer, sheet_name="Time Series", index=False)

        insights = []
        for i in data.get("insights", []):
            insights.append({"category": i.get("category"), "title": i.get("title"), "finding": i.get("body"), "evidence": " | ".join(str(e) for e in i.get("evidence", [])), "confidence": i.get("confidence")})
        pd.DataFrame(insights, columns=["category", "title", "finding", "evidence", "confidence"]).to_excel(writer, sheet_name="Insights", index=False)

        forecast = data.get("forecast", {})
        if forecast.get("available"):
            f_rows = [{"period": p["period"], "value": p["value"], "lower": p["lower"], "upper": p["upper"], "type": "forecast"} for p in forecast["forecast"]]
            h_rows = [{"period": p["period"], "value": p["value"], "lower": None, "upper": None, "type": "actual"} for p in forecast["history"]]
            pd.DataFrame(h_rows + f_rows).to_excel(writer, sheet_name="Forecast", index=False)
            pd.DataFrame(forecast.get("models_evaluated", [])).to_excel(writer, sheet_name="Forecast Models", index=False)
        else:
            pd.DataFrame([{"reason": forecast.get("reason", "Forecast not generated")}]).to_excel(writer, sheet_name="Forecast", index=False)

        corr = data.get("correlations")
        if corr:
            pd.DataFrame(corr["matrix"], index=corr["columns"], columns=corr["columns"]).to_excel(writer, sheet_name="Correlations")
        pd.DataFrame([{"issue": i.get("message"), "severity": i.get("severity"), "column": i.get("column"), "type": i.get("type")} for i in q.get("issues", [])]).to_excel(writer, sheet_name="Data Quality Issues", index=False)
        pd.DataFrame([{"limitation": item} for item in data.get("limitations", []) + data.get("assumptions", [])]).to_excel(writer, sheet_name="Limitations", index=False)

        # Format workbooks: header styling, freeze panes and readable column widths.
        for ws in writer.book.worksheets:
            ws.freeze_panes = "A2"
            header_fill = PatternFill("solid", fgColor="1E3A8A")
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = header_fill
                cell.alignment = Alignment(vertical="center", wrap_text=True)
            for column_cells in ws.columns:
                max_len = 0
                for cell in list(column_cells)[:200]:
                    text = "" if cell.value is None else str(cell.value)
                    max_len = max(max_len, min(len(text), 80))
                ws.column_dimensions[get_column_letter(column_cells[0].column)].width = max(10, min(55, max_len + 2))


def render_csv(data: dict[str, Any], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(["section", "item", "value", "detail"])
        ds, etl, q = data["dataset"], data.get("etl") or {}, data.get("quality", {})
        writer.writerow(["dataset", "name", ds["name"], ds.get("original_filename", "")])
        writer.writerow(["dataset", "format", str(ds.get("format", "")).upper(), ""])
        writer.writerow(["dataset", "rows", ds.get("rows"), ""])
        writer.writerow(["dataset", "columns", ds.get("columns"), ""])
        writer.writerow(["generated_at", "timestamp", data.get("generated_at"), ""])
        for key in ("status", "rows_extracted", "rows_loaded", "duplicate_records", "invalid_records", "duration_ms"):
            writer.writerow(["etl", key, etl.get(key, ""), ""])
        writer.writerow(["quality", "score", q.get("score"), f"grade {q.get('grade', 'n/a')}"])
        for name, value in q.get("dimensions", {}).items():
            writer.writerow(["quality", name, value, "percent"])
        for issue in q.get("issues", []):
            writer.writerow(["quality_issue", issue.get("type"), issue.get("severity"), issue.get("message")])
        for k in data.get("kpis", []):
            writer.writerow(["kpi", k.get("label"), k.get("value"), k.get("description", "")])
        for s in data.get("statistics", {}).get("numeric", []):
            writer.writerow(["statistic", s["column"], s.get("mean"), json.dumps({k: s.get(k) for k in ("count", "sum", "median", "mode", "min", "max", "std_dev", "variance", "p25", "p75", "p90", "p95", "missing", "unique")}, default=str)])
        business = data.get("business", {})
        for key in ("categories", "products", "regions", "customers", "expense_distribution"):
            b = business.get(key)
            if not b:
                continue
            for r in b.get("rows", []):
                writer.writerow([f"breakdown_{key}", r["name"], r.get("metric_value"), f"metric={b['metric_label']}; count={r['count']}; share_pct={r.get('share_pct')}"])
        for point in business.get("time_series", []):
            for key, value in point.items():
                if key == "period":
                    continue
                writer.writerow(["time_series", f"{point['period']} {key}", value, ""])
        for i in data.get("insights", []):
            writer.writerow(["insight", i.get("title"), i.get("category"), f"{i.get('body')} | Evidence: {' | '.join(str(e) for e in i.get('evidence', []))}"])
        forecast = data.get("forecast", {})
        if forecast.get("available"):
            for p in forecast.get("forecast", []):
                writer.writerow(["forecast", p["period"], p["value"], f"lower={p['lower']}; upper={p['upper']}; model={forecast['selected_model']['label']}"])
        for item in data.get("limitations", []) + data.get("assumptions", []):
            writer.writerow(["limitation", "", "", item])


def render_json(data: dict[str, Any], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


RENDERERS = {"pdf": render_pdf, "xlsx": render_xlsx, "csv": render_csv, "json": render_json}
