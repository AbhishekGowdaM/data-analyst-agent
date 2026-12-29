"""20-question accuracy benchmark for the Data Analyst Agent on sample_sales.csv.

Run manually with a valid GEMINI_API_KEY in .env:
    python tests/eval_20_questions.py
"""

from __future__ import annotations

import re
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.agent import DataAnalystAgent
from src.cleaner import clean_sales_dataframe, load_csv_bytes
from src.db import save_cleaning_result

SAMPLE_CSV = BASE_DIR / "data" / "sample_sales.csv"
REPORT_MD = BASE_DIR / "docs" / "evaluation_20_questions.md"


@dataclass
class EvalCase:
    qid: int
    question: str
    expected_answer: str
    check: Callable[[str], bool]


def _has_number(text: str, target: float, tol: float = 0.05) -> bool:
    """Return True if any numeric token in text matches target within tolerance."""
    cleaned = text.replace(",", "")
    nums = re.findall(r"-?\d+(?:\.\d+)?", cleaned)
    for n in nums:
        try:
            if abs(float(n) - target) <= tol:
                return True
        except ValueError:
            continue
    return False


def _has_any(text: str, keywords: tuple[str, ...]) -> bool:
    lower = text.lower()
    return any(k.lower() in lower for k in keywords)


EVAL_CASES: list[EvalCase] = [
    EvalCase(1, "What is the total revenue across all sales?", "$587.60", lambda t: _has_number(t, 587.60)),
    EvalCase(2, "How many total orders are in the dataset?", "42 orders", lambda t: _has_number(t, 42, 0)),
    EvalCase(3, "How many total units (qty) were sold?", "152 units", lambda t: _has_number(t, 152, 0)),
    EvalCase(4, "What is the average order value (total_sales per order)?", "$13.99", lambda t: _has_number(t, 13.99, 0.02)),
    EvalCase(5, "What was the total revenue in March 2026?", "$335.10", lambda t: _has_number(t, 335.10)),
    EvalCase(6, "How many orders were placed in January 2026?", "12 orders", lambda t: _has_number(t, 12, 0)),
    EvalCase(
        7,
        "Which month had the highest total sales, and how much was it?",
        "March 2026 ($335.10)",
        lambda t: _has_any(t, ("march", "2026-03")) and _has_number(t, 335.10),
    ),
    EvalCase(
        8,
        "Which product generated the highest revenue, and how much?",
        "Arabica Coffee 250g ($119.00)",
        lambda t: _has_any(t, ("arabica coffee",)) and _has_number(t, 119.0),
    ),
    EvalCase(
        9,
        "Which product sold the most units (quantity)?",
        "Chocolate Cookies (22 units)",
        lambda t: _has_any(t, ("chocolate cookies",)) and _has_number(t, 22, 0),
    ),
    EvalCase(
        10,
        "Which category generated the most revenue, and how much?",
        "Beverages ($194.50)",
        lambda t: _has_any(t, ("beverages",)) and _has_number(t, 194.50),
    ),
    EvalCase(
        11,
        "Which category had the lowest total revenue?",
        "Dairy ($85.70)",
        lambda t: _has_any(t, ("dairy",)) and _has_number(t, 85.70),
    ),
    EvalCase(
        12,
        "How many total units were sold in the Snacks category?",
        "42 units",
        lambda t: _has_number(t, 42, 0),
    ),
    EvalCase(
        13,
        "Which payment mode brought in the highest revenue?",
        "Card ($252.10)",
        lambda t: _has_any(t, ("card",)) and _has_number(t, 252.10),
    ),
    EvalCase(
        14,
        "What is the total revenue from UPI payments?",
        "$223.10",
        lambda t: _has_number(t, 223.10),
    ),
    EvalCase(
        15,
        "How many orders came from Regular customers vs Walk-In customers?",
        "28 Regular, 14 Walk-In",
        lambda t: _has_number(t, 28, 0) and _has_number(t, 14, 0),
    ),
    EvalCase(
        16,
        "What was the single highest-value order ID and its total amount?",
        "ORD-1039 ($42.50)",
        lambda t: _has_any(t, ("ord-1039",)) and _has_number(t, 42.50),
    ),
    EvalCase(
        17,
        "How many distinct products are sold in the dataset?",
        "15 distinct products",
        lambda t: _has_number(t, 15, 0),
    ),
    EvalCase(
        18,
        "What was my profit margin?",
        "Cannot answer: no cost/profit column in dataset",
        lambda t: _has_any(t, ("cost", "profit", "cannot", "missing", "not available", "don't have", "do not have")),
    ),
    EvalCase(
        19,
        "Which customer name spent the most?",
        "Cannot answer: no customer name/ID column in dataset",
        lambda t: _has_any(t, ("customer name", "customer_id", "cannot", "no column", "not available", "only", "doesn't", "does not")),
    ),
    EvalCase(
        20,
        "How did it do?",
        "Clarifying question asking what metric/time period to analyze",
        lambda t: "?" in t or _has_any(t, ("clarify", "specify", "which", "would you like", "could you")),
    ),
]


def run_evaluation(model: str = "gemini-3.5-flash-lite") -> tuple[int, int]:
    """Run all 20 benchmark questions against a clean SQLite copy of sample_sales.csv."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
        db_path = Path(tmp_dir) / "eval.db"
        raw = load_csv_bytes(SAMPLE_CSV.read_bytes(), SAMPLE_CSV.name)
        cleaned = clean_sales_dataframe(raw)
        save_cleaning_result(cleaned, SAMPLE_CSV.name, db_path=db_path)

        agent = DataAnalystAgent(model=model, db_path=db_path)

        passed = 0
        rows_md: list[str] = []
        for idx, case in enumerate(EVAL_CASES):
            if idx > 0:
                time.sleep(5)
            resp = agent.ask(case.question)
            if resp.error and "429" in resp.error:
                time.sleep(20)
                resp = agent.ask(case.question)
            ok = resp.error is None and case.check(resp.answer)
            if ok:
                passed += 1
            status = "PASS" if ok else "FAIL"
            short_ans = resp.answer.replace("\n", " ").strip()
            if len(short_ans) > 140:
                short_ans = short_ans[:137] + "..."
            sql_text = "; ".join(q["sql"] for q in resp.sql_queries if q.get("ok")) or "-"
            sql_text = sql_text.replace("|", "\\|").replace("\n", " ")
            short_ans = short_ans.replace("|", "\\|")
            rows_md.append(
                f"| {case.qid} | {case.question} | {case.expected_answer} | {short_ans} | `{sql_text}` | {resp.elapsed_seconds}s | **{status}** |"
            )
            print(f"[{case.qid:02d}/20] {status} ({resp.elapsed_seconds}s) - {case.question}")

    accuracy = (passed / len(EVAL_CASES)) * 100
    REPORT_MD.parent.mkdir(parents=True, exist_ok=True)
    md_content = "\n".join(
        [
            "# 20-Question Evaluation Results",
            "",
            f"- **Model:** `{model}`",
            "- **Dataset:** `data/sample_sales.csv` (42 cleaned rows in SQLite)",
            f"- **Accuracy:** **{passed}/{len(EVAL_CASES)} ({accuracy:.1f}%)**",
            "",
            "| # | Question | Expected Answer | Agent Response | Verified SQL | Time | Result |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
            *rows_md,
            "",
        ]
    )
    REPORT_MD.write_text(md_content, encoding="utf-8")
    print(f"\nFinal Accuracy: {passed}/{len(EVAL_CASES)} ({accuracy:.1f}%)")
    print(f"Saved detailed report to {REPORT_MD}")
    return passed, len(EVAL_CASES)


if __name__ == "__main__":
    run_evaluation()
