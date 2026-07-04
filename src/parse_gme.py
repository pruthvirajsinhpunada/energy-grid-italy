"""Parse GME MGP Prezzi daily XMLs into the raw price parquet layout.

Backfills the 2025-01 -> 2025-09 gap that energy-charts lacks for Italian
bidding zones. Zone column CNOR = Centre-North, consistent with the
IT-Centre-North series used elsewhere.

Input:  data/external/gme/YYYYMMDDMGPPrezzi.xml  (from the GME MGP Download
        page, "Prezzi" dataset)
Output: data/raw/price_YYYY-MM.parquet  (same schema as download.py), then
        rebuilds price_full.parquet from all monthly files on disk.

Usage:
    python src/parse_gme.py
"""

from pathlib import Path
from xml.etree import ElementTree

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
GME_DIR = ROOT / "data" / "external" / "gme"
RAW_DIR = ROOT / "data" / "raw"
ZONE = "CNOR"  # Centre-North; falls back to PUN when zone value is absent


def parse_file(xml_path: Path) -> pd.DataFrame:
    rows = []
    for prezzi in ElementTree.parse(xml_path).getroot().iter("Prezzi"):
        get = lambda tag: prezzi.findtext(tag)
        value = get(ZONE) or get("PUN")
        if value is None:
            continue
        rows.append(
            {
                "date": get("Data"),
                "ora": int(get("Ora")),
                "price_eur_mwh": float(value.replace(",", ".")),
            }
        )
    df = pd.DataFrame(rows)
    # Ora is 1..24 (23/25 on DST days) counting hours of the local day.
    # Midnight local -> UTC, then consecutive UTC hours: correct across DST.
    midnight_utc = (
        pd.Timestamp(df["date"].iloc[0])
        .tz_localize("Europe/Rome")
        .tz_convert("UTC")
    )
    df["ts_utc"] = midnight_utc + pd.to_timedelta(df["ora"] - 1, unit="h")
    return df[["ts_utc", "price_eur_mwh"]]


def main() -> None:
    files = sorted(GME_DIR.glob("*MGPPrezzi.xml"))
    if not files:
        raise SystemExit(f"no GME XMLs in {GME_DIR}")

    frames = [parse_file(f) for f in files]
    full = pd.concat(frames).sort_values("ts_utc")
    print(f"parsed {len(files)} files -> {len(full)} hourly prices, "
          f"{full.ts_utc.min()} -> {full.ts_utc.max()}")

    for month, chunk in full.groupby(full["ts_utc"].dt.strftime("%Y-%m")):
        out = RAW_DIR / f"price_{month}.parquet"
        if out.exists():  # keep energy-charts months authoritative
            existing = pd.read_parquet(out)
            chunk = (
                pd.concat([existing, chunk])
                .drop_duplicates("ts_utc", keep="first")
                .sort_values("ts_utc")
            )
        chunk.to_parquet(out, index=False)
        print(f"wrote {out.name}: {len(chunk)} rows")

    monthly = sorted(RAW_DIR.glob("price_2*.parquet"))
    combined = (
        pd.concat([pd.read_parquet(f) for f in monthly])
        .drop_duplicates("ts_utc")
        .sort_values("ts_utc")
    )
    combined.to_parquet(RAW_DIR / "price_full.parquet", index=False)
    print(f"== price_full: {len(combined)} rows from {len(monthly)} files, "
          f"{combined.ts_utc.min()} -> {combined.ts_utc.max()}")


if __name__ == "__main__":
    main()
