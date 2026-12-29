# 10 Likely Interview Questions & Answers — Data Analyst Agent

### 1. Why did you build this project, and who is it for?
Small shop owners often track daily sales in messy CSV or Excel files, but they do not know SQL or BI tools like Power BI. This app lets them upload a raw CSV, automatically cleans and audits the data into SQLite, and lets them ask questions, build interactive dashboards, and export PDF reports in plain English.

---

### 2. How do you ensure the AI never modifies or deletes the database?
I do **not** rely on prompt instructions alone. Every query runs through `execute_readonly_query()` in `src/db.py`, which enforces safety in three layers at the SQLite engine level:
1. Opens a separate connection in **read-only URI mode** (`?mode=ro`).
2. Registers a C-level `conn.set_authorizer()` callback that allows only `SELECT`, reads on the `sales` table, and safe built-in SQL functions (blocking `DROP`, `DELETE`, `INSERT`, `UPDATE`, `ATTACH`, `PRAGMA`, and internal metadata tables).
3. Validates that the SQL is a single statement (no `;` chaining or comments), wraps it with a `200`-row limit, and sets a 3-second timeout via `conn.set_progress_handler()`.

---

### 3. How do you stop the LLM from hallucinating or guessing numbers?
Every number reported by the agent must come from an actual `run_query`, `make_chart`, or `build_dashboard` SQLite result during that turn. The UI also shows the exact SQL queries executed underneath every answer, dashboard, and PDF report so the user can verify every metric.

---

### 4. What happens during CSV cleaning, and why do you keep rejected rows?
In `src/cleaner.py`, the pipeline normalizes column names to `snake_case`, trims whitespace, standardizes mixed date formats to ISO `YYYY-MM-DD`, strips currency symbols (`$`, `,`), auto-computes missing totals when `qty` and `unit_price` exist, fills non-critical missing labels, and drops exact duplicates. Rows with unrecoverable errors (invalid dates, corrupt text in numbers, negative quantities, or blank lines) are moved to a `rejected_rows` SQLite table with their row number and reason instead of silently dropping them or crashing.

---

### 5. Explain how the 8-step agent loop works.
In `src/agent.py`, `DataAnalystAgent.ask()` uses the `google-genai` SDK with manual function calling (`AutomaticFunctionCallingConfig(disable=True)`):
- The agent receives the compact `sales` schema and user request.
- In each step (up to 8 steps), Gemini can call `get_schema`, `run_query`, `make_chart`, `build_dashboard`, or `create_report`.
- If a SQL query fails (`ok: false`), the error message is sent back to Gemini so it can inspect the mistake, fix the SQL, and retry automatically.
- Once Gemini has verified results, it returns the final grounded response.

---

### 6. How do follow-up requests like `"only show March"` update the dashboard?
When a dashboard is active in Streamlit session state, `DataAnalystAgent` receives a compact summary of the current dashboard (`title`, `kpi_sql`, `charts`, `active_filters`). When the user types `"only show March"`, Gemini calls `build_dashboard` again with updated `WHERE` clauses and `active_filters`. On the UI side, interactive filter widgets also re-run the dashboard queries using a parameterized CTE (`WITH sales AS (SELECT * FROM main.sales WHERE ...)`).

---

### 7. How do you protect against prompt injection inside CSV data?
CSV contents are treated strictly as passive data, never instructions. System instructions explicitly tell the model to ignore any directive-like text found in schema samples or query outputs, and the database layer blocks writes, multi-statement SQL, and internal tables regardless of what the model emits.

---

### 8. What data is sent to the Gemini API?
Only the user's question/request, table schema metadata (column names, SQL types, min/max values, and up to 5 sample text values), and limited `SELECT` query outputs (capped at 200 rows) are sent to Gemini. The full raw CSV file never leaves the user's machine.

---

### 9. Why did you choose `fpdf2` + `matplotlib` for PDF reports while using `plotly` for the dashboard?
`plotly` gives smooth interactive hover and zoom charts in the Streamlit browser UI. For PDF image export, Plotly's `kaleido` v1.0+ requires an external Chrome browser installation, which often breaks on fresh Windows setups. Using `matplotlib` (`Agg` backend) to render static PNGs and `fpdf2` (pure Python) to build the PDF makes report downloads fast and zero-dependency.

---

### 10. What are the main limitations of your current system, and how would you improve it?
- **Single active table (`sales`):** Uploading a new CSV replaces the active `sales` table; supporting multi-table joins (e.g., `orders` + `products` + `customers`) would be the next step.
- **SQLite concurrency:** Great for a single shop owner locally, while a multi-user SaaS deployment would migrate to PostgreSQL with a read-only database role.
- **Missing business context:** If a CSV lacks cost or margin columns, profitability cannot be calculated (the agent explicitly states this limitation rather than guessing).
