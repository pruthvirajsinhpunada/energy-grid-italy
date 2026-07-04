# Power BI dashboard

Power BI Desktop is Windows-only. On macOS, build the report in **Power BI
Service** (app.powerbi.com, works in the browser with a free account):

## Data refresh flow

1. `python src/export_for_bi.py` → writes `mart_hourly.csv`, `mart_daily.csv`
   (plus `forecast_metrics.csv` / `dispatch_daily_profit.csv` from
   `data/processed/` once models have run).
2. Upload the CSVs to OneDrive (same Microsoft account) — Power BI Service
   can auto-refresh from OneDrive hourly.
3. In Power BI Service: Workspace → Upload → OneDrive → build report.

## Dashboard spec (one page, four blocks)

| Block | Visual | Fields |
|---|---|---|
| KPI row | 4 cards | mean load, peak load, mean price, total battery profit |
| Load | line chart | `mart_daily`: load_mean_mw + load_peak_mw over date_local |
| Price heat | matrix (hour × month) | `mart_hourly`: avg price_eur_mwh — shows the solar duck curve |
| Battery | column chart | `dispatch_daily_profit`: profit_eur by day; card = cumulative € |
| Forecast QA | line | `forecast_metrics`: daily MAPE % — model health over time |

Slicers: year, month, weekday/weekend.

## Alternative if Power BI stays inconvenient on Mac

Same spec ships as a Streamlit page (`streamlit run app.py`) — keep Power BI
for the CV screenshot, Streamlit for the live portfolio link.
