# Estacionalidad Mensual (2021–2024), Backtesting Mensual->Anual sobre 2025
# y Plan Logístico de Cadena de Frío 2026–2027 para CS Calderón (001756, Distrito 17D02 Quito) en R (fable).

suppressPackageStartupMessages({
  library(readr)
  library(dplyr)
  library(tidyr)
  library(tsibble)
  library(fable)
  library(fabletools)
  library(feasts)
})

out_dir      <- "data/processed/calderon"
monthly_path <- file.path(out_dir, "cs_calderon_monthly_2021_2024.csv")
annual_path  <- file.path(out_dir, "cs_calderon_annual_2021_2025.csv")
demo_path    <- file.path(out_dir, "calderon_demographics_2021_2027.csv")

if (!file.exists(monthly_path) || !file.exists(annual_path)) {
  stop("Ejecuta primero python/calderon/etl_calderon.py")
}

key_vaccines <- c(
  "Penta_Hexa_1", "Penta_Hexa_2", "Penta_Hexa_3",
  "Neumococo_1", "Neumococo_2", "Neumococo_3",
  "Rotavirus_1", "Rotavirus_2", "bOPV_3",
  "SRP_1", "SRP_2", "Fiebre_Amarilla", "Varicela"
)

m_df <- read_csv(monthly_path, show_col_types = FALSE) %>%
  filter(vaccine %in% key_vaccines) %>%
  mutate(ym = yearmonth(date))

a_df <- read_csv(annual_path, show_col_types = FALSE) %>%
  filter(vaccine %in% key_vaccines)

demo_df <- read_csv(demo_path, show_col_types = FALSE)

# 1. Estacionalidad mensual empírica (48 meses: 2021–2024)
seasonality_summary <- m_df %>%
  group_by(vaccine, month) %>%
  summarise(
    mean_doses = round(mean(doses, na.rm = TRUE), 2),
    sd_doses   = round(sd(doses, na.rm = TRUE), 2),
    min_doses  = min(doses, na.rm = TRUE),
    max_doses  = max(doses, na.rm = TRUE),
    .groups    = "drop"
  ) %>%
  group_by(vaccine) %>%
  mutate(
    seasonal_index = round(mean_doses / mean(mean_doses), 4),
    monthly_weight = mean_doses / sum(mean_doses)
  ) %>%
  ungroup()

write_csv(seasonality_summary, file.path(out_dir, "cs_calderon_monthly_seasonality.csv"))

# 2. Backtesting fuera de muestra: entrenar con 48 meses (2021–2024), proyectar 12 meses de 2025
ts_month <- m_df %>%
  select(vaccine, ym, doses) %>%
  as_tsibble(key = vaccine, index = ym) %>%
  fill_gaps(doses = 0L)

fit_m_bt <- suppressWarnings(
  ts_month %>%
    model(
      ETS_Monthly    = ETS(doses),
      ARIMA_Monthly  = ARIMA(doses),
      SNAIVE_Monthly = SNAIVE(doses)
    )
)

fc_m_2025 <- suppressWarnings(fit_m_bt %>% forecast(h = 12)) %>%
  as_tibble() %>%
  mutate(pred_month_doses = pmax(0, .mean)) %>%
  group_by(vaccine, .model) %>%
  summarise(pred_annual_2025 = round(sum(pred_month_doses), 0), .groups = "drop")

actual_2025 <- a_df %>%
  filter(year == 2025) %>%
  select(vaccine, actual_2025 = doses)

bt_2025 <- fc_m_2025 %>%
  inner_join(actual_2025, by = "vaccine") %>%
  mutate(
    error_doses = pred_annual_2025 - actual_2025,
    abs_error   = abs(error_doses),
    ape_pct     = if_else(actual_2025 > 0, round(100 * abs_error / actual_2025, 2), NA_real_)
  ) %>%
  arrange(vaccine, abs_error)

write_csv(bt_2025, file.path(out_dir, "cs_calderon_backtest_2025.csv"))

cat("=== BACKTEST CS CALDERÓN (001756) SOBRE 2025 REAL ===\n")
print(
  bt_2025 %>%
    group_by(.model) %>%
    summarise(mean_abs_error_doses = round(mean(abs_error), 1), mape_pct = round(mean(ape_pct, na.rm = TRUE), 2))
)

best_bt_mod <- bt_2025 %>%
  group_by(vaccine) %>%
  slice_min(abs_error, n = 1, with_ties = FALSE) %>%
  ungroup() %>%
  select(vaccine, best_monthly_model = .model, bt_2025_ape_pct = ape_pct)

# 3. Pronóstico anual 2026–2027 + Plan operativo mensual de cadena de frío 2026
ts_ann <- a_df %>%
  select(vaccine, year, doses) %>%
  as_tsibble(key = vaccine, index = year) %>%
  fill_gaps()

fit_ann <- suppressWarnings(
  ts_ann %>%
    model(
      ETS_SES = ETS(doses ~ error("A") + trend("N") + season("N")),
      ARIMA   = ARIMA(doses)
    )
)

fc_ann <- suppressWarnings(fit_ann %>% forecast(h = 2)) %>%
  hilo(level = c(80, 95)) %>%
  mutate(
    point_doses = pmax(0, round(.mean, 0)),
    lower_80    = pmax(0, round(`80%`$lower, 0)),
    upper_80    = pmax(0, round(`80%`$upper, 0)),
    lower_95    = pmax(0, round(`95%`$lower, 0)),
    upper_95    = pmax(0, round(`95%`$upper, 0))
  ) %>%
  as_tibble() %>%
  select(vaccine, .model, year, point_doses, lower_80, upper_80, lower_95, upper_95) %>%
  left_join(demo_df, by = "year") %>%
  left_join(best_bt_mod, by = "vaccine") %>%
  mutate(
    proj_doses_per_km2      = round(point_doses / area_km2, 1),
    proj_doses_per_1000_hab = round((point_doses / parish_pop_est) * 1000, 2)
  )

write_csv(fc_ann, file.path(out_dir, "cs_calderon_annual_forecast_2026_2027.csv"))

plan_2026 <- fc_ann %>%
  filter(.model == "ETS_SES", year == 2026) %>%
  select(vaccine, annual_2026_est = point_doses, annual_2026_upper80 = upper_80) %>%
  inner_join(seasonality_summary %>% select(vaccine, month, seasonal_index, monthly_weight), by = "vaccine") %>%
  mutate(
    expected_month_doses      = round(annual_2026_est * monthly_weight, 0),
    cold_chain_stock_buffer10 = ceiling(expected_month_doses * 1.10)
  ) %>%
  arrange(vaccine, month)

write_csv(plan_2026, file.path(out_dir, "cs_calderon_monthly_supply_plan_2026.csv"))
cat("Pronóstico 2026–2027 y plan mensual 2026 de CS Calderón guardados en", out_dir, "\n")
