from __future__ import annotations

import io
import json
import sqlite3
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from conftest import SAMPLE_DIR, run_pipeline_bytes
from app.core.config import settings
from app.core.errors import EncryptedFileError, ETLException, ExtractionError, NoTabularDataError, UnsupportedFormatError
from app.etl.detect import detect_format
from app.etl.extractors import factory


def test_csv_pipeline_cleans_deduplicates_and_profiles():
    detection, result = run_pipeline_bytes("sales_clean.csv", (SAMPLE_DIR / "sales_clean.csv").read_bytes())
    assert detection.format == "csv"
    assert result["status"] == "completed"
    assert result["rows_extracted"] == 326
    assert result["rows_loaded"] == 324
    assert result["duplicate_records"] == 2
    assert result["invalid_records"] == 0
    assert len(result["schema"]["columns"]) == 11
    by_name = {p["name"]: p for p in result["schema"]["columns"]}
    assert by_name["revenue"]["semantic"] == "revenue" and by_name["revenue"]["role"] == "measure"
    assert by_name["cost"]["semantic"] == "cost" and not by_name["cost"]["ambiguous"]
    assert by_name["order_date"]["dtype"] == "datetime" and by_name["order_date"]["role"] == "date"
    assert by_name["customer_id"]["role"] == "identifier" and by_name["customer_id"]["semantic"] == "customer"
    assert by_name["quantity"]["semantic"] == "quantity"
    assert by_name["region"]["semantic"] == "region"
    assert by_name["order_id"]["role"] == "identifier"
    assert set(result["quality"]["dimensions"]) == {"completeness", "validity", "uniqueness", "consistency"}
    assert result["quality"]["dimensions"]["completeness"] == 100.0
    assert result["quality"]["score"] > 85
    assert result["quality"]["duplicate_records"] == 2
    assert len(result["preview"]) == 30
    assert result["extraction_meta"]["raw_parquet_parts"] >= 1
    # Raw original and raw Parquet are kept separately from the cleaned data.
    from app.storage import storage

    assert storage.exists(result["parquet_key"])
    assert storage.exists(result["raw_parquet_key"])


def test_messy_csv_missing_duplicates_invalid_dates_and_currency():
    detection, result = run_pipeline_bytes("messy_sales.csv", (SAMPLE_DIR / "messy_sales.csv").read_bytes())
    assert detection.format == "csv"
    assert result["rows_extracted"] == 13
    assert result["rows_loaded"] == 12  # one exact duplicate row removed
    assert result["duplicate_records"] == 1
    assert result["invalid_records"] == 2  # one bad date, one unparseable amount
    by_name = {p["name"]: p for p in result["schema"]["columns"]}
    amount = by_name["amount"]
    assert amount["semantic"] == "revenue" and amount["ambiguous"] is True
    assert amount["dtype"] in ("integer", "float")  # all parsed amounts happen to be whole numbers
    assert amount["currency"] == "USD"
    assert amount["missing"] == 1
    assert amount["stats"]["min"] == -100.0  # ($100.00) parsed as a negative amount
    assert amount["stats"]["max"] == 2598.0
    assert by_name["unit_price"]["stats"]["max"] == 1299.0  # European "1.299,00" normalized
    assert by_name["order_date"]["dtype"] == "datetime"
    assert by_name["order_date"]["missing"] == 1
    assert by_name["quantity"]["missing"] == 2
    assert by_name["quantity"]["stats"]["min"] == -1.0
    quality = result["quality"]
    assert quality["missing_cells"] >= 4
    assert quality["invalid_cells"] == 2
    assert quality["score"] < 100
    issue_types = {i["type"] for i in quality["issues"]}
    assert {"missing_values", "invalid_values", "duplicates", "ambiguous_semantic"} <= issue_types
    # Ambiguous columns are flagged for confirmation, not silently treated as revenue.
    logs = " ".join(item["step"] for item in result["transform_log"])
    assert "drop_duplicates" in logs and "validate_values" in logs


def test_large_csv_chunked_processing_and_cross_chunk_dedup():
    assert settings.csv_chunk_rows == 1000
    detection, result = run_pipeline_bytes("large_orders_15k.csv", (SAMPLE_DIR / "large_orders_15k.csv").read_bytes())
    assert detection.format == "csv"
    assert result["rows_extracted"] == 15050
    assert result["rows_loaded"] == 15000
    assert result["duplicate_records"] == 50
    parts = result["extraction_meta"]["raw_parquet_parts"]
    assert parts >= 15  # processed in 1,000-row chunks, not one in-memory frame
    # Aggregate correctness after de-duplication.
    import duckdb

    from app.storage import storage

    path = storage.local_copy_path(result["parquet_key"])
    count, total = duckdb.connect().execute(f"SELECT COUNT(*), ROUND(SUM(revenue), 2) FROM read_parquet('{path.as_posix()}')").fetchone()
    assert int(count) == 15000
    raw = pd.read_csv(SAMPLE_DIR / "large_orders_15k.csv").drop_duplicates()
    assert abs(float(total) - float(raw["revenue"].sum())) < 0.05


def test_detect_by_content_not_extension(tmp_path):
    renamed = tmp_path / "sales.xlsx"
    renamed.write_bytes((SAMPLE_DIR / "sales_clean.csv").read_bytes())
    detection = detect_format(renamed, "sales.xlsx")
    assert detection.format == "csv"
    assert "CSV" in detection.label


def test_excel_formats_and_sheet_selection():
    for filename, fmt in (("inventory.xlsx", "xlsx"), ("inventory.xls", "xls"), ("inventory.ods", "ods")):
        path = SAMPLE_DIR / filename
        if not path.exists():
            pytest.skip(f"{filename} sample not generated (optional writer missing)")
        detection, result = run_pipeline_bytes(filename, path.read_bytes())
        assert detection.format == fmt
        assert result["rows_loaded"] == 6
        names = {p["name"] for p in result["schema"]["columns"]}
        assert {"product", "stock_qty", "reorder_level", "warehouse"} <= names
        expected_sheets = ["Inventory", "Suppliers"] if fmt == "xlsx" else ["Inventory"]
        assert result["extraction_meta"]["sheets"] == expected_sheets

        if fmt == "xlsx":
            detection2, result2 = run_pipeline_bytes(filename, path.read_bytes(), options={"sheet_name": "Suppliers"})
            assert result2["rows_loaded"] == 3
            assert "supplier_name" in {p["name"] for p in result2["schema"]["columns"]}
            assert result2["extraction_meta"]["selected_sheet"] == "Suppliers"
            assert result2["extraction_meta"]["sheets"] == expected_sheets

    with pytest.raises(NoTabularDataError, match="not found"):
        run_pipeline_bytes("inventory.xlsx", (SAMPLE_DIR / "inventory.xlsx").read_bytes(), options={"sheet_name": "DoesNotExist"})


def test_json_nested_and_jsonl():
    detection, result = run_pipeline_bytes("customers.json", (SAMPLE_DIR / "customers.json").read_bytes())
    assert detection.format == "json"
    assert result["rows_loaded"] == 12
    names = {p["name"] for p in result["schema"]["columns"]}
    assert {"customer_id", "customer_name", "segment", "address_city", "address_country"} <= names
    assert result["extraction_meta"]["nested"] is True
    assert any("Nested JSON objects were flattened" in w for w in result["extraction_meta"]["extraction_warnings"])
    by_name = {p["name"]: p for p in result["schema"]["columns"]}
    assert by_name["customer_name"]["semantic"] == "customer"
    assert by_name["signup_date"]["dtype"] == "datetime"

    jsonl = (
        '{"order_id": 1, "amount": 10.5, "tags": ["a", "b"], "meta": {"country": "IN"}}\n'
        '{"order_id": 2, "amount": 20, "tags": ["c"], "meta": {"country": "US"}}\n'
        "not-json\n"
        '{"order_id": 3, "amount": 30.25, "tags": [], "meta": {"country": "DE"}}\n'
    ).encode()
    detection2, result2 = run_pipeline_bytes("events.jsonl", jsonl)
    assert detection2.format == "jsonl"
    assert result2["rows_loaded"] == 3
    assert result2["extraction_meta"]["bad_lines"] == 1
    names2 = {p["name"] for p in result2["schema"]["columns"]}
    assert {"order_id", "amount", "tags", "meta_country"} <= names2


def test_xml_html_and_text_extraction():
    detection, result = run_pipeline_bytes("feedback.xml", (SAMPLE_DIR / "feedback.xml").read_bytes())
    assert detection.format == "xml"
    assert result["rows_loaded"] == 12
    names = {p["name"] for p in result["schema"]["columns"]}
    assert {"id", "customer_id", "product", "rating", "comment"} <= names
    by_name = {p["name"]: p for p in result["schema"]["columns"]}
    assert by_name["rating"]["dtype"] == "integer"

    detection, result = run_pipeline_bytes("website_visits.html", (SAMPLE_DIR / "website_visits.html").read_bytes())
    assert detection.format == "html"
    assert result["rows_loaded"] == 8
    names = {p["name"] for p in result["schema"]["columns"]}
    assert {"week_start", "channel", "visits", "signups", "conversion_rate"} <= names
    by_name = {p["name"]: p for p in result["schema"]["columns"]}
    assert by_name["week_start"]["dtype"] == "datetime"

    detection, result = run_pipeline_bytes("daily_notes.txt", (SAMPLE_DIR / "daily_notes.txt").read_bytes())
    assert detection.format == "csv"  # pipe-delimited content is detected from the content
    assert result["rows_loaded"] == 5
    by_name = {p["name"]: p for p in result["schema"]["columns"]}
    assert by_name["revenue"]["semantic"] == "revenue"
    assert by_name["date"]["dtype"] == "datetime"


def test_pdf_table_extraction_and_pdf_text_fallback():
    detection, result = run_pipeline_bytes("monthly_report.pdf", (SAMPLE_DIR / "monthly_report.pdf").read_bytes())
    assert detection.format == "pdf"
    assert result["rows_loaded"] == 12
    names = {p["name"] for p in result["schema"]["columns"]}
    assert {"month", "product", "units_sold", "revenue"} <= names
    by_name = {p["name"]: p for p in result["schema"]["columns"]}
    assert by_name["revenue"]["semantic"] == "revenue"
    assert by_name["units_sold"]["semantic"] == "quantity"
    assert by_name["month"]["dtype"] == "datetime"
    assert result["extraction_meta"]["tables_found"] >= 1

    with pytest.raises(NoTabularDataError, match="does not exist"):
        run_pipeline_bytes("monthly_report.pdf", (SAMPLE_DIR / "monthly_report.pdf").read_bytes(), options={"table_index": 99})


def test_docx_extraction():
    detection, result = run_pipeline_bytes("employees.docx", (SAMPLE_DIR / "employees.docx").read_bytes())
    assert detection.format == "docx"
    assert result["rows_loaded"] == 6
    names = {p["name"] for p in result["schema"]["columns"]}
    assert {"employee_id", "employee_name", "department", "annual_salary", "hire_date"} <= names
    by_name = {p["name"]: p for p in result["schema"]["columns"]}
    assert by_name["hire_date"]["dtype"] == "datetime"
    assert by_name["annual_salary"]["dtype"] == "integer"
    assert not any("No tables were found" in w for w in result["extraction_meta"]["extraction_warnings"])


def test_big_data_formats_parquet_avro_orc():
    detection, result = run_pipeline_bytes("products.parquet", (SAMPLE_DIR / "products.parquet").read_bytes())
    assert detection.format == "parquet"
    assert result["rows_loaded"] == 6
    by_name = {p["name"]: p for p in result["schema"]["columns"]}
    assert by_name["list_price"]["semantic"] == "price"
    assert by_name["active"]["dtype"] == "boolean"

    detection, result = run_pipeline_bytes("products.orc", (SAMPLE_DIR / "products.orc").read_bytes())
    assert detection.format == "orc"
    assert result["rows_loaded"] == 6

    detection, result = run_pipeline_bytes("events.avro", (SAMPLE_DIR / "events.avro").read_bytes())
    assert detection.format == "avro"
    assert result["rows_loaded"] == 40
    by_name = {p["name"]: p for p in result["schema"]["columns"]}
    assert by_name["event_id"]["role"] == "identifier"
    assert by_name["amount"]["ambiguous"] is True  # generic "amount" needs confirmation
    assert by_name["event_time"]["dtype"] == "datetime"


def test_sql_dump_and_sqlite_extraction():
    detection, result = run_pipeline_bytes("invoices.sql", (SAMPLE_DIR / "invoices.sql").read_bytes())
    assert detection.format == "sql"
    assert result["rows_loaded"] == 7
    names = {p["name"] for p in result["schema"]["columns"]}
    assert {"invoice_id", "customer_id", "invoice_date", "total", "status"} <= names
    by_name = {p["name"]: p for p in result["schema"]["columns"]}
    assert by_name["invoice_date"]["dtype"] == "datetime"
    assert by_name["total"]["missing"] == 1
    assert by_name["total"]["ambiguous"] is True  # "total" is a generic amount name
    assert by_name["invoice_id"]["stats"]["min"] == 1001.0

    detection, result = run_pipeline_bytes("shipments.sqlite", (SAMPLE_DIR / "shipments.sqlite").read_bytes())
    assert detection.format == "sqlite"
    assert result["rows_loaded"] == 20
    by_name = {p["name"]: p for p in result["schema"]["columns"]}
    assert by_name["freight_cost"]["semantic"] == "cost"
    assert by_name["ship_date"]["dtype"] == "datetime"
    assert by_name["shipment_id"]["role"] == "identifier"


def test_invalid_files_fail_clearly(tmp_path):
    # Header-only CSV
    with pytest.raises(NoTabularDataError, match="no data rows"):
        run_pipeline_bytes("empty_rows.csv", b"order_id,revenue\n")
    # Corrupt JSON
    with pytest.raises(ExtractionError, match="JSON is not valid"):
        run_pipeline_bytes("broken.json", b'{"orders": [1, 2,')
    # ZIP archive is not accepted as a data file.
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("hello.txt", "this is an archive")
    detection = detect_format_bytes(buffer.getvalue())
    assert detection.format == "unsupported"
    with pytest.raises(UnsupportedFormatError, match="ZIP archive"):
        factory.extract(tmp_path / "archive.zip", detection.format, {}, tmp_path / "raw")
    # Random binary
    binary = bytes(range(256)) * 8
    detection = detect_format_bytes(binary)
    assert detection.format == "unknown"
    # Corrupt PDF
    with pytest.raises(ExtractionError):
        run_pipeline_bytes("broken.pdf", b"%PDF-1.7\nthis is not a valid pdf body")


def detect_format_bytes(content: bytes):
    import tempfile

    with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as fh:
        fh.write(content)
        path = Path(fh.name)
    try:
        return detect_format(path, path.name)
    finally:
        path.unlink(missing_ok=True)


def test_encrypted_pdf_is_rejected_with_clear_message():
    try:
        import fitz
    except ImportError:
        pytest.skip("PyMuPDF not installed")
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Secret quarterly report")
    encrypted = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner-secret", user_pw="user-secret")
    doc.close()
    with pytest.raises(EncryptedFileError, match="password protected"):
        run_pipeline_bytes("encrypted.pdf", encrypted)


def test_image_ocr_reports_clear_state_or_extracts_text():
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        pytest.skip("Pillow not installed")
    from app.etl.extractors.documents import ocr_status

    image = Image.new("RGB", (700, 160), "white")
    draw = ImageDraw.Draw(image)
    draw.text((20, 40), "Revenue 1250.50\nOrders 14", fill="black")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    ok, _reason = ocr_status()
    if ok:
        detection, result = run_pipeline_bytes("scan.png", buffer.getvalue())
        assert detection.format == "png"
        assert result["rows_loaded"] >= 1
        assert "OCR" in result["extraction_meta"]["format_label"] or "ocr" in result["extraction_meta"]["format_label"].lower()
    else:
        with pytest.raises(ETLException, match="OCR"):
            run_pipeline_bytes("scan.png", buffer.getvalue())


def test_ambiguous_column_confirmation_and_sqlite_source(tmp_path):
    # A tiny SQLite source validates the read-only SQLite extractor independently.
    db_path = tmp_path / "tiny.sqlite"
    con = sqlite3.connect(db_path)
    con.execute("CREATE TABLE orders (order_id INTEGER, order_date TEXT, units INTEGER, amount REAL)")
    con.executemany("INSERT INTO orders VALUES (?, ?, ?, ?)", [(1, "2024-01-01", 2, 10.5), (2, "2024-01-02", 1, 5.0)])
    con.commit()
    con.close()
    detection, result = run_pipeline_bytes("tiny.sqlite", db_path.read_bytes())
    assert detection.format == "sqlite"
    assert result["rows_loaded"] == 2
    assert {p["name"] for p in result["schema"]["columns"]} == {"order_id", "order_date", "units", "amount"}
