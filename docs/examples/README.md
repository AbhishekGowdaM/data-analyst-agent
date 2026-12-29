# Example Requests, Dashboards, and PDF Reports

Generated directly from `data/sample_sales.csv` using the read-only SQLite engine, Plotly/Matplotlib chart builders, and `fpdf2` PDF generator.

## Request: "Analyse last 3 months' sales"
- **PDF Report:** [`example1_last_3_months_report.pdf`](./example1_last_3_months_report.pdf)
- **Dashboard Screenshot:** [`example1_last_3_months_dashboard.png`](./example1_last_3_months_dashboard.png)
- **KPIs:** `{'total_orders': 42, 'total_revenue': 587.6, 'total_units': 152, 'avg_order_value': 13.99}`

![Last 3 Months Sales Overview (Jan-Mar 2026)](./example1_last_3_months_dashboard.png)

## Request: "Show a dashboard of top products"
- **PDF Report:** [`example2_top_products_report.pdf`](./example2_top_products_report.pdf)
- **Dashboard Screenshot:** [`example2_top_products_dashboard.png`](./example2_top_products_dashboard.png)
- **KPIs:** `{'unique_products': 15, 'total_orders': 42, 'total_revenue': 587.6, 'total_units': 152}`

![Top Products Performance Dashboard](./example2_top_products_dashboard.png)

## Request: "Only show March sales"
- **PDF Report:** [`example3_march_only_report.pdf`](./example3_march_only_report.pdf)
- **Dashboard Screenshot:** [`example3_march_only_dashboard.png`](./example3_march_only_dashboard.png)
- **KPIs:** `{'march_orders': 19, 'march_revenue': 335.1, 'march_units': 85, 'avg_order_value': 17.64}`

![March 2026 Sales Dashboard (Filtered)](./example3_march_only_dashboard.png)
