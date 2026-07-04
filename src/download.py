"""Download Italian electricity load and day-ahead price data.

Primary source (no auth): energy-charts.info API (Fraunhofer ISE, serving
ENTSO-E / market data). Used for development and modelling.

Planned production source: Terna Open Data API (dati.terna.it, CC BY 4.0,
free registration) -- see TernaSource stub below. Swap sources without
touching the rest of the pipeline.

Usage:
    python src/download.py --start 2023-01 --end 2026-06
    python src/download.py --start 2026-05 --end 2026-05   # single month
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import pandas as pd
import requests

RAW_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"
API_BASE = "https://api.energy-charts.info"
BIDDING_ZONE = "IT-Centre-North"  # dev proxy; national PUN comes with GME/Terna later
REQUEST_PAUSE_S = 6.0  # be polite to the free API (429s below ~1 req/5s)


class EnergyChartsSource:
    """Free, no-auth API. 15-minute resolution."""

    def __init__(self, session: requests.Session | None = None):
        self.session = session or requests.Session()

    def _get(self, endpoint: str, params: dict) -> dict:
        for attempt in range(6):
            try:
                resp = self.session.get(
                    f"{API_BASE}/{endpoint}", params=params, timeout=60
                )
                if resp.status_code == 429:
                    wait = 60 * (attempt + 1)
                    print(f"  429 rate-limited, sleeping {wait}s", flush=True)
                    time.sleep(wait)
                    continue
                if resp.status_code == 404:
                    # Source has no data for this slice (e.g. Italian price
                    # zones missing on energy-charts for parts of 2025).
                    return {}
                resp.raise_for_status()
                return resp.json()
            except (requests.RequestException, ValueError) as exc:
                if attempt == 5:
                    raise
                wait = 2 ** (attempt + 1)
                print(f"  retry {endpoint} in {wait}s ({exc})")
                time.sleep(wait)
        raise RuntimeError(f"{endpoint}: still rate-limited after 6 attempts")

    def load(self, start: str, end: str) -> pd.DataFrame:
        """Hourly-resolution total load (MW) for Italy, columns: ts_utc, load_mw."""
        payload = self._get(
            "public_power", {"country": "it", "start": start, "end": end}
        )
        if not payload:
            return pd.DataFrame(columns=["ts_utc", "load_mw"])
        series = {p["name"]: p["data"] for p in payload["production_types"]}
        if "Load" not in series:
            raise KeyError(f"'Load' missing; got {list(series)}")
        df = pd.DataFrame(
            {
                "ts_utc": pd.to_datetime(payload["unix_seconds"], unit="s", utc=True),
                "load_mw": series["Load"],
            }
        )
        return df.dropna(subset=["load_mw"])

    def price(self, start: str, end: str) -> pd.DataFrame:
        """Day-ahead price (EUR/MWh), columns: ts_utc, price_eur_mwh."""
        payload = self._get(
            "price", {"bzn": BIDDING_ZONE, "start": start, "end": end}
        )
        if not payload:
            return pd.DataFrame(columns=["ts_utc", "price_eur_mwh"])
        df = pd.DataFrame(
            {
                "ts_utc": pd.to_datetime(payload["unix_seconds"], unit="s", utc=True),
                "price_eur_mwh": payload["price"],
            }
        )
        return df.dropna(subset=["price_eur_mwh"])


class TernaSource:
    """Terna Open Data API (dati.terna.it). Requires free client credentials.

    TODO: implement once credentials are registered. Endpoints of interest:
      - /load/v2.0/total-load       (actual + forecast national load)
      - /generation/v2.0/...        (generation mix)
    Data licence: CC BY 4.0 -- safe for a public portfolio.
    """

    def __init__(self, client_id: str, client_secret: str):
        raise NotImplementedError("Register at dati.terna.it, then implement.")


def month_range(start: str, end: str) -> list[tuple[str, str]]:
    """Inclusive list of (first_day, last_day) ISO dates for each month."""
    months = pd.period_range(start=start, end=end, freq="M")
    return [
        (str(m.start_time.date()), str(m.end_time.date()))
        for m in months
    ]


def download(start: str, end: str) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    source = EnergyChartsSource()

    for kind, fetch in (("load", source.load), ("price", source.price)):
        for first, last in month_range(start, end):
            out = RAW_DIR / f"{kind}_{first[:7]}.parquet"
            if out.exists():
                print(f"skip {out.name} (exists)", flush=True)
                continue
            df = fetch(first, last)
            if df.empty:
                print(f"no data for {kind} {first[:7]} (source gap), skipping",
                      flush=True)
                time.sleep(REQUEST_PAUSE_S)
                continue
            df.to_parquet(out, index=False)
            print(f"wrote {out.name}: {len(df)} rows", flush=True)
            time.sleep(REQUEST_PAUSE_S)

        # Combine from EVERYTHING on disk, not just this run's window,
        # so partial re-runs never shrink the full file.
        monthly = sorted(RAW_DIR.glob(f"{kind}_2*.parquet"))
        full = (
            pd.concat([pd.read_parquet(f) for f in monthly])
            .drop_duplicates("ts_utc")
            .sort_values("ts_utc")
        )
        combined = RAW_DIR / f"{kind}_full.parquet"
        full.to_parquet(combined, index=False)
        print(
            f"== {kind}: {len(full)} rows from {len(monthly)} files, "
            f"{full.ts_utc.min()} -> {full.ts_utc.max()} -> {combined.name}",
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True, help="YYYY-MM (first month)")
    parser.add_argument("--end", required=True, help="YYYY-MM (last month)")
    args = parser.parse_args()
    download(args.start, args.end)
