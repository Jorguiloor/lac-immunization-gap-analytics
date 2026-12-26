# Vigilancia Multi-Escala de Coberturas Vacunales y Modelos Predictivos (Global · América Latina · Micro-Territorial)

Sistema reproducible de analítica en salud pública, econometría de panel y modelado predictivo implementado íntegramente en **Python y R**, estructurado en **tres escalas epidemiológicas complementarias** para superar la falacia ecológica de los promedios nacionales:

1. **Escala 1 — Global (`195` países + `24` agregados internacionales, `1980–2025`):** Seguimiento de metas de la **Agenda de Inmunización 2030 (IA2030)** sobre estimaciones oficiales **OMS/UNICEF (WUENIC)** vía *Our World in Data (OWID, corte 2026)*.
2. **Escala 2 — Regional Profunda: América Latina (`20` países, `11` antígenos, `1980–2030`):** Panel multivariado que integra **WUENIC + OMS GHO (`DTP1`, `MCV2`) + ONU WPP (nacimientos `1980–2030`) + Banco Mundial (WDI)** para cuantificar niños **Cero Dosis**, deserción `DTP1→DTP3` y `MCV1→MCV2`, erosión pre-COVID (`2016–2019`), pronósticos híbridos **R `fable` + Python `scikit-learn`** e **Índice de Vulnerabilidad OPS/PAHO**.
3. **Escala 3 — Micro-Territorial y Densidad Poblacional: CS Flavio Alfaro (`unicodigo 001247`, Manabí, Ecuador, `2021–2027`):** Vigilancia operativa de atención primaria en un cantón de baja densidad (**`19.66 hab/km²`**, `1,343.43 km²`, **`68.5%` población rural dispersa**, INEC Censo 2022), armonizando registros mensuales y anuales del **Ministerio de Salud Pública (MSP)**, comparando cobertura local frente al benchmark WUENIC de Ecuador y proyectando el plan mensual de cadena de frío `2026–2027`.

---

## 1. Hallazgos Epidemiológicos Verificados

### A. América Latina (`20` países, corte `2025` y proyección `2030`)
* **Sesgo de agregación corregido con nacimientos ONU WPP:** En `2025`, la cobertura `DTP3` ponderada por nacimientos es **`83.01%`** (`-3.0` p.p. inferior al promedio simple no ponderado de `86.0%`), dejando **`1,544,207` niños sin `DTP3`** y **`974,759` niños Cero Dosis (`sin DTP1`)**.
* **Brecha crítica en 2ª dosis de sarampión (`MCV2`):** La cobertura regional ponderada alcanza apenas **`71.20%`** (meta $\ge 95\%$), equivalente a **`2,618,037` niños susceptibles** sin esquema completo.
* **Evidencia econométrica de erosión pre-pandemia (R `vcovCL` HC1):** Con efectos fijos de país y errores estándar clusterizados, `DTP3` en América Latina ya presentaba una caída significativa de **`-2.94` p.p. en `2016–2019`** ($p = 0.048$) antes del choque COVID-19 (**`-8.88` p.p.** en `2020–2022`, $p = 0.0001$).
* **Calibración y desempeño predictivo (`2023–2025` $\rightarrow$ `2026–2030`):** La transformación `scaled_logit` en R `fable` redujo el *clipping* artificial en `100%` del `57.3%` al `8.9%`, logrando una cobertura empírica `IC 80%` de **`78.3%–82.9%`**, mientras el ML recursivo multi-paso (`h=1..3`) redujo el `RMSE` frente a `Naive` en **`-30.9%` (`MCV1`)**, **`-17.9%` (`MCV2`)** y **`-11.1%` (`DTP3`)**.

### B. Micro-Territorial: CS Flavio Alfaro (`001247`, Distrito `13D07`, Manabí)
* **Concentración territorial creciente en baja densidad:** En los `1,343.43 km²` del cantón (`26,415` hab en Censo 2022; `19.66 hab/km²`; radio equivalente $R_{\text{eq}} = 20.68\text{ km}$), la participación del **CS Flavio Alfaro (`Nivel 1`)** sobre el total cantonal subió de **`88.2%` (`2021`) a `97.4%` (`2025`)**, quedando el *Hospital Básico San Andrés (`001413`)* enfocado en profilaxis neonatal intrahospitalaria (`BCG` y `HB Cero`).
* **Recuperación de datos 2021 y efecto transición Hexavalente (`2025`):** La auditoría recuperó `327` dosis de `fIPV_2` perdidas en `2021` por la errata `'ffipv_2'` del archivo crudo (`6,232` dosis físicas reales en `2021`, `1,200` registros mensuales exactos `2021–2024`). Además, al descontar `fIPV` separado (`721` dosis en `2024`) absorbido por **Hexavalente** en `2025`, el volumen comparable del esquema regular permaneció exactamente estable (**`6,051` dosis en `2024` vs. `6,051` en `2025`**), mientras **`Penta/Hexa 3` creció `+20.1%` (`319 → 383`, cobertura local estimada de `90.5%` frente a `77.0%` nacional WUENIC Ecuador)** y la deserción `SRP1→SRP2` bajó de `33.1%` (`2021`) a **`0.58%` (`2025`)**.
* **Validación predictiva local sobre `2025` real:** El *backtesting* mensual$\rightarrow$anual (`48` meses `2021–2024` proyectados sobre el cierre anual `2025`) alcanzó un **`MAPE` de `7.91%`** (`SNAIVE_Monthly`, error medio de `28.5` dosis/año) y `10.4%` (`ARIMA_Monthly`).

---

## 2. Arquitectura Tecnológica (Python + R)

| Módulo / Capa | Lenguaje | Librerías principales | Responsabilidad |
| :--- | :---: | :--- | :--- |
| **Ingesta y Caché SHA-256** | Python | `urllib`, `requests`, `zipfile`, `xml.etree` | Descarga OWID/OMS/ONU/WDI y lectura XML sin modificar archivos MSP `.zip`/`.rar` |
| **Motor Analítico Multi-Escala** | Python + R | `pandas`, `numpy`, `tidyverse` | Brechas IA2030, Cero Dosis, deserción, densidad `dosis/km²` e Índice OPS |
| **Econometría de Panel** | R | `sandwich` (`vcovCL`), `lmtest`, `broom` | Efectos fijos intrapaís con errores robustos clusterizados y regímenes |
| **Series Temporales y Ensemble** | R + Python | `tsibble`, `fable`, `feasts`, `scikit-learn` | `scaled_logit` ETS/ARIMA, ML recursivo `h=1..3`, Ensemble R+Python y plan de frío |
| **Dashboards y Suite QA** | Python | `streamlit`, `plotly`, `py_compile` | 2 dashboards interactivos (`8501` LATAM y `8502` Flavio Alfaro) + QA automatizado |

---

## 3. Estructura del Repositorio

```text
lac-immunization-gap-analytics/
├── README.md                              # Documentación general multi-escala
├── run_pipeline.py                        # Orquestador reproducible de 13 pasos + QA
├── requirements.txt                       # Dependencias de Python
├── install_packages.R                     # Instalación automatizada de paquetes R
├── docs/
│   ├── METHODOLOGY.md                     # Fórmulas operativas, econometría y diccionario
│   └── AUDIT_AND_LIMITATIONS.md           # Auditoría de código, correcciones de datos y sesgos
├── data/
│   ├── raw/                               # Caché crudo OWID global y data/raw/lac/ (SHA-256)
│   ├── Flavio Alfaro Data/                # Archivos originales MSP 2021–2025 (solo lectura)
│   └── processed/
│       ├── lac/                           # 13 datasets verificados para América Latina
│       └── flavio_alfaro/                 # 13 artefactos verificados + WebGIS HTML estilo INEC
├── python/
│   ├── ingest/download_owid_wuenic.py     # Ingesta global OWID WUENIC
│   ├── analytics/build_immunization_metrics.py # Brechas y alertas globales (195 países)
│   ├── lac/                               # Módulo regional América Latina (20 países)
│   │   ├── filter_latam.py
│   │   ├── ingest_latam_enrichment.py
│   │   ├── multivariate_forecast_latam.py
│   │   ├── build_latam_risk_index.py
│   │   └── app_latam_streamlit.py         # Dashboard Regional LATAM (5 pestañas, puerto 8501)
│   ├── flavio_alfaro/                     # Módulo micro-territorial CS Flavio Alfaro (001247)
│   │   ├── etl_flavio_alfaro.py
│   │   ├── build_geovisualizador_flavio_alfaro.py # WebGIS estilo INEC (DPA 1305, 3 parroquias, 114 recintos)
│   │   └── app_flavio_alfaro_streamlit.py # Dashboard + Geovisualizador INEC (5 pestañas, puerto 8502)
│   └── tests/verify_pipeline.py           # Suite QA (compilación, esquemas y cotas matemáticas)
└── r/
    ├── 01_auditoria_eda.R
    ├── 02_analisis_brechas_global.R
    ├── lac/
    │   ├── 01_latam_forecast_fable.R
    │   └── 02_multivariate_panel_analysis.R
    └── flavio_alfaro/
        └── 01_flavio_alfaro_forecast_and_seasonality.R
```

---

## 4. Ejecución Reproducible (*Quickstart*)

Requiere **Python $\ge 3.11$** y **R $\ge 4.4$** ( más `WinRAR`/`Rar.exe` en Windows si se regenera el corte local `2025.rar`):

```bash
# 1. Configurar entorno Python
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 2. Instalar dependencias de R
Rscript install_packages.R

# 3. Ejecutar el pipeline multi-escala completo (12 pasos + verificación QA)
python run_pipeline.py

# 4A. Abrir Dashboard Regional de América Latina (puerto 8501)
streamlit run python/lac/app_latam_streamlit.py --server.port 8501

# 4B. Abrir Dashboard Micro-Territorial CS Flavio Alfaro (puerto 8502)
streamlit run python/flavio_alfaro/app_flavio_alfaro_streamlit.py --server.port 8502
```

Para ejecutar sin descargas de red usando la caché local, emplea `python run_pipeline.py --skip-download`. Consulta las definiciones matemáticas en [docs/METHODOLOGY.md](docs/METHODOLOGY.md) y el registro de auditoría y corrección de datos en [docs/AUDIT_AND_LIMITATIONS.md](docs/AUDIT_AND_LIMITATIONS.md).
