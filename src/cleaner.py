"""CSV loading, validation, and data cleaning helpers for shop sales files."""

from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

DATE_NAME_HINTS = ("date", "day", "time", "month", "timestamp")
NUMERIC_NAME_HINTS = (
    "qty",
    "quantity",
    "unit",
    "units",
    "count",
    "price",
    "cost",
    "amount",
    "total",
    "sales",
    "revenue",
    "discount",
    "tax",
    "profit",
)
INTEGER_NAME_HINTS = ("qty", "quantity", "units", "count")
CATEGORY_CASE_HINTS = ("category", "payment", "mode", "method", "type", "status", "region", "channel")
CURRENCY_PATTERN = re.compile(r"[$€£₹,\s]")
NUMERIC_LIKE_PATTERN = re.compile(r"^[+-]?[$€£₹]?\s*\d[\d,]*(\.\d+)?$")


class CSVValidationError(ValueError):
    """Raised when an uploaded file is empty, unreadable, or invalid CSV."""


@dataclass
class CleaningResult:
    """Container holding raw preview, cleaned DataFrame, rejected rows, and audit summary."""

    raw_preview: pd.DataFrame
    clean_df: pd.DataFrame
    rejected_df: pd.DataFrame
    column_types: dict[str, str]
    summary: dict[str, Any] = field(default_factory=dict)


def _to_snake_case(name: str, index: int) -> str:
    """Convert a messy CSV column header into a safe SQL snake_case identifier."""
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", str(name).strip().lower()).strip("_")
    if not cleaned:
        cleaned = f"col_{index + 1}"
    if cleaned[0].isdigit():
        cleaned = f"col_{cleaned}"
    return cleaned


def _deduplicate_column_names(raw_cols: list[Any]) -> tuple[list[str], dict[str, str]]:
    """Normalize column names and resolve any duplicate headers after cleaning."""
    seen: dict[str, int] = {}
    clean_cols: list[str] = []
    renamed: dict[str, str] = {}

    for idx, orig in enumerate(raw_cols):
        base = _to_snake_case(str(orig), idx)
        if base in seen:
            seen[base] += 1
            final = f"{base}_{seen[base]}"
        else:
            seen[base] = 1
            final = base
        clean_cols.append(final)
        if str(orig) != final:
            renamed[str(orig)] = final

    return clean_cols, renamed


def _is_missing(val: Any) -> bool:
    """Return True if a cell value is None, NaN, or blank text."""
    if val is None or pd.isna(val):
        return True
    return str(val).strip() == ""


def _parse_number(val: Any) -> float | None:
    """Strip currency/commas and parse a float; return None if invalid."""
    if _is_missing(val):
        return None
    cleaned = CURRENCY_PATTERN.sub("", str(val).strip())
    try:
        return float(cleaned)
    except ValueError:
        return None


def _detect_column_roles(df: pd.DataFrame) -> tuple[list[str], list[str], list[str]]:
    """Classify cleaned column names into date, numeric, and text columns."""
    date_cols: list[str] = []
    numeric_cols: list[str] = []
    text_cols: list[str] = []

    for col in df.columns:
        non_empty = [v for v in df[col].tolist() if not _is_missing(v)]
        if any(hint in col for hint in DATE_NAME_HINTS):
            date_cols.append(col)
        elif any(hint in col for hint in NUMERIC_NAME_HINTS):
            numeric_cols.append(col)
        elif non_empty:
            num_matches = sum(1 for v in non_empty if NUMERIC_LIKE_PATTERN.match(str(v).strip()))
            if num_matches / len(non_empty) >= 0.7:
                numeric_cols.append(col)
            else:
                text_cols.append(col)
        else:
            text_cols.append(col)

    return date_cols, numeric_cols, text_cols


def _find_first_matching_col(columns: list[str], keywords: tuple[str, ...]) -> str | None:
    """Find the first column whose name contains any keyword."""
    for col in columns:
        if any(kw in col for kw in keywords):
            return col
    return None


def load_csv_bytes(file_bytes: bytes, filename: str = "uploaded.csv") -> pd.DataFrame:
    """Read raw CSV bytes safely with clear error messages for empty or wrong files."""
    if not file_bytes or len(file_bytes.strip()) == 0:
        raise CSVValidationError(f"The file '{filename}' is empty. Please upload a valid CSV file with data.")

    if filename and not filename.lower().endswith(".csv"):
        raise CSVValidationError(
            f"Unsupported file type for '{filename}'. Please upload a .csv file."
        )

    decoded: str | None = None
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            decoded = file_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue

    if decoded is None:
        raise CSVValidationError(f"Could not read '{filename}' as text. Please save it as UTF-8 CSV.")

    try:
        df = pd.read_csv(io.StringIO(decoded), dtype=str, keep_default_na=False)
    except Exception as exc:
        raise CSVValidationError(f"Could not parse '{filename}' as a CSV file: {exc}") from exc

    if df.empty or len(df.columns) == 0:
        raise CSVValidationError(f"'{filename}' has no data rows. Please upload a CSV with at least one row.")

    if len(df.columns) < 2:
        raise CSVValidationError(
            f"'{filename}' only has 1 column ('{df.columns[0]}'). Please check the CSV delimiter (expected commas)."
        )

    return df


def clean_sales_dataframe(raw_df: pd.DataFrame) -> CleaningResult:
    """Clean column names, dates, numbers, duplicates, and missing values, tracking rejected rows."""
    if raw_df.empty:
        raise CSVValidationError("The uploaded CSV contains no rows.")

    raw_preview = raw_df.head(10).copy()
    raw_row_count = len(raw_df)

    df = raw_df.copy()
    clean_cols, renamed_cols = _deduplicate_column_names(list(df.columns))
    df.columns = clean_cols

    trimmed_cells = 0
    for col in clean_cols:
        original_vals = df[col].astype(str)
        stripped_vals = original_vals.str.strip()
        trimmed_cells += int((original_vals != stripped_vals).sum())
        df[col] = stripped_vals

    date_cols, numeric_cols, text_cols = _detect_column_roles(df[clean_cols])
    if not numeric_cols:
        raise CSVValidationError(
            "No numeric sales columns (such as quantity, price, or total) were found in this CSV."
        )

    qty_col = _find_first_matching_col(numeric_cols, ("qty", "quantity", "units"))
    unit_price_col = _find_first_matching_col(numeric_cols, ("unit_price", "price"))
    total_col = _find_first_matching_col(numeric_cols, ("total_sales", "total_amount", "total", "sales", "revenue"))
    product_col = _find_first_matching_col(text_cols, ("product", "item", "sku"))

    rejected_records: list[dict[str, Any]] = []
    cleaned_rows: list[dict[str, Any]] = []

    dates_standardized = 0
    numbers_cleaned = 0
    missing_filled = 0
    computed_totals = 0

    for idx in range(len(df)):
        orig_num = idx + 1
        row = df.iloc[idx]
        raw_row_dict = {col: raw_df.iloc[idx][orig_col] for col, orig_col in zip(clean_cols, raw_df.columns)}

        # 1. Completely blank row
        if all(_is_missing(row[col]) for col in clean_cols):
            rejected_records.append(
                {"original_row": orig_num, "reason": "Completely empty row", "raw_data": raw_row_dict}
            )
            continue

        # 2. Missing product/item name if that column exists
        if product_col and _is_missing(row[product_col]):
            rejected_records.append(
                {
                    "original_row": orig_num,
                    "reason": f"Missing required value in '{product_col}'",
                    "raw_data": raw_row_dict,
                }
            )
            continue

        cleaned_row: dict[str, Any] = {}
        row_invalid_reason: str | None = None

        # 3. Validate and standardize dates
        for dcol in date_cols:
            raw_date = row[dcol]
            if _is_missing(raw_date):
                row_invalid_reason = f"Missing date in '{dcol}'"
                break
            parsed_dt = pd.to_datetime(raw_date, format="mixed", errors="coerce")
            if pd.isna(parsed_dt):
                row_invalid_reason = f"Invalid date '{raw_date}' in '{dcol}'"
                break
            iso_date = parsed_dt.strftime("%Y-%m-%d")
            if str(raw_date) != iso_date:
                dates_standardized += 1
            cleaned_row[dcol] = iso_date

        if row_invalid_reason:
            rejected_records.append(
                {"original_row": orig_num, "reason": row_invalid_reason, "raw_data": raw_row_dict}
            )
            continue

        # 4. Validate and clean numeric columns
        parsed_nums: dict[str, float | None] = {}
        for ncol in numeric_cols:
            raw_num = row[ncol]
            if _is_missing(raw_num):
                parsed_nums[ncol] = None
                continue
            val = _parse_number(raw_num)
            if val is None:
                row_invalid_reason = f"Invalid number '{raw_num}' in '{ncol}'"
                break
            if val < 0:
                row_invalid_reason = f"Negative value ({val}) in '{ncol}'"
                break
            if CURRENCY_PATTERN.search(str(raw_num)):
                numbers_cleaned += 1
            parsed_nums[ncol] = val

        if row_invalid_reason:
            rejected_records.append(
                {"original_row": orig_num, "reason": row_invalid_reason, "raw_data": raw_row_dict}
            )
            continue

        # Auto-compute total if missing and qty + unit_price are available
        if total_col and parsed_nums.get(total_col) is None and qty_col and unit_price_col:
            q_val = parsed_nums.get(qty_col)
            p_val = parsed_nums.get(unit_price_col)
            if q_val is not None and p_val is not None:
                parsed_nums[total_col] = round(q_val * p_val, 2)
                computed_totals += 1
                missing_filled += 1

        # Reject if a numeric column is still missing
        for ncol in numeric_cols:
            if parsed_nums.get(ncol) is None:
                row_invalid_reason = f"Missing numeric value in '{ncol}'"
                break
        if row_invalid_reason:
            rejected_records.append(
                {"original_row": orig_num, "reason": row_invalid_reason, "raw_data": raw_row_dict}
            )
            continue

        for ncol, val in parsed_nums.items():
            cleaned_row[ncol] = val

        # 5. Clean text columns & fill missing non-critical values
        for tcol in text_cols:
            val = row[tcol]
            if _is_missing(val):
                default_text = "Walk-In" if "customer" in tcol else "Unknown"
                cleaned_row[tcol] = default_text
                missing_filled += 1
            elif any(hint in tcol for hint in CATEGORY_CASE_HINTS):
                cleaned_row[tcol] = str(val).strip().title()
            else:
                cleaned_row[tcol] = str(val).strip()

        cleaned_rows.append(cleaned_row)

    if not cleaned_rows:
        raise CSVValidationError(
            "All rows were rejected during cleaning. Please inspect the data formatting and try again."
        )

    clean_df = pd.DataFrame(cleaned_rows, columns=clean_cols)

    # 6. Remove exact duplicate rows (keep first)
    before_dedup = len(clean_df)
    clean_df = clean_df.drop_duplicates(keep="first").reset_index(drop=True)
    duplicates_removed = before_dedup - len(clean_df)

    # Enforce proper dtypes for SQLite insertion
    column_types: dict[str, str] = {}
    for col in clean_cols:
        if col in date_cols:
            clean_df[col] = clean_df[col].astype(str)
            column_types[col] = "TEXT"
        elif col in numeric_cols:
            numeric_series = pd.to_numeric(clean_df[col], errors="raise")
            if any(hint in col for hint in INTEGER_NAME_HINTS) and (numeric_series % 1 == 0).all():
                clean_df[col] = numeric_series.astype(int)
                column_types[col] = "INTEGER"
            else:
                clean_df[col] = numeric_series.astype(float).round(2)
                column_types[col] = "REAL"
        else:
            clean_df[col] = clean_df[col].astype(str)
            column_types[col] = "TEXT"

    rejected_df = pd.DataFrame(rejected_records)
    if not rejected_df.empty:
        rejected_df["raw_data"] = rejected_df["raw_data"].apply(json.dumps)

    summary = {
        "raw_rows": raw_row_count,
        "clean_rows": len(clean_df),
        "rejected_rows": len(rejected_records),
        "duplicates_removed": duplicates_removed,
        "columns_renamed": renamed_cols,
        "dates_standardized": dates_standardized,
        "numbers_cleaned": numbers_cleaned,
        "missing_values_filled": missing_filled,
        "computed_totals": computed_totals,
        "trimmed_cells": trimmed_cells,
    }

    return CleaningResult(
        raw_preview=raw_preview,
        clean_df=clean_df,
        rejected_df=rejected_df,
        column_types=column_types,
        summary=summary,
    )
