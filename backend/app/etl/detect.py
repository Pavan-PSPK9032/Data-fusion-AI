"""File format detection by signature and content. The extension is only a hint."""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path

from lxml import etree

from app.etl.types import DetectionResult

EXTENSION_LABELS = {
    "csv": "CSV",
    "tsv": "TSV",
    "xlsx": "Excel workbook (XLSX)",
    "xls": "Excel workbook (XLS)",
    "xlsb": "Excel binary workbook (XLSB)",
    "ods": "OpenDocument spreadsheet",
    "json": "JSON",
    "jsonl": "JSON Lines",
    "xml": "XML",
    "html": "HTML",
    "pdf": "PDF document",
    "docx": "Word document (DOCX)",
    "txt": "Text",
    "parquet": "Apache Parquet",
    "avro": "Apache Avro",
    "orc": "Apache ORC",
    "sql": "SQL dump",
    "sqlite": "SQLite database",
    "png": "PNG image (OCR)",
    "jpg": "JPEG image (OCR)",
    "tiff": "TIFF image (OCR)",
    "gif": "GIF image (OCR)",
}

SUPPORTED_FORMATS = set(EXTENSION_LABELS)
IMAGE_FORMATS = {"png", "jpg", "tiff", "gif"}


def _decode_text(raw: bytes) -> str | None:
    if not raw:
        return ""
    if b"\x00" in raw[:200]:
        # UTF-16 text has NUL bytes but is still text.
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            try:
                return raw.decode("utf-16")
            except UnicodeDecodeError:
                return None
        return None
    for encoding in ("utf-8-sig", "utf-8", "utf-16"):
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, UnicodeError):
            continue
    try:
        from charset_normalizer import from_bytes

        best = from_bytes(raw).best()
        if best is not None:
            return str(best)
    except Exception:
        pass
    return None


def _looks_like_jsonl(text: str) -> bool:
    """True when the content is a sequence of JSON objects/arrays, one per line.

    A few malformed lines are tolerated here; the JSONL extractor skips and counts them.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    candidate_lines = [line for line in lines[:20] if line.startswith(("{", "["))]
    if len(candidate_lines) < 2:
        return False
    parsed = 0
    for line in candidate_lines:
        try:
            value = json.loads(line)
        except Exception:
            continue
        if isinstance(value, (dict, list)):
            parsed += 1
    return parsed >= 2


def _sniff_delimiter(text: str) -> str | None:
    sample_lines = [line for line in text.splitlines() if line.strip()][:15]
    if len(sample_lines) < 2:
        return None
    sample = "\n".join(sample_lines)
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        return dialect.delimiter
    except csv.Error:
        pass
    # Fallback: choose the delimiter with the most consistent column count.
    best_delim, best_cols = None, 1
    for delimiter in (",", "\t", ";", "|"):
        counts = [line.count(delimiter) + 1 for line in sample_lines]
        if counts[0] >= 2 and len(set(counts)) <= max(1, len(counts) // 4) and counts[0] > best_cols:
            best_delim, best_cols = delimiter, counts[0]
    return best_delim


def detect_format(path: str | Path, filename: str = "") -> DetectionResult:
    path = Path(path)
    filename = filename or path.name
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext == "jpeg":
        ext = "jpg"
    if ext == "tif":
        ext = "tiff"

    with path.open("rb") as fh:
        head = fh.read(8192)
        fh.seek(0, 2)
        size = fh.tell()
        fh.seek(max(0, size - 512))
        tail = fh.read(512)

    def result(fmt: str, reason: str, warnings: list[str] | None = None) -> DetectionResult:
        return DetectionResult(
            format=fmt,
            label=EXTENSION_LABELS.get(fmt, fmt.upper()),
            reason=reason,
            extension=ext,
            warnings=warnings or [],
        )

    if not head:
        return result("empty", "The file is empty (0 bytes).")

    # ---- binary signatures first ----
    if head.startswith(b"%PDF-"):
        return result("pdf", "PDF signature (%PDF-) found in the file header.")
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return result("png", "PNG image signature found.")
    if head.startswith(b"\xff\xd8\xff"):
        return result("jpg", "JPEG image signature found.")
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return result("tiff", "TIFF image signature found.")
    if head.startswith((b"GIF87a", b"GIF89a")):
        return result("gif", "GIF image signature found.")
    if head.startswith(b"PAR1") or tail.startswith(b"PAR1"):
        return result("parquet", "Parquet magic bytes (PAR1) found.")
    if head.startswith(b"ORC"):
        return result("orc", "ORC magic bytes (ORC) found.")
    if head.startswith(b"Obj\x01"):
        return result("avro", "Avro object container signature found.")
    if head.startswith(b"SQLite format 3\x00"):
        return result("sqlite", "SQLite database header found.")
    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
        except zipfile.BadZipFile:
            return result("unknown", "The ZIP container is damaged or truncated and cannot be opened.")
        if "word/document.xml" in names:
            return result("docx", "Office Open XML package contains a Word document.")
        if "xl/workbook.xml" in names:
            return result("xlsx", "Office Open XML package contains an Excel workbook.")
        if "xl/workbook.bin" in names:
            return result("xlsb", "Office Open XML package contains a binary Excel workbook.")
        if "mimetype" in names:
            try:
                with zipfile.ZipFile(path) as zf:
                    mime = zf.read("mimetype").decode("ascii", errors="ignore")
                if "opendocument.spreadsheet" in mime:
                    return result("ods", "OpenDocument spreadsheet package found.")
            except Exception:
                pass
        return result(
            "unsupported",
            "The file is a ZIP archive, not a supported data document. Extract it and upload the files inside.",
        )
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        if ext == "xls":
            return result("xls", "Legacy OLE compound file with an .xls extension.")
        # Probe OLE workbook stream names.
        try:
            import xlrd

            book = xlrd.open_workbook(str(path), on_demand=True)
            book.release_resources()
            return result("xls", "Legacy OLE compound file contains an Excel workbook.")
        except Exception:
            return result(
                "unsupported",
                "The file is a legacy OLE document (for example .doc or .ppt). Save it as .xls, .xlsx, .docx or PDF and upload again.",
            )

    # ---- text formats ----
    text = _decode_text(head if len(head) < 8192 else head) or ""
    if b"\x00" in head[:200] and not text:
        return result("unknown", "The file contains binary data that does not match any supported format.")

    stripped = text.lstrip("\ufeff \t\r\n")
    lower = stripped[:4000].lower()

    if stripped.startswith(("{", "[")):
        try:
            json.loads(text if size <= 8192 else path.read_text(encoding="utf-8-sig", errors="replace"))
            return result("json", "Content parses as valid JSON.")
        except Exception:
            if _looks_like_jsonl(text):
                return result("jsonl", "Each line parses as a separate JSON value.")
            return result("json", "Content starts like JSON. The parser will validate it and report syntax errors.")

    if stripped.startswith("<"):
        if re.search(r"<!doctype\s+html|<html[\s>]|<body[\s>]|<table[\s>]", lower):
            return result("html", "Markup contains HTML document or table tags.")
        try:
            etree.fromstring(stripped[:4096] if size > 4096 else stripped.encode("utf-8"))
        except Exception:
            pass
        return result("xml", "Markup starts with an XML declaration or tag.")

    if re.search(r"\binsert\s+into\b", lower) or re.search(r"\bcreate\s+table\b", lower):
        return result("sql", "Content contains SQL statements (CREATE TABLE / INSERT INTO).")

    delimiter = _sniff_delimiter(text)
    if delimiter == "\t":
        return result("tsv", "Text content is tab-delimited.")
    if delimiter in (",", ";", "|"):
        if ext == "tsv" and delimiter != "\t":
            return result("txt", "The .tsv extension is present, but the content is not tab-delimited.", ["Delimiter sniffing found a different separator."])
        return result("csv", f"Text content is delimited with '{delimiter}'.")

    if ext in ("csv", "tsv"):
        # Single-column CSV is valid and has no sniffable delimiter.
        first = next((line for line in text.splitlines() if line.strip()), "")
        if ext == "tsv" or delimiter is None:
            return result("csv" if ext == "csv" else "tsv", "No delimiter was detected, so the file will be read as a single text column.")
    return result("txt", "Content is plain text without a consistent table delimiter.")


def list_sheets(path: str | Path, fmt: str) -> list[str]:
    """Return non-empty worksheet names for spreadsheet formats."""
    path = Path(path)
    fmt = fmt.lower()
    if fmt == "xlsx":
        import openpyxl

        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            names = []
            for ws in wb.worksheets:
                # In read-only mode max_row/max_column can be None until the sheet dimension is read.
                # Check the first rows directly instead.
                non_empty = False
                for idx, row in enumerate(ws.iter_rows(values_only=True)):
                    if any(value not in (None, "") for value in row):
                        non_empty = True
                        break
                    if idx >= 25:
                        break
                if non_empty:
                    names.append(ws.title)
            return names
        finally:
            wb.close()
    if fmt == "xls":
        import xlrd

        book = xlrd.open_workbook(str(path), on_demand=True)
        try:
            return [name for name in book.sheet_names() if book.sheet_by_name(name).nrows > 0]
        finally:
            book.release_resources()
    if fmt == "xlsb":
        import pyxlsb

        with pyxlsb.open_workbook(str(path)) as wb:
            return [name for name in wb.sheets if wb.get_sheet(name).dimension is not None and wb.get_sheet(name).dimension.h > 0]
    if fmt == "ods":
        from odf.opendocument import load
        from odf.table import Table

        doc = load(str(path))
        return [t.getAttribute("name") for t in doc.getElementsByType(Table)]
    return []


def count_pdf_tables(path: str | Path, max_pages: int = 200) -> int:
    import pdfplumber

    with pdfplumber.open(str(path)) as pdf:
        pages = pdf.pages[:max_pages]
        total = 0
        for page in pages:
            try:
                total += len(page.find_tables())
            except Exception:
                continue
        return total


def list_sql_tables(path: str | Path, fmt: str) -> list[str]:
    path = Path(path)
    if fmt == "sqlite":
        import sqlite3

        con = sqlite3.connect(str(path))
        try:
            rows = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
            return [r[0] for r in rows]
        finally:
            con.close()
    text = path.read_text(encoding="utf-8", errors="replace")
    names = re.findall(r"INSERT\s+INTO\s+[`\"\[]?([A-Za-z_][\w$]*)[`\"\]]?", text, flags=re.I)
    seen: list[str] = []
    for name in names:
        if name not in seen:
            seen.append(name)
    if not seen:
        seen = re.findall(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"\[]?([A-Za-z_][\w$]*)[`\"\]]?", text, flags=re.I)
    return seen
