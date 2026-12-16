"""Extractors for delimited text, JSON/JSONL, XML and HTML sources."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

import pandas as pd

from app.core.config import settings
from app.core.errors import CorruptFileError, ExtractionError, NoTabularDataError
from app.etl.extractors.common import (
    clean_header_names,
    decode_file_text,
    rows_to_dataframe,
    sanitize_for_arrow,
    write_dataframe_parts,
)
from app.etl.types import ExtractedTable, ExtractionResult


def _sniff_delimiter(sample: str, default: str = ",") -> str:
    lines = [line for line in sample.splitlines() if line.strip()][:20]
    if len(lines) < 2:
        return default
    try:
        return csv.Sniffer().sniff("\n".join(lines), delimiters=",;\t|").delimiter
    except csv.Error:
        pass
    best, best_cols = default, 1
    for delim in (",", "\t", ";", "|"):
        counts = [line.count(delim) + 1 for line in lines]
        if counts[0] >= 2 and len(set(counts)) <= max(1, len(counts) // 4) and counts[0] > best_cols:
            best, best_cols = delim, counts[0]
    return best


def extract_delimited(path: Path, fmt: str, options: dict, raw_dir: Path, table_name: str = "data") -> ExtractionResult:
    encoding, sample = decode_file_text(path)
    delimiter = "\t" if fmt == "tsv" else _sniff_delimiter(sample, ",")
    if fmt == "csv" and "," not in sample.splitlines()[0] if sample.splitlines() else False:
        delimiter = _sniff_delimiter(sample, ",")

    chunksize = max(1000, settings.csv_chunk_rows)
    parts: list[str] = []
    columns: list[str] = []
    originals: list[str] = []
    total_rows = 0
    skipped = 0
    read_options = dict(
        sep=delimiter,
        encoding=encoding,
        dtype=object,
        keep_default_na=False,
        na_filter=False,
        chunksize=chunksize,
        skip_blank_lines=True,
        on_bad_lines="skip",
        engine="python",
    )
    try:
        reader = pd.read_csv(path, **read_options)
        for idx, chunk in enumerate(reader):
            chunk = chunk.dropna(how="all")
            if chunk.empty:
                continue
            if idx == 0:
                columns, originals = clean_header_names(list(chunk.columns))
                chunk.columns = columns
            else:
                chunk.columns = columns[: len(chunk.columns)]
                if len(chunk.columns) != len(columns):
                    skipped += 1
                    continue
            part_df = sanitize_for_arrow(chunk.reset_index(drop=True))
            part_path = raw_dir / f"{table_name}_raw_{len(parts):05d}.parquet"
            import pyarrow as pa
            import pyarrow.parquet as pq

            table = pa.Table.from_pandas(part_df, preserve_index=False)
            pq.write_table(table, part_path, compression="zstd")
            parts.append(part_path.as_posix())
            total_rows += len(part_df)
    except pd.errors.EmptyDataError as exc:
        raise NoTabularDataError("The file has no header or data rows.") from exc
    except Exception as exc:
        raise CorruptFileError(f"The {fmt.upper()} parser could not read this file: {exc}") from exc

    if not columns:
        raise NoTabularDataError("The file has a header but no data rows to analyze.")
    if total_rows == 0:
        raise NoTabularDataError("The file has a header but no data rows to analyze.")

    table = ExtractedTable(
        name=table_name,
        columns=columns,
        rows=total_rows,
        parquet_parts=parts,
        meta={
            "delimiter": delimiter,
            "encoding": encoding,
            "original_columns": originals,
            "skipped_malformed_lines": skipped,
            "streamed": True,
        },
    )
    warnings = []
    if skipped:
        warnings.append(f"{skipped} malformed or truncated lines were skipped during CSV parsing.")
    return ExtractionResult(
        format=fmt,
        label="CSV" if fmt == "csv" else "TSV",
        tables=[table],
        metadata={"encoding": encoding, "delimiter": delimiter, "chunks": len(parts)},
        warnings=warnings,
    )


def _flatten_records(records: list[Any], max_depth: int = 2) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for record in records:
        if isinstance(record, dict):
            rows.append(record)
        else:
            rows.append({"value": record})
    try:
        return pd.json_normalize(rows, max_level=max_depth, sep=".")
    except Exception:
        # Fallback for deeply nested / mixed structures.
        flat_rows = []
        for row in rows:
            flat: dict[str, Any] = {}
            for key, value in row.items():
                if isinstance(value, dict):
                    for k2, v2 in value.items():
                        flat[f"{key}.{k2}"] = json.dumps(v2, ensure_ascii=False, default=str) if isinstance(v2, (dict, list)) else v2
                elif isinstance(value, list):
                    flat[key] = json.dumps(value, ensure_ascii=False, default=str)
                else:
                    flat[key] = value
            flat_rows.append(flat)
        return pd.DataFrame(flat_rows)


def _json_tables(payload: Any) -> list[tuple[str, list[Any]]]:
    """Find tables in common JSON shapes: array of objects, object with array fields, nested data."""
    if isinstance(payload, list):
        return [("records", payload)]
    if isinstance(payload, dict):
        # Unwrap common single container keys first when they hold a list.
        for key in ("data", "records", "results", "items", "rows"):
            value = payload.get(key)
            if isinstance(value, list) and value:
                return _json_tables(value)
            if isinstance(value, dict) and len(payload) <= 3:
                nested = _json_tables(value)
                if nested and nested[0][1]:
                    return nested
        tables: list[tuple[str, list[Any]]] = []
        for key, value in payload.items():
            if isinstance(value, list) and value and any(isinstance(v, (dict, list)) for v in value[:50]):
                tables.append((str(key), value))
        if tables:
            return tables
        # Single record object.
        return [("record", [payload])]
    return [("value", [{"value": payload}])]


def extract_json(path: Path, raw_dir: Path, options: dict | None = None) -> ExtractionResult:
    options = options or {}
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CorruptFileError(f"The JSON is not valid: {exc.msg} (line {exc.lineno}, column {exc.colno}).") from exc

    found = _json_tables(payload)
    selected = options.get("table_name")
    if selected:
        found = [item for item in found if item[0] == selected]
        if not found:
            raise NoTabularDataError(f"JSON table '{selected}' was not found.")
    tables: list[ExtractedTable] = []
    warnings: list[str] = []
    for name, records in found:
        if not records:
            continue
        # A list of lists is a table with header row.
        if all(isinstance(r, list) for r in records):
            df, cols, originals = rows_to_dataframe(records)
            if df.empty:
                continue
            parts, rows, _ = write_dataframe_parts(df, raw_dir, name)
            tables.append(ExtractedTable(name=name, columns=cols, rows=rows, parquet_parts=parts, meta={"original_columns": originals, "nested": False}))
            continue
        df = _flatten_records(records)
        df, cols, originals = _rename_columns(df)
        if df.empty:
            continue
        parts, rows, _ = write_dataframe_parts(df, raw_dir, name)
        tables.append(ExtractedTable(name=name, columns=cols, rows=rows, parquet_parts=parts, meta={"original_columns": originals, "nested": any("." in c for c in cols), "records": len(records)}))

    if not tables:
        # A JSON object with no arrays still produces one row.
        df = _flatten_records([payload] if isinstance(payload, dict) else [{"value": payload}])
        df, cols, originals = _rename_columns(df)
        parts, rows, _ = write_dataframe_parts(df, raw_dir, "record")
        tables.append(ExtractedTable(name="record", columns=cols, rows=rows, parquet_parts=parts, meta={"original_columns": originals}))

    nested = any("." in c for t in tables for c in t.columns)
    if nested:
        warnings.append("Nested JSON objects were flattened into columns using dot notation.")
    return ExtractionResult(format="json", label="JSON", tables=tables, metadata={"tables_found": [t.name for t in tables], "nested": nested}, warnings=warnings)


def _rename_columns(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str], list[str]]:
    cols, originals = clean_header_names(list(df.columns))
    df = df.copy()
    df.columns = cols
    return df, cols, originals


def extract_jsonl(path: Path, raw_dir: Path, options: dict | None = None) -> ExtractionResult:
    encoding, _ = decode_file_text(path)
    parts: list[str] = []
    columns: list[str] = []
    originals: list[str] = []
    rows = 0
    bad_lines = 0
    batch: list[Any] = []
    batch_size = max(1000, settings.csv_chunk_rows)

    def flush() -> None:
        nonlocal rows, columns, originals, batch
        if not batch:
            return
        df = _flatten_records(batch)
        if not columns:
            df, columns, originals = _rename_columns(df)
        else:
            df = df.reindex(columns=columns)
        part_df = sanitize_for_arrow(df)
        import pyarrow as pa
        import pyarrow.parquet as pq

        part_path = raw_dir / f"records_raw_{len(parts):05d}.parquet"
        pq.write_table(pa.Table.from_pandas(part_df, preserve_index=False), part_path, compression="zstd")
        parts.append(part_path.as_posix())
        rows += len(df)
        batch = []

    with path.open("r", encoding=encoding, errors="replace") as fh:
        for line in fh:
            text = line.strip()
            if not text:
                continue
            try:
                batch.append(json.loads(text))
            except json.JSONDecodeError:
                bad_lines += 1
                continue
            if len(batch) >= batch_size:
                flush()
    flush()
    if not parts or rows == 0:
        raise NoTabularDataError("No valid JSON records were found in the JSON Lines file.")
    warnings = [f"{bad_lines} invalid JSON lines were skipped."] if bad_lines else []
    table = ExtractedTable(name="records", columns=columns, rows=rows, parquet_parts=parts, meta={"original_columns": originals, "bad_lines": bad_lines, "streamed": True})
    return ExtractionResult(format="jsonl", label="JSON Lines", tables=[table], metadata={"records": rows, "bad_lines": bad_lines}, warnings=warnings)


def _xml_rows(element) -> list[dict[str, Any]]:
    row: dict[str, Any] = {}
    for key, value in (element.attrib or {}).items():
        row[f"@{key}"] = value
    for child in element:
        tag = child.tag.split("}")[-1] if isinstance(child.tag, str) else str(child.tag)
        if len(child) == 0:
            text_value = (child.text or "").strip()
            if tag in row:
                idx = 2
                while f"{tag}_{idx}" in row:
                    idx += 1
                tag = f"{tag}_{idx}"
            row[tag] = text_value if text_value != "" else None
        else:
            nested = _xml_rows(child)
            row[tag] = json.dumps(nested[0] if len(nested) == 1 else nested, ensure_ascii=False, default=str)
    text_value = (element.text or "").strip()
    if not row and text_value:
        row["value"] = text_value
    return [row]


def extract_xml(path: Path, raw_dir: Path, options: dict | None = None) -> ExtractionResult:
    from lxml import etree

    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False, huge_tree=False)
    try:
        tree = etree.parse(str(path), parser)
    except (etree.XMLSyntaxError, ValueError) as exc:
        raise CorruptFileError(f"The XML document is not well formed: {exc}") from exc
    root = tree.getroot()

    def local(tag: Any) -> str:
        return tag.split("}")[-1] if isinstance(tag, str) else str(tag)

    groups: dict[str, list] = {}
    for child in root:
        groups.setdefault(local(child.tag), []).append(child)
    candidates = [(tag, items) for tag, items in groups.items() if len(items) >= 2]
    selected_name = (options or {}).get("table_name")
    tables: list[ExtractedTable] = []
    if candidates:
        if selected_name:
            candidates = [c for c in candidates if c[0] == selected_name]
            if not candidates:
                raise NoTabularDataError(f"XML record group '{selected_name}' was not found.")
        candidates.sort(key=lambda item: len(item[1]), reverse=True)
        for tag, items in candidates:
            records: list[dict[str, Any]] = []
            for item in items:
                if len(item) == 0 and not item.attrib:
                    records.append({tag: (item.text or "").strip()})
                else:
                    records.extend(_xml_rows(item))
            df = _flatten_records(records)
            df, cols, originals = _rename_columns(df)
            if df.empty:
                continue
            parts, rows, _ = write_dataframe_parts(df, raw_dir, tag)
            tables.append(ExtractedTable(name=tag, columns=cols, rows=rows, parquet_parts=parts, meta={"original_columns": originals, "records": len(items), "root": local(root.tag)}))
    else:
        root_row = _xml_rows(root)[0]
        df = pd.DataFrame([root_row])
        df, cols, originals = _rename_columns(df)
        parts, rows, _ = write_dataframe_parts(df, raw_dir, "record")
        tables.append(ExtractedTable(name="record", columns=cols, rows=rows, parquet_parts=parts, meta={"original_columns": originals, "root": local(root.tag)}))
    if not tables:
        raise NoTabularDataError("The XML document does not contain repeating records or values.")
    return ExtractionResult(format="xml", label="XML", tables=tables, metadata={"root": local(root.tag), "tables_found": [t.name for t in tables]})


def extract_html(path: Path, raw_dir: Path, options: dict | None = None) -> ExtractionResult:
    from bs4 import BeautifulSoup

    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    soup = BeautifulSoup(raw, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())

    found_tables = soup.find_all("table")
    built: list[tuple[str, pd.DataFrame, list[str], list[str], int]] = []
    for idx, table_tag in enumerate(found_tables):
        trs = table_tag.find_all("tr")
        if not trs:
            continue
        rows: list[list[str]] = []
        header: list[str] | None = None
        for tr in trs:
            cells = tr.find_all(["th", "td"])
            if not cells:
                continue
            values = [" ".join(cell.get_text(" ", strip=True).split()) for cell in cells]
            if header is None and (tr.find("th") is not None or not rows):
                header = values
                continue
            rows.append(values)
        if not rows:
            continue
        df, cols, originals = rows_to_dataframe(rows, header)
        if df.empty:
            continue
        caption = table_tag.find("caption")
        name = (caption.get_text(" ", strip=True) if caption else f"table_{idx + 1}")[:80] or f"table_{idx + 1}"
        built.append((name, df, cols, originals, len(rows)))

    selected = (options or {}).get("table_index")
    if built:
        if selected is not None and selected < len(built):
            built = [built[selected]]
        elif selected is not None and selected >= len(built):
            raise NoTabularDataError(f"HTML table index {selected} does not exist. Found {len(built)} tables.")
        else:
            built.sort(key=lambda item: item[4], reverse=True)
            built = built[:1]
        tables = []
        for name, df, cols, originals, _ in built:
            parts, rows, _ = write_dataframe_parts(df, raw_dir, "html_table")
            tables.append(ExtractedTable(name=name, columns=cols, rows=rows, parquet_parts=parts, meta={"original_columns": originals, "html_table": True}))
        return ExtractionResult(format="html", label="HTML", tables=tables, text=text, metadata={"tables_found": len(found_tables), "text_chars": len(text)})

    if not text:
        raise NoTabularDataError("The HTML document has no text or tables.")
    df = pd.DataFrame({"line_number": range(1, len(text.splitlines()) + 1), "text": text.splitlines()})
    parts, rows, cols = write_dataframe_parts(df, raw_dir, "html_text")
    table = ExtractedTable(name="text", columns=cols, rows=rows, parquet_parts=parts, meta={"original_columns": cols, "html_table": False})
    return ExtractionResult(format="html", label="HTML", tables=[table], text=text, metadata={"tables_found": 0, "text_chars": len(text)})


def extract_txt(path: Path, raw_dir: Path, options: dict | None = None) -> ExtractionResult:
    encoding, sample = decode_file_text(path)
    delimiter = _sniff_delimiter(sample, "")
    if delimiter and delimiter in (",", "\t", ";", "|"):
        # Treat a consistently delimited text file as tabular.
        return extract_delimited(path, "csv" if delimiter != "\t" else "tsv", options or {}, raw_dir)
    text = path.read_text(encoding=encoding, errors="replace")
    lines = text.splitlines()
    if not any(line.strip() for line in lines):
        raise NoTabularDataError("The text file is empty.")
    df = pd.DataFrame({"line_number": range(1, len(lines) + 1), "text": lines})
    parts, rows, cols = write_dataframe_parts(df, raw_dir, "text")
    table = ExtractedTable(name="text", columns=cols, rows=rows, parquet_parts=parts, meta={"original_columns": cols, "encoding": encoding})
    return ExtractionResult(format="txt", label="Text", tables=[table], text=text[:200_000], metadata={"lines": len(lines), "encoding": encoding})
