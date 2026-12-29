"""Tests proving strict read-only SQLite enforcement, single-statement rules, row limits, and timeouts."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from src.cleaner import clean_sales_dataframe, load_csv_bytes
from src.db import execute_readonly_query, get_database_schema, save_cleaning_result

SAMPLE_CSV = Path(__file__).resolve().parent.parent / "data" / "sample_sales.csv"


@pytest.fixture()
def sample_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "safety_test.db"
    raw = load_csv_bytes(SAMPLE_CSV.read_bytes(), SAMPLE_CSV.name)
    result = clean_sales_dataframe(raw)
    save_cleaning_result(result, SAMPLE_CSV.name, db_path=db_path)
    return db_path


@pytest.mark.parametrize(
    "bad_sql",
    [
        "DROP TABLE sales",
        "DELETE FROM sales",
        "INSERT INTO sales (product_name) VALUES ('hack')",
        "UPDATE sales SET total_sales = 0",
        "ALTER TABLE sales ADD COLUMN extra TEXT",
        "CREATE TABLE evil (x INT)",
        "PRAGMA table_info(sales)",
        "ATTACH DATABASE ':memory:' AS extra",
        "SELECT COUNT(*) FROM sales; DROP TABLE sales",
        "SELECT * FROM sales -- comment",
        "SELECT * FROM sqlite_master",
        "SELECT * FROM dataset_metadata",
    ],
)
def test_blocks_writes_multi_statements_and_internal_tables(sample_db: Path, bad_sql: str) -> None:
    res = execute_readonly_query(bad_sql, db_path=sample_db)
    assert res["ok"] is False
    assert res["error"]

    # Confirm sales table row count is completely untouched
    with sqlite3.connect(sample_db) as conn:
        count = conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
    assert count == 42


def test_allows_select_and_with_cte(sample_db: Path) -> None:
    res = execute_readonly_query(
        "WITH cat AS (SELECT category, SUM(total_sales) AS rev FROM sales GROUP BY category) "
        "SELECT category, ROUND(rev, 2) AS rev FROM cat ORDER BY rev DESC",
        db_path=sample_db,
    )
    assert res["ok"] is True
    assert res["row_count"] == 5
    assert res["columns"] == ["category", "rev"]


def test_enforces_row_limit_and_truncation_flag(sample_db: Path) -> None:
    res = execute_readonly_query("SELECT * FROM sales", db_path=sample_db, max_rows=5)
    assert res["ok"] is True
    assert res["row_count"] == 5
    assert res["truncated"] is True


def test_enforces_query_timeout(sample_db: Path) -> None:
    # Heavy cross-join query guaranteed to exceed 0.005s
    slow_sql = (
        "SELECT COUNT(*) AS cnt FROM sales a, sales b, sales c, sales d"
    )
    res = execute_readonly_query(slow_sql, db_path=sample_db, timeout_seconds=0.005)
    assert res["ok"] is False
    assert "timed out" in res["error"].lower()


def test_get_database_schema_returns_expected_columns(sample_db: Path) -> None:
    schema = get_database_schema(db_path=sample_db)
    assert schema["ok"] is True
    assert schema["table_name"] == "sales"
    assert schema["row_count"] == 42
    col_names = [c["name"] for c in schema["columns"]]
    assert "sale_date" in col_names
    assert "total_sales" in col_names
