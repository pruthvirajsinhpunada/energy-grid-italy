# ⚡ Italian Energy Grid: Forecast + Optimize

End-to-end analytics system on the Italian electricity grid: a **SQL warehouse**
of hourly national load and day-ahead prices, **statistical baselines in R**,
**machine-learning forecasts in Python**, and (phase 2) a **battery-dispatch
optimizer** (mixed-integer programming) that turns forecasts into money.

> BSc Data Analytics portfolio project — Università della Campania "Luigi Vanvitelli".

## Architecture

```
energy-charts API (dev) ─┐
Terna Open Data (prod)  ─┤→ src/download.py → data/raw/*.parquet
                          │
                          ▼
                 DuckDB warehouse  (sql/schema.sql)
                 raw → staging → marts (+ QA gap checks)
                          │
        ┌─────────────────┼──────────────────────┐
        ▼                 ▼                      ▼
  R: SARIMA/ETS      Python: ML forecast    CSV exports
  baseline (fable)   (boosting, NN)         → Power BI dashboard
        └────────┬────────┘
                 ▼
     Phase 2: battery dispatch MIP (PuLP)
     forecast → optimal charge/discharge → € arbitrage
```

## Stack — and why each piece

| Tool | Job |
|---|---|
| **Python** (pandas, requests) | ingestion, ML models, optimizer |
| **SQL** (DuckDB) | warehouse: staging, feature views with window functions, QA |
| **R** (fable/feasts) | statistical forecasting baseline — the RMSE to beat |
| **Power BI** | executive dashboard (load, price, forecast accuracy, dispatch P&L) |
| **Google Colab** | notebooks run without local setup |

## Data

- **Hourly national load (MW)** and **day-ahead price (EUR/MWh)**, 2023 → today.
- Dev source: [energy-charts.info](https://energy-charts.info) API (Fraunhofer ISE,
  ENTSO-E data; private/internal use — not redistributed in this repo).
- Production source (planned): [Terna Open Data](https://dati.terna.it) — CC BY 4.0.
- Raw data is **not** committed; rebuild with one command (below).

## Reproduce

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python src/download.py --start 2023-01 --end 2026-06   # ~10 min (API rate limits)
python src/build_warehouse.py                          # builds DuckDB + QA report
python src/export_for_bi.py                            # CSVs for R / Power BI
jupyter lab notebooks/01_eda.ipynb
```

## Results

| Model | Horizon | RMSE (MW) | MAPE |
|---|---|---|---|
| Seasonal naive (R) | 14 d | _tbd_ | _tbd_ |
| ETS (R) | 14 d | _tbd_ | _tbd_ |
| ARIMA + Fourier (R) | 14 d | _tbd_ | _tbd_ |
| Gradient boosting (Py) | 14 d | _tbd_ | _tbd_ |

## Roadmap

- [x] Ingestion with resume + rate-limit handling
- [x] DuckDB warehouse: staging → hourly mart → leak-free feature view
- [x] EDA notebook (Colab-ready)
- [x] R statistical baselines
- [ ] Python ML forecast (LightGBM + calendar/lag features, rolling-origin CV)
- [ ] Battery dispatch MIP: maximize arbitrage profit subject to capacity,
      power, efficiency constraints — compare profit under perfect vs
      forecast prices (the *value of a better forecast*, in euros)
- [ ] Power BI dashboard
- [ ] Swap ingestion to Terna Open Data API (CC BY 4.0)
