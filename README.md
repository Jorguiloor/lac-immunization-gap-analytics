# Vigilancia de Coberturas Vacunales OMS/UNICEF (WUENIC): Análisis de Brechas, Caídas y Pronóstico 2026–2030

Proyecto de analítica en salud pública y modelado predictivo basado en las estimaciones oficiales **OMS/UNICEF de Cobertura Nacional de Inmunización (WUENIC)** publicadas a través de **Our World in Data (OWID)**.

Su propósito es transformar la serie histórica anual (**1980–2025**) en una herramienta de vigilancia epidemiológica para **detectar retrocesos de cobertura**, **cuantificar brechas frente a las metas de la Agenda de Inmunización 2030 (IA2030)** y **proyectar trayectorias de cobertura vacunal (2026–2030)** por país y antígeno.

---

## 1. Relevancia en Salud Pública

El monitoreo sistemático de la cobertura vacunal es uno de los indicadores más sensibles del desempeño de la atención primaria en salud:

* **Indicadores trazadores del sistema de salud:** La tercera dosis de difteria, tétanos y tosferina (**DTP3**) mide la capacidad de retención y acceso continuo a los servicios de inmunización infantil.
* **Vigilancia temprana de brotes:** La primera dosis contra el sarampión (**MCV1**) actúa como *"canario en la mina"* epidemiológico; debido al altísimo número reproductivo básico ($R_0$) del sarampión, caídas moderadas de cobertura generan rápidamente bolsas de población susceptible y brotes.
* **Seguimiento post-pandemia y metas IA2030:** Tras las disrupciones de 2020–2022, muchos países muestran recuperación asimétrica. El proyecto permite distinguir entre sistemas resilientes, países estancados y países en deterioro activo respecto a los umbrales internacionales (**$\ge 90\%$** para vacunas trazadoras y **$\ge 95\%$** para sarampión).

---

## 2. Fuente de Datos e Ingesta Reproducible

El pipeline consume directamente los endpoints oficiales de OWID (verificados con corte **2026**), garantizando reproducibilidad sin descargas manuales:

* **CSV de datos completos (9,473 registros · 219 entidades · 1980–2025):**
  ```text
  https://ourworldindata.org/grapher/vaccination-coverage-who-unicef.csv?v=1&csvType=full&useColumnShortNames=true
  ```
* **JSON de metadatos (definiciones, unidades, rangos temporales y fuentes):**
  ```text
  https://ourworldindata.org/grapher/vaccination-coverage-who-unicef.metadata.json?v=1&csvType=full&useColumnShortNames=true
  ```

### Antígenos incluidos en el dataset

| Columna (`shortName`) | Antígeno / Vacuna | Cobertura temporal | Unidad | Uso epidemiológico principal |
| :--- | :--- | :---: | :---: | :--- |
| `coverage__antigen_dtpcv3` | **DTP3** (Difteria, Tétanos, Tosferina - 3ª dosis) | 1980–2025 | % | Trazador estándar de inmunización rutinaria |
| `coverage__antigen_mcv1` | **MCV1** (Sarampión - 1ª dosis) | 1980–2025 | % | Alerta temprana de riesgo epidémico (meta $\ge 95\%$) |
| `coverage__antigen_pol3` | **Pol3** (Poliomielitis - 3ª dosis) | 1980–2024 | % | Vigilancia de erradicación de polio |
| `coverage__antigen_rcv1` | **RCV1** (Rubéola - 1ª dosis) | 1980–2025 | % | Control de síndrome de rubéola congénita |
| `coverage__antigen_hepb3` | **HepB3** (Hepatitis B - 3ª dosis) | 1985–2025 | % | Prevención de infección crónica y hepatocarcinoma |
| `coverage__antigen_hib3` | **Hib3** (*Haemophilus influenzae* tipo b) | 1990–2025 | % | Prevención de meningitis y neumonía infantil |
| `coverage__antigen_rotac` | **RotaC** (Rotavirus - esquema completo) | 2006–2025 | % | Reducción de mortalidad por diarrea grave |
| `coverage__antigen_pcvc` | **PCVc** (Neumococo conjugado - dosis final) | 2008–2025 | % | Prevención de enfermedad neumocócica invasiva |
| `coverage__antigen_ipv1` | **IPV1** (Polio inactivada - 1ª dosis) | 2015–2025 | % | Transición global de polio |

---

## 3. Objetivos Analíticos y Definiciones Operativas

Para que los indicadores tengan validez epidemiológica, se definen las siguientes métricas base:

1. **Brecha frente a meta OMS ($\text{Gap}_{i,a,t}$):**
   $$\text{Gap}_{i,a,t} = \max\left(0,\ \text{Meta}_a - \text{Cobertura}_{i,a,t}\right)$$
   donde $\text{Meta}_a = 95\%$ para `mcv1` y $\text{Meta}_a = 90\%$ para el resto de antígenos trazadores.
2. **Caída interanual ($\Delta \text{YoY}$):**
   $$\Delta \text{YoY}_{i,a,t} = \text{Cobertura}_{i,a,t} - \text{Cobertura}_{i,a,t-1}$$
   Se clasifican como **alertas de retroceso** los descensos $\le -3$ puntos porcentuales (moderado) y $\le -5$ p.p. (crítico), o tendencias negativas sostenidas durante $\ge 2$ años consecutivos.
3. **Índice de recuperación post-COVID-19:**
   Comparación de la cobertura más reciente (2024–2025) frente a la línea base pre-pandemia (2019) y el valle pandémico (2020–2022), segmentando a los países en:
   * *Recuperados / Superan 2019*
   * *Recuperación parcial*
   * *Estancados o en deterioro adicional*

---

## 4. Arquitectura Tecnológica (Python + R)

El proyecto se implementa íntegramente en **Python** y **R**, combinando la versatilidad de Python para ingeniería de datos y *machine learning* con la solidez estadística y epidemiológica de R:

| Capa | Lenguaje | Ecosistema / Librerías | Responsabilidad principal |
| :--- | :---: | :--- | :--- |
| **Ingesta y Auditoría** | Python | `requests`, `pandas`, `json` | Descarga reproducible de CSV + JSON OWID, validación de esquema y caché local |
| **Analítica Epidemiológica** | R / Python | `tidyverse`, `dplyr`, `pandas` | Cálculo de brechas IA2030, $\Delta \text{YoY}$, alertas de retroceso y recuperación |
| **Modelado Predictivo (2026–2030)** | R + Python | `fable`, `forecast`, `tsibble` (R)<br>`statsmodels`, `scikit-learn` (Python) | ETS/Holt amortiguado, ARIMA con intervención COVID-19 y *walk-forward backtesting* |
| **Dashboards Interactivos** | R / Python | **Shiny** (`bslib`, `plotly`) y/o **Streamlit** (`plotly`) | 3 vistas interactivas para vigilancia de brechas, caídas y pronósticos |
| **Reportes Reproducibles** | R | `ggplot2`, `Quarto` / `rmarkdown` | Gráficos de calidad editorial y boletines epidemiológicos automatizados |

---

## 5. Diseño de Dashboards (3 Vistas Estratégicas)

El módulo de visualización se organiza en **tres vistas orientadas a la toma de decisiones**:

### Vista 1: Panorama Global, Regional y Metas IA2030
* Tendencia histórica agregada (1980–2025) por antígeno y comparación entre regiones/grupos de ingreso.
* Semáforo de cumplimiento de metas OMS ($\ge 90\%$ / $\ge 95\%$) en el último año disponible.
* Brecha entre vacunas tradicionales (`DTP3`, `MCV1`) y vacunas de introducción más reciente (`PCVc`, `RotaC`, `IPV1`).

### Vista 2: Radar de Brechas y Caídas de Cobertura
* Ranking y mapa coroplético de países con mayor caída reciente ($\Delta \text{YoY}$ negativo) y mayor brecha acumulada.
* Matriz de recuperación post-pandemia (2019 vs. 2025) para identificar rezagos estructurales.
* Tabla priorizada de alertas epidemiológicas filtrable por antígeno, región y severidad.

### Vista 3: Explorador País $\times$ Antígeno y Pronóstico 2026–2030
* Serie temporal individual (1980–2025) + proyección 2026–2030 con bandas de incertidumbre (IC 80% y IC 95%).
* Indicador de **año estimado de cumplimiento de meta OMS** bajo trayectoria tendencial (*Business-As-Usual*).
* Comparador multi-país o multi-antígeno dentro del mismo país (detección de inconsistencias o abandono entre dosis).

---

## 6. Enfoque del Modelo Predictivo (Series Temporales 2026–2030)

El objetivo del modelo es **proyectar la cobertura vacunal anual para el horizonte 2026–2030** por país y antígeno, cuantificando la incertidumbre y la probabilidad de alcanzar las metas IA2030.

### Retos metodológicos considerados
* **Acotamiento físico:** Toda predicción debe estar acotada estrictamente en $[0\%, 100\%]$ (mediante transformación *logit* o *clipping* calibrado).
* **Choque estructural 2020–2022:** La caída pandémica no representa una tendencia secular lineal; incluirla sin tratamiento distorsiona las pendientes de largo plazo.
* **Longitudes heterogéneas:** Mientras `DTP3` y `MCV1` tienen hasta 46 observaciones anuales (1980–2025), antígenos como `IPV1` (2015–2025) tienen series cortas ($\le 11$ puntos).

### Estrategia de modelado y validación
1. **Preprocesamiento y reglas de elegibilidad:**
   * Separar entidades soberanas de agregados regionales/ingresos de OWID para evitar doble conteo.
   * Exigir un mínimo de observaciones históricas recientes para emitir pronóstico (p. ej., $\ge 6$ años válidos para modelos de suavizamiento).
   * Manejo explícito del choque COVID-19 (variables indicadoras de intervención o ventana ponderada).
2. **Modelos candidatos (de menor a mayor complejidad):**
   * *Baseline:* Último valor observado (*Naive*) y promedio móvil reciente.
   * *Suavizamiento exponencial con tendencia amortiguada (Damped Holt / ETS):* Implementado con `fable::ETS()` en R y `statsmodels.tsa.holtwinters` en Python; ideal para evitar extrapolaciones irreales hacia 100% o 0%.
   * *ARIMA con intervención (`fable::ARIMA()` / `statsmodels`):* Para series largas (1980–2025) con cambios de régimen.
3. **Validación temporal (*Walk-Forward / Backtesting*):**
   * Entrenamiento hasta 2021/2022 y evaluación fuera de muestra sobre **2023–2025** usando **MAE**, **RMSE** y cobertura empírica de los intervalos de predicción.

---

## 7. Estructura del Proyecto

```text
lac-immunization-gap-analytics/
├── README.md                    # Documentación principal y marco epidemiológico
├── run_pipeline.py              # Orquestador reproducible de 10 pasos + QA (Global + LATAM)
├── requirements.txt             # Dependencias de Python
├── install_packages.R           # Script de instalación de paquetes R (tidyverts + sandwich/lmtest)
├── docs/
│   ├── METHODOLOGY.md           # Definiciones operativas, econometría y diccionario de datos
│   └── AUDIT_AND_LIMITATIONS.md # Auditoría técnica de sesgos, correcciones y riesgos residuales
├── data/
│   ├── raw/                     # Caché crudo OWID global y data/raw/lac/ (OMS, ONU WPP, WDI)
│   └── processed/               # Series globales y subcarpeta lac/ (13 artefactos verificados)
├── python/
│   ├── ingest/                  # Descarga global OWID WUENIC con manifiesto SHA-256
│   ├── analytics/               # Brechas IA2030, caídas YoY y recuperación (195 países)
│   ├── lac/                     # Módulo profundo América Latina (20 países):
│   │   ├── filter_latam.py              # Filtrado CEPAL/OPS y benchmarks
│   │   ├── ingest_latam_enrichment.py   # OMS (DTP1, MCV2) + ONU WPP + Banco Mundial
│   │   ├── multivariate_forecast_latam.py # ML recursivo, Ensemble R+Python y carga 2030
│   │   ├── build_latam_risk_index.py    # Índice compuesto de vulnerabilidad y Tiers OPS
│   │   └── app_latam_streamlit.py       # Dashboard interactivo de 5 pestañas
│   └── tests/
│       └── verify_pipeline.py   # Suite automatizada de verificación de código e integridad
└── r/
    ├── 01_auditoria_eda.R       # Auditoría exploratoria inicial (219 entidades)
    ├── 02_analisis_brechas_global.R # Resumen global IA2030 y benchmark internacional
    └── lac/
        ├── 01_latam_forecast_fable.R        # Pronósticos 2026–2030 (scaled_logit + calibración IC)
        └── 02_multivariate_panel_analysis.R # Efectos fijos con errores clusterizados (vcovCL)
```

---

## 8. Reproducibilidad y Ejecución Rápida (*Quickstart*)

Para reproducir íntegramente el análisis global y de América Latina (10 pasos + suite QA) en cualquier entorno con **Python $\ge 3.11$** y **R $\ge 4.4$**:

```bash
# 1. Crear entorno virtual e instalar dependencias de Python
python -m venv .venv
.venv\Scripts\activate        # En Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# 2. Instalar paquetes de R
Rscript install_packages.R

# 3. Ejecutar el pipeline reproducible completo (10 pasos + suite QA)
python run_pipeline.py

# 4. Iniciar el dashboard interactivo de América Latina (5 pestañas)
streamlit run python/lac/app_latam_streamlit.py
```

Si ya cuentas con los datos crudos cacheados en `data/raw/` y `data/raw/lac/`, ejecuta sin red usando `python run_pipeline.py --skip-download`. Consulta el detalle metodológico en [docs/METHODOLOGY.md](docs/METHODOLOGY.md) y la auditoría de sesgos y limitaciones en [docs/AUDIT_AND_LIMITATIONS.md](docs/AUDIT_AND_LIMITATIONS.md).

---

## 9. Limitaciones y Consideraciones Metodológicas

* **Naturaleza de WUENIC:** Los datos son estimaciones anuales consolidadas por OMS/UNICEF a partir de reportes administrativos y encuestas; no representan registros nominales individuales ni permiten desagregación subnacional (distritos/municipios).
* **Ponderación demográfica resuelta en el módulo LATAM:** Mientras el CSV base de OWID solo reporta porcentajes (`%`), el módulo `lac/` integra nacimientos anuales de *UN World Population Prospects* (`1980–2030`) para calcular coberturas regionales **ponderadas por nacimientos** y estimar el volumen absoluto de niños Cero Dosis (`sin DTP1`) e incompletos (`sin DTP3` / `sin MCV2`).
* **Corte temporal por antígeno:** En la actualización verificada, `coverage__antigen_pol3` llega hasta **2024**, mientras que los otros antígenos alcanzan **2025**. El pipeline respeta estrictamente `last_observed_year` por serie.

---

## 10. Hoja de Ruta

- [x] **Fase 0:** Verificación de endpoints OWID (CSV + JSON de metadatos) y definición del marco epidemiológico en Python + R (`README.md`).
- [x] **Fase 1 — Entorno e Ingesta:** Instalación de Python y R, `requirements.txt`, `install_packages.R`, descarga reproducible con manifiesto `SHA-256` y auditoría de datos.
- [x] **Fase 2 — Motor Analítico Global y Filtrado LATAM:** Cálculo de brechas IA2030, caídas $\Delta \text{YoY}$, recuperación post-pandemia y módulo dedicado para los 20 países de América Latina.
- [x] **Fase 3 — Modelado Predictivo y Econometría LATAM (2026–2030):** Modelos `fable` (`scaled_logit`, `ARIMA_COVID`, calibración de intervalos), econometría con errores clusterizados (`vcovCL`), ML recursivo multivariado, Ensemble R+Python e Índice de Vulnerabilidad OPS.
- [x] **Fase 4 — Dashboard Interactivo y Suite QA:** Dashboard Streamlit de 5 pestañas (`app_latam_streamlit.py`) y verificación automatizada (`verify_pipeline.py`).
