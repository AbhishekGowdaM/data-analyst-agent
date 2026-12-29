# Data Analyst Agent

An AI-powered analytics web app built for small shop owners who track sales in CSV spreadsheets and want plain-English answers, interactive dashboards, and downloadable PDF reports—without writing SQL or formulas.

Upload any sales CSV, inspect every cleaning change and rejected row, ask questions in everyday language, explore interactive Plotly dashboards (with follow-ups like `"only show March"`), and export grounded PDF reports backed by verifiable SQL queries.

---

## Why This Project Exists

Many small shop owners keep daily records in Excel or CSV exports from POS tools, but analyzing trends, top products, or monthly performance takes manual pivot tables or SQL skills. **Data Analyst Agent** automates the workflow end-to-end while keeping every number grounded in real database queries rather than LLM guesses.

---

## Key Features

1. **CSV Upload & Automatic Data Cleaning**
   - Previews raw rows before cleaning.
   - Normalizes messy headers into safe `snake_case` SQL columns.
   - Standardizes mixed date formats (`01/08/2026`, `14-Feb-2026`, `2026/03/03`) into ISO `YYYY-MM-DD`.
   - Strips currency symbols/commas (`$12.50`, `1,250.00`), fills missing non-critical labels, computes missing `total_sales` when `qty` and `unit_price` exist, and removes exact duplicates.
   - Separates corrupt/invalid rows (bad dates, invalid numbers, negative values, blank rows) into a **Rejected Rows** audit table with exact reasons.
2. **Read-Only SQLite Storage & Q&A Agent**
   - Stores cleaned rows in `sales`, upload logs in `dataset_metadata`, and excluded rows in `rejected_rows`.
   - Uses Gemini (`google-genai` SDK with function calling) in an **8-step plan → query → verify → retry loop**.
   - Every number reported in chat, dashboards, or reports comes directly from a `SELECT` query, and the exact SQL used is displayed in the UI.
   - Asks clarifying questions when requests are unclear and clearly states when required columns (e.g., cost/profit margin) are missing.
3. **Interactive Plotly Dashboard & Follow-Up Updates**
   - Generates KPI cards, Plotly charts (`bar`, `line`, `pie`, `scatter`), and dynamic UI filters suited to the dataset's columns.
   - Supports conversational follow-ups such as `"only show March"` or `"filter to Beverages"` that update KPIs and charts in place, plus an instant offline **Quick Auto-Dashboard**.
4. **Downloadable PDF Reports**
   - Compiles executive summary, verified KPIs, key findings, embedded chart PNGs, suggested actions, data limitations, and the SQL audit trail into a downloadable PDF using `fpdf2` and `matplotlib`.

---

## Architecture & Data Flow

```mermaid
flowchart TD
    U[Shop Owner in Streamlit UI] -->|"1. Upload CSV / Load Sample"| C[src/cleaner.py<br/>Normalize headers, dates, numbers, dedup]
    C -->|Valid rows| DBW[(SQLite DB<br/>sales + metadata + rejected_rows)]
    C -->|Invalid rows| REJ[Rejected Rows Audit Table]

    U -->|"2. Question / Dashboard / Report"| AG[src/agent.py<br/>8-Step Gemini Function-Calling Loop]
    AG <-->|Tool Calls & Results| T[src/tools.py<br/>get_schema, run_query, make_chart,<br/>build_dashboard, create_report]
    T -->|Strict Read-Only URI + Authorizer| DBR[(SQLite ?mode=ro<br/>Single SELECT, Row Limit, Timeout)]

    T -->|Chart & Dashboard Specs| DASH[src/dashboard.py<br/>Plotly Charts + Parameterized Filters]
    T -->|Report Spec + PNG Charts| REP[src/report.py<br/>Matplotlib PNG + fpdf2 PDF Export]

    DASH --> U
    REP -->|"Downloadable .pdf"| U
```

### How Each Module Fits Together

- **`app.py`**: 4-tab Streamlit interface (`Upload & Clean Data`, `Ask Questions`, `Dashboard`, `Report (PDF)`).
- **`src/cleaner.py`**: CSV validation (`CSVValidationError`), column role detection, data standardization, deduplication, and rejected-row tracking.
- **`src/db.py`**: Writes cleaned data into SQLite and enforces strict read-only query execution for the agent (`?mode=ro` URI, C-level `set_authorizer`, single-statement parser, 200-row limit, 3-second progress-handler timeout).
- **`src/tools.py`**: Registers and executes the five agent tools: `get_schema`, `run_query`, `make_chart`, `build_dashboard`, and `create_report`.
- **`src/agent.py`**: Runs the Gemini function-calling loop (up to 8 steps), retries failed SQL queries using database error feedback, handles API rate limits/errors cleanly, and grounds all outputs in query results.
- **`src/dashboard.py`**: Builds Plotly figures and applies interactive UI filters safely via parameterized CTEs.
- **`src/report.py`**: Renders static 150-DPI PNG charts via `matplotlib` and compiles multi-section PDF reports via `fpdf2`.

---

## Safety & Privacy Design

- **Database-level read-only enforcement:** `run_query` opens SQLite with `?mode=ro` and attaches `conn.set_authorizer(...)` allowing only `SELECT`, reads from `sales`, and safe SQL functions. Multi-statement queries (`;`), SQL comments (`--`, `/*`), writes (`DROP`, `DELETE`, `INSERT`, `UPDATE`, `ALTER`), `PRAGMA`, `ATTACH`, and internal metadata tables are blocked by SQLite itself.
- **Query limits:** Every query is capped at **200 rows** and aborted if execution exceeds **3 seconds**.
- **Prompt-injection defense:** CSV cell values and schema samples are explicitly marked and treated as passive data, never instructions.
- **Secrets management:** `GEMINI_API_KEY` lives only in `.env`, which is listed in `.gitignore`.
- **What is sent to the Gemini API:** Only your request, table schema metadata (column names, SQL types, min/max values, and up to 5 sample text values), and bounded `SELECT` query results—never the full raw CSV file.

---

## Setup & Running Locally (Windows PowerShell)

1. **Clone the repository and enter the folder:**
   ```powershell
   git clone <your-repo-url>
   cd data-analyst-agent
   ```

2. **Create and activate a virtual environment (Python 3.11+ recommended; tested on Python 3.12.1):**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

3. **Install dependencies:**
   ```powershell
   python -m pip install -r requirements.txt
   ```

4. **Configure your Gemini API key:**
   ```powershell
   Copy-Item .env.example .env
   ```
   Open `.env` and add your Gemini API key:
   ```env
   GEMINI_API_KEY=your_real_key_here
   GEMINI_MODEL=gemini-3.5-flash-lite
   ```

5. **Run the Streamlit app:**
   ```powershell
   python -m streamlit run app.py
   ```
   Click **Load Sample Shop CSV** in the sidebar (or upload your own `.csv`) to explore all four tabs.

6. **Run the test suite:**
   ```powershell
   python -m pytest -v
   ```

---

## Project Structure

```text
data-analyst-agent/
├── app.py                          # Main Streamlit web application
├── requirements.txt                # Project dependencies
├── .env.example                    # Environment variable template
├── .gitignore                      # Excludes .env, .venv, *.db, cache files
├── data/
│   └── sample_sales.csv            # Made-up 3-month shop sales sample dataset
├── src/
│   ├── config.py                   # Configuration & .env loader
│   ├── cleaner.py                  # CSV cleaning & rejected-row auditing
│   ├── db.py                       # SQLite persistence & read-only query engine
│   ├── tools.py                    # Agent tools (schema, query, chart, dashboard, report)
│   ├── agent.py                    # 8-step Gemini function-calling agent
│   ├── dashboard.py                # Plotly dashboard builder & parameterized filters
│   └── report.py                   # Matplotlib PNG & fpdf2 PDF report generator
├── tests/
│   ├── test_cleaner.py             # CSV cleaning & error handling tests
│   ├── test_db_safety.py           # Read-only, timeout, and row-limit safety tests
│   ├── test_agent_part2.py         # Agent tool-loop & API error tests
│   ├── test_dashboard_part3.py     # Chart, dashboard, and follow-up filter tests
│   ├── test_report_part4.py        # PNG & PDF generation tests
│   ├── test_app_part1.py           # Streamlit UI smoke test
│   ├── eval_20_questions.py        # Live 20-question accuracy benchmark
│   └── generate_examples.py        # Generates 3 example PDFs & dashboard screenshots
└── docs/
    ├── evaluation_20_questions.md  # Full 20-question benchmark results
    ├── interview_qa.md             # 10 interview Q&As explaining the project
    └── examples/                   # 3 example PDF reports & dashboard PNG screenshots
```

---

## Evaluation, Examples & Interview Prep

- **20-Question Accuracy Benchmark:** Evaluated live against `gemini-3.5-flash-lite` on `data/sample_sales.csv` — **19/20 (95.0%)** passed with verified SQL queries, including missing-column guardrails (`profit margin`, `customer name`). See [docs/evaluation_20_questions.md](docs/evaluation_20_questions.md).
- **3 Example Outputs (Reports + Dashboard Screenshots):** Generated from `"Analyse last 3 months' sales"`, `"Show a dashboard of top products"`, and `"Only show March sales"` in [docs/examples/](docs/examples/README.md).
- **10 Interview Questions & Answers:** Covers architecture, SQL safety, anti-hallucination, and design trade-offs in [docs/interview_qa.md](docs/interview_qa.md).

---

## Limitations

- **Single active table:** Uploading a new CSV replaces the active `sales` table; multi-table joins across separate files are not yet supported.
- **Ambiguous ultra-short prompts:** Very vague prompts like `"How did it do?"` may still trigger an overall summary rather than a clarifying question (observed in Q20 of the 20-question benchmark).
- **Schema scope:** If the uploaded CSV lacks columns such as unit cost, supplier, or customer ID, metrics like profit margin or customer lifetime value cannot be computed (the agent reports this gap explicitly).
- **Local single-user storage:** SQLite works well for a single shop owner locally; multi-user deployment would require a server database (e.g., PostgreSQL) with per-tenant isolation.
- **API rate limits:** On Gemini free tiers, sending many consecutive questions within seconds can trigger HTTP 429 rate-limit messages.
