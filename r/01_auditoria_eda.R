# Fase 1: Auditoría inicial y análisis exploratorio (EDA) en R
# Lee los archivos descargados en data/raw/ y valida la estructura de series WUENIC.

suppressPackageStartupMessages({
  library(readr)
  library(dplyr)
  library(tidyr)
  library(jsonlite)
})

raw_csv <- "data/raw/vaccination-coverage-who-unicef.csv"
raw_meta <- "data/raw/vaccination-coverage-who-unicef.metadata.json"

if (!file.exists(raw_csv) || !file.exists(raw_meta)) {
  stop("No se encontraron los archivos en data/raw/. Ejecuta primero python/ingest/download_owid_wuenic.py")
}

df <- read_csv(raw_csv, show_col_types = FALSE)
meta <- fromJSON(raw_meta)

cat("=== AUDITORÍA DE DATOS WUENIC (OWID) ===\n")
cat("Filas:", nrow(df), "| Columnas:", ncol(df), "\n")
cat("Entidades únicas:", n_distinct(df$entity), "\n")
cat("Rango temporal:", min(df$year, na.rm = TRUE), "-", max(df$year, na.rm = TRUE), "\n\n")

# Separar entidades soberanas (con código ISO-3 de 3 letras) vs agregados OWID
df_tagged <- df %>%
  mutate(is_country = !is.na(code) & nchar(code) == 3 & !grepl("^OWID_", code))

cat("Países/territorios (ISO-3):", n_distinct(df_tagged$entity[df_tagged$is_country]), "\n")
cat("Agregados regionales/ingresos:", n_distinct(df_tagged$entity[!df_tagged$is_country]), "\n\n")

# Resumen de completitud por antígeno
long_df <- df_tagged %>%
  pivot_longer(
    cols = starts_with("coverage__antigen_"),
    names_to = "antigen",
    values_to = "coverage"
  ) %>%
  filter(!is.na(coverage))

summary_antigens <- long_df %>%
  group_by(antigen) %>%
  summarise(
    n_obs = n(),
    n_countries = n_distinct(entity[is_country]),
    year_min = min(year),
    year_max = max(year),
    mean_cov = round(mean(coverage), 2),
    min_cov = min(coverage),
    max_cov = max(coverage),
    .groups = "drop"
  ) %>%
  arrange(desc(n_obs))

print(summary_antigens, n = Inf)
