"""Schema, data-type and business-semantic inference that does not depend on fixed column names."""
from __future__ import annotations

import re
import unicodedata
from typing import Any

import pandas as pd

MISSING_TOKENS = {
    "",
    "na",
    "n/a",
    "null",
    "none",
    "nan",
    "nil",
    "-",
    "--",
    "unknown",
    "undefined",
    "<na>",
    "#n/a",
    "#na",
}

CURRENCY_SYMBOLS = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "₹": "INR",
    "¥": "JPY",
    "₩": "KRW",
    "₽": "RUB",
    "₺": "TRY",
    "R$": "BRL",
    "A$": "AUD",
    "C$": "CAD",
    "CHF": "CHF",
    "USD": "USD",
    "EUR": "EUR",
    "GBP": "GBP",
    "INR": "INR",
    "JPY": "JPY",
    "CAD": "CAD",
    "AUD": "AUD",
}

BOOLEAN_TRUE = {"true", "yes", "y", "t", "1"}
BOOLEAN_FALSE = {"false", "no", "n", "f", "0"}

SEMANTIC_LABELS = {
    "revenue": "Revenue",
    "cost": "Cost / Expense",
    "profit": "Profit",
    "quantity": "Quantity",
    "price": "Price / Rate",
    "percent": "Percentage",
    "customer": "Customer",
    "product": "Product",
    "category": "Category / Group",
    "region": "Region / Geography",
    "date": "Date / Time",
    "identifier": "Identifier",
    "boolean": "Boolean flag",
    "numeric": "Numeric measure",
    "text": "Text",
}

AMBIGUOUS_GENERIC_COLUMNS = {
    "amount",
    "total_amount",
    "transaction_value",
    "transaction_amount",
    "total_value",
    "order_value",
    "value",
    "total",
    "figure",
    "balance",
}


def normalize_column_name(name: Any, index: int = 0) -> str:
    text = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode("ascii")
    text = text.strip().lower()
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    text = re.sub(r"_+", "_", text)
    if not text:
        text = f"column_{index + 1}"
    if text[0].isdigit():
        text = f"f_{text}"
    return text


def make_unique_columns(names: list[Any]) -> tuple[list[str], dict[str, str]]:
    """Return clean, unique column names and a clean -> original mapping."""
    clean: list[str] = []
    used: set[str] = set()
    mapping: dict[str, str] = {}
    for idx, original in enumerate(names):
        base = normalize_column_name(original, idx)
        candidate = base
        suffix = 2
        while candidate in used:
            candidate = f"{base}_{suffix}"
            suffix += 1
        used.add(candidate)
        clean.append(candidate)
        mapping[candidate] = str(original)
    return clean, mapping


def _is_missing_scalar(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and pd.isna(value):
        return True
    try:
        if pd.isna(value) is True:
            return True
    except (TypeError, ValueError):
        pass
    if isinstance(value, str):
        return value.strip().lower() in MISSING_TOKENS
    return False


def clean_text_series(series: pd.Series) -> pd.Series:
    def clean(value: Any) -> Any:
        if _is_missing_scalar(value):
            return pd.NA
        if isinstance(value, str):
            text = re.sub(r"\s+", " ", value.replace("\u00a0", " ").replace("\u200b", " ")).strip()
            return pd.NA if text.lower() in MISSING_TOKENS else text
        return value

    return series.map(clean)


def detect_currency(series: pd.Series) -> str | None:
    counts: dict[str, int] = {}
    pattern = re.compile(r"(R\$|A\$|C\$|[$€£₹¥₩₽₺]|\b(?:USD|EUR|GBP|INR|JPY|CAD|AUD|CHF)\b)", re.I)
    for value in series.dropna().astype(str).head(5000):
        for match in pattern.findall(value):
            code = CURRENCY_SYMBOLS.get(match.upper()) or CURRENCY_SYMBOLS.get(match)
            if code:
                counts[code] = counts.get(code, 0) + 1
    if not counts:
        return None
    return max(counts, key=counts.get)


def parse_numeric_series(series: pd.Series) -> tuple[pd.Series, pd.Series, str | None]:
    """Parse numbers with currency symbols, thousands separators, parentheses and percent signs.

    Returns (numeric values, failure mask for non-missing cells, detected currency).
    """
    non_missing = series.notna()
    cleaned = series.astype("string").str.strip()
    currency = detect_currency(series)

    def strip_affixes(value: Any) -> tuple[Any, float]:
        if value is None or pd.isna(value):
            return pd.NA, 1.0
        text = str(value).strip()
        if not text:
            return pd.NA, 1.0
        negative = text.startswith("(") and text.endswith(")")
        if negative:
            text = text[1:-1].strip()
        multiplier = 1.0
        if text.endswith("%"):
            multiplier = 1.0
            text = text[:-1].strip()
        text = re.sub(r"(?i)\b(?:USD|EUR|GBP|INR|JPY|CAD|AUD|CHF|KRW|RUB|TRY)\b", "", text)
        text = re.sub(r"R\$|A\$|C\$|[$€£₹¥₩₽₺]", "", text)
        text = text.replace("\u00a0", "").replace(" ", "")
        # Thousands separators: 1,234,567.89 or 1.234.567,89 (European style)
        if re.match(r"^-?\d{1,3}(\.\d{3})+(,\d+)?$", text):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
        text = text.replace("−", "-")
        if negative:
            text = f"-{text}"
        return text, multiplier

    parsed = cleaned.map(strip_affixes)
    texts = parsed.map(lambda item: item[0])
    numeric = pd.to_numeric(texts, errors="coerce")
    failure = non_missing & numeric.isna()
    return numeric.astype("float64"), failure, currency


def parse_datetime_series(series: pd.Series) -> tuple[pd.Series, pd.Series]:
    non_missing = series.notna()
    # Excel serial dates appear as numbers in spreadsheet or CSV date columns.
    if pd.api.types.is_numeric_dtype(series):
        numeric = pd.to_numeric(series, errors="coerce")
        plausible = numeric.between(20_000, 80_000)
        converted = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")
        if plausible.any():
            converted.loc[plausible] = pd.to_datetime("1899-12-30") + pd.to_timedelta(numeric[plausible], unit="D")
        failure = non_missing & converted.isna()
        return converted, failure
    text = series.astype("string").str.strip()
    try:
        parsed = pd.to_datetime(text, errors="coerce", format="mixed", dayfirst=False)
    except (ValueError, TypeError):
        parsed = pd.to_datetime(text, errors="coerce")
    failure = non_missing & parsed.isna()
    return parsed, failure


def _parse_boolean(series: pd.Series) -> tuple[pd.Series, pd.Series]:
    lowered = series.astype("string").str.strip().str.lower()
    mapped = lowered.map(
        lambda v: True if v in BOOLEAN_TRUE else (False if v in BOOLEAN_FALSE else pd.NA)
    ).astype("boolean")
    failure = series.notna() & mapped.isna()
    return mapped, failure


def infer_column_type(series: pd.Series, name: str) -> tuple[str, float, str | None]:
    """Infer the logical type of one column from a sample.

    Returns (dtype, confidence, currency). Types: integer, float, boolean, datetime, string.
    """
    non_missing = series.dropna()
    if len(non_missing) == 0:
        return "string", 0.3, None

    # Already-typed numeric values (from Excel/Parquet/etc.)
    if pd.api.types.is_bool_dtype(series):
        return "boolean", 1.0, None
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime", 1.0, None
    if pd.api.types.is_integer_dtype(series):
        return "integer", 1.0, None
    if pd.api.types.is_float_dtype(series):
        values = non_missing.dropna()
        if len(values) and (values % 1 == 0).all():
            return "integer", 0.95, None
        return "float", 1.0, None

    text_sample = non_missing.astype(str).head(5000)
    lowered = set(text_sample.str.strip().str.lower())
    name_hint = name.lower()
    looks_boolean_tokens = lowered.issubset(BOOLEAN_TRUE | BOOLEAN_FALSE) and bool(lowered)
    # 1/0 values in a numeric-looking column are numeric, not boolean, unless the name says flag/active.
    if looks_boolean_tokens and (lowered - {"1", "0"}) or any(k in name_hint for k in ("flag", "active", "enabled", "is_")):
        if lowered.issubset(BOOLEAN_TRUE | BOOLEAN_FALSE):
            return "boolean", 0.9, None

    # Dates: require either a date-like name or clearly date-formatted strings.
    numeric, numeric_fail, currency = parse_numeric_series(series)
    n = len(non_missing)
    numeric_ok = 1 - float(numeric_fail.sum()) / n
    date_name = bool(re.search(r"(date|time|timestamp|created|updated|month|day|period|year_month)", name_hint))
    date_pattern = re.compile(
        r"^\s*(\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{2,4}|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{2,4}|\d{4}[-/.]\d{1,2}|[A-Za-z]{3,9}\s+\d{4})([ T].*)?\s*$"
    )
    date_like_ratio = float(text_sample.str.match(date_pattern).sum()) / n
    # Numbers are checked before dates: strings like "8420.00" must not be read as the year 8420.
    # Pure years such as 2023 are also numeric, not timestamps.
    if numeric_ok >= 0.9:
        values = numeric.dropna()
        if len(values) and (values % 1 == 0).all():
            return "integer", round(numeric_ok, 2), currency
        return "float", round(numeric_ok, 2), currency
    if date_like_ratio >= 0.7 or (date_name and date_like_ratio >= 0.4):
        parsed, fail = parse_datetime_series(series)
        if (1 - float(fail.sum()) / n) >= 0.7:
            return "datetime", round(1 - float(fail.sum()) / n, 2), None
    if date_name and numeric_ok >= 0.85 and pd.api.types.is_numeric_dtype(series):
        values = pd.to_numeric(series, errors="coerce").dropna()
        if len(values) and values.between(20_000, 80_000).mean() > 0.9:
            return "datetime", 0.85, None

    return "string", 0.8, None


def infer_semantic(name: str, dtype: str) -> tuple[str, str, bool, float]:
    """Infer (semantic, role, ambiguous, confidence) from a normalized column name and dtype."""
    n = name.lower()
    tokens = set(re.split(r"[_\W]+", n))
    is_measure_type = dtype in ("integer", "float")
    is_text_type = dtype in ("string", "boolean")

    def has(*words: str) -> bool:
        return any(word in n for word in words)

    # --- dates ---
    if dtype == "datetime":
        return "date", "date", False, 0.95

    if dtype == "boolean":
        return "boolean", "dimension", False, 0.9

    # --- identifiers (before numeric measures) ---
    id_like = (
        n == "id"
        or n.endswith("_id")
        or n.endswith("_code")
        or n.endswith("_number")
        or n.endswith("_no")
        or n in {"sku", "isbn", "uuid", "invoice", "invoice_no", "order_no", "order_number", "zip", "zipcode", "postal_code"}
    )
    if id_like:
        if has("customer", "client", "buyer", "account"):
            return "customer", "identifier", False, 0.9
        if has("product", "item", "sku"):
            return "product", "identifier", False, 0.9
        return "identifier", "identifier", False, 0.9
    if is_measure_type and re.search(r"(^|_)(year|month|day|quarter|week|hour|minute|second)($|_)", n) and not has("sales", "revenue", "cost", "expense", "profit", "amount", "qty", "quantity"):
        return "date_part", "dimension", False, 0.75

    # --- generic amount candidates must be confirmed when numeric ---
    if is_measure_type and n in AMBIGUOUS_GENERIC_COLUMNS:
        return "revenue", "measure", True, 0.5

    # --- percentages ---
    if is_measure_type and (n.endswith("_pct") or n.endswith("_percent") or n.endswith("percentage") or "margin_pct" in n or n == "margin" or "rate" in tokens and "tax" in tokens):
        return "percent", "measure", n == "margin", 0.7

    # --- profit before cost/revenue (margin/profit contain hints) ---
    if is_measure_type and has("profit", "earnings", "net_income"):
        return "profit", "measure", False, 0.88
    if is_measure_type and has("unit_cost", "cost_per", "price_per"):
        return "cost", "measure", True, 0.6

    # --- cost / expense ---
    if is_measure_type and (has("cost", "expense", "expenditure", "spend", "cogs", "overhead") or tokens & {"spent", "spending"}):
        ambiguous = bool(tokens & {"unit", "avg", "average"})
        return "cost", "measure", ambiguous, 0.72 if ambiguous else 0.86

    # --- explicit revenue / sales ---
    revenue_exact = {
        "revenue",
        "sales",
        "total_revenue",
        "gross_revenue",
        "net_revenue",
        "net_sales",
        "gross_sales",
        "sales_revenue",
        "sales_amount",
        "total_sales",
        "turnover",
        "income",
        "gross_income",
        "total_income",
        "net_income_sales",
        "gmv",
    }
    if is_measure_type and n in revenue_exact:
        return "revenue", "measure", False, 0.95
    if is_measure_type and has("revenue", "sales") and not has("cost", "expense", "tax", "discount", "profit", "growth", "target", "margin", "unit", "per_", "return", "refund"):
        return "revenue", "measure", False, 0.86

    # --- quantity ---
    quantity_exact = {"quantity", "qty", "units", "units_sold", "unit_count", "volume", "stock", "inventory", "on_hand", "stock_qty", "quantity_sold"}
    if is_measure_type and (n in quantity_exact or (has("quantity", "qty", "units_sold") and not has("price", "cost", "amount"))):
        return "quantity", "measure", False, 0.86
    if is_measure_type and has("stock", "inventory") and not has("value", "cost", "amount", "price"):
        return "quantity", "measure", bool(has("value")), 0.7

    # --- price ---
    if is_measure_type and (n in {"price", "unit_price", "rate", "unitprice", "price_per_unit"} or has("price") and not has("sales", "revenue", "total")):
        return "price", "measure", n == "rate", 0.82 if n != "rate" else 0.55

    # --- text dimensions / identifiers ---
    if has("customer", "client", "buyer"):
        return "customer", "dimension" if not id_like else "identifier", False, 0.82
    if has("product", "item", "sku"):
        return "product", "dimension" if not id_like else "identifier", False, 0.82
    if has("category", "segment", "department", "product_type", "group", "channel") or n in {"type", "class"}:
        return "category", "dimension", False, 0.82
    if has("region", "country", "state", "city", "province", "territory", "location", "geo", "latitude", "longitude", "postal", "zip"):
        return "region", "geo" if is_text_type else "dimension", False, 0.8
    if has("description", "comment", "note", "review", "feedback", "address", "message"):
        return "text", "text" if is_text_type else "dimension", False, 0.72

    if is_measure_type:
        return "numeric", "measure", False, 0.6

    if is_text_type:
        return "text", "dimension", False, 0.55
    return "text", "dimension", False, 0.4


def public_schema_entry(profile: dict[str, Any]) -> dict[str, Any]:
    entry = dict(profile)
    entry["semantic_label"] = SEMANTIC_LABELS.get(profile.get("semantic", "text"), profile.get("semantic", "Text"))
    return entry
