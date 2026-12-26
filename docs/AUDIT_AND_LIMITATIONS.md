# Auditoría Técnica de Código, Limpieza de Datos y Limitaciones Multi-Escala

Registro consolidado de las **inconsistencias reales detectadas en las fuentes crudas y en el modelado**, las correcciones verificadas automáticamente por `python/tests/verify_pipeline.py` y las limitaciones metodológicas que deben observarse en salud pública.

---

## 1. Correcciones en el Módulo Micro-Territorial (CS Flavio Alfaro, MSP `2021–2025`)

| Hallazgo en los datos crudos del MSP Ecuador | Impacto sin corrección | Solución implementada y verificada |
| :--- | :--- | :--- |
| **1. Erratas de encabezados en `MSP_Esquema_Regular_2021.xlsx`** | En `2021`, los encabezados crudos se llamaban `'hb_ 24 horas'`, `'bcg_364_dias'` y `'ffipv_2'` (doble `f`), provocando la pérdida silenciosa de esas 3 series en `2021` (`1,164` filas en vez de `1,200`). | Normalizador léxico + diccionario de alias en `etl_flavio_alfaro.py`; ahora se recuperan las **`1,200` filas exactas (`25` vacunas $\times$ `48` meses)** validado con `assert len(m) == 1200`. |
| **2. Celdas vacías dispersas en XML de `.xlsx`** | Las filas XML de Excel omiten etiquetas `<c>` vacías; indexar por posición desplazaba columnas y lanzaba `ValueError: 32 columns passed, 31 had`. | Decodificación exacta de la coordenada alfanumérica XML (`r="AF12"`) a índice base 0 (`_col_idx_from_ref`). |
| **3. Cambio estructural `2025` (formato ancho mensual $\rightarrow$ largo anual + transición a Hexavalente)** | Comparar la suma bruta de jeringas de `2025` (`6,139`) contra `2024` (`6,793`) sugería una caída falsa de `-9.6%`, cuando en realidad `fIPV_1/2` (`721` dosis en `2024`) se integró dentro de **Hexavalente**. | Creación del indicador `comparable_core_doses`, demostrando que las terceras dosis completadas subieron **`+20.1%` en `Penta/Hexa 3`** (`319 → 383`) y **`+21.0%` en `Neumococo 3`** (`315 → 381`). |
| **4. Sesgo de recién nacidos (`BCG_24h = 0` en CS Tipo B)** | Evaluar `BCG` solo en el CS `001247` haría creer que no hay cobertura neonatal en el cantón. | Se extrajo en paralelo el **Hospital Básico San Andrés (`001413`)**, comprobando la división funcional cantonal: partos institucionales en `001413` y `>97%` del esquema ambulatorio en `001247`. |

---

## 2. Correcciones en el Módulo Regional (América Latina, `20` países)

1. **Ponderación demográfica por nacimientos (`UN WPP 1980–2030`):** Corrige la sobreestimación de `+3.0` p.p. del promedio simple en `DTP3` (`86.0%` simple vs. `83.01%` ponderado real).
2. **Eliminación de `NaN`s por desfase temporal de Banco Mundial (`2024` vs. `2025`):** Propagación causal intrapaís acompañada de `macro_ref_year` en `latam_zero_dose_summary.csv`.
3. **Transformación `scaled_logit` y calibración empírica en R `fable`:** Redujo el *clipping* artificial en `100%` de `57.3%` a `8.9%`, con cobertura empírica `IC 80%` de `78.3%–82.9%` en `554` observaciones fuera de muestra.
4. **Evaluación recursiva `h=1..3` sin fuga de rezagos y errores clusterizados `vcovCL` (HC1):** Garantiza comparación justa entre R y Python y corrige la inferencia econométrica ante autocorrelación intrapaís.

---

## 3. Limitaciones Residuales para Toma de Decisiones

* **Denominador demográfico local:** Mientras el MSP no publique microdatos nominales del padrón cantonal por mes de nacimiento, la cobertura porcentual local del CS Flavio Alfaro utiliza una cohorte estimada a partir del Censo INEC 2022 (`~415–423` nacidos vivos/año); puede superar levemente o diferir del `100%` cuando acuden familias de recintos limítrofes (p. ej. parroquia Convento de Chone) o en campañas de recuperación de rezagados (lo que explica deserciones aparentes negativas como `-8.8%` en `Hexa 1→3` en `2025`).
* **Escenarios tendenciales (*Business-As-Usual*):** Tanto los pronósticos regionales `2026–2030` como el plan de cadena de frío `2026–2027` asumen continuidad operativa sin rupturas de stock ni cambios normativos adicionales en el esquema nacional de vacunación.
