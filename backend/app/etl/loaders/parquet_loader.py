"""Load staged Parquet parts into a de-duplicated analytical Parquet dataset using DuckDB."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core.errors import ETLException


class LoadResult:
    def __init__(self, parquet_path: str, row_count: int, staged_rows: int, duplicate_records: int, columns: list[str]):
        self.parquet_path = parquet_path
        self.row_count = row_count
        self.staged_rows = staged_rows
        self.duplicate_records = duplicate_records
        self.columns = columns


def _sql_quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def load_parquet(staged_parts: list[str], final_path: str | Path, columns: list[str]) -> LoadResult:
    """Create the analytical Parquet file: exact global de-duplication + ZSTD compression.

    DuckDB performs the distinct operation out of core, so all rows are not loaded into Python memory.
    """
    if not staged_parts:
        raise ETLException("No staged Parquet parts were produced by the transform stage.")
    final_path = Path(final_path)
    final_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = final_path.with_suffix(".tmp.parquet")
    try:
        import duckdb

        con = duckdb.connect(database=":memory:")
        try:
            con.execute("SET memory_limit='2GB'")
            con.execute("SET threads=4")
            staged_glob = (Path(staged_parts[0]).parent / "staged_*.parquet").as_posix().replace("'", "''")
            staged_rows = int(con.execute(f"SELECT COUNT(*) FROM read_parquet('{staged_glob}')").fetchone()[0])
            select_cols = ", ".join(_sql_quote_ident(c) for c in columns)
            out_sql = temp_path.as_posix().replace("'", "''")
            con.execute(
                f"COPY (SELECT DISTINCT {select_cols} FROM read_parquet('{staged_glob}')) TO '{out_sql}' "
                "(FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)"
            )
            row_count = int(con.execute(f"SELECT COUNT(*) FROM read_parquet('{out_sql}')").fetchone()[0])
            actual_columns = [row[0] for row in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{out_sql}')").fetchall()]
        finally:
            con.close()
        if actual_columns[: len(columns)] != columns:
            raise ETLException("The analytical Parquet schema does not match the transformed schema.")
        if temp_path.exists():
            if final_path.exists():
                final_path.unlink()
            temp_path.replace(final_path)
    except ETLException:
        raise
    except Exception as exc:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)
        raise ETLException(f"Loading the cleaned data into analytical storage failed: {exc}") from exc
    return LoadResult(
        parquet_path=final_path.as_posix(),
        row_count=row_count,
        staged_rows=staged_rows,
        duplicate_records=staged_rows - row_count,
        columns=columns,
    )


def read_parquet_rows(parquet_path: str | Path, limit: int = 50, offset: int = 0, order_by: str | None = None, descending: bool = False) -> list[dict[str, Any]]:
    """Read a page of rows from a dataset Parquet file via DuckDB."""
    import duckdb

    path = Path(parquet_path)
    if not path.exists():
        return []
    con = duckdb.connect(database=":memory:")
    try:
        rel = con.execute("SELECT * FROM read_parquet(?) LIMIT ? OFFSET ?", [path.as_posix(), int(limit), int(offset)])
        columns = [d[0] for d in rel.description]
        rows = rel.fetchall()
    finally:
        con.close()
    from app.etl.transformers.engine import _jsonable_value

    return [{col: _jsonable_value(val) for col, val in zip(columns, row)} for row in rows]


def duckdb_query(parquet_path: str | Path, sql: str, params: list[Any] | None = None) -> tuple[list[str], list[tuple]]:
    """Run a read-only DuckDB query with the dataset registered as view `dataset`."""
    import duckdb

    con = duckdb.connect(database=":memory:")
    try:
        con.execute("SET memory_limit='2GB'")
        raw_path = Path(parquet_path).as_posix()
        con.execute(f"CREATE VIEW dataset AS SELECT * FROM read_parquet('{raw_path.replace(chr(39), chr(39) * 2)}')")
        rel = con.execute(sql, params or [])
        columns = [d[0] for d in rel.description] if rel.description else []
        rows = rel.fetchall() if rel.description else []
        return columns, rows
    finally:
        con.close()
