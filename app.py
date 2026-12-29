"""Streamlit web app for the Data Analyst Agent (Parts 1, 2, and 3)."""

from __future__ import annotations

import importlib
from datetime import date
from pathlib import Path

import streamlit as st

import src.agent as _agent
import src.config as _cfg
import src.dashboard as _dashboard
import src.db as _db
import src.report as _report
import src.tools as _tools

# If Streamlit hot-reloaded from an earlier run, refresh updated modules once.
if not hasattr(_cfg, "get_gemini_settings"):
    importlib.reload(_cfg)
if not hasattr(_db, "execute_readonly_query"):
    importlib.reload(_db)
if not hasattr(_dashboard, "build_default_dashboard_spec"):
    importlib.reload(_dashboard)
if not hasattr(_report, "generate_report_pdf"):
    importlib.reload(_report)
if not hasattr(_tools, "_run_create_report"):
    importlib.reload(_tools)
if getattr(_agent, "AGENT_BUILD", 0) < 6:
    importlib.reload(_agent)

from src.agent import DataAnalystAgent
from src.cleaner import CSVValidationError, clean_sales_dataframe, load_csv_bytes
from src.config import DATA_DIR, DB_PATH, get_gemini_settings
from src.dashboard import (
    apply_filters_to_dashboard,
    build_default_dashboard_spec,
    build_plotly_figure,
)
from src.db import load_active_dataset_info, save_cleaning_result
from src.report import build_default_report_spec

SAMPLE_CSV_PATH = DATA_DIR / "sample_sales.csv"

st.set_page_config(
    page_title="Data Analyst Agent",
    page_icon="📊",
    layout="wide",
)

st.title("📊 Data Analyst Agent")
st.caption("Upload shop sales data, clean it into SQLite, ask questions, and explore interactive dashboards.")


def _process_uploaded_bytes(file_bytes: bytes, filename: str) -> None:
    """Load, clean, and save CSV data into SQLite, resetting chat and dashboard state."""
    try:
        raw_df = load_csv_bytes(file_bytes, filename=filename)
        result = clean_sales_dataframe(raw_df)
        dataset_id = save_cleaning_result(result, filename=filename, db_path=DB_PATH)
    except CSVValidationError as exc:
        st.error(f"Upload error: {exc}")
        return
    except Exception as exc:
        st.error(f"Unexpected error while processing '{filename}': {exc}")
        return

    st.session_state["last_raw_preview"] = result.raw_preview
    st.session_state["chat_messages"] = []
    st.session_state["active_dashboard"] = None
    st.session_state["dashboard_note"] = None
    st.session_state["active_report"] = None
    st.session_state["report_error"] = None
    st.success(f"Cleaned and saved '{filename}' to SQLite (Dataset #{dataset_id}).")


def _run_question(
    prompt: str,
    model_name: str,
    dashboard_mode: bool = False,
    report_mode: bool = False,
) -> None:
    """Send user request to DataAnalystAgent and update chat, dashboard, or report state."""
    history = [
        {"role": m["role"], "content": m["content"]}
        for m in st.session_state.get("chat_messages", [])
    ]
    active_dash = st.session_state.get("active_dashboard") if dashboard_mode else None

    if not dashboard_mode and not report_mode:
        st.session_state["chat_messages"].append({"role": "user", "content": prompt})

    try:
        agent = DataAnalystAgent(model=model_name, db_path=DB_PATH)
        response = agent.ask(prompt, history=history, active_dashboard=active_dash)

        if response.dashboard_spec:
            st.session_state["active_dashboard"] = response.dashboard_spec
            st.session_state["dashboard_note"] = response.answer
            st.session_state["dashboard_elapsed"] = response.elapsed_seconds
        elif dashboard_mode:
            st.session_state["dashboard_note"] = response.answer
            st.session_state["dashboard_error"] = response.error

        if response.report_spec:
            st.session_state["active_report"] = response.report_spec
            st.session_state["report_elapsed"] = response.elapsed_seconds
            st.session_state["report_error"] = None
        elif report_mode:
            st.session_state["report_error"] = response.error or response.answer

        if not dashboard_mode and not report_mode:
            st.session_state["chat_messages"].append(
                {
                    "role": "assistant",
                    "content": response.answer,
                    "sql_queries": response.sql_queries,
                    "tool_trace": response.tool_trace,
                    "charts": response.charts,
                    "dashboard_built": bool(response.dashboard_spec),
                    "report_built": bool(response.report_spec),
                    "report_spec": response.report_spec,
                    "steps_used": response.steps_used,
                    "elapsed_seconds": response.elapsed_seconds,
                    "data_sent_to_api": response.data_sent_to_api,
                    "error": response.error,
                }
            )
    except ValueError as exc:
        msg = str(exc)
        if dashboard_mode:
            st.session_state["dashboard_error"] = msg
        elif report_mode:
            st.session_state["report_error"] = msg
        else:
            st.session_state["chat_messages"].append(
                {"role": "assistant", "content": msg, "error": msg}
            )
    except Exception as exc:
        msg = f"Unexpected error while running the agent: {exc}"
        if dashboard_mode:
            st.session_state["dashboard_error"] = msg
        elif report_mode:
            st.session_state["report_error"] = msg
        else:
            st.session_state["chat_messages"].append(
                {"role": "assistant", "content": msg, "error": msg}
            )


def _format_kpi_value(name: str, val: object) -> str:
    """Format KPI numbers nicely based on column name."""
    if val is None:
        return "0"
    if isinstance(val, (int, float)):
        lower = name.lower()
        if any(k in lower for k in ("revenue", "sales", "amount", "price", "avg", "total_value")):
            return f"${val:,.2f}"
        if isinstance(val, float) and not val.is_integer():
            return f"{val:,.2f}"
        return f"{int(val):,}"
    return str(val)


with st.sidebar:
    st.header("1. Upload Sales CSV")
    uploaded_file = st.file_uploader("Choose a CSV file", type=["csv"])
    if uploaded_file is not None:
        if st.button("Clean & Load Uploaded CSV", type="primary", width="stretch"):
            _process_uploaded_bytes(uploaded_file.getvalue(), uploaded_file.name)

    st.divider()
    st.markdown("**Don't have a file handy?**")
    if st.button("Load Sample Shop CSV", width="stretch"):
        if Path(SAMPLE_CSV_PATH).exists():
            _process_uploaded_bytes(SAMPLE_CSV_PATH.read_bytes(), SAMPLE_CSV_PATH.name)
        else:
            st.error("Sample CSV file was not found in data/sample_sales.csv.")

    st.divider()
    api_key, env_model = get_gemini_settings()
    model_options = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-flash-latest"]
    if env_model and env_model not in model_options:
        model_options.append(env_model)
    selected_model = st.selectbox(
        "Gemini Model",
        options=model_options,
        index=0,
        help="gemini-3.5-flash-lite is fastest; gemini-3.8-flash is stronger for complex reasoning.",
    )
    if api_key and api_key != "your_gemini_api_key_here":
        st.success(f"Gemini API configured (`{selected_model}`)")
    else:
        st.warning("Gemini API key not set in `.env`. Copy `.env.example` to `.env` to enable AI features.")

    st.info(
        "Privacy note: Only your request, table schema metadata (column names, types, min/max, "
        "up to 5 sample text values), and read-only SQL query results are sent to Gemini—never the raw CSV."
    )


active_info = load_active_dataset_info(DB_PATH)

if active_info is None:
    st.info("Upload a sales CSV from the left sidebar or click **Load Sample Shop CSV** to begin.")
else:
    tab_upload, tab_qa, tab_dash, tab_report = st.tabs(
        ["🧹 Upload & Clean Data", "💬 Ask Questions (AI Analyst)", "📈 Dashboard", "📄 Report (PDF)"]
    )

    with tab_upload:
        summary = active_info["summary"]
        st.subheader(f"Active Dataset: `{active_info['filename']}`")

        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Raw Rows", summary["raw_rows"])
        col2.metric("Clean Rows Saved", summary["clean_rows"])
        col3.metric("Duplicates Removed", summary["duplicates_removed"])
        col4.metric("Rejected Rows", summary["rejected_rows"])

        with st.expander("What Changed During Cleaning", expanded=True):
            c1, c2 = st.columns(2)
            with c1:
                st.markdown("**Cleaning Counts**")
                st.write(
                    {
                        "Dates standardized (YYYY-MM-DD)": summary["dates_standardized"],
                        "Currency/number cells cleaned": summary["numbers_cleaned"],
                        "Missing values filled": summary["missing_values_filled"],
                        "Totals auto-computed (qty * price)": summary["computed_totals"],
                        "Whitespace cells trimmed": summary["trimmed_cells"],
                        "Exact duplicates removed": summary["duplicates_removed"],
                    }
                )
            with c2:
                st.markdown("**Column Names Normalized**")
                if summary["columns_renamed"]:
                    st.json(summary["columns_renamed"])
                else:
                    st.write("All column names were already clean.")

        sub_clean, sub_raw, sub_rejected, sub_schema = st.tabs(
            ["Cleaned SQLite Data", "Raw CSV Preview", "Rejected Rows", "SQLite Schema"]
        )

        with sub_clean:
            st.caption("Showing first 20 cleaned rows stored in SQLite table `sales`:")
            st.dataframe(active_info["preview_df"], width="stretch")

        with sub_raw:
            raw_preview = st.session_state.get("last_raw_preview")
            if raw_preview is not None:
                st.caption("First 10 rows of the original uploaded CSV before cleaning:")
                st.dataframe(raw_preview, width="stretch")
            else:
                st.info("Re-upload or reload the CSV in this session to view the pre-cleaning raw preview.")

        with sub_rejected:
            rejected_df = active_info["rejected_df"]
            if rejected_df.empty:
                st.success("Zero rows were rejected.")
            else:
                st.warning(f"{len(rejected_df)} row(s) were rejected and excluded from `sales`:")
                st.dataframe(rejected_df, width="stretch")

        with sub_schema:
            st.caption("Detected SQLite column types and summaries:")
            st.dataframe(active_info["columns"], width="stretch")

    with tab_qa:
        st.subheader(f"Ask Questions About `{active_info['filename']}`")
        if "chat_messages" not in st.session_state:
            st.session_state["chat_messages"] = []

        hdr_col1, hdr_col2 = st.columns([5, 1])
        with hdr_col1:
            st.caption(
                "Every number reported comes directly from a read-only SQLite SELECT query. "
                "Try one of these starter questions:"
            )
        with hdr_col2:
            if st.button("Clear Chat", width="stretch"):
                st.session_state["chat_messages"] = []
                st.rerun()

        example_cols = st.columns(4)
        examples = [
            "Analyse last 3 months' sales",
            "What are the top 5 products by total sales?",
            "Compare sales by payment mode",
            "What was my profit margin?",
        ]
        selected_example: str | None = None
        for idx, example in enumerate(examples):
            if example_cols[idx].button(example, key=f"ex_{idx}", width="stretch"):
                selected_example = example

        for msg_idx, msg in enumerate(st.session_state["chat_messages"]):
            with st.chat_message(msg["role"]):
                if msg.get("error"):
                    st.error(msg["content"])
                else:
                    st.markdown(msg["content"])

                if msg.get("dashboard_built"):
                    st.info("Dashboard updated! Switch to the **📈 Dashboard** tab to interact with it.")

                if msg.get("report_built") and msg.get("report_spec"):
                    rep_spec = msg["report_spec"]
                    st.info("PDF Report generated! Download below or view in the **📄 Report (PDF)** tab.")
                    st.download_button(
                        "Download PDF Report",
                        data=rep_spec["pdf_bytes"],
                        file_name="sales_report.pdf",
                        mime="application/pdf",
                        key=f"chat_pdf_{msg_idx}",
                    )

                for chart_idx, chart_spec in enumerate(msg.get("charts") or []):
                    fig = build_plotly_figure(chart_spec)
                    st.plotly_chart(fig, key=f"chat_chart_{msg_idx}_{chart_idx}", width="stretch")

                sql_queries = msg.get("sql_queries") or []
                if sql_queries:
                    with st.expander(f"SQL Used ({len(sql_queries)} query run(s))"):
                        for q in sql_queries:
                            status_label = "OK" if q["ok"] else f"Failed (retried): {q['error']}"
                            label_prefix = f"{q['label']} • " if q.get("label") else ""
                            st.caption(
                                f"{label_prefix}Step {q['step']} • {status_label} • Rows returned: {q['row_count']}"
                                + (" (truncated to limit)" if q.get("truncated") else "")
                            )
                            st.code(q["sql"], language="sql")

                tool_trace = msg.get("tool_trace") or []
                data_sent = msg.get("data_sent_to_api") or []
                if tool_trace or data_sent:
                    elapsed = msg.get("elapsed_seconds")
                    time_suffix = f" in {elapsed}s" if elapsed is not None else ""
                    with st.expander(
                        f"Agent Steps ({msg.get('steps_used', 0)}/8{time_suffix}) & Data Sent to Gemini"
                    ):
                        if tool_trace:
                            st.markdown("**Tool Steps**")
                            st.json(tool_trace)
                        if data_sent:
                            st.markdown("**Data Sent to Gemini API**")
                            for item in data_sent:
                                st.write(f"- {item}")

        user_prompt = st.chat_input("Ask a question or request a chart (e.g. 'plot monthly sales')...")
        prompt_to_run = selected_example or user_prompt
        if prompt_to_run:
            with st.spinner("Planning queries and verifying results..."):
                _run_question(prompt_to_run, model_name=selected_model, dashboard_mode=False)
            st.rerun()

    with tab_dash:
        st.subheader(f"Interactive Dashboard — `{active_info['filename']}`")

        dash_btn_cols = st.columns(3)
        dash_prompt_clicked: str | None = None
        if dash_btn_cols[0].button("Quick Auto-Dashboard (Instant)", width="stretch"):
            auto_dash = build_default_dashboard_spec(db_path=DB_PATH)
            if auto_dash.get("ok"):
                st.session_state["active_dashboard"] = auto_dash
                st.session_state["dashboard_note"] = "Built instant overview dashboard from your SQLite schema."
                st.session_state["dashboard_error"] = None
            else:
                st.session_state["dashboard_error"] = auto_dash.get("error")
        if dash_btn_cols[1].button("AI: Top Products Dashboard", width="stretch"):
            dash_prompt_clicked = "Show a dashboard of top products"
        if dash_btn_cols[2].button("AI: Last 3 Months Sales Dashboard", width="stretch"):
            dash_prompt_clicked = "Analyse last 3 months' sales with a dashboard"

        active_dash = st.session_state.get("active_dashboard")
        placeholder = (
            "Follow up to update this dashboard (e.g. 'only show March', 'filter to Beverages')..."
            if active_dash
            else "Describe a dashboard to build (e.g. 'show a dashboard of top products')..."
        )
        with st.form("dashboard_request_form", clear_on_submit=True):
            f_col1, f_col2 = st.columns([5, 1])
            typed_dash_req = f_col1.text_input("Dashboard Request / Follow-up", placeholder=placeholder, label_visibility="collapsed")
            submitted_dash = f_col2.form_submit_button("Update", type="primary", width="stretch")

        req_to_run = dash_prompt_clicked or (typed_dash_req.strip() if submitted_dash and typed_dash_req.strip() else None)
        if req_to_run:
            st.session_state["dashboard_error"] = None
            with st.spinner("Building dashboard from verified SQL queries..."):
                _run_question(req_to_run, model_name=selected_model, dashboard_mode=True)
            st.rerun()

        if st.session_state.get("dashboard_error"):
            st.error(st.session_state["dashboard_error"])

        active_dash = st.session_state.get("active_dashboard")
        if active_dash is None:
            st.info(
                "Click **Quick Auto-Dashboard (Instant)** or ask the AI to build a custom dashboard above."
            )
        else:
            st.markdown(f"### {active_dash.get('title', 'Sales Dashboard')}")
            if st.session_state.get("dashboard_note"):
                elapsed = st.session_state.get("dashboard_elapsed")
                suffix = f" ({elapsed}s)" if elapsed is not None else ""
                st.caption(f"{st.session_state['dashboard_note']}{suffix}")

            ai_filters = active_dash.get("active_filters") or {}
            if ai_filters:
                st.info(f"AI-applied filters: {ai_filters}")

            # Interactive UI filters chosen from available columns
            filter_opts = active_dash.get("filter_options") or {}
            date_col = filter_opts.get("date_col")
            min_d_str = filter_opts.get("min_date")
            max_d_str = filter_opts.get("max_date")
            cat_opts: dict[str, list[str]] = filter_opts.get("categories") or {}

            selected_date_range: tuple[date, date] | None = None
            selected_cats: dict[str, list[str]] = {}

            if date_col or cat_opts:
                with st.expander("Interactive Filters", expanded=True):
                    num_filter_cols = (1 if date_col and min_d_str and max_d_str else 0) + len(cat_opts)
                    filter_cols_ui = st.columns(max(1, num_filter_cols))
                    col_idx = 0

                    if date_col and min_d_str and max_d_str:
                        min_d = date.fromisoformat(min_d_str[:10])
                        max_d = date.fromisoformat(max_d_str[:10])
                        picked_dates = filter_cols_ui[col_idx].date_input(
                            f"Date range ({date_col})",
                            value=(min_d, max_d),
                            min_value=min_d,
                            max_value=max_d,
                            key="dash_date_filter",
                        )
                        if isinstance(picked_dates, tuple) and len(picked_dates) == 2:
                            if picked_dates != (min_d, max_d):
                                selected_date_range = picked_dates
                        col_idx += 1

                    for c_name, c_vals in cat_opts.items():
                        picked = filter_cols_ui[col_idx].multiselect(
                            c_name.replace("_", " ").title(),
                            options=c_vals,
                            default=[],
                            key=f"dash_cat_{c_name}",
                        )
                        if picked:
                            selected_cats[c_name] = picked
                        col_idx += 1

            rendered_dash = (
                apply_filters_to_dashboard(
                    active_dash,
                    date_col=date_col,
                    date_range=selected_date_range,
                    categorical_filters=selected_cats,
                    db_path=DB_PATH,
                )
                if (selected_date_range or selected_cats)
                else active_dash
            )

            kpis = rendered_dash.get("kpis") or {}
            if kpis:
                kpi_cols = st.columns(len(kpis))
                for idx, (k_name, k_val) in enumerate(kpis.items()):
                    kpi_cols[idx].metric(
                        label=k_name.replace("_", " ").title(),
                        value=_format_kpi_value(k_name, k_val),
                    )

            charts = rendered_dash.get("charts") or []
            for i in range(0, len(charts), 2):
                row_cols = st.columns(2)
                for j in range(2):
                    if i + j < len(charts):
                        chart_spec = charts[i + j]
                        fig = build_plotly_figure(chart_spec)
                        row_cols[j].plotly_chart(
                            fig,
                            key=f"dash_chart_{i + j}",
                            width="stretch",
                        )

            with st.expander("SQL Queries Powering This Dashboard"):
                eff_params = rendered_dash.get("effective_params")
                if eff_params:
                    st.caption(f"Filter parameters: `{eff_params}`")
                st.caption("KPI Query")
                st.code(rendered_dash.get("effective_kpi_sql") or rendered_dash.get("kpi_sql", ""), language="sql")
                for idx, c in enumerate(charts, start=1):
                    st.caption(f"Chart {idx}: {c.get('title', 'Chart')}")
                    st.code(c.get("effective_sql") or c.get("sql", ""), language="sql")

    with tab_report:
        st.subheader(f"Sales Report & PDF Export — `{active_info['filename']}`")

        rep_btn_cols = st.columns(3)
        rep_prompt_clicked: str | None = None
        if rep_btn_cols[0].button("Quick Auto-Report (Instant PDF)", width="stretch"):
            auto_rep = build_default_report_spec(db_path=DB_PATH)
            if auto_rep.get("ok"):
                st.session_state["active_report"] = auto_rep
                st.session_state["report_error"] = None
                st.session_state["report_elapsed"] = None
            else:
                st.session_state["report_error"] = auto_rep.get("error")
        if rep_btn_cols[1].button("AI: Last 3 Months Sales Report", width="stretch"):
            rep_prompt_clicked = "Create a detailed sales report for the last 3 months"
        if rep_btn_cols[2].button("AI: Top Products Report", width="stretch"):
            rep_prompt_clicked = "Create a report on top products and category performance"

        with st.form("report_request_form", clear_on_submit=True):
            rf_col1, rf_col2 = st.columns([5, 1])
            typed_rep_req = rf_col1.text_input(
                "Custom Report Request",
                placeholder="Ask for a custom report (e.g. 'create a March sales report with charts')...",
                label_visibility="collapsed",
            )
            submitted_rep = rf_col2.form_submit_button("Generate", type="primary", width="stretch")

        rep_to_run = rep_prompt_clicked or (typed_rep_req.strip() if submitted_rep and typed_rep_req.strip() else None)
        if rep_to_run:
            st.session_state["report_error"] = None
            with st.spinner("Querying SQLite and compiling PDF report..."):
                _run_question(rep_to_run, model_name=selected_model, report_mode=True)
            st.rerun()

        if st.session_state.get("report_error"):
            st.error(st.session_state["report_error"])

        active_rep = st.session_state.get("active_report")
        if active_rep is None:
            st.info(
                "Click **Quick Auto-Report (Instant PDF)** or ask the AI above to build a downloadable PDF report."
            )
        else:
            hdr_r1, hdr_r2 = st.columns([4, 1])
            with hdr_r1:
                st.markdown(f"### {active_rep.get('title', 'Sales Report')}")
                if active_rep.get("subtitle"):
                    st.caption(active_rep["subtitle"])
            with hdr_r2:
                st.download_button(
                    "Download PDF",
                    data=active_rep["pdf_bytes"],
                    file_name="sales_report.pdf",
                    mime="application/pdf",
                    type="primary",
                    width="stretch",
                )

            st.markdown("#### Executive Summary")
            st.write(active_rep.get("summary", ""))

            rep_kpis = active_rep.get("kpis") or {}
            if rep_kpis:
                rk_cols = st.columns(len(rep_kpis))
                for idx, (k_name, k_val) in enumerate(rep_kpis.items()):
                    rk_cols[idx].metric(
                        label=k_name.replace("_", " ").title(),
                        value=_format_kpi_value(k_name, k_val),
                    )

            col_f, col_a = st.columns(2)
            with col_f:
                st.markdown("#### Key Findings")
                for item in active_rep.get("key_findings") or []:
                    st.write(f"- {item}")
            with col_a:
                st.markdown("#### Suggested Actions")
                for item in active_rep.get("suggested_actions") or []:
                    st.write(f"- {item}")

            rep_charts = active_rep.get("charts") or []
            if rep_charts:
                st.markdown("#### Charts Included in PDF")
                for i in range(0, len(rep_charts), 2):
                    rc_cols = st.columns(2)
                    for j in range(2):
                        if i + j < len(rep_charts):
                            fig = build_plotly_figure(rep_charts[i + j])
                            rc_cols[j].plotly_chart(
                                fig,
                                key=f"rep_chart_{i + j}",
                                width="stretch",
                            )

            st.markdown("#### Limitations")
            for item in active_rep.get("limitations") or []:
                st.write(f"- {item}")

            with st.expander("SQL Queries Used in This Report"):
                for idx, q in enumerate(active_rep.get("sql_queries") or [], start=1):
                    sql_txt = q.get("sql", q) if isinstance(q, dict) else str(q)
                    lbl = q.get("label", f"Query {idx}") if isinstance(q, dict) else f"Query {idx}"
                    st.caption(lbl)
                    st.code(sql_txt, language="sql")
