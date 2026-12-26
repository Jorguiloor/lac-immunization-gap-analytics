"""
Orquestador reproducible de extremo a extremo (Alcance Global + Módulo Profundo América Latina).
Ejecuta secuencialmente los 10 pasos en Python y R y finaliza con la suite de verificación:
  1. Ingesta global OWID WUENIC (Python)
  2. Auditoría exploratoria inicial (R)
  3. Motor analítico global de brechas y caídas (Python)
  4. Resumen epidemiológico internacional IA2030 (R)
  5. Filtrado estructural de América Latina - 20 países (Python)
  6. Ingesta y enriquecimiento multivariado LATAM: OMS DTP1/MCV2 + UN WPP + Banco Mundial (Python)
  7. Pronóstico 2026–2030 con scaled_logit y calibración de intervalos en R (fable)
  8. Econometría de panel con errores clusterizados y regímenes pre/post-COVID en R (sandwich/lmtest)
  9. ML multivariado recursivo, Ensemble R+Python y carga proyectada 2026–2030 (Python)
 10. Índice compuesto de vulnerabilidad vacunal OPS/PAHO + Suite de verificación (Python)

Uso:
  python run_pipeline.py
  python run_pipeline.py --skip-download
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

    raise FileNotFoundError(
        "No se encontró Rscript. Instala R >= 4.4 y asegúrate de que esté en el PATH."
    )


def run_step(label: str, cmd: list[str]) -> None:
    """Ejecuta un paso del pipeline verificando código de salida 0."""
    print(f"\n{'=' * 68}\n[PIPELINE] {label}\n{'=' * 68}")
    result = subprocess.run(cmd, cwd=PROJECT_ROOT, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"Falló el paso '{label}' (exit code {result.returncode}).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Ejecuta el pipeline reproducible Global + LATAM (Python + R).")
    parser.add_argument(
        "--skip-download",
        action="store_true",
        help="Usa los archivos crudos cacheados en data/raw/ y data/raw/lac/ sin consultar red.",
    )
    args = parser.parse_args()

    py_exe = sys.executable
    rscript_exe = find_rscript()

    if not args.skip_download:
        run_step("1/10 Ingesta global OWID WUENIC (Python)", [py_exe, "python/ingest/download_owid_wuenic.py"])
    else:
        print("\n[PIPELINE] 1/10 Omitiendo descarga global (--skip-download); usando data/raw/.")

    run_step("2/10 Auditoría inicial y EDA global (R)", [rscript_exe, "r/01_auditoria_eda.R"])
    run_step("3/10 Motor analítico global de brechas y caídas (Python)", [py_exe, "python/analytics/build_immunization_metrics.py"])
    run_step("4/10 Resumen epidemiológico internacional IA2030 (R)", [rscript_exe, "r/02_analisis_brechas_global.R"])
    run_step("5/10 Filtrado estructural América Latina - 20 países (Python)", [py_exe, "python/lac/filter_latam.py"])

    enrich_cmd = [py_exe, "python/lac/ingest_latam_enrichment.py"]
    if args.skip_download:
        enrich_cmd.append("--skip-download")
    run_step("6/10 Enriquecimiento multivariado LATAM: OMS + UN WPP + Banco Mundial (Python)", enrich_cmd)

    run_step("7/10 Pronósticos LATAM 2026–2030 con scaled_logit y calibración (R fable)", [rscript_exe, "r/lac/01_latam_forecast_fable.R"])
    run_step("8/10 Econometría de panel y regímenes con errores clusterizados (R)", [rscript_exe, "r/lac/02_multivariate_panel_analysis.R"])
    run_step("9/10 ML multivariado recursivo, Ensemble R+Python y carga 2026–2030 (Python)", [py_exe, "python/lac/multivariate_forecast_latam.py"])
    run_step("10/10 Índice de vulnerabilidad OPS y verificación integral (Python)", [py_exe, "python/lac/build_latam_risk_index.py"])
    run_step("QA Suite de verificación automatizada de código y datos", [py_exe, "python/tests/verify_pipeline.py"])

    print("\nPipeline Global + América Latina verificado exitosamente. Artefactos listos en data/processed/.")


if __name__ == "__main__":
    main()
