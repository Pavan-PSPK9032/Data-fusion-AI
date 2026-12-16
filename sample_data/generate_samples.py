"""Generate deterministic sample business datasets for DataFusion AI demos and tests.

Run from the project root:
    backend/.venv/Scripts/python.exe sample_data/generate_samples.py
"""
from __future__ import annotations

import csv
import json
import random
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parent
random.seed(42)

PRODUCTS = [
    ("Laptop Pro 14", "Electronics", 1299.0),
    ("Wireless Earbuds", "Electronics", 149.0),
    ("Office Chair", "Furniture", 329.0),
    ("Standing Desk", "Furniture", 599.0),
    ("Coffee Maker", "Appliances", 189.0),
    ("Blender X2", "Appliances", 99.0),
]
REGIONS = ["North", "South", "East", "West"]
SEASON = {1: 0.92, 2: 0.9, 3: 1.0, 4: 0.97, 5: 1.02, 6: 1.0, 7: 0.95, 8: 0.96, 9: 1.03, 10: 1.06, 11: 1.22, 12: 1.35}


def money(value: float) -> str:
    return f"{value:.2f}"


def gen_sales():
    rows = []
    order = 10000
    start = date(2024, 1, 1)
    total_months = 18
    customer_ids = [f"C{i:03d}" for i in range(1, 13)]
    for m in range(total_months):
        year = start.year + (start.month - 1 + m) // 12
        month = (start.month - 1 + m) % 12 + 1
        trend = 1 + 0.012 * m
        season = SEASON[month]
        for _ in range(18):
            order += 1
            day = random.randint(1, 27)
            d = date(year, month, day)
            product, category, base_price = random.choice(PRODUCTS)
            region = random.choice(REGIONS)
            customer_id = random.choice(customer_ids)
            qty = random.randint(1, 6)
            price = round(base_price * random.uniform(0.94, 1.06), 2)
            revenue = round(qty * price * trend * season, 2)
            cost = round(revenue * random.uniform(0.58, 0.74), 2)
            rows.append(
                {
                    "order_id": f"ORD-{order}",
                    "order_date": d.isoformat(),
                    "customer_id": customer_id,
                    "product": product,
                    "category": category,
                    "region": region,
                    "quantity": qty,
                    "unit_price": money(price),
                    "revenue": money(revenue),
                    "cost": money(cost),
                    "sales_channel": random.choice(["Online", "Retail", "Partner"]),
                }
            )
    rows.sort(key=lambda r: r["order_date"])
    with (OUT / "sales_clean.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        # Insert two exact duplicate rows to demonstrate de-duplication.
        data = rows + [dict(rows[3]), dict(rows[10])]
        writer.writerows(data)
    print(f"sales_clean.csv: {len(data)} rows (2 duplicates)")


def gen_customers():
    segments = ["Enterprise", "SMB", "Consumer"]
    cities = [("Austin", "USA"), ("Berlin", "Germany"), ("Mumbai", "India"), ("Toronto", "Canada"), ("London", "UK"), ("Sydney", "Australia")]
    customers = []
    for i in range(1, 13):
        city, country = cities[(i - 1) % len(cities)]
        customers.append(
            {
                "customer_id": f"C{i:03d}",
                "customer_name": f"Customer {i:02d}",
                "segment": segments[i % 3],
                "email": f"customer{i:02d}@example.com",
                "signup_date": (date(2023, 1, 5) + timedelta(days=27 * i)).isoformat(),
                "loyalty_tier": random.choice(["Gold", "Silver", "Bronze"]),
                "address": {"city": city, "country": country},
            }
        )
    (OUT / "customers.json").write_text(json.dumps({"customers": customers}, indent=2), encoding="utf-8")
    print(f"customers.json: {len(customers)} customers (nested address)")


def gen_expenses():
    categories = [("Rent", 2400, 40), ("Salaries", 5200, 180), ("Marketing", 1500, 500), ("Logistics", 900, 220)]
    vendors = {"Rent": "City Properties", "Salaries": "Payroll Inc", "Marketing": "AdSpend Co", "Logistics": "SwiftShip"}
    rows = []
    start = date(2024, 1, 1)
    for m in range(18):
        year = start.year + m // 12
        month = m % 12 + 1
        for cat, base, variation in categories:
            growth = 1 + 0.02 * m
            amount = round((base + random.uniform(-variation, variation)) * growth, 2)
            rows.append({"month": f"{year:04d}-{month:02d}-01", "expense_category": cat, "expense_amount": money(amount), "vendor": vendors[cat], "payment_method": random.choice(["Card", "Bank Transfer"])})
    with (OUT / "expenses.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"expenses.csv: {len(rows)} rows")


def gen_messy():
    header = ["order_id", "order_date", "customer_name", "product", "category", "region", "quantity", "unit_price", "amount", "notes"]
    rows = [
        ["M001", "2024-01-05", "Acme Corp", "Laptop Pro 14", "Electronics", "North", "2", "$1,299.00", "$2,598.00", "paid"],
        ["M002", "2024-01-12", "Beta LLC", "Office Chair", "Furniture", "South", "3", "329.00", "987.00", "paid"],
        ["M003", "2024-02-03", "Acme Corp", "Wireless Earbuds", "Electronics", "North", "5", "$149.00", "$745.00", ""],
        ["M004", "2024-02-14", "Gamma Inc", "Standing Desk", "Furniture", "East", "N/A", "599.00", "1,198.00", "qty to confirm"],
        ["M005", "2024/13/45", "Delta Co", "Coffee Maker", "Appliances", "West", "1", "$189.00", "$189.00", "bad date"],
        ["M006", "2024-03-02", "Beta LLC", "Blender X2", "Appliances", "South", "4", "$99.00", "not available", "bad amount"],
        ["M007", "2024-03-15", "Acme Corp", "Laptop Pro 14", "Electronics", "North", "1", "1.299,00", "1.299,00", "european format"],
        ["M008", "2024-04-01", "Echo Ltd", "Office Chair", "Furniture", "East", "2", "$329.00", "($100.00)", "refund adjustment"],
        ["M009", "2024-04-18", "Foxtrot GmbH", "Standing Desk", "Furniture", "West", "-1", "599.00", "599.00", "return"],
        ["M010", "2024-05-06", "Acme Corp", "Wireless Earbuds", "Electronics", "North", "2", "$149.00", "$298.00", ""],
        ["M011", "2024-05-20", "Gamma Inc", "Coffee Maker", "Appliances", "East", "", "189.00", "189.00", ""],
        ["M012", "2024-06-11", "Beta LLC", "Blender X2", "Appliances", "South", "1", "$99.00", "$99.00", ""],
    ]
    rows.append(list(rows[1]))  # exact duplicate of M002
    with (OUT / "messy_sales.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)
    print(f"messy_sales.csv: {len(rows)} rows (duplicates, missing, invalid dates, currency formats, ambiguous amount)")


def gen_inventory():
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Inventory"
    ws.append(["product", "stock_qty", "reorder_level", "warehouse", "last_counted"])
    stock = [("Laptop Pro 14", 42, 20, "WH-A", "2025-05-01"), ("Wireless Earbuds", 8, 25, "WH-A", "2025-05-01"), ("Office Chair", 65, 30, "WH-B", "2025-05-02"), ("Standing Desk", 12, 15, "WH-B", "2025-05-02"), ("Coffee Maker", 0, 10, "WH-A", "2025-05-03"), ("Blender X2", -3, 12, "WH-C", "2025-05-03")]
    for row in stock:
        ws.append(row)
    ws2 = wb.create_sheet("Suppliers")
    ws2.append(["supplier_id", "supplier_name", "lead_time_days", "country"])
    ws2.append(["S01", "Nordic Parts", 14, "Sweden"])
    ws2.append(["S02", "Pacific Components", 21, "Vietnam"])
    ws2.append(["S03", "Metro Wholesale", 7, "USA"])
    wb.save(OUT / "inventory.xlsx")
    print("inventory.xlsx: sheets Inventory (6 rows) and Suppliers (3 rows)")

    # ODS version of the Inventory sheet
    try:
        import pandas as pd

        df = pd.read_excel(OUT / "inventory.xlsx", sheet_name="Inventory")
        df.to_excel(OUT / "inventory.ods", sheet_name="Inventory", index=False, engine="odf")
        print("inventory.ods: created")
    except Exception as exc:
        print(f"inventory.ods skipped: {exc}")

    # Legacy XLS version via xlwt (optional dev package)
    try:
        import xlwt

        book = xlwt.Workbook()
        sheet = book.add_sheet("Inventory")
        with (OUT / "inventory.xlsx").open("rb") as _:
            pass
        wb2 = openpyxl.load_workbook(OUT / "inventory.xlsx", read_only=True)
        for r_idx, row in enumerate(wb2["Inventory"].iter_rows(values_only=True)):
            for c_idx, value in enumerate(row):
                sheet.write(r_idx, c_idx, value if not isinstance(value, datetime) else value.isoformat())
        book.save(str(OUT / "inventory.xls"))
        wb2.close()
        print("inventory.xls: created")
    except Exception as exc:
        print(f"inventory.xls skipped (install xlwt to generate): {exc}")


def gen_pdf():
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    doc = SimpleDocTemplate(str(OUT / "monthly_report.pdf"), pagesize=A4, title="Monthly Sales Report")
    story = [Paragraph("Monthly Sales Report — H1 2025", styles["Title"]), Spacer(1, 8), Paragraph("Prepared by the sales operations team. Figures are in USD unless stated otherwise.", styles["Normal"]), Spacer(1, 12)]
    rows = [["month", "product", "units_sold", "revenue"]] + [
        ["2025-01", "Laptop Pro 14", 24, "31,176.00"],
        ["2025-01", "Office Chair", 31, "10,199.00"],
        ["2025-02", "Laptop Pro 14", 27, "35,073.00"],
        ["2025-02", "Office Chair", 28, "9,212.00"],
        ["2025-03", "Laptop Pro 14", 22, "28,578.00"],
        ["2025-03", "Office Chair", 35, "11,515.00"],
        ["2025-04", "Laptop Pro 14", 30, "38,970.00"],
        ["2025-04", "Office Chair", 33, "10,857.00"],
        ["2025-05", "Laptop Pro 14", 26, "33,774.00"],
        ["2025-05", "Office Chair", 36, "11,844.00"],
        ["2025-06", "Laptop Pro 14", 29, "37,671.00"],
        ["2025-06", "Office Chair", 34, "11,186.00"],
    ]
    table = Table(rows, colWidths=[80, 150, 80, 110])
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
    story.append(table)
    story.append(Spacer(1, 14))
    story.append(Paragraph("Summary: Laptop Pro 14 remained the largest revenue contributor in every month. Office Chair units were stable. No refunds are included in this report.", styles["Normal"]))
    doc.build(story)
    print("monthly_report.pdf: 1-page PDF with a 12-row table")


def gen_docx():
    import docx

    document = docx.Document()
    document.add_heading("Employee Compensation Summary 2025", level=1)
    document.add_paragraph("This document lists the current employees of the company and their annual base salary.")
    table = document.add_table(rows=1, cols=5)
    for i, title in enumerate(["employee_id", "employee_name", "department", "annual_salary", "hire_date"]):
        table.rows[0].cells[i].text = title
    employees = [("E001", "Aarav Sharma", "Engineering", 98000, "2021-04-12"), ("E002", "Maya Chen", "Data", 105000, "2020-09-01"), ("E003", "Liam O'Brien", "Sales", 76000, "2022-01-17"), ("E004", "Sofia Rossi", "Marketing", 71000, "2023-03-06"), ("E005", "Noah Williams", "Engineering", 112000, "2019-11-25"), ("E006", "Aisha Khan", "Operations", 68000, "2024-02-19")]
    for row in employees:
        cells = table.add_row().cells
        for i, value in enumerate(row):
            cells[i].text = str(value)
    document.save(str(OUT / "employees.docx"))
    print(f"employees.docx: {len(employees)} rows")


def gen_xml_html():
    xml = ['<?xml version="1.0" encoding="UTF-8"?>', "<feedback>"]
    comments = ["Fast delivery and good packaging.", "Setup was confusing but support helped.", "Excellent value for the price.", "The item arrived scratched.", "Would buy again.", "Delivery was late by three days."]
    for i in range(1, 13):
        rating = [5, 4, 3, 2, 5, 4, 1, 5, 4, 3, 5, 2][i - 1]
        xml.append(f"  <entry><id>FB{i:03d}</id><customer_id>C{(i % 12) + 1:03d}</customer_id><product>{PRODUCTS[i % 6][0]}</product><rating>{rating}</rating><channel>{'Email' if i % 2 else 'Web'}</channel><comment>{comments[i % 6]}</comment></entry>")
    xml.append("</feedback>")
    (OUT / "feedback.xml").write_text("\n".join(xml), encoding="utf-8")
    print("feedback.xml: 12 feedback entries")

    html = """<!doctype html><html><head><title>Website Visits</title></head><body>
<h1>Website Traffic — Weekly Summary</h1>
<p>Weekly visits by channel.</p>
<table><thead><tr><th>week_start</th><th>channel</th><th>visits</th><th>signups</th><th>conversion_rate</th></tr></thead><tbody>
<tr><td>2025-04-07</td><td>Organic</td><td>4120</td><td>164</td><td>3.98</td></tr>
<tr><td>2025-04-07</td><td>Paid</td><td>2380</td><td>71</td><td>2.98</td></tr>
<tr><td>2025-04-14</td><td>Organic</td><td>4380</td><td>181</td><td>4.13</td></tr>
<tr><td>2025-04-14</td><td>Paid</td><td>2510</td><td>84</td><td>3.35</td></tr>
<tr><td>2025-04-21</td><td>Organic</td><td>4010</td><td>156</td><td>3.89</td></tr>
<tr><td>2025-04-21</td><td>Paid</td><td>2240</td><td>62</td><td>2.77</td></tr>
<tr><td>2025-04-28</td><td>Organic</td><td>4690</td><td>203</td><td>4.33</td></tr>
<tr><td>2025-04-28</td><td>Paid</td><td>2660</td><td>92</td><td>3.46</td></tr>
</tbody></table></body></html>"""
    (OUT / "website_visits.html").write_text(html, encoding="utf-8")
    print("website_visits.html: 8 rows")


def gen_bigdata():
    import pandas as pd
    import pyarrow as pa
    import pyarrow.orc as orc
    import pyarrow.parquet as pq
    from fastavro import writer as avro_writer

    products = pd.DataFrame(
        [
            {"product_id": "P001", "product": "Laptop Pro 14", "category": "Electronics", "list_price": 1299.0, "launch_year": 2023, "weight_kg": 1.4, "active": True},
            {"product_id": "P002", "product": "Wireless Earbuds", "category": "Electronics", "list_price": 149.0, "launch_year": 2022, "weight_kg": 0.05, "active": True},
            {"product_id": "P003", "product": "Office Chair", "category": "Furniture", "list_price": 329.0, "launch_year": 2021, "weight_kg": 14.2, "active": True},
            {"product_id": "P004", "product": "Standing Desk", "category": "Furniture", "list_price": 599.0, "launch_year": 2022, "weight_kg": 27.5, "active": True},
            {"product_id": "P005", "product": "Coffee Maker", "category": "Appliances", "list_price": 189.0, "launch_year": 2020, "weight_kg": 3.1, "active": False},
            {"product_id": "P006", "product": "Blender X2", "category": "Appliances", "list_price": 99.0, "launch_year": 2024, "weight_kg": 2.3, "active": True},
        ]
    )
    table = pa.Table.from_pandas(products, preserve_index=False)
    pq.write_table(table, OUT / "products.parquet", compression="zstd")
    orc.write_table(table, OUT / "products.orc")
    print("products.parquet and products.orc: 6 rows")

    schema = {
        "type": "record",
        "name": "Event",
        "fields": [
            {"name": "event_id", "type": "string"},
            {"name": "user_id", "type": "string"},
            {"name": "event_type", "type": "string"},
            {"name": "event_time", "type": "string"},
            {"name": "amount", "type": ["null", "double"], "default": None},
        ],
    }
    events = []
    base = datetime(2025, 1, 1, 9, 0, 0)
    for i in range(1, 41):
        events.append({"event_id": f"EV{i:04d}", "user_id": f"U{(i % 8) + 1:03d}", "event_type": ["view", "add_to_cart", "purchase"][i % 3], "event_time": (base + timedelta(hours=7 * i)).isoformat(), "amount": round(20.0 + (i % 7) * 15.5, 2) if i % 3 == 2 else None})
    with (OUT / "events.avro").open("wb") as fh:
        avro_writer(fh, schema, events)
    print("events.avro: 40 rows")


def gen_sql():
    sql_lines = [
        "-- Sample SQL dump for DataFusion AI",
        "CREATE TABLE invoices (invoice_id INT, customer_id VARCHAR(10), invoice_date DATE, total DECIMAL(10,2), status VARCHAR(20));",
        "INSERT INTO invoices (invoice_id, customer_id, invoice_date, total, status) VALUES (1001, 'C001', '2025-01-15', 2598.00, 'paid'), (1002, 'C002', '2025-01-18', 987.00, 'paid'), (1003, 'C003', '2025-02-02', 745.00, 'pending'), (1004, 'C001', '2025-02-11', 1198.00, 'paid');",
        "INSERT INTO invoices (invoice_id, customer_id, invoice_date, total, status) VALUES (1005, 'C004', '2025-03-05', 189.00, 'paid'), (1006, 'C005', '2025-03-22', NULL, 'cancelled'), (1007, 'C002', '2025-04-01', 599.00, 'paid');",
    ]
    (OUT / "invoices.sql").write_text("\n".join(sql_lines), encoding="utf-8")
    print("invoices.sql: 7 rows")

    db_path = OUT / "shipments.sqlite"
    db_path.unlink(missing_ok=True)
    con = sqlite3.connect(db_path)
    con.execute("CREATE TABLE shipments (shipment_id INTEGER, order_id TEXT, carrier TEXT, ship_date TEXT, weight_kg REAL, freight_cost REAL)")
    rows = [(f"SH{2000 + i}", f"ORD-{10000 + i * 3}", ["DHL", "UPS", "FedEx"][i % 3], (date(2025, 1, 3) + timedelta(days=4 * i)).isoformat(), round(1.2 + (i % 8) * 0.9, 2), round(12.5 + (i % 8) * 3.1, 2)) for i in range(1, 21)]
    con.executemany("INSERT INTO shipments VALUES (?, ?, ?, ?, ?, ?)", rows)
    con.commit()
    con.close()
    print("shipments.sqlite: 20 rows")


def gen_text():
    (OUT / "daily_notes.txt").write_text(
        "date|region|units_sold|revenue|notes\n"
        "2025-06-01|North|12|8420.00|promotion started\n"
        "2025-06-01|South|8|5310.00|\n"
        "2025-06-02|North|10|6980.00|\n"
        "2025-06-02|East|7|4215.00|rainy day\n"
        "2025-06-03|West|11|7605.00|new store opened\n",
        encoding="utf-8",
    )
    print("daily_notes.txt: pipe-delimited text table")


def gen_large():
    # A 15,000-row file used to exercise chunked processing and cross-chunk de-duplication.
    path = OUT / "large_orders_15k.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["order_id", "order_date", "region", "product", "quantity", "revenue", "cost"])
        for i in range(1, 15001):
            year = 2024 + (i % 2)
            month = (i % 12) + 1
            writer.writerow([f"L{i:06d}", f"{year}-{month:02d}-{(i % 27) + 1:02d}", REGIONS[i % 4], PRODUCTS[i % 6][0], (i % 5) + 1, f"{round(50 + (i % 400) * 1.75, 2):.2f}", f"{round(30 + (i % 250) * 1.1, 2):.2f}"])
        # Repeated rows in later chunks test global de-duplication across chunks.
        for i in range(1, 51):
            writer.writerow([f"L{i:06d}", f"{2024 + (i % 2)}-{(i % 12) + 1:02d}-{(i % 27) + 1:02d}", REGIONS[i % 4], PRODUCTS[i % 6][0], (i % 5) + 1, f"{round(50 + (i % 400) * 1.75, 2):.2f}", f"{round(30 + (i % 250) * 1.1, 2):.2f}"])
    print("large_orders_15k.csv: 15,050 rows (50 cross-chunk duplicates)")


if __name__ == "__main__":
    gen_sales()
    gen_customers()
    gen_expenses()
    gen_messy()
    gen_inventory()
    gen_pdf()
    gen_docx()
    gen_xml_html()
    gen_bigdata()
    gen_sql()
    gen_text()
    gen_large()
    print("Sample data generated in", OUT)
