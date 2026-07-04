# Italian load forecasting — statistical baseline (SARIMA / ETS / STL)
#
# Role in the project: this is the benchmark every ML model (Python side)
# must beat. Classic time-series stats is where R shines.
#
# Requires: install.packages(c("fable", "feasts", "tsibble", "dplyr",
#                              "readr", "lubridate", "ggplot2"))

library(dplyr)
library(readr)
library(lubridate)
library(tsibble)
library(fable)
library(feasts)
library(ggplot2)

# Exported by src/export_for_bi.py (also feeds Power BI)
hourly <- read_csv("../powerbi/mart_hourly.csv") |>
  mutate(ts_utc = as_datetime(ts_utc)) |>
  as_tsibble(index = ts_utc) |>
  fill_gaps() |>
  # a handful of NA hours (DST transitions) -- linear interpolation,
  # STL/ARIMA require a complete series
  mutate(load_mw = approx(x = which(!is.na(load_mw)),
                          y = load_mw[!is.na(load_mw)],
                          xout = seq_along(load_mw))$y)

# ---- Train / test split: last 14 days held out -------------------------
cutoff <- max(hourly$ts_utc) - days(14)
train <- hourly |> filter(ts_utc <= cutoff)
test  <- hourly |> filter(ts_utc >  cutoff)

# ---- Decomposition: see what we're dealing with ------------------------
train |>
  model(STL(load_mw ~ season(period = 24) + season(period = 24 * 7))) |>
  components() |>
  autoplot()
ggsave("stl_decomposition.png", width = 12, height = 8)

# ---- Models -------------------------------------------------------------
# Note: full SARIMA on hourly data with weekly seasonality is expensive;
# fable's ARIMA handles it via Fourier terms.
fits <- train |>
  model(
    naive_seasonal = SNAIVE(load_mw ~ lag("week")),
    ets            = ETS(load_mw),
    arima_fourier  = ARIMA(load_mw ~ PDQ(0, 0, 0) + pdq(d = 0) +
                           fourier(period = 24, K = 6) +
                           fourier(period = 24 * 7, K = 3))
  )

fc <- fits |> forecast(h = nrow(test))

# ---- Accuracy vs held-out 14 days ---------------------------------------
acc <- fc |> accuracy(test) |> arrange(RMSE)
print(acc)
write_csv(acc, "baseline_accuracy.csv")

fc |>
  autoplot(bind_rows(tail(train, 24 * 21), test), level = 80) +
  labs(title = "14-day holdout: statistical baselines",
       y = "Load (MW)")
ggsave("baseline_forecast.png", width = 12, height = 6)

# The RMSE of the best model here is the number to beat from Python
# (gradient boosting / NN). Log it in README results table.
