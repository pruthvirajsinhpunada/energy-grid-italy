"""Export warehouse marts to CSV for Power BI and R.

Power BI Desktop is Windows-only; on this Mac the flow is:
  1. run this export
  2. upload CSVs to OneDrive (or push to GitHub)
  3. build the report in Power BI Service (browser) or on a Windows VM

Usage:
    python src/export_for_bi.py
"""

from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "processed" / "energy.duckdb"
OUT = ROOT / "powerbi"

EXPORTS = {
    "mart_hourly": "SELECT * FROM mart_hourly ORDER BY ts_utc",
    "mart_daily": """
        SELECT
            date_trunc('day', ts_local)          AS date_local,
            avg(load_mw)                          AS load_mean_mw,
            max(load_mw)                          AS load_peak_mw,
            min(load_mw)                          AS load_min_mw,
            avg(price_eur_mwh)                    AS price_mean,
            max(price_eur_mwh) - min(price_eur_mwh) AS price_daily_spread
        FROM mart_hourly
        GROUP BY 1 ORDER BY 1
    """,
}


def main() -> None:
    OUT.mkdir(exist_ok=True)
    con = duckdb.connect(str(DB_PATH), read_only=True)
    for name, query in EXPORTS.items():
        out_file = OUT / f"{name}.csv"
        con.execute(
            f"COPY ({query}) TO '{out_file}' (HEADER, DELIMITER ',')"
        )
        n = con.execute(f"SELECT count(*) FROM ({query})").fetchone()[0]
        print(f"wrote {out_file.name}: {n} rows")

    # Small committed extract so the deployed Streamlit app needs no warehouse
    app_dir = ROOT / "data" / "app"
    app_dir.mkdir(parents=True, exist_ok=True)
    app_parquet = app_dir / "mart_hourly.parquet"
    con.execute(
        f"COPY (SELECT * FROM mart_hourly ORDER BY ts_utc) "
        f"TO '{app_parquet}' (FORMAT PARQUET, COMPRESSION ZSTD)"
    )
    print(f"wrote {app_parquet.relative_to(ROOT)} for Streamlit deploy")
    con.close()


if __name__ == "__main__":
    main()
