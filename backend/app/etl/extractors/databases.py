"""Database source extractors: SQLite files and SQL dump files (INSERT statements)."""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, Iterator

import pandas as pd

from app.core.config import settings
from app.core.errors import CorruptFileError, NoTabularDataError
from app.etl.detect import list_sql_tables
from app.etl.extractors.common import write_dataframe_parts
from app.etl.types import ExtractedTable, ExtractionResult


def _quote_sqlite(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def extract_sqlite(path: Path, options: dict, raw_dir: Path) -> ExtractionResult:
    """Read a SQLite database file in read-only mode. SQL statements are never executed from user text."""
    try:
        con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    except Exception as exc:
        raise CorruptFileError(f"The SQLite database could not be opened: {exc}") from exc
    try:
        names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
        if not names:
            raise NoTabularDataError("The SQLite database does not contain any tables.")
        selected = options.get("table_name")
        if selected:
            if selected not in names:
                raise NoTabularDataError(f"Table '{selected}' was not found. Available tables: {', '.join(names)}.")
            table_name = selected
        else:
            # Pick the table with the most rows.
            table_name = max(names, key=lambda n: con.execute(f"SELECT COUNT(*) FROM {_quote_sqlite(n)}").fetchone()[0])
        cursor = con.execute(f"SELECT * FROM {_quote_sqlite(table_name)}")
        columns = [d[0] for d in cursor.description or []]
        if not columns:
            raise NoTabularDataError(f"Table '{table_name}' has no columns.")
        parts: list[str] = []
        rows = 0
        batch_size = max(1000, settings.csv_chunk_rows)
        while True:
            batch = cursor.fetchmany(batch_size)
            if not batch:
                break
            df = pd.DataFrame(batch, columns=columns)
            new_parts, count, _ = write_dataframe_parts(df, raw_dir, "sqlite")
            parts.extend(new_parts)
            rows += count
        if rows == 0:
            raise NoTabularDataError(f"Table '{table_name}' is empty.")
    except NoTabularDataError:
        raise
    except sqlite3.Error as exc:
        raise CorruptFileError(f"The SQLite database could not be read: {exc}") from exc
    finally:
        con.close()
    table = ExtractedTable(name=table_name, columns=columns, rows=rows, parquet_parts=parts, meta={"original_columns": columns, "tables": names, "table": table_name, "read_only": True})
    return ExtractionResult(format="sqlite", label="SQLite database", tables=[table], metadata={"tables": names, "selected_table": table_name})


# ------------------------- SQL dump parsing -------------------------

_NUMERIC_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")


def _convert_token(token: str) -> Any:
    text = token.strip()
    upper = text.upper()
    if upper == "NULL":
        return None
    if upper == "TRUE":
        return True
    if upper == "FALSE":
        return False
    if _NUMERIC_RE.match(text):
        try:
            return int(text) if re.fullmatch(r"[+-]?\d+", text) else float(text)
        except ValueError:
            return text
    return text


def _read_value(text: str, pos: int) -> tuple[Any, int]:
    n = len(text)
    while pos < n and text[pos].isspace():
        pos += 1
    if pos >= n:
        return None, pos
    ch = text[pos]
    if ch in ("'", '"'):
        quote = ch
        pos += 1
        buf: list[str] = []
        while pos < n:
            c = text[pos]
            if c == "\\" and pos + 1 < n:
                nxt = text[pos + 1]
                buf.append({"n": "\n", "r": "\r", "t": "\t", "0": "\0"}.get(nxt, nxt))
                pos += 2
                continue
            if c == quote:
                if pos + 1 < n and text[pos + 1] == quote:
                    buf.append(quote)
                    pos += 2
                    continue
                pos += 1
                break
            buf.append(c)
            pos += 1
        return "".join(buf), pos
    if ch == "(":
        depth = 0
        start = pos
        while pos < n:
            if text[pos] == "(":
                depth += 1
            elif text[pos] == ")":
                depth -= 1
                if depth == 0:
                    pos += 1
                    break
            pos += 1
        return text[start:pos], pos
    start = pos
    while pos < n and text[pos] not in ",)":
        pos += 1
    return _convert_token(text[start:pos]), pos


def _parse_tuples(text: str, pos: int) -> tuple[list[list[Any]], int]:
    """Parse (v1, v2), (v3, v4); starting at pos. Returns rows and end offset."""
    n = len(text)
    rows: list[list[Any]] = []
    while pos < n:
        while pos < n and text[pos].isspace():
            pos += 1
        if pos >= n or text[pos] != "(":
            break
        pos += 1
        row: list[Any] = []
        while pos < n:
            value, pos = _read_value(text, pos)
            row.append(value)
            while pos < n and text[pos].isspace():
                pos += 1
            if pos < n and text[pos] == ",":
                pos += 1
                continue
            if pos < n and text[pos] == ")":
                pos += 1
                break
            # Unexpected character: stop this row safely.
            break
        rows.append(row)
        while pos < n and text[pos].isspace():
            pos += 1
        if pos < n and text[pos] == ",":
            pos += 1
            continue
        break
    return rows, pos


def _quote_ident_list(raw: str) -> list[str]:
    cols = []
    for part in raw.split(","):
        name = part.strip().strip("`\"[]")
        if name:
            cols.append(name)
    return cols


def extract_sql_dump(path: Path, options: dict, raw_dir: Path) -> ExtractionResult:
    """Parse INSERT INTO ... VALUES statements without executing any SQL."""
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    tables = list_sql_tables(path, "sql")
    if not tables:
        raise NoTabularDataError("No INSERT INTO statements or tables were found in the SQL dump. Only INSERT-based dumps are supported.")
    selected = options.get("table_name")
    if selected:
        if selected not in tables:
            raise NoTabularDataError(f"Table '{selected}' was not found in the SQL dump. Available tables: {', '.join(tables)}.")
        table_name = selected
    else:
        # Choose the table with the most INSERT statements.
        table_name = max(tables, key=lambda t: len(re.findall(rf"INSERT\s+INTO\s+[`\"\[]?{re.escape(t)}[`\"\]]?", text, flags=re.I)))

    columns: list[str] = []
    parts: list[str] = []
    rows_total = 0
    buffer: list[dict[str, Any]] = []

    def flush() -> None:
        nonlocal buffer, rows_total
        if not buffer:
            return
        df = pd.DataFrame(buffer, columns=columns)
        new_parts, count, _ = write_dataframe_parts(df, raw_dir, "sql_dump")
        parts.extend(new_parts)
        rows_total += count
        buffer = []

    pattern = re.compile(
        rf"INSERT\s+INTO\s+[`\"\[]?{re.escape(table_name)}[`\"\]]?\s*(?:\(([^)]*)\))?\s*VALUES\s*",
        flags=re.I,
    )
    try:
        for match in pattern.finditer(text):
            col_list = _quote_ident_list(match.group(1)) if match.group(1) else []
            parsed, _end = _parse_tuples(text, match.end())
            for values in parsed:
                if not values:
                    continue
                if not columns:
                    if col_list:
                        columns = col_list
                    else:
                        columns = [f"column_{i + 1}" for i in range(len(values))]
                if col_list and len(col_list) == len(values):
                    row = dict(zip(col_list, values))
                    if set(col_list) - set(columns):
                        columns.extend(c for c in col_list if c not in columns)
                elif len(values) == len(columns):
                    row = dict(zip(columns, values))
                else:
                    # Different arity (for example partial inserts); pad or add columns.
                    width = max(len(columns), len(values))
                    columns.extend(f"column_{i + 1}" for i in range(len(columns), width))
                    row = {columns[i]: (values[i] if i < len(values) else None) for i in range(width)}
                buffer.append(row)
                if len(buffer) >= max(1000, settings.csv_chunk_rows):
                    flush()
        flush()
    except Exception as exc:
        raise CorruptFileError(f"The SQL dump could not be parsed: {exc}") from exc
    if rows_total == 0 or not columns:
        raise NoTabularDataError(f"No INSERT rows were found for table '{table_name}'. The dump may use a different format (for example COPY or extended inserts split across statements).")
    table = ExtractedTable(name=table_name, columns=columns, rows=rows_total, parquet_parts=parts, meta={"original_columns": columns, "tables": tables, "table": table_name, "parser": "insert_values"})
    return ExtractionResult(format="sql", label="SQL dump", tables=[table], metadata={"tables": tables, "selected_table": table_name, "rows": rows_total})
