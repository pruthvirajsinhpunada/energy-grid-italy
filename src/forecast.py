"""Day-ahead load forecasting with LightGBM.

Task: at 12:00 each day, predict hourly load for the next day (the real
day-ahead market timeline). Features come from the leak-free SQL view
`mart_features` (only lags >= 24h are usable for a day-ahead horizon).

Evaluation: rolling-origin backtest over the last N days -- retrain window
slides forward one day at a time, mimicking production. Metrics land in
data/processed/forecast_metrics.csv; per-hour predictions in
data/processed/forecast_predictions.parquet (feeds Power BI + optimizer).

Usage:
    python src/forecast.py --backtest-days 60
"""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "processed" / "energy.duckdb"
OUT_DIR = ROOT / "data" / "processed"

# Only features known at forecast time (day-ahead => no 1h lag)
FEATURES = [
    "hour_of_day",
    "day_of_week",
    "month",
    "is_weekend",
    "load_lag_24h",
    "load_lag_168h",
    "price_lag_24h",
    "load_roll_mean_24h",
    "load_roll_std_168h",
]
TARGET = "load_mw"

LGB_PARAMS = {
    "objective": "regression",
    "metric": "rmse",
    "num_leaves": 63,
    "learning_rate": 0.05,
    "feature_fraction": 0.9,
    "verbosity": -1,
    "seed": 42,
}


def load_features() -> pd.DataFrame:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    df = con.execute("SELECT * FROM mart_features ORDER BY ts_utc").df()
    con.close()
    df = df.dropna(subset=FEATURES + [TARGET]).reset_index(drop=True)
    df["date_local"] = pd.to_datetime(df["ts_local"]).dt.date
    return df


def rolling_backtest(df: pd.DataFrame, backtest_days: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One model per test day, trained on all data strictly before it."""
    days = sorted(df["date_local"].unique())
    test_days = days[-backtest_days:]
    preds, rows = [], []

    for i, day in enumerate(test_days):
        train = df[df["date_local"] < day]
        test = df[df["date_local"] == day]
        if len(train) < 24 * 90 or test.empty:  # need >= ~3 months history
            continue

        model = lgb.train(
            LGB_PARAMS,
            lgb.Dataset(train[FEATURES], label=train[TARGET]),
            num_boost_round=400,
        )
        yhat = model.predict(test[FEATURES])
        preds.append(
            pd.DataFrame(
                {
                    "ts_utc": test["ts_utc"].values,
                    "actual_mw": test[TARGET].values,
                    "pred_mw": yhat,
                }
            )
        )
        rmse = float(np.sqrt(np.mean((test[TARGET].values - yhat) ** 2)))
        mape = float(np.mean(np.abs((test[TARGET].values - yhat) / test[TARGET].values))) * 100
        rows.append({"date": day, "rmse_mw": rmse, "mape_pct": mape})
        if (i + 1) % 10 == 0:
            print(f"  {i + 1}/{len(test_days)} days backtested", flush=True)

    return pd.concat(preds, ignore_index=True), pd.DataFrame(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backtest-days", type=int, default=60)
    args = parser.parse_args()

    df = load_features()
    print(f"features: {len(df)} rows, {df.ts_utc.min()} -> {df.ts_utc.max()}")

    pred_df, metrics = rolling_backtest(df, args.backtest_days)

    pred_df.to_parquet(OUT_DIR / "forecast_predictions.parquet", index=False)
    metrics.to_csv(OUT_DIR / "forecast_metrics.csv", index=False)

    print("\n== LightGBM day-ahead backtest ==")
    print(f"days evaluated : {len(metrics)}")
    print(f"mean RMSE (MW) : {metrics.rmse_mw.mean():.0f}")
    print(f"mean MAPE (%)  : {metrics.mape_pct.mean():.2f}")
    print("Compare with r/baseline_accuracy.csv (SNAIVE/ETS/ARIMA).")


if __name__ == "__main__":
    main()
