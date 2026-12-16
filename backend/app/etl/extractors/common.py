from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from app.core.config import settings


def decode_file_text(path: str | Path, sample_bytes: int = 262_144) -> tuple[str, str]:
    """Return (encoding, decoded text sample) for a text file."""
    path = Path(path)
    raw = path.read_bytes()[:sample_bytes]
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return "utf-16", raw.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for encoding in ("utf-8-sig", "utf-8"):
        try:
            return encoding, raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    try:
        from charset_normalizer import from_bytes

        best = from_bytes(raw).best()
        if best is not None:
            return (best.encoding or "utf-8"), str(best)[:sample_bytes]
    except Exception:
        pass
    return "latin-1", raw.decode("latin-1", errors="replace")


def clean_header_names(columns: list[Any], prefix: str = "column") -> tuple[list[str], list[str]]:
    """Make header names usable while recording the original header text."""
    originals = ["" if c is None else str(c) for c in columns]
    clean: list[str] = []
    used: dict[str, int] = {}
    for idx, name in enumerate(originals):
        base = name.strip() if name and name.strip() else f"{prefix}_{idx + 1}"
        count = used.get(base, 0) + 1
        used[base] = count
        clean.append(base if count == 1 else f"{base}_{count}")
    return clean, originals


def sanitize_for_arrow(df: pd.DataFrame) -> pd.DataFrame:
    """Convert nested values to JSON text and mixed object columns to strings for Arrow."""
    out = df.copy()
    for col in out.columns:
        series = out[col]
        if series.dtype == object:
            def conv(value: Any) -> Any:
                if value is None:
                    return None
                if isinstance(value, (dict, list, tuple, set)):
                    return json.dumps(value, ensure_ascii=False, default=str)
                try:
                    if isinstance(value, float) and math.isnan(value):
                        return None
                except Exception:
                    pass
                return value

            converted = series.map(conv)
            kinds = {type(v) for v in converted.dropna().head(200) if v is not None}
            if len(kinds) > 1:
                converted = converted.map(
                    lambda v: None if v is None or v == "" else str(v)
                )
            out[col] = converted
    return out


def write_dataframe_parts(
    df: pd.DataFrame,
    raw_dir: str | Path,
    prefix: str,
    chunk_rows: int | None = None,
) -> tuple[list[str], int, list[str]]:
    """Write a DataFrame to raw Parquet parts, keeping the original source values."""
    raw_dir = Path(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    columns = [str(c) for c in df.columns]
    chunk_rows = chunk_rows or settings.csv_chunk_rows
    parts: list[str] = []
    total = 0
    if len(df) == 0:
        return parts, 0, columns
    for idx, start in enumerate(range(0, len(df), chunk_rows)):
        chunk = sanitize_for_arrow(df.iloc[start : start + chunk_rows])
        table = pa.Table.from_pandas(chunk, preserve_index=False)
        part = raw_dir / f"{prefix}_raw_{idx:05d}.parquet"
        pq.write_table(table, part, compression="zstd")
        parts.append(part.as_posix())
        total += len(chunk)
    return parts, total, columns


def rows_to_dataframe(rows: list[list[Any]], header: list[Any] | None = None) -> tuple[pd.DataFrame, list[str], list[str]]:
    """Build a DataFrame from table rows, trimming empty trailing columns/rows."""
    if not rows:
        return pd.DataFrame(), [], []
    width = max(len(r) for r in rows)
    padded = [list(r) + [None] * (width - len(r)) for r in rows]
    if header is None:
        header = [f"column_{i + 1}" for i in range(width)]
    else:
        header = list(header) + [""] * (width - len(header))
    cols, originals = clean_header_names(header[:width])
    df = pd.DataFrame(padded, columns=cols)
    # Drop columns that are completely empty and unnamed in the header.
    keep = [c for i, c in enumerate(cols) if not (originals[i].strip() == "" and df[c].isna().all() or originals[i].strip() == "" and (df[c].astype(str).str.strip() == "").all())]
    if not keep:
        return pd.DataFrame(), [], []
    return df[keep], [str(c) for c in df[keep].columns], [originals[cols.index(c)] for c in keep]
