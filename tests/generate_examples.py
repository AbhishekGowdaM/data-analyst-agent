"""Generate 3 real example PDF reports and dashboard preview PNGs in docs/examples/."""

from __future__ import annotations

import io
import sys
import tempfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image, ImageDraw, ImageFont

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.cleaner import clean_sales_dataframe, load_csv_bytes
from src.db import save_cleaning_result
from src.report import generate_report_pdf, render_chart_png
from src.tools import execute_tool

SAMPLE_CSV = BASE_DIR / "data" / "sample_sales.csv"
EXAMPLES_DIR = BASE_DIR / "docs" / "examples"


def _render_dashboard_screenshot(dash_spec: dict, output_path: Path) -> None:
    """Compose a clean visual dashboard snapshot PNG (title, KPI cards, and chart panels)."""
    charts = dash_spec.get("charts") or []
    kpis = dash_spec.get("kpis") or {}

    chart_imgs = [Image.open(io.BytesIO(render_chart_png(c))) for c in charts[:2]]
    width = 1280
    header_h = 165
    chart_h = max((img.height for img in chart_imgs), default=360)
    height = header_h + chart_h + 60

    canvas = Image.new("RGB", (width, height), color=(248, 250, 252))
    draw = ImageDraw.Draw(canvas)
    font_lg = ImageFont.load_default()

    # Header bar
    draw.rectangle([0, 0, width, 64], fill=(20, 40, 80))
    draw.text((28, 22), f"Data Analyst Agent - {dash_spec.get('title', 'Dashboard')}", fill=(255, 255, 255), font=font_lg)

    active_filters = dash_spec.get("active_filters") or {}
    if active_filters:
        draw.text((880, 22), f"Filters: {active_filters}", fill=(191, 219, 254), font=font_lg)

    # KPI Cards
    if kpis:
        card_w = (width - 80) // max(1, len(kpis))
        for idx, (k, v) in enumerate(kpis.items()):
            x0 = 28 + idx * (card_w + 10)
            draw.rounded_rectangle([x0, 80, x0 + card_w - 10, 150], radius=10, fill=(255, 255, 255), outline=(203, 213, 225))
            draw.text((x0 + 16, 94), k.replace("_", " ").upper(), fill=(100, 116, 139), font=font_lg)
            val_txt = f"${v:,.2f}" if isinstance(v, float) and any(w in k for w in ("rev", "sales", "avg")) else f"{v:,}" if isinstance(v, (int, float)) else str(v)
            draw.text((x0 + 16, 120), val_txt, fill=(15, 23, 42), font=font_lg)

    # Chart panels side-by-side
    for idx, img in enumerate(chart_imgs):
        resized = img.resize((595, int(img.height * (595 / img.width))))
        x_pos = 28 + idx * 620
        canvas.paste(resized, (x_pos, header_h))

    canvas.save(output_path, format="PNG")


def generate_all() -> None:
    EXAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
        db_path = Path(tmp_dir) / "examples.db"
        raw = load_csv_bytes(SAMPLE_CSV.read_bytes(), SAMPLE_CSV.name)
        save_cleaning_result(clean_sales_dataframe(raw), SAMPLE_CSV.name, db_path=db_path)

        specs = [
            {
                "slug": "example1_last_3_months",
                "request": "Analyse last 3 months' sales",
                "dash_args": {
                    "title": "Last 3 Months Sales Overview (Jan-Mar 2026)",
                    "kpi_sql": "SELECT COUNT(*) AS total_orders, ROUND(SUM(total_sales), 2) AS total_revenue, SUM(qty) AS total_units, ROUND(AVG(total_sales), 2) AS avg_order_value FROM sales",
                    "charts": [
                        {
                            "title": "Monthly Revenue Trend",
                            "chart_type": "line",
                            "sql": "SELECT strftime('%Y-%m', sale_date) AS month, ROUND(SUM(total_sales), 2) AS revenue FROM sales GROUP BY month ORDER BY month",
                            "x_col": "month",
                            "y_col": "revenue",
                        },
                        {
                            "title": "Revenue by Category",
                            "chart_type": "bar",
                            "sql": "SELECT category, ROUND(SUM(total_sales), 2) AS revenue FROM sales GROUP BY category ORDER BY revenue DESC",
                            "x_col": "category",
                            "y_col": "revenue",
                        },
                    ],
                    "filter_columns": ["category", "payment_mode"],
                },
                "summary": "Across the 3-month period (2026-01-03 to 2026-03-31), the shop recorded 42 clean orders totaling $587.60 across 152 units sold.",
                "findings": [
                    "Monthly revenue grew steadily: $105.20 in January, $147.30 in February, and $335.10 in March.",
                    "Beverages led all categories with $194.50 in total revenue, followed by Household ($114.50) and Bakery ($103.50).",
                    "Average order value across all 42 transactions was $13.99.",
                ],
                "actions": [
                    "Prepare extra Beverage and Bakery stock ahead of peak monthly demand.",
                    "Run bundle promotions for Dairy ($85.70) and Snacks ($89.40) to raise basket size.",
                ],
            },
            {
                "slug": "example2_top_products",
                "request": "Show a dashboard of top products",
                "dash_args": {
                    "title": "Top Products Performance Dashboard",
                    "kpi_sql": "SELECT COUNT(DISTINCT product_name) AS unique_products, COUNT(*) AS total_orders, ROUND(SUM(total_sales), 2) AS total_revenue, SUM(qty) AS total_units FROM sales",
                    "charts": [
                        {
                            "title": "Top 5 Products by Revenue",
                            "chart_type": "bar",
                            "sql": "SELECT product_name, ROUND(SUM(total_sales), 2) AS revenue FROM sales GROUP BY product_name ORDER BY revenue DESC LIMIT 5",
                            "x_col": "product_name",
                            "y_col": "revenue",
                        },
                        {
                            "title": "Top 5 Products by Units Sold",
                            "chart_type": "bar",
                            "sql": "SELECT product_name, SUM(qty) AS units FROM sales GROUP BY product_name ORDER BY units DESC LIMIT 5",
                            "x_col": "product_name",
                            "y_col": "units",
                        },
                    ],
                    "filter_columns": ["category", "payment_mode"],
                },
                "summary": "Out of 15 distinct products sold, Arabica Coffee 250g generated the highest revenue ($119.00), while Chocolate Cookies led in unit volume (22 units).",
                "findings": [
                    "Arabica Coffee 250g generated $119.00 across 14 units, more than double the runner-up Sourdough Bread ($58.50).",
                    "Chocolate Cookies sold the most units (22), followed by Whole Milk 1L (17) and Arabica Coffee 250g (14).",
                ],
                "actions": [
                    "Avoid stockouts on Arabica Coffee 250g and Chocolate Cookies.",
                    "Pair fast-moving Chocolate Cookies with high-value coffee packs at checkout.",
                ],
            },
            {
                "slug": "example3_march_only",
                "request": "Only show March sales",
                "dash_args": {
                    "title": "March 2026 Sales Dashboard (Filtered)",
                    "kpi_sql": "SELECT COUNT(*) AS march_orders, ROUND(SUM(total_sales), 2) AS march_revenue, SUM(qty) AS march_units, ROUND(AVG(total_sales), 2) AS avg_order_value FROM sales WHERE sale_date LIKE '2026-03%'",
                    "charts": [
                        {
                            "title": "March Revenue by Category",
                            "chart_type": "bar",
                            "sql": "SELECT category, ROUND(SUM(total_sales), 2) AS revenue FROM sales WHERE sale_date LIKE '2026-03%' GROUP BY category ORDER BY revenue DESC",
                            "x_col": "category",
                            "y_col": "revenue",
                        },
                        {
                            "title": "March Revenue by Payment Mode",
                            "chart_type": "pie",
                            "sql": "SELECT payment_mode, ROUND(SUM(total_sales), 2) AS revenue FROM sales WHERE sale_date LIKE '2026-03%' GROUP BY payment_mode ORDER BY revenue DESC",
                            "x_col": "payment_mode",
                            "y_col": "revenue",
                        },
                    ],
                    "filter_columns": ["category", "payment_mode"],
                    "active_filters": {"month": "2026-03"},
                },
                "summary": "March 2026 was the strongest month with 19 orders totaling $335.10 across 84 units sold (average order value $17.64).",
                "findings": [
                    "March alone accounted for $335.10 out of $587.60 total Q1 revenue.",
                    "Average order value in March rose to $17.64 compared to the overall 3-month average of $13.99.",
                ],
                "actions": [
                    "Review what promotions or customer traffic drove the March surge and repeat in April.",
                    "Keep digital payment options (UPI and Card) prominent at checkout.",
                ],
            },
        ]

        readme_lines = [
            "# Example Requests, Dashboards, and PDF Reports",
            "",
            "Generated directly from `data/sample_sales.csv` using the read-only SQLite engine, Plotly/Matplotlib chart builders, and `fpdf2` PDF generator.",
            "",
        ]

        for item in specs:
            dash_res = execute_tool("build_dashboard", item["dash_args"], db_path=db_path)
            assert dash_res["ok"], dash_res
            dash_spec = dash_res["dashboard_spec"]

            png_path = EXAMPLES_DIR / f"{item['slug']}_dashboard.png"
            _render_dashboard_screenshot(dash_spec, png_path)

            rep_res = execute_tool(
                "create_report",
                {
                    "title": item["dash_args"]["title"],
                    "summary": item["summary"],
                    "key_findings": item["findings"],
                    "suggested_actions": item["actions"],
                    "limitations": [
                        "4 invalid rows from the raw CSV were excluded during cleaning.",
                        "No product cost column exists, so profit margins cannot be calculated.",
                    ],
                    "kpi_sql": item["dash_args"]["kpi_sql"],
                    "charts": item["dash_args"]["charts"],
                },
                db_path=db_path,
            )
            assert rep_res["ok"], rep_res
            pdf_path = EXAMPLES_DIR / f"{item['slug']}_report.pdf"
            pdf_path.write_bytes(rep_res["report_spec"]["pdf_bytes"])

            readme_lines.extend(
                [
                    f"## Request: \"{item['request']}\"",
                    f"- **PDF Report:** [`{pdf_path.name}`](./{pdf_path.name})",
                    f"- **Dashboard Screenshot:** [`{png_path.name}`](./{png_path.name})",
                    f"- **KPIs:** `{dash_spec['kpis']}`",
                    "",
                    f"![{item['dash_args']['title']}](./{png_path.name})",
                    "",
                ]
            )

        (EXAMPLES_DIR / "README.md").write_text("\n".join(readme_lines), encoding="utf-8")
        print(f"Generated 3 example PDFs and dashboard screenshots in {EXAMPLES_DIR}")


if __name__ == "__main__":
    generate_all()
