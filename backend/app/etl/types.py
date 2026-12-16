from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd


@dataclass
class DetectionResult:
    format: str
    label: str
    reason: str
    extension: str = ""
    warnings: list[str] = field(default_factory=list)


@dataclass
class ExtractedTable:
    name: str
    columns: list[str]
    rows: int = 0
    dataframe: pd.DataFrame | None = None
    parquet_parts: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class ExtractionResult:
    format: str
    label: str
    tables: list[ExtractedTable] = field(default_factory=list)
    text: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass
class TransformResult:
    columns: list[str]
    source_columns: dict[str, str]
    schema: list[dict[str, Any]]
    stats: dict[str, Any]
    transform_log: list[dict[str, Any]]
    staged_parts: list[str]
    staged_rows: int
    within_chunk_duplicates: int
    invalid_records: int
    sample_rows: list[dict[str, Any]]
    currency_codes: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
