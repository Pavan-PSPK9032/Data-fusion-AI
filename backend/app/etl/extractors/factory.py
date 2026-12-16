"""Extractor factory: select the right adapter from the detected format."""
from __future__ import annotations

from pathlib import Path

from app.core.errors import ExtractionError, UnsupportedFormatError
from app.etl.extractors import bigdata, databases, documents, spreadsheets, tabular
from app.etl.types import ExtractionResult

SUPPORTED_TEXT_FORMATS = {"csv", "tsv", "json", "jsonl", "xml", "html", "txt"}
SUPPORTED_SPREADSHEETS = {"xlsx", "xls", "xlsb", "ods"}
SUPPORTED_DOCUMENTS = {"pdf", "docx"}
SUPPORTED_BIGDATA = {"parquet", "avro", "orc"}
SUPPORTED_IMAGES = {"png", "jpg", "tiff", "gif"}


def supported_formats() -> list[str]:
    return sorted(SUPPORTED_TEXT_FORMATS | SUPPORTED_SPREADSHEETS | SUPPORTED_DOCUMENTS | SUPPORTED_BIGDATA | SUPPORTED_IMAGES | {"sql", "sqlite"})


def extract(path: str | Path, fmt: str, options: dict | None, raw_dir: str | Path) -> ExtractionResult:
    path = Path(path)
    options = options or {}
    raw_dir = Path(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    fmt = fmt.lower()
    try:
        if fmt in ("csv", "tsv"):
            return tabular.extract_delimited(path, fmt, options, raw_dir)
        if fmt == "json":
            return tabular.extract_json(path, raw_dir, options)
        if fmt == "jsonl":
            return tabular.extract_jsonl(path, raw_dir, options)
        if fmt == "xml":
            return tabular.extract_xml(path, raw_dir, options)
        if fmt == "html":
            return tabular.extract_html(path, raw_dir, options)
        if fmt == "txt":
            return tabular.extract_txt(path, raw_dir, options)
        if fmt in SUPPORTED_SPREADSHEETS:
            return spreadsheets.extract_spreadsheet(path, fmt, options, raw_dir)
        if fmt == "pdf":
            return documents.extract_pdf(path, options, raw_dir)
        if fmt == "docx":
            return documents.extract_docx(path, options, raw_dir)
        if fmt in SUPPORTED_IMAGES:
            return documents.extract_image(path, fmt, raw_dir)
        if fmt == "parquet":
            return bigdata.extract_parquet(path, raw_dir)
        if fmt == "avro":
            return bigdata.extract_avro(path, raw_dir)
        if fmt == "orc":
            return bigdata.extract_orc(path, raw_dir)
        if fmt == "sqlite":
            return databases.extract_sqlite(path, options, raw_dir)
        if fmt == "sql":
            return databases.extract_sql_dump(path, options, raw_dir)
    except ExtractionError:
        raise
    except MemoryError as exc:
        raise ExtractionError("The file is too large to process with the available memory. Increase server memory or split the file.") from exc
    except Exception as exc:
        raise ExtractionError(f"The {fmt.upper()} extractor failed: {exc}") from exc
    if fmt == "unsupported":
        raise UnsupportedFormatError(
            "The file is a ZIP archive, not a supported data document. Extract it and upload the files inside."
        )
    raise UnsupportedFormatError(f"The detected format '{fmt}' is not supported. Supported formats: {', '.join(supported_formats())}.")
