"""Plotly chart builders, dashboard specification logic, and interactive filters."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from src.config import DB_PATH
from src.db import execute_readonly_query, get_database_schema

SUPPORTED_CHART_TYPES = ("bar", "line", "pie", "scatter")


def build_plotly_figure(chart_spec: dict[str, Any]) -> go.Figure:
    """Create a styled Plotly figure from a validated chart specification."""
    rows = chart_spec.get("data_rows") or []
    df = pd.DataFrame(rows)
    title = chart_spec.get("title", "Chart")
    chart_type = str(chart_spec.get("chart_type", "bar")).lower()
    x_col = chart_spec.get("x_col", "")
    y_col = chart_spec.get("y_col", "")
    color_col = chart_spec.get("color_col") or None

    if df.empty or x_col not in df.columns or y_col not in df.columns:
        fig = go.Figure()
        fig.update_layout(
            title=title,
            annotations=[
                {
                    "text": "No matching data for the current selection.",
                    "xref": "paper",
                    "yref": "paper",
                    "showarrow": False,
                    "font": {"size": 14},
                }
            ],
            height=340,
        )
        return fig

    if color_col and color_col not in df.columns:
        color_col = None

    if chart_type == "line":
        fig = px.line(df, x=x_col, y=y_col, color=color_col, markers=True, title=title)
    elif chart_type == "pie":
        fig = px.pie(df, names=x_col, values=y_col, title=title, hole=0.35)
    elif chart_type == "scatter":
        fig = px.scatter(df, x=x_col, y=y_col, color=color_col, title=title)
    else:
        fig = px.bar(df, x=x_col, y=y_col, color=color_col, title=title, text_auto=".2s")

    fig.update_layout(
        height=380,
        margin={"l": 20, "r": 20, "t": 50, "b": 20},
        legend={"orientation": "h", "yanchor": "bottom", "y": -0.25},
    )
    return fig


def _pick_columns_from_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Identify date, metric, product, and categorical filter columns from schema metadata."""
    cols = schema.get("columns", [])
    names = [c["name"] for c in cols]

    date_col = next((c["name"] for c in cols if "date" in c["name"]), None)
    revenue_col = next(
        (
            c["name"]
            for c in cols
            if c["sql_type"] in ("REAL", "INTEGER")
            and any(k in c["name"] for k in ("total", "sales", "revenue", "amount"))
        ),
        None,
    )
    if revenue_col is None:
        revenue_col = next((c["name"] for c in cols if c["sql_type"] in ("REAL", "INTEGER")), None)

    qty_col = next(
        (
            c["name"]
            for c in cols
            if c["sql_type"] in ("REAL", "INTEGER")
            and any(k in c["name"] for k in ("qty", "quantity", "units"))
        ),
        None,
    )
    product_col = next(
        (c["name"] for c in cols if any(k in c["name"] for k in ("product", "item", "sku"))),
        None,
    )
    cat_cols = [
        c["name"]
        for c in cols
        if c["sql_type"] == "TEXT"
        and "date" not in c["name"]
        and "id" not in c["name"]
        and 1 < int(c.get("distinct_count", 0)) <= 20
        and c["name"] != product_col
    ]

    return {
        "all": names,
        "date_col": date_col,
        "revenue_col": revenue_col,
        "qty_col": qty_col,
        "product_col": product_col,
        "filter_cols": cat_cols[:3],
    }


def get_filter_options(
    filter_columns: list[str] | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Fetch available date bounds and distinct categorical options from SQLite (read-only)."""
    schema = get_database_schema(db_path=db_path)
    if not schema.get("ok"):
        return {"date_col": None, "min_date": None, "max_date": None, "categories": {}}

    picked = _pick_columns_from_schema(schema)
    valid_names = set(picked["all"])
    date_col = picked["date_col"]

    min_date: str | None = None
    max_date: str | None = None
    if date_col:
        res = execute_readonly_query(
            f'SELECT MIN("{date_col}") AS min_d, MAX("{date_col}") AS max_d FROM sales',
            db_path=db_path,
        )
        if res.get("ok") and res.get("rows"):
            min_date = res["rows"][0].get("min_d")
            max_date = res["rows"][0].get("max_d")

    target_cols = [c for c in (filter_columns or picked["filter_cols"]) if c in valid_names]
    categories: dict[str, list[str]] = {}
    for col in target_cols:
        res = execute_readonly_query(
            f'SELECT DISTINCT "{col}" AS val FROM sales WHERE "{col}" IS NOT NULL ORDER BY "{col}"',
            db_path=db_path,
            max_rows=50,
        )
        if res.get("ok"):
            categories[col] = [str(r["val"]) for r in res.get("rows", [])]

    return {
        "date_col": date_col,
        "min_date": min_date,
        "max_date": max_date,
        "categories": categories,
    }


def _wrap_sql_with_filtered_sales(base_sql: str, where_parts: list[str]) -> str:
    """Shadow `sales` with a filtered CTE so existing KPI/chart queries re-run cleanly."""
    if not where_parts:
        return base_sql
    where_sql = " AND ".join(where_parts)
    stripped = base_sql.strip()
    if stripped.upper().startswith("WITH "):
        rest = stripped[5:].lstrip()
        return f"WITH sales AS (SELECT * FROM main.sales WHERE {where_sql}), {rest}"
    return f"WITH sales AS (SELECT * FROM main.sales WHERE {where_sql}) {stripped}"


def apply_filters_to_dashboard(
    dashboard_spec: dict[str, Any],
    date_col: str | None,
    date_range: tuple[date, date] | None,
    categorical_filters: dict[str, list[str]],
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Re-execute KPI and chart SQL queries with parameterized UI filters applied."""
    schema = get_database_schema(db_path=db_path)
    valid_cols = {c["name"] for c in schema.get("columns", [])} if schema.get("ok") else set()

    where_parts: list[str] = []
    params: list[Any] = []

    if date_col and date_col in valid_cols and date_range and len(date_range) == 2:
        start_d, end_d = date_range
        where_parts.append(f'"{date_col}" >= ? AND "{date_col}" <= ?')
        params.extend([start_d.strftime("%Y-%m-%d"), end_d.strftime("%Y-%m-%d")])

    for col, selected_vals in categorical_filters.items():
        if col in valid_cols and selected_vals:
            placeholders = ", ".join(["?"] * len(selected_vals))
            where_parts.append(f'"{col}" IN ({placeholders})')
            params.extend(selected_vals)

    param_tuple = tuple(params)
    updated = dict(dashboard_spec)
    updated["effective_params"] = list(params)

    # Re-run KPI SQL
    kpi_sql = dashboard_spec.get("kpi_sql", "")
    if kpi_sql:
        filtered_kpi_sql = _wrap_sql_with_filtered_sales(kpi_sql, where_parts)
        kpi_res = execute_readonly_query(filtered_kpi_sql, db_path=db_path, params=param_tuple)
        if kpi_res.get("ok") and kpi_res.get("rows"):
            updated["kpis"] = kpi_res["rows"][0]
            updated["effective_kpi_sql"] = filtered_kpi_sql
        elif kpi_res.get("ok"):
            updated["kpis"] = {k: 0 for k in (dashboard_spec.get("kpis") or {}).keys()}
            updated["effective_kpi_sql"] = filtered_kpi_sql

    # Re-run each chart's SQL
    new_charts: list[dict[str, Any]] = []
    for chart in dashboard_spec.get("charts", []):
        c_copy = dict(chart)
        c_sql = chart.get("sql", "")
        if c_sql:
            filtered_c_sql = _wrap_sql_with_filtered_sales(c_sql, where_parts)
            c_res = execute_readonly_query(filtered_c_sql, db_path=db_path, params=param_tuple)
            if c_res.get("ok"):
                c_copy["data_rows"] = c_res.get("rows", [])
                c_copy["effective_sql"] = filtered_c_sql
        new_charts.append(c_copy)

    updated["charts"] = new_charts
    return updated


def build_default_dashboard_spec(db_path: Path = DB_PATH) -> dict[str, Any]:
    """Generate a quick overview dashboard directly from the active SQLite schema."""
    schema = get_database_schema(db_path=db_path)
    if not schema.get("ok"):
        return {"ok": False, "error": schema.get("error", "No dataset loaded.")}

    picked = _pick_columns_from_schema(schema)
    rev_col = picked["revenue_col"]
    qty_col = picked["qty_col"]
    date_col = picked["date_col"]
    prod_col = picked["product_col"]
    filter_cols = picked["filter_cols"]

    if not rev_col:
        return {"ok": False, "error": "No numeric sales column found to build a dashboard."}

    kpi_parts = ["COUNT(*) AS total_orders", f'ROUND(SUM("{rev_col}"), 2) AS total_revenue']
    if qty_col and qty_col != rev_col:
        kpi_parts.append(f'SUM("{qty_col}") AS total_units')
    kpi_parts.append(f'ROUND(AVG("{rev_col}"), 2) AS avg_order_value')
    kpi_sql = f"SELECT {', '.join(kpi_parts)} FROM sales"

    kpi_res = execute_readonly_query(kpi_sql, db_path=db_path)
    if not kpi_res.get("ok") or not kpi_res.get("rows"):
        return {"ok": False, "error": kpi_res.get("error", "Failed to compute KPIs.")}

    charts: list[dict[str, Any]] = []

    if date_col:
        monthly_sql = (
            f'SELECT strftime(\'%Y-%m\', "{date_col}") AS month, '
            f'ROUND(SUM("{rev_col}"), 2) AS revenue '
            f'FROM sales GROUP BY month ORDER BY month'
        )
        m_res = execute_readonly_query(monthly_sql, db_path=db_path)
        if m_res.get("ok"):
            charts.append(
                {
                    "title": "Monthly Revenue Trend",
                    "chart_type": "line",
                    "x_col": "month",
                    "y_col": "revenue",
                    "sql": monthly_sql,
                    "data_rows": m_res.get("rows", []),
                }
            )

    if prod_col:
        top_sql = (
            f'SELECT "{prod_col}" AS product, ROUND(SUM("{rev_col}"), 2) AS revenue '
            f'FROM sales GROUP BY "{prod_col}" ORDER BY revenue DESC LIMIT 8'
        )
        p_res = execute_readonly_query(top_sql, db_path=db_path)
        if p_res.get("ok"):
            charts.append(
                {
                    "title": "Top Products by Revenue",
                    "chart_type": "bar",
                    "x_col": "product",
                    "y_col": "revenue",
                    "sql": top_sql,
                    "data_rows": p_res.get("rows", []),
                }
            )

    for cat_col in filter_cols[:2]:
        cat_sql = (
            f'SELECT "{cat_col}" AS {cat_col}, ROUND(SUM("{rev_col}"), 2) AS revenue '
            f'FROM sales GROUP BY "{cat_col}" ORDER BY revenue DESC'
        )
        c_res = execute_readonly_query(cat_sql, db_path=db_path)
        if c_res.get("ok"):
            charts.append(
                {
                    "title": f"Revenue by {cat_col.replace('_', ' ').title()}",
                    "chart_type": "pie" if len(c_res.get("rows", [])) <= 6 else "bar",
                    "x_col": cat_col,
                    "y_col": "revenue",
                    "sql": cat_sql,
                    "data_rows": c_res.get("rows", []),
                }
            )

    filter_options = get_filter_options(filter_columns=filter_cols, db_path=db_path)

    return {
        "ok": True,
        "title": f"Sales Overview — {schema['filename']}",
        "kpi_sql": kpi_sql,
        "kpis": kpi_res["rows"][0],
        "charts": charts,
        "filter_columns": filter_cols,
        "filter_options": filter_options,
        "active_filters": {},
    }
