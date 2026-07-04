"""Build the DuckDB warehouse from raw parquet files.

Usage:
    python src/build_warehouse.py
"""

from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "processed" / "energy.duckdb"
SCHEMA = ROOT / "sql" / "schema.sql"


def main() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH))
    con.execute(f"SET file_search_path = '{ROOT}'")
    con.execute(SCHEMA.read_text())

    print("Tables/views:")
    for (name,) in con.execute(
        "SELECT table_name FROM information_schema.tables ORDER BY 1"
    ).fetchall():
        print(f"  {name}")

    rows, lo, hi = con.execute(
        "SELECT count(*), min(ts_utc), max(ts_utc) FROM mart_hourly"
    ).fetchone()
    print(f"mart_hourly: {rows} rows, {lo} -> {hi}")

    # Source resolution: hourly (n_quarters=1) up to 2025, 15-min (=4) from 2026.
    # n_quarters=2 and the known 120-min gaps occur only at autumn DST switches.
    bad_hours = con.execute(
        "SELECT count(*) FROM mart_hourly WHERE n_quarters NOT IN (1, 2, 4)"
    ).fetchone()[0]
    gaps = con.execute(
        "SELECT count(*) FROM qa_gaps WHERE gap_minutes > 120"
    ).fetchone()[0]
    print(f"QA: unexpected quarter-counts: {bad_hours}, gaps >120min: {gaps}")

    con.close()


if __name__ == "__main__":
    main()
