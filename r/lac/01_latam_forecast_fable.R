# Modelo Predictivo a Largo Plazo (2026–2030) para América Latina en R (fable)
# Cubre los 9 antígenos base WUENIC + DTP1 (Cero Dosis) y MCV2 (2ª dosis sarampión).
# Mejoras verificadas:
# 1. Transformación scaled_logit en (-0.5, 100.5) para acotamiento físico natural [0, 100]%.
# 2. Variable de intervención covid_shock (2020–2022) en ARIMA_COVID.
# 3. Filtro de elegibilidad en backtesting (n_train >= 9) para evitar fallos en ETS_Damped.
# 4. Evaluación de calibración empírica de intervalos (IC 80% e IC 95%) en 2023–2025.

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
panel_csv <- "data/processed/lac/latam_enriched_panel.csv"
if (!file.exists(input_csv) || !file.exists(panel_csv)) {
  stop("Ejecuta primero python/lac/filter_latam.py y python/lac/ingest_latam_enrichment.py")
}

scaled_logit <- new_transformation(
  transformation = function(x) log((x + 0.5) / (100.5 - x)),
  inverse        = function(x) (100.5 * exp(x) - 0.5) / (1 + exp(x))
)

base_df <- read_csv(input_csv, show_col_types = FALSE) %>%
  select(entity, code, subregion_lac, year, antigen, antigen_name, ia2030_target, coverage)

# Incorporar DTP1 (Cero Dosis) y MCV2 (2ª dosis sarampión) desde el panel enriquecido
extra_df <- read_csv(panel_csv, show_col_types = FALSE) %>%
  filter(year <= 2025) %>%
  select(entity, code, subregion_lac, year, DTP1, MCV2) %>%
  pivot_longer(cols = c(DTP1, MCV2), names_to = "antigen", values_to = "coverage") %>%
  filter(!is.na(coverage)) %>%
  mutate(
    antigen_name = if_else(
      antigen == "DTP1",
      "Diphtheria-Tetanus-Pertussis (1st dose / Zero-Dose inverse)",
      "Measles-Containing Vaccine (2nd dose)"
    ),
    ia2030_target = if_else(antigen == "MCV2", 95.0, 90.0)
  ) %>%
  select(entity, code, subregion_lac, year, antigen, antigen_name, ia2030_target, coverage)

df <- bind_rows(base_df, extra_df) %>%
  distinct(entity, code, antigen, year, .keep_all = TRUE) %>%
  mutate(covid_shock = as.integer(year %in% c(2020L, 2021L, 2022L)))

# Exigir mínimo 8 observaciones totales para proyección a 2030
series_valid <- df %>%
  group_by(entity, code, subregion_lac, antigen, antigen_name, ia2030_target) %>%
  filter(n() >= 8) %>%
  ungroup()

ts_data <- series_valid %>%
  as_tsibble(key = c(entity, code, subregion_lac, antigen, antigen_name, ia2030_target), index = year) %>%
  fill_gaps() %>%
  mutate(covid_shock = if_else(is.na(covid_shock), as.integer(year %in% c(2020L, 2021L, 2022L)), covid_shock))

# 1. Backtesting walk-forward (train <= 2022 con al menos 9 puntos para ETS_Damped sin errores)
train_bt <- ts_data %>%
  filter(year <= 2022) %>%
  group_by_key() %>%
  filter(sum(!is.na(coverage)) >= 9) %>%
  ungroup()

future_bt <- new_data(train_bt, n = 3) %>% mutate(covid_shock = 0L)

cat("Entrenando 5 modelos candidatos para backtesting (<=2022 vs 2023-2025)...\n")
fit_bt <- suppressWarnings(
  train_bt %>%
    model(
      ETS_Damped  = ETS(scaled_logit(coverage) ~ error("A") + trend("Ad") + season("N")),
      ETS_SES     = ETS(scaled_logit(coverage) ~ error("A") + trend("N") + season("N")),
      ARIMA_Auto  = ARIMA(scaled_logit(coverage)),
      ARIMA_COVID = ARIMA(scaled_logit(coverage) ~ covid_shock),
      Naive       = NAIVE(coverage)
    )
)

fc_bt <- suppressWarnings(fit_bt %>% forecast(new_data = future_bt))
acc_bt <- suppressWarnings(
  fc_bt %>%
    accuracy(ts_data) %>%
    select(entity, code, antigen, .model, RMSE, MAE) %>%
    filter(!is.na(RMSE))
)

write_csv(acc_bt, "data/processed/lac/latam_backtest_metrics.csv")

# Calibración empírica de intervalos de predicción (IC 80% e IC 95%) en 2023–2025
obs_test <- ts_data %>%
  as_tibble() %>%
  filter(year >= 2023, !is.na(coverage)) %>%
  select(entity, code, antigen, year, actual_cov = coverage)

calib_bt <- fc_bt %>%
  hilo(level = c(80, 95)) %>%
  mutate(
    l80 = pmax(0, pmin(100, `80%`$lower)),
    u80 = pmax(0, pmin(100, `80%`$upper)),
    l95 = pmax(0, pmin(100, `95%`$lower)),
    u95 = pmax(0, pmin(100, `95%`$upper))
  ) %>%
  as_tibble() %>%
  inner_join(obs_test, by = c("entity", "code", "antigen", "year")) %>%
  group_by(.model) %>%
  summarise(
    n_eval = n(),
    empirical_cov_80_pct = round(100 * mean(actual_cov >= l80 & actual_cov <= u80, na.rm = TRUE), 1),
    empirical_cov_95_pct = round(100 * mean(actual_cov >= l95 & actual_cov <= u95, na.rm = TRUE), 1),
    mean_width_80_pp = round(mean(u80 - l80, na.rm = TRUE), 2),
    mean_width_95_pp = round(mean(u95 - l95, na.rm = TRUE), 2),
    .groups = "drop"
  )

write_csv(calib_bt, "data/processed/lac/latam_interval_calibration.csv")
cat("=== CALIBRACIÓN EMPÍRICA DE INTERVALOS EN BACKTEST (2023–2025) ===\n")
print(calib_bt)

best_models <- acc_bt %>%
  filter(.model %in% c("ETS_Damped", "ETS_SES", "ARIMA_Auto", "ARIMA_COVID")) %>%
  group_by(entity, code, antigen) %>%
  slice_min(RMSE, n = 1, with_ties = FALSE) %>%
  ungroup() %>%
  rename(best_model = .model, bt_rmse = RMSE, bt_mae = MAE)

# 2. Entrenamiento final con toda la serie disponible y proyección hasta 2030
cat("Ajustando modelos finales con transformación scaled_logit y proyectando hasta 2030...\n")
fit_full <- suppressWarnings(
  ts_data %>%
    model(
      ETS_Damped  = ETS(scaled_logit(coverage) ~ error("A") + trend("Ad") + season("N")),
      ETS_SES     = ETS(scaled_logit(coverage) ~ error("A") + trend("N") + season("N")),
      ARIMA_Auto  = ARIMA(scaled_logit(coverage)),
      ARIMA_COVID = ARIMA(scaled_logit(coverage) ~ covid_shock)
    )
)

# Identificar último año observado por serie para conservar solo años estrictamente futuros <= 2030
last_obs_yr <- ts_data %>%
  as_tibble() %>%
  filter(!is.na(coverage)) %>%
  group_by(entity, code, antigen) %>%
  summarise(last_observed_year = max(year), .groups = "drop")

future_full <- new_data(ts_data, n = 6) %>% mutate(covid_shock = 0L)

fc_full <- suppressWarnings(fit_full %>% forecast(new_data = future_full)) %>%
  hilo(level = c(80, 95)) %>%
  mutate(
    lower_80       = pmax(0, pmin(100, `80%`$lower)),
    upper_80       = pmax(0, pmin(100, `80%`$upper)),
    lower_95       = pmax(0, pmin(100, `95%`$lower)),
    upper_95       = pmax(0, pmin(100, `95%`$upper)),
    point_forecast = pmax(0, pmin(100, .mean))
  ) %>%
  as_tibble() %>%
  inner_join(last_obs_yr, by = c("entity", "code", "antigen")) %>%
  filter(year > last_observed_year, year <= 2030) %>%
  select(
    entity, code, subregion_lac, antigen, antigen_name, ia2030_target,
    .model, last_observed_year, year, point_forecast, lower_80, upper_80, lower_95, upper_95
  )

fc_selected <- fc_full %>%
  left_join(best_models, by = c("entity", "code", "antigen")) %>%
  mutate(best_model = if_else(is.na(best_model), "ETS_SES", best_model)) %>%
  filter(.model == best_model) %>%
  mutate(
    projected_gap = pmax(0, ia2030_target - point_forecast),
    meets_ia2030_proj = point_forecast >= ia2030_target
  ) %>%
  arrange(entity, antigen, year)

write_csv(fc_selected, "data/processed/lac/latam_forecasts_2026_2030.csv")
cat("Pronósticos guardados:", nrow(fc_selected), "filas -> data/processed/lac/latam_forecasts_2026_2030.csv\n")
