"""Spreadsheet extractors: XLSX, XLS, XLSB and ODS."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from app.core.errors import CorruptFileError, NoTabularDataError
from app.etl.detect import list_sheets
from app.etl.extractors.common import rows_to_dataframe, sanitize_for_arrow, write_dataframe_parts
from app.etl.types import ExtractedTable, ExtractionResult


def _rows_to_clean_rows(rows: list[list[Any]]) -> list[list[Any]]:
    cleaned: list[list[Any]] = []
    for row in rows:
        values = list(row)
        if not any(v not in (None, "") and not (isinstance(v, float) and pd.isna(v)) for v in values):
            continue
        # Trim trailing empty cells.
        while values and (values[-1] is None or values[-1] == "" or (isinstance(values[-1], float) and pd.isna(values[-1]))):
            values.pop()
        cleaned.append(values)
    return cleaned


def _read_xlsx(path: Path, sheet: str) -> list[list[Any]]:
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb[sheet]
        rows = [list(row) for row in ws.iter_rows(values_only=True)]
        return _rows_to_clean_rows(rows)
    finally:
        wb.close()


def _read_xls(path: Path, sheet: str) -> list[list[Any]]:
    import xlrd

    book = xlrd.open_workbook(str(path), on_demand=True)
    try:
        ws = book.sheet_by_name(sheet)
        rows = []
        for r in range(ws.nrows):
            row = []
            for c in range(ws.ncols):
                cell = ws.cell(r, c)
                value = cell.value
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        value = xlrd.xldate_as_datetime(value, book.datemode)
                    except Exception:
                        pass
                elif cell.ctype == xlrd.XL_CELL_EMPTY:
                    value = None
                row.append(value)
            rows.append(row)
        return _rows_to_clean_rows(rows)
    finally:
        book.release_resources()


def _read_xlsb(path: Path, sheet: str) -> list[list[Any]]:
    import pyxlsb

    rows: list[list[Any]] = []
    with pyxlsb.open_workbook(str(path)) as wb:
        with wb.get_sheet(sheet) as ws:
            for row in ws.rows:
                values = []
                for cell in row:
                    value = cell.v
                    # pyxlsb returns dates as serial numbers; convert when identified.
                    if getattr(cell, "f", None) == "d" or isinstance(value, str) and value.startswith("date"):
                        pass
                    values.append(value)
                rows.append(values)
    return _rows_to_clean_rows(rows)


def _read_ods(path: Path, sheet: str) -> list[list[Any]]:
    df = pd.read_excel(path, engine="odf", sheet_name=sheet, header=None, dtype=object)
    rows = [list(row) for row in df.itertuples(index=False, name=None)]
    return _rows_to_clean_rows(rows)


def extract_spreadsheet(path: Path, fmt: str, options: dict, raw_dir: Path) -> ExtractionResult:
    try:
        sheets = list_sheets(path, fmt)
    except Exception as exc:
        raise CorruptFileError(f"The {fmt.upper()} workbook could not be opened. It may be damaged or password protected: {exc}") from exc
    if not sheets:
        raise NoTabularDataError("The workbook does not contain any non-empty worksheets.")

    selected = options.get("sheet_name")
    if selected:
        if selected not in sheets:
            raise NoTabularDataError(f"Worksheet '{selected}' was not found. Available worksheets: {', '.join(sheets)}.")
        sheet = selected
    else:
        sheet = sheets[0]

    readers = {"xlsx": _read_xlsx, "xls": _read_xls, "xlsb": _read_xlsb, "ods": _read_ods}
    try:
        rows = readers[fmt](path, sheet)
    except Exception as exc:
        raise CorruptFileError(f"Worksheet '{sheet}' could not be read: {exc}") from exc
    if len(rows) < 2:
        raise NoTabularDataError(f"Worksheet '{sheet}' does not have a header row and at least one data row.")
    header = [("" if v is None else str(v)) for v in rows[0]]
    data_rows = rows[1:]
    df, cols, originals = rows_to_dataframe(data_rows, header)
    if df.empty:
        raise NoTabularDataError(f"Worksheet '{sheet}' does not contain tabular data.")

    parts, count, _ = write_dataframe_parts(df, raw_dir, "sheet", settings_chunk())
    table = ExtractedTable(
        name=sheet,
        columns=cols,
        rows=count,
        parquet_parts=parts,
        meta={"original_columns": originals, "sheet": sheet, "sheets": sheets},
    )
    return ExtractionResult(
        format=fmt,
        label={"xlsx": "Excel workbook (XLSX)", "xls": "Excel workbook (XLS)", "xlsb": "Excel binary workbook (XLSB)", "ods": "OpenDocument spreadsheet"}[fmt],
        tables=[table],
        metadata={"sheets": sheets, "selected_sheet": sheet},
    )


def settings_chunk() -> int:
    from app.core.config import settings

    return settings.csv_chunk_rows
