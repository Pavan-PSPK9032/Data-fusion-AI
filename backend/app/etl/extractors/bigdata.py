"""Extractors for columnar and big-data formats: Parquet, Avro and ORC."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from app.core.config import settings
from app.core.errors import CorruptFileError, ExtractionError, NoTabularDataError
from app.etl.extractors.common import sanitize_for_arrow
from app.etl.types import ExtractedTable, ExtractionResult


def extract_parquet(path: Path, raw_dir: Path) -> ExtractionResult:
    try:
        pf = pq.ParquetFile(path)
    except Exception as exc:
        raise CorruptFileError(f"The Parquet file could not be opened: {exc}") from exc
    columns = list(pf.schema_arrow.names)
    if not columns:
        raise NoTabularDataError("The Parquet file has no columns.")
    chunk_rows = max(1000, settings.csv_chunk_rows)
    parts: list[str] = []
    rows = 0
    try:
        for idx, batch in enumerate(pf.iter_batches(batch_size=chunk_rows)):
            if batch.num_rows == 0:
                continue
            part = raw_dir / f"parquet_raw_{idx:05d}.parquet"
            pq.write_table(pa.Table.from_batches([batch]), part, compression="zstd")
            parts.append(part.as_posix())
            rows += batch.num_rows
    except Exception as exc:
        raise CorruptFileError(f"The Parquet data could not be read: {exc}") from exc
    if rows == 0:
        raise NoTabularDataError("The Parquet file has columns but no rows.")
    table = ExtractedTable(name="parquet", columns=columns, rows=rows, parquet_parts=parts, meta={"original_columns": columns, "row_groups": pf.num_row_groups, "streamed": True})
    return ExtractionResult(format="parquet", label="Apache Parquet", tables=[table], metadata={"row_groups": pf.num_row_groups, "chunks": len(parts)})


def extract_orc(path: Path, raw_dir: Path) -> ExtractionResult:
    try:
        import pyarrow.orc as orc

        reader = orc.ORCFile(path)
    except Exception as exc:
        raise CorruptFileError(f"The ORC file could not be opened: {exc}") from exc
    columns = list(reader.schema.names)
    if not columns:
        raise NoTabularDataError("The ORC file has no columns.")
    parts: list[str] = []
    rows = 0
    try:
        for stripe_index in range(reader.nstripes):
            batch = reader.read_stripe(stripe_index)
            if batch.num_rows == 0:
                continue
            part = raw_dir / f"orc_raw_{stripe_index:05d}.parquet"
            table_batch = batch if isinstance(batch, pa.Table) else pa.Table.from_batches([batch])
            pq.write_table(table_batch, part, compression="zstd")
            parts.append(part.as_posix())
            rows += batch.num_rows
    except Exception as exc:
        raise CorruptFileError(f"The ORC data could not be read: {exc}") from exc
    if rows == 0:
        raise NoTabularDataError("The ORC file has columns but no rows.")
    table = ExtractedTable(name="orc", columns=columns, rows=rows, parquet_parts=parts, meta={"original_columns": columns, "stripes": reader.nstripes, "streamed": True})
    return ExtractionResult(format="orc", label="Apache ORC", tables=[table], metadata={"stripes": reader.nstripes, "chunks": len(parts)})


def extract_avro(path: Path, raw_dir: Path) -> ExtractionResult:
    try:
        from fastavro import reader as avro_reader
    except ImportError as exc:  # pragma: no cover
        raise ExtractionError("Avro extraction requires fastavro. Install backend/requirements.txt.") from exc
    columns: list[str] = []
    try:
        with path.open("rb") as fh:
            reader = avro_reader(fh)
            # Discover columns from the writer schema when available.
            for field in reader.writer_schema.get("fields", []):
                columns.append(str(field.get("name")))
    except Exception as exc:
        raise CorruptFileError(f"The Avro file could not be opened: {exc}") from exc

    chunk_rows = max(1000, settings.csv_chunk_rows)
    parts: list[str] = []
    rows = 0
    batch: list[dict] = []

    def flush() -> None:
        nonlocal batch, rows, columns
        if not batch:
            return
        if not columns:
            for record in batch:
                for key in record.keys():
                    if key not in columns:
                        columns.append(str(key))
        df = pd.DataFrame(batch).reindex(columns=columns)
        # Avro unions and records become nested Python values; write them as JSON text.
        df = sanitize_for_arrow(df)
        part = raw_dir / f"avro_raw_{len(parts):05d}.parquet"
        pq.write_table(pa.Table.from_pandas(df, preserve_index=False), part, compression="zstd")
        parts.append(part.as_posix())
        rows += len(df)
        batch = []

    try:
        with path.open("rb") as fh:
            for record in avro_reader(fh):
                batch.append(record if isinstance(record, dict) else {"value": record})
                if len(batch) >= chunk_rows:
                    flush()
        flush()
    except Exception as exc:
        raise CorruptFileError(f"The Avro data could not be read: {exc}") from exc
    if rows == 0 or not columns:
        raise NoTabularDataError("The Avro file has no readable records.")
    table = ExtractedTable(name="avro", columns=columns, rows=rows, parquet_parts=parts, meta={"original_columns": columns, "streamed": True})
    return ExtractionResult(format="avro", label="Apache Avro", tables=[table], metadata={"records": rows, "chunks": len(parts)})
