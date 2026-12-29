"""Tests for Part 4: chart PNG rendering, fpdf2 PDF generation, create_report tool, and UI."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

import src.config as config
from src.agent import DataAnalystAgent
from src.cleaner import clean_sales_dataframe, load_csv_bytes
from src.db import save_cleaning_result
from src.report import build_default_report_spec, generate_report_pdf, render_chart_png
from src.tools import execute_tool

SAMPLE_CSV = Path(__file__).resolve().parent.parent / "data" / "sample_sales.csv"


@pytest.fixture()
def sample_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "report_test.db"
    raw = load_csv_bytes(SAMPLE_CSV.read_bytes(), SAMPLE_CSV.name)
    result = clean_sales_dataframe(raw)
    save_cleaning_result(result, SAMPLE_CSV.name, db_path=db_path)
    return db_path


def test_render_chart_png_and_pdf_unicode_safety() -> None:
    png = render_chart_png(
        {
            "title": "Revenue — Q1 ‘26",
            "chart_type": "bar",
            "x_col": "month",
            "y_col": "revenue",
            "data_rows": [{"month": "2026-01", "revenue": 100.5}, {"month": "2026-02", "revenue": 140.0}],
        }
    )
    assert png.startswith(b"\x89PNG\r\n\x1a\n")

    pdf_bytes = generate_report_pdf(
        {
            "title": "Shop Report — Jan–Mar ‘26",
            "summary": "Total revenue reached ₹543.55 across 42 orders.",
            "kpis": {"total_orders": 42, "total_revenue": 543.55},
            "key_findings": ["Coffee led all products."],
            "charts": [
                {
                    "title": "Monthly Sales",
                    "chart_type": "line",
                    "x_col": "month",
                    "y_col": "revenue",
                    "data_rows": [{"month": "2026-01", "revenue": 100.5}],
                }
            ],
            "suggested_actions": ["Restock top items."],
            "limitations": ["Cost column missing."],
            "sql_queries": [{"label": "KPIs", "sql": "SELECT COUNT(*) FROM sales"}],
        }
    )
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1500


def test_build_default_report_spec(sample_db: Path) -> None:
    rep = build_default_report_spec(db_path=sample_db)
    assert rep["ok"] is True
    assert rep["pdf_bytes"].startswith(b"%PDF-")
    assert len(rep["key_findings"]) >= 3
    assert len(rep["suggested_actions"]) >= 2
    assert len(rep["limitations"]) >= 2
    assert len(rep["sql_queries"]) >= 2


def test_create_report_tool_validation_and_success(sample_db: Path) -> None:
    bad = execute_tool(
        "create_report",
        {"title": "Bad", "summary": "", "key_findings": []},
        db_path=sample_db,
    )
    assert bad["ok"] is False

    ok = execute_tool(
        "create_report",
        {
            "title": "Top Categories Report",
            "summary": "Beverages and Bakery drive top shop revenue.",
            "key_findings": ["Top 5 categories generated all recorded sales."],
            "suggested_actions": ["Bundle top Beverages with Bakery items."],
            "limitations": ["Only 3 months of sales data are included."],
            "kpi_sql": "SELECT COUNT(*) AS orders, ROUND(SUM(total_sales), 2) AS revenue FROM sales",
            "charts": [
                {
                    "title": "Revenue by Category",
                    "chart_type": "bar",
                    "sql": "SELECT category, ROUND(SUM(total_sales), 2) AS revenue FROM sales GROUP BY category ORDER BY revenue DESC",
                    "x_col": "category",
                    "y_col": "revenue",
                }
            ],
        },
        db_path=sample_db,
    )
    assert ok["ok"] is True
    assert ok["report_spec"]["pdf_bytes"].startswith(b"%PDF-")
    assert len(ok["executed_sqls"]) == 2


class _FakeModels:
    def __init__(self, scripted: list[object]) -> None:
        self._responses = list(scripted)

    def generate_content(self, model, contents, config):
        return self._responses.pop(0)


class _FakeClient:
    def __init__(self, scripted: list[object]) -> None:
        self.models = _FakeModels(scripted)


def test_agent_create_report_includes_prior_sql_in_pdf(sample_db: Path) -> None:
    step1 = SimpleNamespace(
        function_calls=[
            SimpleNamespace(
                name="run_query",
                args={"sql": "SELECT COUNT(*) AS orders, ROUND(SUM(total_sales), 2) AS revenue FROM sales"},
            )
        ],
        candidates=[],
        text=None,
    )
    step2 = SimpleNamespace(
        function_calls=[
            SimpleNamespace(
                name="create_report",
                args={
                    "title": "Q1 Sales Report",
                    "summary": "Verified 42 clean orders in Q1.",
                    "key_findings": ["42 orders completed."],
                    "suggested_actions": ["Maintain coffee stock."],
                    "limitations": ["No cost data available."],
                    "charts": [
                        {
                            "title": "Monthly Sales",
                            "chart_type": "line",
                            "sql": "SELECT strftime('%Y-%m', sale_date) AS month, ROUND(SUM(total_sales), 2) AS rev FROM sales GROUP BY month ORDER BY month",
                            "x_col": "month",
                            "y_col": "rev",
                        }
                    ],
                },
            )
        ],
        candidates=[],
        text=None,
    )
    step3 = SimpleNamespace(function_calls=[], candidates=[], text="Your Q1 PDF report is ready.")

    agent = DataAnalystAgent(db_path=sample_db, client=_FakeClient([step1, step2, step3]))
    resp = agent.ask("Create a Q1 sales PDF report")

    assert resp.report_spec is not None
    assert resp.report_spec["pdf_bytes"].startswith(b"%PDF-")
    assert len(resp.report_spec["sql_queries"]) == 2


def test_streamlit_quick_auto_report_ui(tmp_path: Path, monkeypatch) -> None:
    test_db = tmp_path / "ui_report_test.db"
    monkeypatch.setattr(config, "DB_PATH", test_db)

    app_path = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_path))
    at.run(timeout=20)
    assert not at.exception

    load_btn = [b for b in at.sidebar.button if "Load Sample Shop CSV" in b.label][0]
    load_btn.click().run(timeout=20)
    assert not at.exception

    rep_btn = [b for b in at.button if "Quick Auto-Report" in b.label][0]
    rep_btn.click().run(timeout=20)
    assert not at.exception
    assert any("Executive Summary" in m.value for m in at.markdown)
