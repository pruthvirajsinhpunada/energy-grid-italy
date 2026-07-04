"""Battery arbitrage optimizer -- linear program over day-ahead prices.

A grid-scale battery buys energy when the day-ahead price is low and sells
when it is high, subject to physics: energy capacity, charge/discharge power
limits, round-trip efficiency, and end-of-day state of charge.

The headline experiment: run the optimizer with
  (a) PERFECT price foresight  -> theoretical max profit
  (b) day-ahead FORECAST prices (decide on forecast, settle on actual)
The gap (a) - (b) is the monetary value of forecast accuracy -- the number
that ties the whole project together.

Usage:
    python src/optimize_battery.py                 # perfect foresight, full history
    python src/optimize_battery.py --days 90       # last 90 days only
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pandas as pd
import pulp

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "processed" / "energy.duckdb"
OUT_DIR = ROOT / "data" / "processed"


@dataclass(frozen=True)
class Battery:
    """A typical grid-scale BESS unit."""

    capacity_mwh: float = 40.0
    power_mw: float = 10.0
    efficiency: float = 0.90  # round-trip
    soc_start: float = 0.5    # fraction of capacity at day start/end


def optimize_day(prices: list[float], bat: Battery) -> dict:
    """LP for one day: maximize revenue = sum(p_t * (discharge - charge)).

    Decision vars per hour t:
      charge_t    [0, power_mw]   energy bought
      discharge_t [0, power_mw]   energy sold
      soc_t       [0, capacity]   state of charge after hour t
    Efficiency split symmetrically: sqrt(eta) on each leg.
    """
    T = len(prices)
    eta = bat.efficiency ** 0.5
    prob = pulp.LpProblem("battery_arbitrage", pulp.LpMaximize)

    charge = pulp.LpVariable.dicts("charge", range(T), 0, bat.power_mw)
    discharge = pulp.LpVariable.dicts("discharge", range(T), 0, bat.power_mw)
    soc = pulp.LpVariable.dicts("soc", range(T), 0, bat.capacity_mwh)

    prob += pulp.lpSum(
        prices[t] * (discharge[t] - charge[t]) for t in range(T)
    )

    soc0 = bat.soc_start * bat.capacity_mwh
    for t in range(T):
        prev = soc0 if t == 0 else soc[t - 1]
        prob += soc[t] == prev + eta * charge[t] - discharge[t] / eta
    prob += soc[T - 1] == soc0  # leave the battery as found

    prob.solve(pulp.PULP_CBC_CMD(msg=False))

    return {
        "status": pulp.LpStatus[prob.status],
        "profit_eur": pulp.value(prob.objective),
        "charge_mwh": [charge[t].value() for t in range(T)],
        "discharge_mwh": [discharge[t].value() for t in range(T)],
        "soc_mwh": [soc[t].value() for t in range(T)],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=None, help="limit to last N days")
    args = parser.parse_args()

    con = duckdb.connect(str(DB_PATH), read_only=True)
    df = con.execute(
        """
        SELECT date_trunc('day', ts_local) AS day, ts_utc, price_eur_mwh
        FROM mart_hourly
        WHERE price_eur_mwh IS NOT NULL
        ORDER BY ts_utc
        """
    ).df()
    con.close()

    days = sorted(df["day"].unique())
    if args.days:
        days = days[-args.days:]

    bat = Battery()
    daily, schedules = [], []
    for day in days:
        day_df = df[df["day"] == day]
        if len(day_df) != 24:
            continue  # skip DST-shortened / incomplete days
        res = optimize_day(day_df["price_eur_mwh"].tolist(), bat)
        if res["status"] != "Optimal":
            print(f"  {day}: {res['status']} -- skipped")
            continue
        daily.append({"day": day, "profit_eur": res["profit_eur"]})
        schedules.append(
            pd.DataFrame(
                {
                    "ts_utc": day_df["ts_utc"].values,
                    "price_eur_mwh": day_df["price_eur_mwh"].values,
                    "charge_mwh": res["charge_mwh"],
                    "discharge_mwh": res["discharge_mwh"],
                    "soc_mwh": res["soc_mwh"],
                }
            )
        )

    daily_df = pd.DataFrame(daily)
    pd.concat(schedules, ignore_index=True).to_parquet(
        OUT_DIR / "dispatch_schedule.parquet", index=False
    )
    daily_df.to_csv(OUT_DIR / "dispatch_daily_profit.csv", index=False)

    print("\n== Battery arbitrage, perfect foresight ==")
    print(f"battery        : {bat.capacity_mwh} MWh / {bat.power_mw} MW, "
          f"eta {bat.efficiency:.0%}")
    print(f"days optimized : {len(daily_df)}")
    print(f"total profit   : EUR {daily_df.profit_eur.sum():,.0f}")
    print(f"mean daily     : EUR {daily_df.profit_eur.mean():,.0f}")
    print(f"best day       : EUR {daily_df.profit_eur.max():,.0f} "
          f"({daily_df.loc[daily_df.profit_eur.idxmax(), 'day'].date()})")


if __name__ == "__main__":
    main()
