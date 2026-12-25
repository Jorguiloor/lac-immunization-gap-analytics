# Metodología Epidemiológica y Diccionario de Datos

Este documento describe las definiciones operativas, el flujo de transformación y la estructura de los conjuntos de datos generados por `lac-immunization-gap-analytics` para garantizar **reproducibilidad científica** y **transparencia técnica**.

---

## 1. Flujo de Reproducibilidad

El pipeline sigue una arquitectura determinista en dos lenguajes (**Python** para ingesta y ETL; **R** para auditoría estadística y resúmenes epidemiológicos):

1. `python/ingest/download_owid_wuenic.py`: descarga directa del CSV y JSON de metadatos desde OWID, generando `data/raw/manifest.json` con hashes `SHA-256` y marca temporal UTC.
2. `r/01_auditoria_eda.R`: auditoría de completitud, rangos temporales por antígeno y separación de entidades ISO-3 vs. agregados internacionales.
3. `python/analytics/build_immunization_metrics.py`: transformación a formato largo (*tidy*), cálculo de brechas IA2030, caídas interanuales ($\Delta \text{YoY}$), niveles de alerta y clasificación de recuperación post-COVID-19.
4. `r/02_analisis_brechas_global.R`: generación de tablas agregadas de cumplimiento global y *benchmarks* regionales.

Todo el flujo puede ejecutarse de extremo a extremo mediante:
```bash
python run_pipeline.py
```
(o `python run_pipeline.py --skip-download` si ya existe caché local en `data/raw/`).

---

## 2. Definiciones Operativas de Indicadores

| Indicador | Fórmula / Regla | Interpretación en Salud Pública |
| :--- | :--- | :--- |
| **Meta IA2030 (`ia2030_target`)** | $95\%$ para `MCV1`; $90\%$ para el resto de antígenos | Umbral de referencia de la Agenda de Inmunización 2030 (OMS). |
| **Brecha (`gap_to_target`)** | $\max(0,\ \text{Meta}_a - \text{Cobertura}_{i,a,t})$ | Puntos porcentuales faltantes para alcanzar la meta internacional. |
| **Variación YoY (`yoy_delta`)** | $\text{Cobertura}_{t} - \text{Cobertura}_{t-1}$ (solo si $t - (t-1) = 1$) | Cambio anual real; no se interpolan años faltantes. |
| **Nivel de Alerta (`alert_level`)** | `Critical Drop (<= -5 pp)`<br>`Moderate Drop (-5 to -3 pp)`<br>`Sustained Decline (>= 2 yrs)`<br>`Minor Dip (-3 to 0 pp)`<br>`Stable or Gain` | Priorización de retrocesos agudos o tendencias negativas persistentes. |
| **Recuperación (`recovery_status`)** | Compara el último año disponible ($t_{\max} > 2019$) frente a `cov_2019` | `Recovered / Above 2019` ($\Delta \ge 0$), `Near Baseline` ($[-3, 0)$), `Lagging / Deteriorating` ($< -3$). |

---

## 3. Diccionario de Datos Procesados (`data/processed/`)

### `wuenic_long.parquet` / `wuenic_long.csv`
Serie anual en formato *tidy* (`51,232` registros):
* `entity` (`string`): Nombre oficial de país, territorio o agregado OWID.
* `code` (`string`): Código ISO-3 para países; nulo o prefijo `OWID_` para agregados.
* `entity_type` (`string`): `country`, `global`, `who_region`, `unicef_region`, `income_group` o `continent`.
* `year` (`int`): Año de estimación (`1980–2025`, según antígeno).
* `antigen` (`string`): Código corto (`DTP3`, `MCV1`, `Pol3`, `RCV1`, `HepB3`, `Hib3`, `RotaC`, `PCVc`, `IPV1`).
* `coverage` (`float`): Cobertura estimada (`0–100%`).
* `ia2030_target`, `gap_to_target`, `meets_ia2030`, `yoy_delta`, `alert_level`: métricas epidemiológicas calculadas.

### `country_antigen_scorecard.csv`
Resumen del último año disponible por entidad $\times$ antígeno (`1,866` filas):
* Incluye `latest_year`, `latest_coverage`, `latest_gap`, `latest_yoy_delta`, `latest_alert_level`, `cov_2019`, `min_cov_2020_2022`, `delta_vs_2019` y `recovery_status`.

### `global_ia2030_summary.csv` y `regional_benchmark_dtp3_mcv1.csv`
Tablas agregadas generadas en R para reporte internacional:
* Porcentaje de países que cumplen metas IA2030, mediana global, brecha media y conteo de países con caídas críticas o rezago frente a 2019.
* Comparativa de `DTP3` y `MCV1` entre `World`, regiones OMS, regiones UNICEF y grupos de ingreso del Banco Mundial.
