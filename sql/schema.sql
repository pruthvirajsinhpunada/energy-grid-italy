-- Energy Grid Italy: DuckDB warehouse schema
-- Layers: raw (parquet passthrough) -> staging (typed, deduped) -> marts (features)

-- ---------------------------------------------------------------
-- STAGING: typed, deduplicated, UTC + local time
-- ---------------------------------------------------------------
CREATE OR REPLACE TABLE stg_load AS
SELECT DISTINCT
    ts_utc,
    ts_utc AT TIME ZONE 'Europe/Rome'      AS ts_local,
    load_mw
FROM read_parquet('data/raw/load_full.parquet')
WHERE load_mw IS NOT NULL AND load_mw > 0
ORDER BY ts_utc;

CREATE OR REPLACE TABLE stg_price AS
SELECT DISTINCT
    ts_utc,
    ts_utc AT TIME ZONE 'Europe/Rome'      AS ts_local,
    price_eur_mwh
FROM read_parquet('data/raw/price_full.parquet')
WHERE price_eur_mwh IS NOT NULL
ORDER BY ts_utc;

-- ---------------------------------------------------------------
-- MART: hourly grain (load is 15-min; hourly = modelling grain,
-- matches day-ahead market granularity)
-- ---------------------------------------------------------------
CREATE OR REPLACE TABLE mart_hourly AS
WITH load_hourly AS (
    SELECT
        date_trunc('hour', ts_utc)   AS ts_utc,
        avg(load_mw)                 AS load_mw,
        count(*)                     AS n_quarters   -- QA: expect 4
    FROM stg_load
    GROUP BY 1
),
price_hourly AS (
    SELECT
        date_trunc('hour', ts_utc)   AS ts_utc,
        avg(price_eur_mwh)           AS price_eur_mwh
    FROM stg_price
    GROUP BY 1
)
SELECT
    l.ts_utc,
    l.ts_utc AT TIME ZONE 'Europe/Rome'              AS ts_local,
    l.load_mw,
    p.price_eur_mwh,
    l.n_quarters
FROM load_hourly l
LEFT JOIN price_hourly p USING (ts_utc)
ORDER BY l.ts_utc;

-- ---------------------------------------------------------------
-- MART: ML feature view — calendar + lags + rolling stats
-- (window functions; no leakage: only past values)
-- ---------------------------------------------------------------
CREATE OR REPLACE VIEW mart_features AS
SELECT
    ts_utc,
    ts_local,
    load_mw,
    price_eur_mwh,
    -- calendar
    extract(hour  FROM ts_local)                     AS hour_of_day,
    extract(dow   FROM ts_local)                     AS day_of_week,
    extract(month FROM ts_local)                     AS month,
    CASE WHEN extract(dow FROM ts_local) IN (0, 6)
         THEN 1 ELSE 0 END                           AS is_weekend,
    -- lags (hours)
    lag(load_mw,   1) OVER w                         AS load_lag_1h,
    lag(load_mw,  24) OVER w                         AS load_lag_24h,
    lag(load_mw, 168) OVER w                         AS load_lag_168h,
    lag(price_eur_mwh, 24) OVER w                    AS price_lag_24h,
    -- rolling stats over trailing windows (exclude current row)
    avg(load_mw) OVER (
        ORDER BY ts_utc ROWS BETWEEN 24 PRECEDING AND 1 PRECEDING
    )                                                AS load_roll_mean_24h,
    stddev_samp(load_mw) OVER (
        ORDER BY ts_utc ROWS BETWEEN 168 PRECEDING AND 1 PRECEDING
    )                                                AS load_roll_std_168h
FROM mart_hourly
WINDOW w AS (ORDER BY ts_utc)
ORDER BY ts_utc;

-- ---------------------------------------------------------------
-- QA VIEW: gap detection
-- ---------------------------------------------------------------
CREATE OR REPLACE VIEW qa_gaps AS
SELECT
    ts_utc,
    lead(ts_utc) OVER (ORDER BY ts_utc)                       AS next_ts,
    date_diff('minute', ts_utc,
              lead(ts_utc) OVER (ORDER BY ts_utc))            AS gap_minutes
FROM mart_hourly
QUALIFY gap_minutes > 60;
