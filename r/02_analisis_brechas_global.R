# Fase 2: Resumen Epidemiológico Internacional y Validación en R
# Consume data/processed/country_antigen_scorecard.csv y genera tablas agregadas
# de cumplimiento IA2030, brechas y alertas críticas a nivel global y regional.

suppressPackageStartupMessages({
  library(readr)
  library(dplyr)
  library(tidyr)
})

scorecard_path <- "data/processed/country_antigen_scorecard.csv"
if (!file.exists(scorecard_path)) {
  stop("Ejecuta primero python/analytics/build_immunization_metrics.py")
}

sc <- read_csv(scorecard_path, show_col_types = FALSE)

# 1. Cumplimiento global de metas IA2030 por antígeno (solo países soberanos/territorios)
countries_sc <- sc %>% filter(entity_type == "country")

ia2030_summary <- countries_sc %>%
  group_by(antigen, antigen_name, ia2030_target) %>%
  summarise(
    n_countries = n(),
    pct_meeting_target = round(100 * mean(latest_meets_ia2030, na.rm = TRUE), 1),
    median_coverage = round(median(latest_coverage, na.rm = TRUE), 1),
    mean_gap_pp = round(mean(latest_gap, na.rm = TRUE), 2),
    n_critical_drop = sum(latest_alert_level == "Critical Drop (<=-5 pp)", na.rm = TRUE),
    n_moderate_drop = sum(latest_alert_level == "Moderate Drop (-5 to -3 pp)", na.rm = TRUE),
    n_lagging_2019 = sum(recovery_status == "Lagging / Deteriorating (<-3 pp)", na.rm = TRUE),
    .groups = "drop"
  ) %>%
  arrange(pct_meeting_target)

write_csv(ia2030_summary, "data/processed/global_ia2030_summary.csv")

cat("=== RESUMEN GLOBAL DE CUMPLIMIENTO IA2030 (195 PAÍSES) ===\n")
print(ia2030_summary %>% select(antigen, n_countries, pct_meeting_target, median_coverage, mean_gap_pp, n_critical_drop, n_lagging_2019), n = Inf)

# 2. Comparativa de agregados regionales OMS/UNICEF y grupos de ingreso (DTP3 y MCV1)
regional_bench <- sc %>%
  filter(entity_type != "country", antigen %in% c("DTP3", "MCV1")) %>%
  select(entity, entity_type, antigen, latest_year, latest_coverage, latest_gap, delta_vs_2019, recovery_status) %>%
  arrange(antigen, desc(latest_coverage))

write_csv(regional_bench, "data/processed/regional_benchmark_dtp3_mcv1.csv")

cat("\n=== BENCHMARK INTERNACIONAL (DTP3 - ÚLTIMO AÑO) ===\n")
print(regional_bench %>% filter(antigen == "DTP3") %>% select(entity, latest_coverage, latest_gap, delta_vs_2019), n = 30)
