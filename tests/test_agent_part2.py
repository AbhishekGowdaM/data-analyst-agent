"""Tests for agent tools and the 8-step Gemini function-calling loop (with fake client)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from google.genai import errors as genai_errors

from src.agent import DataAnalystAgent, format_api_error
from src.cleaner import clean_sales_dataframe, load_csv_bytes
from src.db import save_cleaning_result
from src.tools import execute_tool

SAMPLE_CSV = Path(__file__).resolve().parent.parent / "data" / "sample_sales.csv"


@pytest.fixture()
def sample_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "agent_test.db"
    raw = load_csv_bytes(SAMPLE_CSV.read_bytes(), SAMPLE_CSV.name)
    result = clean_sales_dataframe(raw)
    save_cleaning_result(result, SAMPLE_CSV.name, db_path=db_path)
    return db_path


class _FakeModels:
    def __init__(self, scripted_responses: list[object]) -> None:
        self._responses = list(scripted_responses)
        self.calls: list[dict] = []

    def generate_content(self, model, contents, config):
        self.calls.append({"model": model, "contents": list(contents), "config": config})
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


class _FakeClient:
    def __init__(self, scripted_responses: list[object]) -> None:
        self.models = _FakeModels(scripted_responses)


def _fc_response(name: str, args: dict) -> SimpleNamespace:
    fc = SimpleNamespace(name=name, args=args)
    return SimpleNamespace(function_calls=[fc], candidates=[], text=None)


def _text_response(text: str) -> SimpleNamespace:
    return SimpleNamespace(function_calls=[], candidates=[], text=text)


def test_execute_tool_handles_schema_query_and_unknown(sample_db: Path) -> None:
    schema = execute_tool("get_schema", {}, db_path=sample_db)
    assert schema["ok"] is True

    query_res = execute_tool(
        "run_query",
        {"sql": "SELECT ROUND(SUM(total_sales), 2) AS total FROM sales"},
        db_path=sample_db,
    )
    assert query_res["ok"] is True
    assert query_res["rows"][0]["total"] > 0

    unknown = execute_tool("not_a_tool", {}, db_path=sample_db)
    assert unknown["ok"] is False


def test_agent_plans_retries_failed_sql_and_grounds_answer(sample_db: Path) -> None:
    # Step 1: get_schema -> Step 2: bad SQL -> Step 3: corrected SQL -> Step 4: final text
    fake_client = _FakeClient(
        [
            _fc_response("get_schema", {}),
            _fc_response("run_query", {"sql": "SELECT SUM(wrong_col) FROM sales"}),
            _fc_response(
                "run_query",
                {"sql": "SELECT COUNT(*) AS orders, ROUND(SUM(total_sales), 2) AS revenue FROM sales"},
            ),
            _text_response("There were 42 orders totaling $543.55."),
        ]
    )

    agent = DataAnalystAgent(db_path=sample_db, client=fake_client)
    resp = agent.ask("What are total orders and revenue?")

    assert resp.error is None
    assert resp.steps_used == 4
    assert len(resp.sql_queries) == 2
    assert resp.sql_queries[0]["ok"] is False
    assert "no such column" in resp.sql_queries[0]["error"].lower()
    assert resp.sql_queries[1]["ok"] is True
    assert "42" in resp.answer
    assert any("Table schema metadata" in item for item in resp.data_sent_to_api)


def test_agent_stops_at_max_steps_and_summarizes(sample_db: Path) -> None:
    # 8 consecutive tool calls, then 1 final summary call without tools
    scripted = [_fc_response("get_schema", {}) for _ in range(8)]
    scripted.append(_text_response("Reached step limit; verified schema for 42 rows."))
    fake_client = _FakeClient(scripted)

    agent = DataAnalystAgent(db_path=sample_db, max_steps=8, client=fake_client)
    resp = agent.ask("Analyse everything")

    assert resp.steps_used == 8
    assert "42 rows" in resp.answer


def test_agent_handles_rate_limit_error_cleanly(sample_db: Path) -> None:
    err = genai_errors.ClientError(429, {"error": {"message": "RESOURCE_EXHAUSTED"}})
    fake_client = _FakeClient([err])

    agent = DataAnalystAgent(db_path=sample_db, client=fake_client)
    resp = agent.ask("Total sales?")

    assert resp.error is not None
    assert "rate limit" in resp.error.lower() or "429" in resp.error


def test_missing_api_key_raises_clear_message(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "src.agent.get_gemini_settings",
        lambda: ("", "gemini-3.8-flash"),
    )
    with pytest.raises(ValueError, match="GEMINI_API_KEY is missing"):
        DataAnalystAgent(db_path=tmp_path / "missing.db")


def test_format_api_error_messages() -> None:
    auth_err = genai_errors.ClientError(401, {"error": {"message": "API_KEY_INVALID"}})
    assert "authentication failed" in format_api_error(auth_err).lower()
