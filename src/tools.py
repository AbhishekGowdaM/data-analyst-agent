"""Agent tool declarations and execution dispatcher."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from google.genai import types

from src.config import DB_PATH
from src.dashboard import SUPPORTED_CHART_TYPES, get_filter_options
from src.db import execute_readonly_query, get_database_schema
from src.report import generate_report_pdf


def get_tool_declarations() -> list[types.FunctionDeclaration]:
    """Return Gemini function declarations for querying, charting, and dashboard building."""
    chart_item_schema = {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Short chart title."},
            "chart_type": {
                "type": "string",
                "enum": list(SUPPORTED_CHART_TYPES),
                "description": "Plotly chart type: bar, line, pie, or scatter.",
            },
            "sql": {
                "type": "string",
                "description": "Single read-only SQLite SELECT query on table 'sales'.",
            },
            "x_col": {"type": "string", "description": "Column name from SQL output for X axis (or pie labels)."},
            "y_col": {"type": "string", "description": "Numeric column name from SQL output for Y axis (or pie values)."},
            "color_col": {"type": "string", "description": "Optional grouping column name from SQL output."},
        },
        "required": ["title", "chart_type", "sql", "x_col", "y_col"],
    }

    return [
        types.FunctionDeclaration(
            name="get_schema",
            description=(
                "Inspect the active SQLite table schema ('sales'), including column names, "
                "SQL types, row count, numeric/date min-max ranges, and sample text values."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {},
            },
        ),
        types.FunctionDeclaration(
            name="run_query",
            description=(
                "Execute a single read-only SQLite SELECT query against the 'sales' table. "
                "Enforces row limits and timeouts. Returns columns, rows, row_count, or an error message."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "sql": {
                        "type": "string",
                        "description": "A single valid SQLite SELECT (or WITH ... SELECT) query on table 'sales'.",
                    }
                },
                "required": ["sql"],
            },
        ),
        types.FunctionDeclaration(
            name="make_chart",
            description=(
                "Run a read-only SQL query and create a single Plotly chart specification "
                "(bar, line, pie, or scatter) grounded directly in the SQL result."
            ),
            parameters_json_schema=chart_item_schema,
        ),
        types.FunctionDeclaration(
            name="build_dashboard",
            description=(
                "Build or update an interactive dashboard with KPI summary metrics, 1 to 4 Plotly charts, "
                "and UI filter columns. Every KPI and chart must use valid read-only SQL on 'sales'."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Dashboard title."},
                    "kpi_sql": {
                        "type": "string",
                        "description": "Single SELECT returning 1 summary row with 2-4 numeric KPI columns.",
                    },
                    "charts": {
                        "type": "array",
                        "items": chart_item_schema,
                        "description": "List of 1 to 4 chart definitions.",
                    },
                    "filter_columns": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Column names from 'sales' to expose as interactive UI filters.",
                    },
                    "active_filters": {
                        "type": "object",
                        "description": "Key-value summary of filters already applied in the SQL (e.g. {'month': 'March 2026'}).",
                    },
                },
                "required": ["title", "kpi_sql", "charts"],
            },
        ),
        types.FunctionDeclaration(
            name="create_report",
            description=(
                "Create a structured PDF-ready sales report with executive summary, key findings "
                "(grounded in SQL queries), visual charts, suggested actions, and limitations."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Report title."},
                    "summary": {"type": "string", "description": "Concise executive summary using verified numbers."},
                    "key_findings": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "3-6 key findings backed strictly by query results.",
                    },
                    "suggested_actions": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "2-4 practical recommendations for the shop owner.",
                    },
                    "limitations": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "2-4 data limitations (e.g. missing cost column, sample date range).",
                    },
                    "kpi_sql": {
                        "type": "string",
                        "description": "Optional single SELECT returning 1 summary row of headline KPIs.",
                    },
                    "charts": {
                        "type": "array",
                        "items": chart_item_schema,
                        "description": "Optional 1 to 3 charts to embed in the PDF report.",
                    },
                },
                "required": ["title", "summary", "key_findings", "suggested_actions", "limitations"],
            },
        ),
    ]


def _run_make_chart(args: dict[str, Any], db_path: Path) -> dict[str, Any]:
    """Execute SQL and validate chart columns for make_chart."""
    title = str(args.get("title", "Chart")).strip() or "Chart"
    chart_type = str(args.get("chart_type", "bar")).strip().lower()
    sql = str(args.get("sql", "")).strip()
    x_col = str(args.get("x_col", "")).strip()
    y_col = str(args.get("y_col", "")).strip()
    color_col = str(args.get("color_col", "")).strip() or None

    if chart_type not in SUPPORTED_CHART_TYPES:
        return {
            "ok": False,
            "sql": sql,
            "error": f"Unsupported chart_type '{chart_type}'. Choose one of {SUPPORTED_CHART_TYPES}.",
        }

    res = execute_readonly_query(sql=sql, db_path=db_path)
    if not res.get("ok"):
        return res

    cols = res.get("columns", [])
    if x_col not in cols or y_col not in cols:
        return {
            "ok": False,
            "sql": res.get("sql", sql),
            "error": (
                f"Chart axes ({x_col}, {y_col}) must exist in SQL output columns {cols}. "
                "Update your SQL column aliases or x_col/y_col."
            ),
        }

    if color_col and color_col not in cols:
        color_col = None

    chart_spec = {
        "title": title,
        "chart_type": chart_type,
        "x_col": x_col,
        "y_col": y_col,
        "color_col": color_col,
        "sql": res.get("sql", sql),
        "data_rows": res.get("rows", []),
        "row_count": res.get("row_count", 0),
    }
    return {
        "ok": True,
        "sql": res.get("sql", sql),
        "row_count": res.get("row_count", 0),
        "truncated": res.get("truncated", False),
        "chart_spec": chart_spec,
    }


def _run_build_dashboard(args: dict[str, Any], db_path: Path) -> dict[str, Any]:
    """Validate KPI query, run all chart queries, and assemble a complete dashboard spec."""
    title = str(args.get("title", "Sales Dashboard")).strip() or "Sales Dashboard"
    kpi_sql = str(args.get("kpi_sql", "")).strip()
    raw_charts = args.get("charts") or []
    filter_columns = [str(c) for c in (args.get("filter_columns") or [])]
    active_filters = dict(args.get("active_filters") or {})

    if not raw_charts or not isinstance(raw_charts, list):
        return {"ok": False, "error": "build_dashboard requires at least 1 chart in 'charts'."}

    kpi_res = execute_readonly_query(sql=kpi_sql, db_path=db_path)
    if not kpi_res.get("ok"):
        return {
            "ok": False,
            "sql": kpi_sql,
            "error": f"KPI query failed: {kpi_res.get('error')}",
        }
    if not kpi_res.get("rows"):
        return {
            "ok": False,
            "sql": kpi_res.get("sql", kpi_sql),
            "error": "KPI query returned 0 rows. Check your WHERE filters.",
        }

    executed_sqls: list[dict[str, Any]] = [
        {
            "label": "Dashboard KPIs",
            "sql": kpi_res.get("sql", kpi_sql),
            "ok": True,
            "row_count": kpi_res.get("row_count", 0),
            "truncated": kpi_res.get("truncated", False),
            "error": None,
        }
    ]

    chart_specs: list[dict[str, Any]] = []
    for idx, chart_args in enumerate(raw_charts[:4], start=1):
        c_res = _run_make_chart(dict(chart_args or {}), db_path=db_path)
        executed_sqls.append(
            {
                "label": f"Chart {idx}: {(chart_args or {}).get('title', 'Chart')}",
                "sql": c_res.get("sql", (chart_args or {}).get("sql", "")),
                "ok": bool(c_res.get("ok", False)),
                "row_count": c_res.get("row_count", 0),
                "truncated": c_res.get("truncated", False),
                "error": c_res.get("error"),
            }
        )
        if not c_res.get("ok"):
            return {
                "ok": False,
                "sql": c_res.get("sql", ""),
                "error": f"Chart {idx} failed: {c_res.get('error')}",
                "executed_sqls": executed_sqls,
            }
        chart_specs.append(c_res["chart_spec"])

    filter_options = get_filter_options(filter_columns=filter_columns or None, db_path=db_path)
    dashboard_spec = {
        "ok": True,
        "title": title,
        "kpi_sql": kpi_res.get("sql", kpi_sql),
        "kpis": kpi_res["rows"][0],
        "charts": chart_specs,
        "filter_columns": list(filter_options.get("categories", {}).keys()),
        "filter_options": filter_options,
        "active_filters": active_filters,
    }

    return {
        "ok": True,
        "dashboard_spec": dashboard_spec,
        "executed_sqls": executed_sqls,
    }


def _run_create_report(args: dict[str, Any], db_path: Path) -> dict[str, Any]:
    """Validate report queries/charts and compile a PDF-ready report specification."""
    title = str(args.get("title", "Sales Analysis Report")).strip() or "Sales Analysis Report"
    summary = str(args.get("summary", "")).strip()
    key_findings = [str(x).strip() for x in (args.get("key_findings") or []) if str(x).strip()]
    suggested_actions = [str(x).strip() for x in (args.get("suggested_actions") or []) if str(x).strip()]
    limitations = [str(x).strip() for x in (args.get("limitations") or []) if str(x).strip()]
    kpi_sql = str(args.get("kpi_sql", "")).strip()
    raw_charts = args.get("charts") or []

    if not summary or not key_findings:
        return {"ok": False, "error": "create_report requires non-empty 'summary' and 'key_findings'."}

    executed_sqls: list[dict[str, Any]] = []
    kpis: dict[str, Any] = {}
    if kpi_sql:
        kpi_res = execute_readonly_query(sql=kpi_sql, db_path=db_path)
        executed_sqls.append(
            {
                "label": "Report KPIs",
                "sql": kpi_res.get("sql", kpi_sql),
                "ok": bool(kpi_res.get("ok", False)),
                "row_count": kpi_res.get("row_count", 0),
                "truncated": kpi_res.get("truncated", False),
                "error": kpi_res.get("error"),
            }
        )
        if not kpi_res.get("ok"):
            return {"ok": False, "sql": kpi_sql, "error": f"Report KPI query failed: {kpi_res.get('error')}"}
        if kpi_res.get("rows"):
            kpis = kpi_res["rows"][0]

    chart_specs: list[dict[str, Any]] = []
    for idx, chart_args in enumerate(raw_charts[:3], start=1):
        c_res = _run_make_chart(dict(chart_args or {}), db_path=db_path)
        executed_sqls.append(
            {
                "label": f"Report Chart {idx}: {(chart_args or {}).get('title', 'Chart')}",
                "sql": c_res.get("sql", (chart_args or {}).get("sql", "")),
                "ok": bool(c_res.get("ok", False)),
                "row_count": c_res.get("row_count", 0),
                "truncated": c_res.get("truncated", False),
                "error": c_res.get("error"),
            }
        )
        if not c_res.get("ok"):
            return {
                "ok": False,
                "sql": c_res.get("sql", ""),
                "error": f"Report chart {idx} failed: {c_res.get('error')}",
                "executed_sqls": executed_sqls,
            }
        chart_specs.append(c_res["chart_spec"])

    report_spec: dict[str, Any] = {
        "ok": True,
        "title": title,
        "summary": summary,
        "kpis": kpis,
        "key_findings": key_findings,
        "charts": chart_specs,
        "suggested_actions": suggested_actions,
        "limitations": limitations,
        "sql_queries": executed_sqls,
    }
    report_spec["pdf_bytes"] = generate_report_pdf(report_spec)

    return {
        "ok": True,
        "report_spec": report_spec,
        "executed_sqls": executed_sqls,
    }


def execute_tool(
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Dispatch an agent tool call safely and return a JSON-serializable dict."""
    args = arguments or {}
    if tool_name == "get_schema":
        return get_database_schema(db_path=db_path)

    if tool_name == "run_query":
        sql = str(args.get("sql", ""))
        return execute_readonly_query(sql=sql, db_path=db_path)

    if tool_name == "make_chart":
        return _run_make_chart(args, db_path=db_path)

    if tool_name == "build_dashboard":
        return _run_build_dashboard(args, db_path=db_path)

    if tool_name == "create_report":
        return _run_create_report(args, db_path=db_path)

    return {"ok": False, "error": f"Unknown tool '{tool_name}'."}
