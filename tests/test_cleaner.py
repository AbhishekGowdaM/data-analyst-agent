"""Unit tests for CSV loading, cleaning, error handling, and SQLite storage."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from src.cleaner import CSVValidationError, clean_sales_dataframe, load_csv_bytes
from src.db import load_active_dataset_info, save_cleaning_result

SAMPLE_CSV = Path(__file__).resolve().parent.parent / "data" / "sample_sales.csv"


def test_load_csv_rejects_empty_and_wrong_files() -> None:
    with pytest.raises(CSVValidationError, match="empty"):
        load_csv_bytes(b"", "empty.csv")

    with pytest.raises(CSVValidationError, match="Unsupported file type"):
        load_csv_bytes(b"a,b\n1,2\n", "notes.txt")

    with pytest.raises(CSVValidationError, match="1 column"):
        load_csv_bytes(b"only_one_col\nhello\n", "single_col.csv")


def test_clean_rejects_missing_numeric_columns() -> None:
    raw = load_csv_bytes(b"Name,City\nAlice,Delhi\nBob,Mumbai\n", "names.csv")
    with pytest.raises(CSVValidationError, match="No numeric sales columns"):
        clean_sales_dataframe(raw)


def test_clean_sample_sales_csv_and_save_to_sqlite(tmp_path: Path) -> None:
    raw_df = load_csv_bytes(SAMPLE_CSV.read_bytes(), SAMPLE_CSV.name)
    result = clean_sales_dataframe(raw_df)

    # Verify normalized column names
    expected_cols = [
        "order_id",
        "sale_date",
        "product_name",
        "category",
        "qty",
        "unit_price",
        "total_sales",
        "payment_mode",
        "customer_type",
    ]
    assert list(result.clean_df.columns) == expected_cols

    # Verify duplicates removed (ORD-1011 and ORD-1023)
    assert result.summary["duplicates_removed"] == 2

    # Verify 4 invalid rows rejected (bad date, bad price, blank row, negative qty)
    assert result.summary["rejected_rows"] == 4
    reasons = " | ".join(result.rejected_df["reason"].tolist())
    assert "Invalid date" in reasons
    assert "Invalid number" in reasons
    assert "Completely empty row" in reasons
    assert "Negative value" in reasons

    # Verify missing total_sales was auto-computed for ORD-1011 (3 * 3.50 = 10.50)
    ord_1011 = result.clean_df[result.clean_df["order_id"] == "ORD-1011"].iloc[0]
    assert ord_1011["total_sales"] == pytest.approx(10.50)
    assert ord_1011["customer_type"] == "Walk-In"

    # Verify dates are ISO YYYY-MM-DD
    assert result.clean_df["sale_date"].str.match(r"^\d{4}-\d{2}-\d{2}$").all()

    # Save into temporary SQLite DB and verify stored types and counts
    db_path = tmp_path / "test_app.db"
    dataset_id = save_cleaning_result(result, filename=SAMPLE_CSV.name, db_path=db_path)
    assert dataset_id == 1

    info = load_active_dataset_info(db_path=db_path)
    assert info is not None
    assert info["clean_rows"] == result.summary["clean_rows"]
    assert info["rejected_rows"] == 4

    with sqlite3.connect(db_path) as conn:
        row_count = conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
        assert row_count == result.summary["clean_rows"]
        # Ensure SQLite stored native integer/real types, not bytes BLOBs
        sample_types = conn.execute(
            "SELECT typeof(qty), typeof(unit_price), typeof(total_sales), typeof(sale_date) FROM sales LIMIT 1"
        ).fetchone()
        assert sample_types == ("integer", "real", "real", "text")
