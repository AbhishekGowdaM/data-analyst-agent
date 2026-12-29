"""Tests for Part 3: make_chart, build_dashboard, Plotly figures, filters, and follow-up updates."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import plotly.graph_objects as go
import pytest
from streamlit.testing.v1 import AppTest

import src.config as config
from src.agent import DataAnalystAgent
from src.cleaner import clean_sales_dataframe, load_csv_bytes
from src.dashboard import (
    apply_filters_to_dashboard,
    build_default_dashboard_spec,
    build_plotly_figure,
)
from src.db import save_cleaning_result
from src.tools import execute_tool

SAMPLE_CSV = Path(__file__).resolve().parent.parent / "data" / "sample_sales.csv"


@pytest.fixture()
def sample_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "dash_test.db"
    raw = load_csv_bytes(SAMPLE_CSV.read_bytes(), SAMPLE_CSV.name)
    result = clean_sales_dataframe(raw)
    save_cleaning_result(result, SAMPLE_CSV.name, db_path=db_path)
    return db_path


def test_make_chart_tool_and_validation(sample_db: Path) -> None:
    ok_res = execute_tool(
        "make_chart",
        {
            "title": "Top Products",
            "chart_type": "bar",
            "sql": "SELECT product_name, ROUND(SUM(total_sales), 2) AS rev FROM sales GROUP BY product_name ORDER BY rev DESC LIMIT 5",
            "x_col": "product_name",
            "y_col": "rev",
        },
        db_path=sample_db,
    )
    assert ok_res["ok"] is True
    assert ok_res["row_count"] == 5
    fig = build_plotly_figure(ok_res["chart_spec"])
    assert isinstance(fig, go.Figure)

    bad_axis = execute_tool(
        "make_chart",
        {
            "title": "Broken",
            "chart_type": "bar",
            "sql": "SELECT product_name, SUM(total_sales) AS rev FROM sales GROUP BY product_name",
            "x_col": "product_name",
            "y_col": "missing_col",
        },
        db_path=sample_db,
    )
    assert bad_axis["ok"] is False
    assert "must exist" in bad_axis["error"].lower()


def test_build_dashboard_and_interactive_filters(sample_db: Path) -> None:
    dash = build_default_dashboard_spec(db_path=sample_db)
    assert dash["ok"] is True
    assert dash["kpis"]["total_orders"] == 42
    full_rev = dash["kpis"]["total_revenue"]
    assert len(dash["charts"]) >= 2

    # Filter to March 2026 only -> revenue and orders must drop strictly
    march_dash = apply_filters_to_dashboard(
        dash,
        date_col="sale_date",
        date_range=(date(2026, 3, 1), date(2026, 3, 31)),
        categorical_filters={},
        db_path=sample_db,
    )
    assert 0 < march_dash["kpis"]["total_orders"] < 42
    assert 0 < march_dash["kpis"]["total_revenue"] < full_rev
    assert "WITH sales AS" in march_dash["effective_kpi_sql"]
    assert march_dash["effective_params"] == ["2026-03-01", "2026-03-31"]

    # Also test categorical filter
    bev_march = apply_filters_to_dashboard(
        dash,
        date_col="sale_date",
        date_range=(date(2026, 3, 1), date(2026, 3, 31)),
        categorical_filters={"category": ["Beverages"]},
        db_path=sample_db,
    )
    assert 0 < bev_march["kpis"]["total_orders"] < march_dash["kpis"]["total_orders"]


def test_empty_chart_builds_graceful_plotly_figure() -> None:
    fig = build_plotly_figure(
        {
            "title": "Empty",
            "chart_type": "pie",
            "x_col": "a",
            "y_col": "b",
            "data_rows": [],
        }
    )
    assert isinstance(fig, go.Figure)


class _FakeModels:
    def __init__(self, scripted_responses: list[object]) -> None:
        self._responses = list(scripted_responses)
        self.calls: list[dict] = []

    def generate_content(self, model, contents, config):
        self.calls.append({"model": model, "contents": list(contents), "config": config})
        return self._responses.pop(0)


class _FakeClient:
    def __init__(self, scripted_responses: list[object]) -> None:
        self.models = _FakeModels(scripted_responses)


def test_agent_builds_and_updates_dashboard_on_followup(sample_db: Path) -> None:
    dash_call_1 = SimpleNamespace(
        function_calls=[
            SimpleNamespace(
                name="build_dashboard",
                args={
                    "title": "Top Products Dashboard",
                    "kpi_sql": "SELECT COUNT(*) AS orders, ROUND(SUM(total_sales), 2) AS revenue FROM sales",
                    "charts": [
                        {
                            "title": "Top Products",
                            "chart_type": "bar",
                            "sql": "SELECT product_name, ROUND(SUM(total_sales), 2) AS revenue FROM sales GROUP BY product_name ORDER BY revenue DESC LIMIT 5",
                            "x_col": "product_name",
                            "y_col": "revenue",
                        }
                    ],
                    "filter_columns": ["category", "payment_mode"],
                },
            )
        ],
        candidates=[],
        text=None,
    )
    dash_done_1 = SimpleNamespace(function_calls=[], candidates=[], text="Built your Top Products dashboard.")

    dash_call_2 = SimpleNamespace(
        function_calls=[
            SimpleNamespace(
                name="build_dashboard",
                args={
                    "title": "Top Products Dashboard (March 2026)",
                    "kpi_sql": "SELECT COUNT(*) AS orders, ROUND(SUM(total_sales), 2) AS revenue FROM sales WHERE sale_date LIKE '2026-03%'",
                    "charts": [
                        {
                            "title": "Top Products (March)",
                            "chart_type": "bar",
                            "sql": "SELECT product_name, ROUND(SUM(total_sales), 2) AS revenue FROM sales WHERE sale_date LIKE '2026-03%' GROUP BY product_name ORDER BY revenue DESC LIMIT 5",
                            "x_col": "product_name",
                            "y_col": "revenue",
                        }
                    ],
                    "filter_columns": ["category", "payment_mode"],
                    "active_filters": {"month": "2026-03"},
                },
            )
        ],
        candidates=[],
        text=None,
    )
    dash_done_2 = SimpleNamespace(function_calls=[], candidates=[], text="Updated dashboard to show March 2026 only.")

    client = _FakeClient([dash_call_1, dash_done_1, dash_call_2, dash_done_2])
    agent = DataAnalystAgent(db_path=sample_db, client=client)

    r1 = agent.ask("Show a dashboard of top products")
    assert r1.dashboard_spec is not None
    assert r1.dashboard_spec["kpis"]["orders"] == 42
    assert len(r1.sql_queries) == 2

    # Follow-up: "only show March" passing active_dashboard
    r2 = agent.ask("only show March", active_dashboard=r1.dashboard_spec)
    assert r2.dashboard_spec is not None
    assert r2.dashboard_spec["active_filters"] == {"month": "2026-03"}
    assert r2.dashboard_spec["kpis"]["orders"] < 42
    # Confirm active dashboard context was sent to Gemini
    sent_text = client.models.calls[2]["contents"][-1].parts[0].text
    assert "Top Products Dashboard" in sent_text


def test_streamlit_quick_auto_dashboard_ui(tmp_path: Path, monkeypatch) -> None:
    test_db = tmp_path / "ui_dash_test.db"
    monkeypatch.setattr(config, "DB_PATH", test_db)

    app_path = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_path))
    at.run(timeout=20)
    assert not at.exception

    load_btn = [b for b in at.sidebar.button if "Load Sample Shop CSV" in b.label][0]
    load_btn.click().run(timeout=20)
    assert not at.exception

    quick_btn = [b for b in at.button if "Quick Auto-Dashboard" in b.label][0]
    quick_btn.click().run(timeout=20)
    assert not at.exception
    assert len(at.metric) >= 4
