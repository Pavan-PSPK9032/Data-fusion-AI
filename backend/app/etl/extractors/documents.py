"""Document extractors: PDF, DOCX, plain text and image OCR."""
from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

import pandas as pd

from app.core.errors import CorruptFileError, EncryptedFileError, ExtractionError, NoTabularDataError
from app.etl.extractors.common import rows_to_dataframe, write_dataframe_parts
from app.etl.types import ExtractedTable, ExtractionResult

MAX_OCR_PAGES = 20


def ocr_status() -> tuple[bool, str]:
    try:
        import pytesseract  # noqa: F401
    except ImportError:
        return False, "The Python OCR package (pytesseract) is not installed."
    if not shutil.which("tesseract"):
        return False, "The Tesseract OCR program is not installed or not on PATH."
    return True, "OCR is available."


def ocr_image(image) -> str:
    ok, reason = ocr_status()
    if not ok:
        raise ExtractionError(f"OCR is not available: {reason} Install Tesseract and add it to PATH, or upload a text-based file.")
    import pytesseract

    try:
        return pytesseract.image_to_string(image)
    except Exception as exc:
        raise ExtractionError(f"OCR failed on the image: {exc}") from exc


def _lines_dataframe(text: str) -> pd.DataFrame:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return pd.DataFrame({"line_number": range(1, len(lines) + 1), "text": lines})


def _table_dataframe(rows: list[list[Any]], header: list[Any] | None = None):
    return rows_to_dataframe(rows, header)


def _pdf_text(path: Path) -> tuple[str, int, bool]:
    try:
        import fitz
    except ImportError as exc:  # pragma: no cover
        raise ExtractionError("PDF text extraction requires PyMuPDF.") from exc
    try:
        doc = fitz.open(str(path))
    except Exception as exc:
        raise CorruptFileError(f"The PDF could not be opened: {exc}") from exc
    try:
        if doc.needs_pass:
            raise EncryptedFileError("The PDF is password protected. Remove the password and upload it again.")
        pages = [page.get_text("text") or "" for page in doc]
        return "\n".join(pages), doc.page_count, bool(doc.is_encrypted)
    finally:
        doc.close()


def _pdf_ocr_text(path: Path) -> tuple[str, int]:
    import fitz

    ok, reason = ocr_status()
    if not ok:
        raise NoTabularDataError(f"The PDF has no extractable text. It is probably a scanned document. OCR is not available: {reason}")
    doc = fitz.open(str(path))
    try:
        page_count = min(doc.page_count, MAX_OCR_PAGES)
        chunks = []
        for idx in range(page_count):
            page = doc[idx]
            pix = page.get_pixmap(dpi=200)
            from PIL import Image
            import io

            image = Image.open(io.BytesIO(pix.tobytes("png")))
            chunks.append(ocr_image(image))
        return "\n".join(chunks), page_count
    finally:
        doc.close()


def extract_pdf(path: Path, options: dict, raw_dir: Path) -> ExtractionResult:
    text, page_count, _ = _pdf_text(path)
    warnings: list[str] = []
    selected = options.get("table_index")
    tables: list[ExtractedTable] = []
    found_tables = 0
    try:
        import pdfplumber

        with pdfplumber.open(str(path)) as pdf:
            if getattr(pdf, "pages", None):
                collected: list[tuple[int, list[list[Any]]]] = []
                for page_no, page in enumerate(pdf.pages):
                    try:
                        page_tables = page.find_tables()
                    except Exception:
                        page_tables = []
                    for table in page_tables:
                        try:
                            data = table.extract() or []
                        except Exception:
                            continue
                        data = [[("" if cell is None else str(cell)) for cell in row] for row in data]
                        if data:
                            collected.append((page_no + 1, data))
                found_tables = len(collected)
                if selected is not None and selected >= found_tables:
                    raise NoTabularDataError(f"PDF table index {selected} does not exist. Found {found_tables} tables.")
                use = collected[selected : selected + 1] if selected is not None else []
                if not use and collected:
                    use = [max(collected, key=lambda item: len(item[1]) * (len(item[1][0]) if item[1] else 0))]
                for table_no, (page_no, data) in enumerate(use):
                    header: list[Any] | None = None
                    body = data
                    # Treat a first row with mostly non-numeric labels as a header.
                    first = data[0]
                    non_empty = [c for c in first if c.strip()]
                    numeric_like = sum(1 for c in non_empty if re.fullmatch(r"[-+]?[\d,.\s$€£%()]+", c.strip()))
                    if non_empty and numeric_like < len(non_empty) * 0.5:
                        header = first
                        body = data[1:]
                    df, cols, originals = _table_dataframe(body, header)
                    if df.empty:
                        continue
                    parts, rows, _ = write_dataframe_parts(df, raw_dir, f"pdf_table_{selected if selected is not None else table_no}")
                    tables.append(
                        ExtractedTable(
                            name=f"page_{page_no}_table_{table_no + 1}",
                            columns=cols,
                            rows=rows,
                            parquet_parts=parts,
                            meta={"original_columns": originals, "page": page_no, "source": "pdf_table"},
                        )
                    )
    except NoTabularDataError:
        raise
    except ImportError:
        warnings.append("pdfplumber is not installed. PDF text was extracted, but tables were not detected.")
    except EncryptedFileError:
        raise
    except Exception as exc:
        warnings.append(f"Table extraction from the PDF failed ({exc}); text content was used instead.")

    if not text.strip() and not tables:
        ocr_text, ocr_pages = _pdf_ocr_text(path)
        text = ocr_text
        warnings.append(f"The PDF had no embedded text. OCR was used on {ocr_pages} page(s); verify the extracted values.")

    if not tables:
        if not text.strip():
            raise NoTabularDataError("The PDF has no extractable text or tables.")
        df = _lines_dataframe(text)
        parts, rows, cols = write_dataframe_parts(df, raw_dir, "pdf_text")
        tables.append(
            ExtractedTable(
                name="pdf_text",
                columns=cols,
                rows=rows,
                parquet_parts=parts,
                meta={"original_columns": cols, "source": "pdf_text"},
            )
        )
        if not options.get("_allow_text_fallback", True):
            raise NoTabularDataError("No tables were found in this PDF.")

    return ExtractionResult(
        format="pdf",
        label="PDF document",
        tables=tables,
        text=text[:500_000],
        metadata={"pages": page_count, "tables_found": found_tables, "selected": "largest" if selected is None and found_tables else selected, "text_chars": len(text)},
        warnings=warnings,
    )


def extract_docx(path: Path, options: dict, raw_dir: Path) -> ExtractionResult:
    try:
        import docx
    except ImportError as exc:  # pragma: no cover
        raise ExtractionError("DOCX extraction requires python-docx.") from exc
    try:
        document = docx.Document(str(path))
    except Exception as exc:
        raise CorruptFileError(f"The Word document could not be opened: {exc}") from exc

    paragraphs = [p.text.strip() for p in document.paragraphs if p.text and p.text.strip()]
    text = "\n".join(paragraphs)
    built: list[tuple[pd.DataFrame, list[str], list[str]]] = []
    for table in document.tables:
        rows: list[list[Any]] = []
        for row in table.rows:
            rows.append([cell.text.strip() for cell in row.cells])
        if len(rows) < 1:
            continue
        header = rows[0]
        # If the first row is all empty, skip it.
        if not any(str(v).strip() for v in header):
            header = None  # type: ignore[assignment]
            body = rows[1:]
        else:
            body = rows[1:]
        df, cols, originals = _table_dataframe(body, header)
        if not df.empty:
            built.append((df, cols, originals))

    selected = options.get("table_index")
    warnings: list[str] = []
    tables: list[ExtractedTable] = []
    if built:
        if selected is not None and selected >= len(built):
            raise NoTabularDataError(f"DOCX table index {selected} does not exist. Found {len(built)} tables.")
        chosen = [built[selected]] if selected is not None else [max(built, key=lambda item: len(item[0]))]
        for idx, (df, cols, originals) in enumerate(chosen):
            parts, rows, _ = write_dataframe_parts(df, raw_dir, f"docx_table_{selected if selected is not None else idx}")
            tables.append(ExtractedTable(name=f"docx_table_{idx + 1}", columns=cols, rows=rows, parquet_parts=parts, meta={"original_columns": originals, "source": "docx_table"}))
    else:
        if not text:
            raise NoTabularDataError("The Word document has no text or tables.")
        df = _lines_dataframe(text)
        parts, rows, cols = write_dataframe_parts(df, raw_dir, "docx_text")
        tables.append(ExtractedTable(name="docx_text", columns=cols, rows=rows, parquet_parts=parts, meta={"original_columns": cols, "source": "docx_text"}))
        warnings.append("No tables were found in the DOCX file. Paragraph text was extracted as lines.")
    return ExtractionResult(format="docx", label="Word document (DOCX)", tables=tables, text=text[:500_000], metadata={"tables_found": len(built), "paragraphs": len(paragraphs)}, warnings=warnings)


def extract_image(path: Path, fmt: str, raw_dir: Path) -> ExtractionResult:
    from PIL import Image, ImageSequence

    try:
        image = Image.open(path)
    except Exception as exc:
        raise CorruptFileError(f"The image could not be opened: {exc}") from exc
    text_parts: list[str] = []
    frames = 0
    try:
        for frame in ImageSequence.Iterator(image):
            if frames >= MAX_OCR_PAGES:
                break
            rgb = frame.convert("RGB")
            text_parts.append(ocr_image(rgb))
            frames += 1
    except ExtractionError:
        raise
    except Exception as exc:
        raise CorruptFileError(f"OCR could not process the image: {exc}") from exc
    text = "\n".join(text_parts)
    if not text.strip():
        raise NoTabularDataError("OCR found no readable text in the image. Use a sharper, higher-resolution image.")
    df = _lines_dataframe(text)
    parts, rows, cols = write_dataframe_parts(df, raw_dir, "ocr")
    table = ExtractedTable(name="ocr_text", columns=cols, rows=rows, parquet_parts=parts, meta={"original_columns": cols, "source": "ocr", "pages": frames})
    return ExtractionResult(
        format=fmt,
        label="Image (OCR)",
        tables=[table],
        text=text[:200_000],
        metadata={"pages": frames, "ocr": True},
        warnings=["Values were read from an image with OCR. Verify numbers and names before using them for decisions."],
    )
