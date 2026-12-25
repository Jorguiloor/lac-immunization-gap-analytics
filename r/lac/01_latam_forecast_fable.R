# Modelo Predictivo a Largo Plazo (2026–2030) para América Latina en R (fable)
# Realiza backtesting (entrenamiento <= 2022, prueba 2023–2025) comparando ETS(A,Ad,N)
# con tendencia amortiguada y ARIMA automático, selecciona el mejor modelo por RMSE
# y genera pronósticos 2026–2030 acotados a [0, 100]% con intervalos al 80% y 95%.

suppressPackageStartupMessages({
  library(readr)
  library(dplyr)
  library(tidyr)
  library(tsibble)
  library(fable)
  library(fabletools)
  library(distributional)
})

input_csv <- "data/processed/lac/latam_wuenic_long.csv"
if (!file.exists(input_csv)) {
  stop("Ejecuta primero python/lac/filter_latam.py")
}

df <- read_csv(input_csv, show_col_types = FALSE) %>%
  select(entity, code, subregion_lac, year, antigen, antigen_name, ia2030_target, coverage)

# Exigir al menos 8 observaciones para modelado estable y completar huecos internos
series_valid <- df %>%
  group_by(entity, code, subregion_lac, antigen, antigen_name, ia2030_target) %>%
  filter(n() >= 8) %>%
  ungroup()

ts_data <- series_valid %>%
  as_tsibble(key = c(entity, code, subregion_lac, antigen, antigen_name, ia2030_target), index = year) %>%
  fill_gaps()

# 1. Backtesting walk-forward: train <= 2022, test 2023–2025
train_bt <- ts_data %>% filter(year <= 2022)
test_bt  <- ts_data %>% filter(year >= 2023)

cat("Entrenando modelos candidatos para backtesting (<=2022 vs 2023-2025)...\n")
fit_bt <- train_bt %>%
  model(
    ETS_Damped = ETS(coverage ~ error("A") + trend("Ad") + season("N")),
    ARIMA_Auto = ARIMA(coverage),
    Naive      = NAIVE(coverage)
  )

fc_bt <- fit_bt %>% forecast(h = 3)
acc_bt <- fc_bt %>%
  accuracy(ts_data) %>%
  select(entity, code, antigen, .model, RMSE, MAE) %>%
  filter(!is.na(RMSE))

write_csv(acc_bt, "data/processed/lac/latam_backtest_metrics.csv")

# Seleccionar mejor modelo (ETS_Damped o ARIMA_Auto) por menor RMSE por país x antígeno
best_models <- acc_bt %>%
  filter(.model %in% c("ETS_Damped", "ARIMA_Auto")) %>%
  group_by(entity, code, antigen) %>%
  slice_min(RMSE, n = 1, with_ties = FALSE) %>%
  ungroup() %>%
  rename(best_model = .model, bt_rmse = RMSE, bt_mae = MAE)

# 2. Entrenamiento final con toda la serie disponible y proyección hasta 2030
cat("Ajustando modelos finales y proyectando hasta 2030...\n")
fit_full <- ts_data %>%
  model(
    ETS_Damped = ETS(coverage ~ error("A") + trend("Ad") + season("N")),
    ARIMA_Auto = ARIMA(coverage)
  )

# Horizonte suficiente para cubrir hasta 2030 (incluyendo Pol3 cuyo último año es 2024 -> h=6)
fc_full <- fit_full %>%
  forecast(h = 6) %>%
  hilo(level = c(80, 95)) %>%
  mutate(
    lower_80 = pmax(0, pmin(100, `80%`$lower)),
    upper_80 = pmax(0, pmin(100, `80%`$upper)),
    lower_95 = pmax(0, pmin(100, `95%`$lower)),
    upper_95 = pmax(0, pmin(100, `95%`$upper)),
    point_forecast = pmax(0, pmin(100, .mean))
  ) %>%
  as_tibble() %>%
  filter(year >= 2025, year <= 2030) %>%
  select(
    entity, code, subregion_lac, antigen, antigen_name, ia2030_target,
    .model, year, point_forecast, lower_80, upper_80, lower_95, upper_95
  )

# Quedarse con el mejor modelo seleccionado en backtesting (fallback ETS_Damped si falta)
fc_selected <- fc_full %>%
  left_join(best_models, by = c("entity", "code", "antigen")) %>%
  mutate(best_model = if_else(is.na(best_model), "ETS_Damped", best_model)) %>%
  filter(.model == best_model) %>%
  mutate(
    projected_gap = pmax(0, ia2030_target - point_forecast),
    meets_ia2030_proj = point_forecast >= ia2030_target
  ) %>%
  arrange(entity, antigen, year)

write_csv(fc_selected, "data/processed/lac/latam_forecasts_2026_2030.csv")
cat("Pronósticos guardados:", nrow(fc_selected), "filas -> data/processed/lac/latam_forecasts_2026_2030.csv\n")
