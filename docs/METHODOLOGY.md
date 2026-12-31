# Metodología Epidemiológica, Econométrica y Diccionario de Datos Multi-Escala

Este documento detalla las definiciones matemáticas, el flujo reproducible de **12 pasos + QA** y el diccionario de artefactos procesados en `data/processed/lac/` y `data/processed/flavio_alfaro/`.

---

## 1. Flujo Reproducible de 12 Pasos (`run_pipeline.py`)

1. **Pasos 1–4 (Escala Global — `195` países + `24` agregados):** Ingesta directa OWID WUENIC (`CSV` + `JSON` con `manifest.json` SHA-256), auditoría R, cálculo de brechas IA2030 ($\ge 95\%$ sarampión, $\ge 90\%$ resto) y *benchmarks* OMS/UNICEF/Banco Mundial.
2. **Pasos 5–10 (Escala Regional — América Latina, `20` países, `11` antígenos):**
   * Enriquecimiento con **OMS GHO (`DTP1`, `MCV2`)**, **ONU WPP (`nacimientos 1980–2030`)** y **Banco Mundial WDI** (`data/raw/lac/manifest_lac.json`).
   * Pronósticos `2026–2030` en R `fable` con transformación `scaled_logit`, intervención `ARIMA_COVID` y calibración empírica de intervalos (`IC 80%`/`95%`).
   * Econometría de efectos fijos con errores robustos clusterizados por país (`sandwich::vcovCL` HC1) para medir erosión pre-COVID (`2016–2019`), choque COVID (`2020–2022`) y recuperación (`2023–2025`).
   * *Backtesting* recursivo multi-paso `h=1..3` en Python (`Ridge`, `RandomForest`, `HistGBM`), **Ensemble Híbrido `50/50` (R + Python)**, carga proyectada de niños no vacunados e **Índice de Vulnerabilidad OPS/PAHO** (`5` Tiers).
3. **Pasos 11–13 (Escala Micro-Territorial Costa — CS Flavio Alfaro `001247`, Manabí, `2021–2027`):**
   * Lectura XML en memoria (modo solo lectura) de los paquetes MSP `2021–2024` (`.zip`, formato ancho mensual) y `2025` (`.rar`, formato largo anual con transición `Pentavalente + fIPV → Hexavalente`).
   * Integración demográfica con Censos INEC `2010` (`25,004` hab) y `2022` (`26,415` hab; `1,343.43 km²`; `19.66 hab/km²`; `68.5%` rural dispersa; radio equivalente $R_{\text{eq}} = \sqrt{A/\pi} = 20.68\text{ km}$) + Geovisualizador INEC (`DPA 1305`, `297` manzanas, `15,935` edificaciones).
   * Estacionalidad mensual (`48` meses), *backtesting* mensual$\rightarrow$anual contra el cierre real `2025`, proyección `2026–2027` y plan mensual de abastecimiento de cadena de frío `2026` (`+10%` margen de reserva).
4. **Pasos 14–16 (Escala Micro-Territorial Sierra — CS Calderón `001756`, Distrito `17D02` Quito, `2021–2027`):**
   * Análisis contrastivo de **hiper-densidad periurbana en parroquia rural de la Sierra** (`DPA 170155` Calderón: `250,877` hab Censo INEC 2022 en `78.10 km²` = **`3,212.3 hab/km²`**, radio equivalente $R_{\text{eq}} = 4.99\text{ km}$, la parroquia rural más poblada del Ecuador).
   * Extracción verificada de `1,200` observaciones mensuales (`2021–2024`) y serie anual (`2021–2025`) para el **CS Tipo B Calderón (`001756`)** junto con la red parroquial MSP (`001766 Carapungo 2`, `001764 San Juan`, `001767 Marianitas`, `001763 San José de Morán`, `001765 Carapungo 1` y `020848 Hospital General Docente de Calderón`).
   * Geovisualizador INEC 100% Python (`DPA 170155`: `534` sectores censales, `2,687` manzanas censales de 15 dígitos y huellas vectoriales individuales 2026 de cada casa/edificación indexadas mediante grilla espacial 2D).

---

## 2. Indicadores Clave Multi-Escala

| Escala | Indicador | Fórmula Operativa | Propósito |
| :---: | :--- | :--- | :--- |
| **LATAM** | Cobertura Ponderada | $\frac{\sum_i \text{Cob}_{i,t} \cdot \text{Nac}_{i,t}}{\sum_i \text{Nac}_{i,t}}$ | Elimina el sesgo de equiparar países con distinta cohorte demográfica |
| **LATAM** | Cero Dosis / Deserción | $100 - \text{DTP1}$ ; $\frac{\text{DTP1} - \text{DTP3}}{\text{DTP1}} \times 100$ | Distingue barreras de acceso inicial frente a fallas de seguimiento |
| **Micro (CS)** | Presión Demográfica y Espacial | $\frac{\text{Dosis}_t}{\text{Pob}_t}\times 1000$ ; $\frac{\text{Dosis}_t}{1343.43\text{ km}^2}$ | Mide intensidad operativa por habitante y por $\text{km}^2$ en territorio rural |
| **Micro (CS)** | Esquema Comparable (`comparable_core_doses`) | Excluye `fIPV_1/2` suelto (`2021–2024`) y `TDAP` (`2025`) | Permite comparar `2021–2024` con `2025` tras la introducción de Hexavalente |
| **Micro (CS)** | Stock Mensual Cadena de Frío | $\lceil \hat{D}_{2026} \cdot w_m \cdot 1.10 \rceil$ | Planificación logística mensual basada en peso estacional empírico $w_m$ |

---

## 3. Diccionario de Artefactos Micro-Territoriales (`data/processed/flavio_alfaro/`)

* `cs_flavio_alfaro_monthly_2021_2024.csv`: `1,200` registros exactos (`25` biológicos $\times$ `48` meses) verificados para `unicodigo = 001247`.
* `cs_flavio_alfaro_annual_2021_2025.csv` y `hospital_san_andres_comparator_2021_2025.csv`: series anuales armonizadas del CS Tipo B (`001247`) y del Hospital Básico (`001413`).
* `flavio_alfaro_demographics_2021_2027.csv` y `flavio_alfaro_density_kpis.csv`: población urbana/rural, densidad `hab/km²`, cohorte `<1 año`, dosis físicas vs. comparables, participación cantonal, deserción intra-esquema y comparación contra WUENIC Ecuador.
* `cs_fa_monthly_seasonality.csv`, `cs_fa_backtest_2025.csv`, `cs_fa_annual_forecast_2026_2027.csv` y `cs_fa_monthly_supply_plan_2026.csv`: salidas estadísticas y logísticas de R `fable`.
