"""
Orquestador reproducible multi-escala de extremo a extremo (Python + R):
  - Escala 1 (Global): 195 países + 24 agregados internacionales (OMS/UNICEF WUENIC vía OWID)
  - Escala 2 (Regional): 20 países de América Latina (WUENIC + OMS DTP1/MCV2 + ONU WPP + Banco Mundial)
  - Escala 3A (Micro-Territorial Costa): CS Flavio Alfaro 001247, Manabí (MSP 2021–2025 + INEC DPA 1305)
  - Escala 3B (Micro-Territorial Sierra): CS Calderón 001756, Distrito 17D02 Quito (MSP 2021–2025 + INEC DPA 170155)

Ejecuta secuencialmente los 16 pasos y cierra con la suite QA de verificación matemática.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent


def find_rscript() -> str:
    """Localiza Rscript en PATH o en ubicaciones estándar de Windows."""
    found = shutil.which("Rscript")
    if found:
        return found

    local_app_data = os.environ.get("LOCALAPPDATA", "")
    candidates = list(Path(local_app_data, "Programs", "R").glob("R-*/bin/Rscript.exe"))
    candidates += list(Path("C:/Program Files/R").glob("R-*/bin/Rscript.exe"))
    if candidates:
        return str(sorted(candidates)[-1])

    raise FileNotFoundError("No se encontró Rscript. Instala R >= 4.4 y agrégalo al PATH.")


def run_step(label: str, cmd: list[str]) -> None:
    """Ejecuta un paso del pipeline verificando código de salida 0."""
    print(f"\n{'=' * 72}\n[PIPELINE] {label}\n{'=' * 72}")
    result = subprocess.run(cmd, cwd=PROJECT_ROOT, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"Falló el paso '{label}' (exit code {result.returncode}).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Ejecuta el pipeline multi-escala Global + LATAM + CS Flavio Alfaro.")
    parser.add_argument(
        "--skip-download",
        action="store_true",
        help="Usa los archivos cacheados en data/raw/ y data/raw/lac/ sin consultar red.",
    )
    args = parser.parse_args()

    py_exe = sys.executable
    rscript_exe = find_rscript()

    if not args.skip_download:
        run_step("1/12 Ingesta global OWID WUENIC (Python)", [py_exe, "python/ingest/download_owid_wuenic.py"])
    else:
        print("\n[PIPELINE] 1/12 Omitiendo descarga global (--skip-download); usando data/raw/.")

    run_step("2/12 Auditoría inicial y EDA global (R)", [rscript_exe, "r/01_auditoria_eda.R"])
    run_step("3/12 Motor analítico global de brechas y caídas (Python)", [py_exe, "python/analytics/build_immunization_metrics.py"])
    run_step("4/12 Resumen epidemiológico internacional IA2030 (R)", [rscript_exe, "r/02_analisis_brechas_global.R"])

    run_step("5/12 Filtrado estructural América Latina - 20 países (Python)", [py_exe, "python/lac/filter_latam.py"])
    enrich_cmd = [py_exe, "python/lac/ingest_latam_enrichment.py"]
    if args.skip_download:
        enrich_cmd.append("--skip-download")
    run_step("6/12 Enriquecimiento multivariado LATAM: OMS + UN WPP + Banco Mundial (Python)", enrich_cmd)
    run_step("7/12 Pronósticos LATAM 2026–2030 con scaled_logit y calibración (R fable)", [rscript_exe, "r/lac/01_latam_forecast_fable.R"])
    run_step("8/12 Econometría de panel y regímenes con errores clusterizados (R)", [rscript_exe, "r/lac/02_multivariate_panel_analysis.R"])
    run_step("9/12 ML multivariado recursivo, Ensemble R+Python y carga 2030 (Python)", [py_exe, "python/lac/multivariate_forecast_latam.py"])
    run_step("10/12 Índice de vulnerabilidad OPS para América Latina (Python)", [py_exe, "python/lac/build_latam_risk_index.py"])

    fa_dir = PROJECT_ROOT / "data" / "Flavio Alfaro Data"
    if fa_dir.exists():
        run_step("11/16 ETL micro-territorial Costa: CS Flavio Alfaro 001247 (Python)", [py_exe, "python/flavio_alfaro/etl_flavio_alfaro.py"])
        run_step("12/16 Estacionalidad, backtest 2025 y plan 2026–2027 CS Flavio Alfaro (R)", [rscript_exe, "r/flavio_alfaro/01_flavio_alfaro_forecast_and_seasonality.R"])
        geo_cmd = [py_exe, "python/flavio_alfaro/build_geovisualizador_flavio_alfaro.py"]
        if args.skip_download:
            geo_cmd.append("--skip-download")
        run_step("13/16 Geovisualizador INEC a nivel de casa DPA 1305 Flavio Alfaro (Python GIS)", geo_cmd)

        run_step("14/16 ETL micro-territorial Sierra: CS Calderón 001756 Quito (Python)", [py_exe, "python/calderon/etl_calderon.py"])
        run_step("15/16 Estacionalidad, backtest 2025 y plan 2026–2027 CS Calderón (R)", [rscript_exe, "r/calderon/01_calderon_forecast_and_seasonality.R"])
        geo_ca_cmd = [py_exe, "python/calderon/build_geovisualizador_calderon.py"]
        if args.skip_download:
            geo_ca_cmd.append("--skip-download")
        run_step("16/16 Geovisualizador INEC a nivel de casa DPA 170155 Calderón Quito (Python GIS)", geo_ca_cmd)
    else:
        print("\n[PIPELINE] Omitiendo pasos 11–16 (no se encontró carpeta local 'data/Flavio Alfaro Data').")

    run_step("QA Suite automatizada de verificación multi-escala", [py_exe, "python/tests/verify_pipeline.py"])
    print("\nPipeline multi-escala completado y verificado exitosamente.")


if __name__ == "__main__":
    main()
