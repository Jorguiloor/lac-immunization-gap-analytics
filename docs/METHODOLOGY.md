# Metodología Epidemiológica, Econométrica y Diccionario de Datos

Este documento describe las definiciones operativas, el flujo de transformación de 10 pasos y los artefactos generados por `lac-immunization-gap-analytics` para garantizar **reproducibilidad científica** y **rigor estadístico**.

---

## 1. Flujo Reproducible de 10 Pasos + QA (`run_pipeline.py`)

1. `python/ingest/download_owid_wuenic.py`: ingesta directa OWID WUENIC (`CSV` + `JSON`) con manifiesto `SHA-256`.
2. `r/01_auditoria_eda.R`: auditoría exploratoria de las `219` entidades (`195` países + `24` agregados).
3. `python/analytics/build_immunization_metrics.py`: transformación *tidy*, brechas IA2030 y alertas de caída $\Delta \text{YoY}$.
4. `r/02_analisis_brechas_global.R`: resumen internacional de cumplimiento IA2030.
5. `python/lac/filter_latam.py`: aislamiento estructural de los **20 países soberanos de América Latina** (definición CEPAL/OPS) y benchmarks regionales.
6. `python/lac/ingest_latam_enrichment.py`: integración con caché crudo (`data/raw/lac/manifest_lac.json`) de **OMS GHO (`DTP1`, `MCV2`)**, **ONU WPP (`nacimientos 1980–2030`)** y **Banco Mundial WDI** (gasto en salud, PIB per cápita PPP, urbanización y mortalidad `<5`).
7. `r/lac/01_latam_forecast_fable.R`: modelado univariado en escala `scaled_logit` para los **11 antígenos** (`ETS_Damped`, `ETS_SES`, `ARIMA_Auto`, `ARIMA_COVID`), calibración empírica de intervalos (`IC 80%`/`95%`) y proyección `2026–2030`.
8. `r/lac/02_multivariate_panel_analysis.R`: econometría de panel con efectos fijos de país y **errores estándar robustos clusterizados por país (`sandwich::vcovCL` HC1)**, descomponiendo la erosión pre-COVID (`2016–2019`), el choque COVID-19 (`2020–2022`) y el rebote post-COVID (`2023–2025`).
9. `python/lac/multivariate_forecast_latam.py`: *backtesting* **recursivo multi-paso real (`h=1..3`, `2023–2025`)** con `Ridge`, `RandomForest` e `HistGBM`, construcción del **Ensemble Híbrido (`50% R fable + 50% Mejor ML Python`)** y estimación de carga proyectada de niños no vacunados (`2026–2030`).
10. `python/lac/build_latam_risk_index.py` + `python/tests/verify_pipeline.py`: cálculo del **Índice Compuesto de Vulnerabilidad Vacunal OPS/PAHO** (`0–100`, 5 Tiers operativos) y verificación automatizada de código y cotas matemáticas.

---

## 2. Definiciones Operativas de Indicadores

| Indicador | Fórmula / Regla | Interpretación en Salud Pública |
| :--- | :--- | :--- |
| **Meta IA2030 (`ia2030_target`)** | $95\%$ para `MCV1` y `MCV2`; $90\%$ para el resto | Umbral OMS/OPS de control e inmunidad colectiva. |
| **Cero Dosis (`zero_dose_pct`)** | $\max(0,\ 100 - \text{DTP1})$ | Porcentaje de niños sin acceso inicial al programa de inmunización. |
| **Deserción Primaria (`dropout_dtp1_dtp3_pct`)** | $\frac{\text{DTP1} - \text{DTP3}}{\text{DTP1}} \times 100$ | Falla de retención/seguimiento del servicio de atención primaria (alerta $\ge 10\%$). |
| **Deserción Sarampión (`dropout_mcv1_mcv2_pct`)** | $\frac{\text{MCV1} - \text{MCV2}}{\text{MCV1}} \times 100$ | Pérdida de protección completa entre 1ª y 2ª dosis de sarampión. |
| **Cobertura Ponderada LATAM** | $\frac{\sum_i \text{Cobertura}_{i,t} \cdot \text{Nacimientos}_{i,t}}{\sum_i \text{Nacimientos}_{i,t}}$ | Cobertura poblacional real de la cohorte regional de nacimientos. |
| **Índice de Vulnerabilidad (`vulnerability_score`)** | $0.30 S_{\text{acceso}} + 0.20 S_{\text{retención}} + 0.25 S_{\text{sarampión}} + 0.15 S_{\text{tendencia}} + 0.10 S_{\text{proy2030}}$ | Escala `[0, 100]` que clasifica a los 20 países en 5 Tiers de intervención OPS. |

---

## 3. Artefactos Principales en `data/processed/lac/`

* `latam_enriched_panel.parquet` / `.csv`: panel maestro país-año (`1980–2030`, `1,020` filas, `20` países).
* `latam_weighted_trends.csv`: comparación anual `1980–2025` entre cobertura ponderada por nacimientos y promedio simple.
* `latam_zero_dose_summary.csv`: corte `2025` de Cero Dosis, deserción `DTP1→DTP3` y `MCV1→MCV2`, cargas absolutas y covariables macro con `macro_ref_year`.
* `latam_forecasts_2026_2030.csv` y `latam_interval_calibration.csv`: pronósticos R `fable` para los `11` antígenos y validación empírica de intervalos.
* `latam_ensemble_forecasts_2026_2030.csv` y `latam_projected_burden_2026_2030.csv`: pronósticos híbridos R+Python y niños no vacunados proyectados a `2030`.
* `latam_determinants_regression.csv` y `latam_regime_erosion_analysis.csv`: resultados econométricos con errores estándar clusterizados por país.
* `latam_vulnerability_index.csv`: ranking regional y tipología operativa OPS/PAHO.
