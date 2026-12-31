# Multi-Scale Immunization Coverage Surveillance & Predictive Analytics (Global · Latin America · Micro-Territorial)

A reproducible public health analytics, panel econometrics, and time-series forecasting system built entirely in **Python and R**, structured across **three complementary epidemiological scales** to overcome the ecological fallacy of national averages:

1. **Scale 1 — Global (`195` countries + `24` international aggregates, `1980–2025`):** Tracking **Immunization Agenda 2030 (IA2030)** targets using official **WHO/UNICEF Estimates of National Immunization Coverage (WUENIC)** via *Our World in Data (OWID, 2026 release)*.
2. **Scale 2 — Regional Deep Dive: Latin America (`20` countries, `11` antigens, `1980–2030`):** A multivariate panel integrating **WUENIC + WHO GHO (`DTP1`, `MCV2`) + UN WPP (annual births `1980–2030`) + World Bank (WDI)** to quantify **zero-dose** children, `DTP1→DTP3` and `MCV1→MCV2` dropout rates, pre-COVID erosion (`2016–2019`), hybrid **R `fable` + Python `scikit-learn`** forecasts, and a **PAHO Vulnerability Index**.
3. **Scale 3A — Micro-Territorial Coast (Dispersed Low-Density Rural): CS Flavio Alfaro (`unicodigo 001247`, Manabí, Ecuador, `2021–2027`):** Operational primary-care surveillance in a dispersed coastal canton (**`19.66 hab/km²`**, `1,343.43 km²`, **`68.5%` dispersed rural population**, INEC 2022 Census), harmonizing **Ministry of Public Health (MSP)** records, projecting `2026–2027` cold-chain supply plans, and embedding a **pure-Python INEC House-Level WebGIS (`DPA 1305`: `15,935` houses, `297` manzanas)**.
4. **Scale 3B — Micro-Territorial Sierra (Hyper-Dense Periurban-Rural): CS Calderón (`unicodigo 001756`, District `17D02` Quito, Pichincha, Ecuador, `2021–2027`):** Comparative Andean surveillance in **Ecuador's most populous rural parish** (**`250,877` inhabitants across `78.10 km²` = `3,212.3 hab/km²`** in INEC 2022 Census; `167×` the density of Flavio Alfaro), auditing `CS Calderón (001756)` alongside the `7`-facility `17D02` parish network, achieving **`4.67%` out-of-sample MAPE** on `2025` actuals, and embedding a **pure-Python INEC House-Level WebGIS (`DPA 170155`: `48,652` houses, `2,687` INEC manzanas, `534` census sectors)**.

---

## 1. Verified Epidemiological Findings

### A. Latin America (`20` countries, `2025` cutoff & `2030` projections)
* **Demographic weighting correction via UN WPP births:** In `2025`, birth-weighted `DTP3` coverage across Latin America is **`83.01%`** (`-3.0` p.p. below the unweighted simple average of `86.0%`), leaving **`1,544,207` children under-immunized for `DTP3`** and **`974,759` zero-dose children (`no DTP1`)**.
* **Critical measles 2nd-dose (`MCV2`) gap:** Regional birth-weighted `MCV2` coverage reaches only **`71.20%`** (vs. the $\ge 95\%$ herd-immunity threshold), leaving **`2,618,037` susceptible children** without full measles protection.
* **Econometric evidence of pre-pandemic erosion (R `vcovCL` HC1):** Using country fixed effects and country-clustered robust standard errors, `DTP3` in Latin America had already declined by **`-2.94` p.p. in `2016–2019`** ($p = 0.048$) prior to the COVID-19 shock (**`-8.88` p.p.** in `2020–2022`, $p = 0.0001$).
* **Forecast calibration & accuracy (`2023–2025` $\rightarrow$ `2026–2030`):** Applying a `scaled_logit` transformation in R `fable` reduced artificial `100%` upper-bound clipping from `57.3%` to `8.9%`, achieving **`78.3%–82.9%` empirical `80%` interval coverage** across `554` out-of-sample points, while recursive multi-step Python ML (`h=1..3`) reduced `RMSE` vs. `Naive` by **`-30.9%` (`MCV1`)**, **`-17.9%` (`MCV2`)**, and **`-11.1%` (`DTP3`)**.

### B. Micro-Territorial: CS Flavio Alfaro (`001247`, District `13D07`, Manabí)
* **Growing primary-care concentration in a dispersed rural territory:** Across the canton's `1,343.43 km²` (`26,415` inhabitants in the 2022 Census; `19.66 hab/km²`; equivalent catchment radius $R_{\text{eq}} = 20.68\text{ km}$), **CS Flavio Alfaro (`Level 1`)** increased its share of total cantonal doses from **`88.2%` (`2021`) to `97.4%` (`2025`)**, while *Hospital Básico San Andrés (`001413`)* focuses on inpatient neonatal prophylaxis (`BCG` and `HB Cero`).
* **2021 data recovery & 2025 Hexavalent transition effect:** Header auditing recovered `327` `fIPV_2` doses missed in `2021` due to a raw MSP column typo (`'ffipv_2'`), restoring `6,232` physical doses in `2021` and all **`1,200` exact monthly records (`25` vaccines $\times$ `48` months, `2021–2024`)**. After adjusting for separate `fIPV` injections (`721` doses in `2024`) absorbed into **Hexavalent** in `2025`, comparable core doses remained stable (**`6,051` in `2024` vs. `6,051` in `2025`**), while **`Penta/Hexa 3` grew `+20.1%` (`319 → 383`, estimated local coverage `90.5%` vs. `77.0%` Ecuador national WUENIC)** and `SRP1→SRP2` dropout fell from `33.1%` (`2021`) to **`0.58%` (`2025`)**.
* **2025 out-of-sample validation & Pure-Python INEC House-Level WebGIS (`DPA 1305`):** Monthly-to-annual backtesting (`48` months `2021–2024` evaluated against actual `2025` totals) achieved **`7.91%` MAPE** (`SNAIVE_Monthly`). The pure-Python WebGIS (`folium` + `streamlit-folium` + `pydeck` MapLibre) integrates official INEC GeoNode WFS cartography (**`3` parishes, `108` census sectors, `297` 15-digit census blocks/manzanas**) with **`15,935` individual house/building footprint polygons** (`2,606` urban amanzanado, `281` rural parish-seat amanzanado, and `13,048` dispersed rural sector-`999` buildings) and **`114` rural communities**.

### C. Micro-Territorial Sierra: CS Calderón (`001756`, District `17D02`, Quito — Andean Hyper-Density Contrast)
* **The Andean "Rural Paradox" (`167×` Coastal rural density):** Although legally classified as a **Rural Parish** (`DPA 170155`) of the Metropolitan District of Quito, Calderón concentrates **`250,877` inhabitants (`2022` Census; `~267,406` estimated in `2025`) within `78.10 km²`** (**`3,212.3 hab/km²`** in `2022`, `3,423.9 hab/km²` in `2025`, equivalent radius $R_{\text{eq}} = 4.99\text{ km}$). Operational vaccine density at **CS Calderón (`001756`)** alone reaches **`211.1 doses/km²`** (`581.7 doses/km²` across all `7` MSP units in the parish) compared with **`4.57 doses/km²`** in coastal Flavio Alfaro.
* **Primary-care leadership & 2025 measles 2nd-dose surge:** Across **`1,200` exact monthly observations (`2021–2024`)** and the `2025` annual closure, **CS Tipo B Calderón (`001756`)** delivered **`36.3%–41.9%`** of all MSP doses in the parish (`16,487` doses in `2025` out of `45,428` across `6` MSP health centers and *Hospital General Docente de Calderón `020848`*). While raw physical injections dropped in `2025` due to the national `Pentavalent + fIPV → Hexavalent` consolidation and single-dose `HPV` schedule transition, infant scheme completions at `CS Calderón 001756` **increased**: **`Penta/Hexa 3` rose `+2.1%` (`808 → 825`)** and **`SRP 2` surged `+33.0%` (`682 → 907`)**, eliminating measles 2nd-dose dropout.
* **High-precision 2025 backtest & Pure-Python INEC House-Level WebGIS (`DPA 170155`):** Monthly-to-annual out-of-sample forecasting (`48` months `2021–2024` tested against `2025` actuals) achieved **`4.67%` MAPE (`ETS_Monthly`, MAE `39.1` doses)** and **`5.08%` MAPE (`ARIMA_Monthly`)**. Using a 2D spatial grid index in pure Python (`0` `.html` files), the WebGIS links official INEC GeoNode WFS cartography (**`1` parish boundary, `534` census sectors, `2,687` 15-digit census blocks/manzanas**) with **`48,652` individual house/building roof polygons** (`14,487` in direct `CS Calderón 001756` blocks, `33,735` across sister parish-network blocks, and `430` dispersed rural `999`/comuna buildings), **`1,589` named streets**, and **`36` neighborhoods and ancestral comunas**.

---

## 2. Technology Stack (Python + R)

| Layer / Module | Language | Key Libraries | Responsibility |
| :--- | :---: | :--- | :--- |
| **Ingestion & SHA-256 Cache** | Python | `urllib`, `requests`, `zipfile`, `xml.etree` | Direct OWID/WHO/UN/WDI ingestion and read-only XML parsing of MSP `.zip`/`.rar` files |
| **Multi-Scale Analytics** | Python + R | `pandas`, `numpy`, `tidyverse` | IA2030 gaps, zero-dose, dropout rates, `doses/km²` Costa vs. Sierra density, PAHO Risk Index |
| **Panel Econometrics** | R | `sandwich` (`vcovCL`), `lmtest`, `broom` | Country fixed effects with country-clustered robust SEs and regime decomposition |
| **Time-Series & Ensemble** | R + Python | `tsibble`, `fable`, `feasts`, `scikit-learn` | `scaled_logit` ETS/ARIMA, recursive `h=1..3` ML, R+Python ensemble, cold-chain planning |
| **Dashboards, WebGIS & QA** | Python | `streamlit`, `plotly`, `folium`, `streamlit-folium`, `pydeck` | 3 interactive dashboards (`8501` LATAM, `8502` Flavio Alfaro, `8503` Calderón), pure-Python WebGIS, QA suite |

---

## 3. Repository Structure

```text
lac-immunization-gap-analytics/
├── README.md                              # Multi-scale project documentation (English)
├── run_pipeline.py                        # Reproducible 16-step end-to-end orchestrator + QA
├── requirements.txt                       # Python dependencies
├── install_packages.R                     # Automated R package installer
├── docs/
│   ├── METHODOLOGY.md                     # Operational KPIs, econometrics, and data dictionary
│   └── AUDIT_AND_LIMITATIONS.md           # Code audit, raw-data fixes, and residual biases
├── data/
│   ├── raw/                               # Global OWID cache and data/raw/lac/ (SHA-256)
│   ├── Flavio Alfaro Data/                # Original national MSP 2021–2025 archives (read-only)
│   └── processed/
│       ├── lac/                           # 13 verified datasets for Latin America
│       ├── flavio_alfaro/                 # 18 verified artifacts for CS Flavio Alfaro (15,935 houses + 297 INEC manzanas)
│       └── calderon/                      # 17 verified artifacts for CS Calderón Quito (48,652 houses + 2,687 INEC manzanas)
├── python/
│   ├── ingest/download_owid_wuenic.py     # Global OWID WUENIC ingestion
│   ├── analytics/build_immunization_metrics.py # Global gaps & alerts (195 countries)
│   ├── lac/                               # Regional Latin America module (20 countries)
│   │   ├── filter_latam.py
│   │   ├── ingest_latam_enrichment.py
│   │   ├── multivariate_forecast_latam.py
│   │   ├── build_latam_risk_index.py
│   │   └── app_latam_streamlit.py         # Regional LATAM Dashboard (5 tabs, port 8501)
│   ├── flavio_alfaro/                     # Micro-territorial Coast module: CS Flavio Alfaro (001247, Manabí)
│   │   ├── etl_flavio_alfaro.py
│   │   ├── build_geovisualizador_flavio_alfaro.py # Pure-Python GIS ETL (DPA 1305)
│   │   ├── geovisualizador_folium.py      # 100% Python WebGIS (folium + pydeck)
│   │   └── app_flavio_alfaro_streamlit.py # Coast Micro-Territorial Dashboard + WebGIS (5 tabs, port 8502)
│   ├── calderon/                          # Micro-territorial Sierra module: CS Calderón (001756, Quito)
│   │   ├── etl_calderon.py
│   │   ├── build_geovisualizador_calderon.py # Pure-Python 2D-grid GIS ETL (DPA 170155, 48,652 houses)
│   │   ├── geovisualizador_calderon_folium.py # 100% Python WebGIS (folium + pydeck)
│   │   └── app_calderon_streamlit.py      # Sierra Micro-Territorial Dashboard + WebGIS (5 tabs, port 8503)
│   └── tests/verify_pipeline.py           # Automated QA suite (syntax, schemas, math bounds, 0 HTML check)
└── r/
    ├── 01_auditoria_eda.R
    ├── 02_analisis_brechas_global.R
    ├── lac/
    │   ├── 01_latam_forecast_fable.R
    │   └── 02_multivariate_panel_analysis.R
    ├── flavio_alfaro/
    │   └── 01_flavio_alfaro_forecast_and_seasonality.R
    └── calderon/
        └── 01_calderon_forecast_and_seasonality.R
```

---

## 4. Reproducible Quickstart

Requires **Python $\ge 3.11$** and **R $\ge 4.4$** (plus `WinRAR`/`Rar.exe` on Windows if regenerating the local `2025.rar` extract):

```bash
# 1. Set up Python environment
python -m venv .venv
.venv\Scripts\activate        # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# 2. Install R packages
Rscript install_packages.R

# 3. Run the full 16-step multi-scale pipeline + QA suite
python run_pipeline.py

# 4A. Launch the Regional Latin America Dashboard (port 8501)
streamlit run python/lac/app_latam_streamlit.py --server.port 8501

# 4B. Launch the Coast Micro-Territorial CS Flavio Alfaro Dashboard + WebGIS (port 8502)
streamlit run python/flavio_alfaro/app_flavio_alfaro_streamlit.py --server.port 8502

# 4C. Launch the Sierra Micro-Territorial CS Calderón (Quito) Dashboard + WebGIS (port 8503)
streamlit run python/calderon/app_calderon_streamlit.py --server.port 8503
```

To run offline using cached raw files, pass `python run_pipeline.py --skip-download`. See [docs/METHODOLOGY.md](docs/METHODOLOGY.md) for mathematical definitions and [docs/AUDIT_AND_LIMITATIONS.md](docs/AUDIT_AND_LIMITATIONS.md) for the data audit and limitations.
