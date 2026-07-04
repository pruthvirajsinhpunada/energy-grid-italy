"""Italian Energy Grid — live analytics dashboard (Streamlit).

Run:  streamlit run app.py
Deploy: Streamlit Community Cloud (free) — point it at this repo; the app
reads the pre-exported parquet in data/app/ (small, committed) so the cloud
app needs no DuckDB rebuild.
"""

from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(page_title="Italian Energy Grid", page_icon="⚡", layout="wide")

ROOT = Path(__file__).resolve().parent
APP_DATA = ROOT / "data" / "app"
WAREHOUSE = ROOT / "data" / "processed" / "energy.duckdb"


@st.cache_data(ttl=3600)
def load_hourly() -> pd.DataFrame:
    """Prefer the committed app extract; fall back to the local warehouse."""
    parquet = APP_DATA / "mart_hourly.parquet"
    if parquet.exists():
        df = pd.read_parquet(parquet)
    else:
        import duckdb

        con = duckdb.connect(str(WAREHOUSE), read_only=True)
        df = con.execute("SELECT * FROM mart_hourly ORDER BY ts_utc").df()
        con.close()
    df["ts_local"] = pd.to_datetime(df["ts_local"])
    return df


@st.cache_data(ttl=3600)
def load_optional(name: str) -> pd.DataFrame | None:
    for folder in (APP_DATA, ROOT / "data" / "processed"):
        f = folder / name
        if f.exists():
            return pd.read_parquet(f) if f.suffix == ".parquet" else pd.read_csv(f)
    return None


df = load_hourly()
df["date"] = df["ts_local"].dt.date
df["hour"] = df["ts_local"].dt.hour
df["month"] = df["ts_local"].dt.month
df["year"] = df["ts_local"].dt.year

st.title("⚡ Italian Energy Grid — Forecast & Optimize")
st.caption(
    "Hourly national load and day-ahead prices · SQL warehouse + LightGBM "
    "forecast + battery-dispatch LP · data: ENTSO-E via energy-charts.info"
)

# ---- sidebar filters ----------------------------------------------------
years = sorted(df["year"].unique())
sel_years = st.sidebar.multiselect("Years", years, default=years)
fdf = df[df["year"].isin(sel_years)]

# ---- KPI row ------------------------------------------------------------
profit = load_optional("dispatch_daily_profit.csv")
k1, k2, k3, k4 = st.columns(4)
k1.metric("Mean load", f"{fdf.load_mw.mean() / 1000:.1f} GW")
k2.metric("Peak load", f"{fdf.load_mw.max() / 1000:.1f} GW")
k3.metric("Mean day-ahead price", f"{fdf.price_eur_mwh.mean():.0f} €/MWh")
k4.metric(
    "Battery arbitrage (40 MWh, total)",
    f"€ {profit.profit_eur.sum():,.0f}" if profit is not None else "run optimizer",
)

# ---- load history -------------------------------------------------------
st.subheader("Daily load")
daily = (
    fdf.groupby("date")
    .agg(mean_mw=("load_mw", "mean"), peak_mw=("load_mw", "max"))
    .reset_index()
)
fig = go.Figure()
fig.add_scatter(x=daily["date"], y=daily["peak_mw"], name="peak", line=dict(width=1))
fig.add_scatter(x=daily["date"], y=daily["mean_mw"], name="mean", line=dict(width=1))
fig.update_layout(height=350, yaxis_title="MW", margin=dict(t=10))
st.plotly_chart(fig, use_container_width=True)

# ---- duck curve ---------------------------------------------------------
left, right = st.columns(2)
with left:
    st.subheader("Price by hour × month — the duck curve")
    heat = fdf.pivot_table(index="hour", columns="month", values="price_eur_mwh", aggfunc="mean")
    st.plotly_chart(
        px.imshow(heat, origin="lower", aspect="auto",
                  labels=dict(x="month", y="hour", color="€/MWh")).update_layout(
            height=400, margin=dict(t=10)),
        use_container_width=True,
    )
with right:
    st.subheader("Load shape by hour")
    shape = fdf.groupby(["hour"]).load_mw.mean().reset_index()
    st.plotly_chart(
        px.line(shape, x="hour", y="load_mw", markers=True).update_layout(
            height=400, yaxis_title="MW", margin=dict(t=10)),
        use_container_width=True,
    )

# ---- battery dispatch ---------------------------------------------------
schedule = load_optional("dispatch_schedule.parquet")
if profit is not None and schedule is not None:
    st.subheader("Battery arbitrage (perfect foresight)")
    c1, c2 = st.columns(2)
    with c1:
        st.plotly_chart(
            px.bar(profit, x="day", y="profit_eur").update_layout(
                height=300, yaxis_title="€/day", margin=dict(t=10)),
            use_container_width=True,
        )
    with c2:
        last_day = pd.to_datetime(schedule["ts_utc"]).dt.date.max()
        sd = schedule[pd.to_datetime(schedule["ts_utc"]).dt.date == last_day]
        fig = go.Figure()
        fig.add_bar(x=list(range(len(sd))), y=sd["charge_mwh"], name="charge")
        fig.add_bar(x=list(range(len(sd))), y=-sd["discharge_mwh"], name="discharge")
        fig.add_scatter(x=list(range(len(sd))), y=sd["price_eur_mwh"],
                        name="price €/MWh", yaxis="y2", line=dict(color="black"))
        fig.update_layout(
            height=300, barmode="relative", title=f"dispatch {last_day}",
            yaxis_title="MWh", margin=dict(t=30),
            yaxis2=dict(overlaying="y", side="right"),
        )
        st.plotly_chart(fig, use_container_width=True)

# ---- forecast health ----------------------------------------------------
metrics = load_optional("forecast_metrics.csv")
if metrics is not None:
    st.subheader("Day-ahead forecast accuracy (LightGBM rolling backtest)")
    st.plotly_chart(
        px.line(metrics, x="date", y="mape_pct", markers=True).update_layout(
            height=280, yaxis_title="MAPE %", margin=dict(t=10)),
        use_container_width=True,
    )
