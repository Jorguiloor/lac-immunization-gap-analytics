# Análisis Econométrico de Panel para América Latina (2000–2025) en R
# Mejoras metodológicas:
# 1. Errores estándar robustos clusterizados por país (sandwich::vcovCL, HC1)
#    para corregir heterocedasticidad y autocorrelación serial intrapaís.
# 2. Descomposición de regímenes epidemiológicos de América Latina:
#    - Referencia: 2000–2015 (Consolidación)
#    - Erosión estructural pre-pandemia: 2016–2019
#    - Choque agudo COVID-19: 2020–2022
#    - Recuperación parcial post-COVID: 2023–2025
# 3. Evaluación sobre DTP3, MCV1, MCV2 y Deserción DTP1->DTP3.

suppressPackageStartupMessages({
  library(readr)
  library(dplyr)
  library(broom)
  library(sandwich)
  library(lmtest)
})

panel_path <- "data/processed/lac/latam_enriched_panel.csv"
if (!file.exists(panel_path)) {
  stop("Ejecuta primero python/lac/ingest_latam_enrichment.py")
}

raw_df <- read_csv(panel_path, show_col_types = FALSE)

# 1. Modelo A: Determinantes estructurales + regímenes (2000–2024, con errores estándar clusterizados por país)
df_macro <- raw_df %>%
  filter(year >= 2000, year <= 2024) %>%
  mutate(
    erosion_2016_2019 = as.integer(year %in% 2016:2019),
    covid_2020_2022   = as.integer(year %in% 2020:2022),
    post_2023_2024    = as.integer(year %in% 2023:2024),
    log_gdp_pc        = if_else(!is.na(gdp_pc_ppp) & gdp_pc_ppp > 0, log(gdp_pc_ppp), NA_real_),
    log_u5_mort       = if_else(!is.na(u5_mortality) & u5_mortality > 0, log(u5_mortality), NA_real_)
  )

fit_fe_clustered <- function(target_col) {
  sub <- df_macro %>%
    select(
      code, year, y = all_of(target_col),
      health_exp_gdp, log_gdp_pc, urban_pct, log_u5_mort,
      erosion_2016_2019, covid_2020_2022, post_2023_2024
    ) %>%
    na.omit()

  mod <- lm(
    y ~ health_exp_gdp + log_gdp_pc + urban_pct + log_u5_mort +
      erosion_2016_2019 + covid_2020_2022 + post_2023_2024 + factor(code),
    data = sub
  )
  vcov_cl <- vcovCL(mod, cluster = ~ code, type = "HC1")
  ct <- coeftest(mod, vcov. = vcov_cl)

  tidy(ct) %>%
    filter(!grepl("^factor\\(code\\)", term), term != "(Intercept)") %>%
    mutate(
      antigen = target_col,
      se_type = "Country-Clustered (HC1)",
      n_obs = nrow(sub),
      n_clusters = n_distinct(sub$code),
      r_squared = round(summary(mod)$r.squared, 3),
      adj_r_squared = round(summary(mod)$adj.r.squared, 3),
      estimate = round(estimate, 3),
      std.error = round(std.error, 3),
      statistic = round(statistic, 2),
      p.value = signif(p.value, 3)
    ) %>%
    select(antigen, term, estimate, std.error, statistic, p.value, se_type, n_obs, n_clusters, r_squared, adj_r_squared)
}

res_macro <- bind_rows(
  fit_fe_clustered("DTP3"),
  fit_fe_clustered("MCV1"),
  fit_fe_clustered("MCV2")
)
write_csv(res_macro, "data/processed/lac/latam_determinants_regression.csv")

cat("=== MODELO A: DETERMINANTES + REGÍMENES CON ERRORES CLUSTERIZADOS POR PAÍS ===\n")
print(res_macro %>% select(antigen, term, estimate, std.error, p.value, r_squared), n = Inf)

# 2. Modelo B: Prueba pura de Erosión Estructural Pre-COVID en los 20 países (2000–2025)
df_regime <- raw_df %>%
  filter(year >= 2000, year <= 2025) %>%
  mutate(
    regime = factor(
      case_when(
        year <= 2015 ~ "1_Baseline_2000_2015",
        year <= 2019 ~ "2_PreCOVID_Erosion_2016_2019",
        year <= 2022 ~ "3_COVID_Shock_2020_2022",
        TRUE         ~ "4_PostCOVID_Recovery_2023_2025"
      ),
      levels = c(
        "1_Baseline_2000_2015",
        "2_PreCOVID_Erosion_2016_2019",
        "3_COVID_Shock_2020_2022",
        "4_PostCOVID_Recovery_2023_2025"
      )
    )
  )

fit_regime_fe <- function(target_col) {
  sub <- df_regime %>%
    select(code, year, y = all_of(target_col), regime) %>%
    na.omit()

  mod <- lm(y ~ regime + factor(code), data = sub)
  vcov_cl <- vcovCL(mod, cluster = ~ code, type = "HC1")
  ct <- coeftest(mod, vcov. = vcov_cl)

  tidy(ct) %>%
    filter(grepl("^regime", term)) %>%
    mutate(
      indicator = target_col,
      regime_period = sub("^regime", "", term),
      estimate_pp_vs_2000_2015 = round(estimate, 2),
      clustered_se = round(std.error, 2),
      p.value = signif(p.value, 3),
      n_obs = nrow(sub),
      n_countries = n_distinct(sub$code)
    ) %>%
    select(indicator, regime_period, estimate_pp_vs_2000_2015, clustered_se, p.value, n_obs, n_countries)
}

res_regime <- bind_rows(
  fit_regime_fe("DTP3"),
  fit_regime_fe("MCV1"),
  fit_regime_fe("MCV2"),
  fit_regime_fe("dropout_dtp1_dtp3_pct")
)
write_csv(res_regime, "data/processed/lac/latam_regime_erosion_analysis.csv")

cat("\n=== MODELO B: CAMBIO DE RÉGIMEN EN AMÉRICA LATINA (VS. LÍNEA BASE 2000–2015) ===\n")
print(res_regime, n = Inf)
