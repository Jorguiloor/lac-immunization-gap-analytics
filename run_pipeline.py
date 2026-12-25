"""
Orquestador reproducible del pipeline completo (Python + R).
Ejecuta secuencialmente:
  1. Ingesta OWID WUENIC (Python)
  2. Auditoría exploratoria inicial (R)
  3. Motor analítico de brechas, caídas y recuperación (Python)
  4. Resumen epidemiológico internacional (R)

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
    print(f"\n{'=' * 60}\n[PIPELINE] {label}\n{'=' * 60}")
    result = subprocess.run(cmd, cwd=PROJECT_ROOT, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"Falló el paso '{label}' (exit code {result.returncode}).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Ejecuta el pipeline reproducible Python + R.")
    parser.add_argument(
        "--skip-download",
        action="store_true",
        help="Omite la descarga desde OWID y usa los archivos existentes en data/raw/.",
    )
    args = parser.parse_args()

    py_exe = sys.executable
    rscript_exe = find_rscript()

    if not args.skip_download:
        run_step("1/4 Ingesta OWID WUENIC (Python)", [py_exe, "python/ingest/download_owid_wuenic.py"])
    else:
        print("\n[PIPELINE] Omitiendo descarga (--skip-download); usando caché en data/raw/.")

    run_step("2/4 Auditoría inicial y EDA (R)", [rscript_exe, "r/01_auditoria_eda.R"])
    run_step(
        "3/4 Motor analítico de brechas y caídas (Python)",
        [py_exe, "python/analytics/build_immunization_metrics.py"],
    )
    run_step("4/4 Resumen epidemiológico internacional (R)", [rscript_exe, "r/02_analisis_brechas_global.R"])

    print("\nPipeline completado exitosamente. Resultados en data/processed/.")


if __name__ == "__main__":
    main()
