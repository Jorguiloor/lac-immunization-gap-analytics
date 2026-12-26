# Auditoría Técnica de Programación, Filtrado y Modelado Predictivo (LATAM)

Este documento detalla los **hallazgos de verificación de código y metodología**, las correcciones estructurales implementadas en Python y R, y las limitaciones residuales que deben considerarse en la interpretación epidemiológica.

---

## 1. Correcciones de Programación y Datos Verificadas por QA (`verify_pipeline.py`)

| Hallazgo en auditoría de código | Impacto original | Corrección implementada |
| :--- | :--- | :--- |
| **1. Sesgo de promedio simple vs. ponderado por nacimientos** | Promediar linealmente los 20 países sobreestimaba `DTP3` en `+3.0` p.p. (`86.0%` simple vs. `83.0%` real), porque Brasil y México pesan igual que Uruguay. | Se integraron nacimientos anuales de *UN WPP* (`1980–2030`) generando `latam_weighted_trends.csv` y graficando ambas curvas en el dashboard. |
| **2. `NaN`s silenciosos en `latam_zero_dose_summary.csv`** | Al tomar la fila `2025` de `DTP3`, las covariables del Banco Mundial (`health_exp_gdp`, `gov_health_pc`, `u5_mortality`, que cierran en `2024`) quedaban `100%` vacías (`20/20 NaNs`). | Propagación causal intrapaís del último dato observado junto con la columna explícita `macro_ref_year` (`0 NaNs` verificado por test). |
| **3. Asimetría de protocolo `1-paso` vs. `3-pasos` entre Python ML y R `fable`** | El ML inicial en Python evaluaba `2023–2025` usando `cov_lag1` observado (`h=1`), mientras R `fable` proyectaba `h=1..3` desde `2022` sin ver `2023–2024`. | Se reescribió `multivariate_forecast_latam.py` con **pronóstico recursivo multi-paso real (`h=1..3`)** y se construyó un **Ensemble Híbrido (`50% R + 50% Python`)**. |
| **4. Errores estándar OLS clásicos y omisión de erosión pre-COVID en R** | Los errores estándar IID subestiman la incertidumbre por autocorrelación intrapaís, y atribuían toda la caída al COVID-19 ignorando el deterioro `2016–2019`. | Se implementó `sandwich::vcovCL(..., cluster = ~ code, type = "HC1")` y regímenes separados (`2016–2019`, `2020–2022`, `2023–2025` vs. `2000–2015`). |
| **5. Clipping artificial en escala lineal y fallo `ETS_Damped` en series cortas** | `57.3%` de intervalos chocaban contra `100%` y series con `<9` puntos pre-2022 lanzaban error en `ETS_Damped`. | Transformación `scaled_logit`, filtro `n_train >= 9` en backtesting y tabla de calibración empírica de intervalos (`latam_interval_calibration.csv`). |
| **6. Inconexión del módulo `lac/` en el orquestador y falta de caché API** | `run_pipeline.py` solo ejecutaba 4 pasos globales y las APIs de OMS/Banco Mundial no tenían caché offline. | `run_pipeline.py` ahora ejecuta los **10 pasos + QA**, con caché crudo SHA-256 en `data/raw/lac/` compatible con `--skip-download`. |

---

## 2. Series Cortas o No Reportadas en América Latina (Comportamiento Controlado)

La auditoría exhaustiva de las `20 × 11 = 220` combinaciones país-antígeno identificó los únicos casos sin proyección a `2030` por ausencia o cortedad de serie oficial en OWID/WUENIC:
* **`Pol3` — Nicaragua (`0` obs en columna OWID `Pol3`):** no se imputa artificialmente.
* **`PCVc` — Cuba (`1` obs, `2025`):** introducción reciente de vacuna antineumocócica nacional; excluida de extrapolación (`n < 8`).
* **`RotaC` — Chile, Cuba, Uruguay (`0` obs) y Costa Rica (`7` obs, `2019–2025`):** introducción reciente o ausencia en esquema rutinario WUENIC; Costa Rica alcanzará el umbral `n >= 8` en el corte `2026`.

---

## 3. Riesgos Metodológicos Residuales en Salud Pública

1. **Escenario tendencial (*Business-As-Usual*):** Ni `fable` ni los modelos de panel pueden anticipar decisiones políticas futuras, compras extraordinarias del Fondo Rotatorio de la OPS, campañas nacionales de seguimiento o crisis de suministro.
2. **Falacia ecológica (nivel nacional vs. municipal):** Un país en `Tier 4` o `Tier 5` con `DTP3 >= 90%` nacional puede albergar municipios fronterizos o periurbanos con coberturas `< 70%` susceptibles a brotes importados de sarampión.
3. **Endogeneidad macro-sanitaria:** En regresiones observacionales de panel, el gasto público en salud como `% del PIB` aumentó abruptamente en `2020–2021` por atención hospitalaria COVID-19 al mismo tiempo que caía la vacunación infantil; por ello los coeficientes deben interpretarse como asociaciones condicionales y no como elasticidades causales directas.
