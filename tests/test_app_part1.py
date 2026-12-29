"""Smoke tests for the Streamlit Part 1 Upload & Cleaning UI."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

import src.config as config


def test_app_loads_and_processes_sample_csv(tmp_path: Path, monkeypatch) -> None:
    test_db = tmp_path / "ui_test.db"
    monkeypatch.setattr(config, "DB_PATH", test_db)

    app_path = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_path))
    # Patch DB_PATH imported inside app module before running
    at.run(timeout=15)
    assert not at.exception

    # Click the "Load Sample Shop CSV" button in the sidebar
    load_btn = [b for b in at.sidebar.button if "Load Sample Shop CSV" in b.label][0]
    load_btn.click().run(timeout=15)

    assert not at.exception
    assert any("Cleaned and saved 'sample_sales.csv'" in s.value for s in at.success)
    assert len(at.metric) == 4
