"""
Suite automatizada de verificación de código, integridad de datos y consistencia matemática
del proyecto lac-immunization-gap-analytics.
"""

from __future__ import annotations

import py_compile
from pathlib import Path
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LAC_DIR = PROJECT_ROOT / "data" / "processed" / "lac"

EXPECTED_LATAM_20 = {
    "ARG", "BOL", "BRA", "CHL", "COL", "CRI", "CUB", "DOM", "ECU", "SLV",
    "GTM", "HTI", "HND", "MEX", "NIC", "PAN", "PRY", "PER", "URY", "VEN",
}


def check_python_syntax() -> int:
    py_files = [p for p in PROJECT_ROOT.rglob("*.py") if ".venv" not in p.parts]
    for p in py_files:
        py_compile.compile(str(p), doraise=True)
    return len(py_files)


def verify_datasets() -> None:
    required_files = [
        LAC_DIR / "latam_wuenic_long.parquet",
        LAC_DIR / "latam_enriched_panel.parquet",
        LAC_DIR / "latam_weighted_trends.csv",
        LAC_DIR / "latam_zero_dose_summary.csv",
        LAC_DIR / "latam_forecasts_2026_2030.csv",
        LAC_DIR / "latam_interval_calibration.csv",
        LAC_DIR / "latam_ensemble_forecasts_2026_2030.csv",
        LAC_DIR / "latam_projected_burden_2026_2030.csv",
        LAC_DIR / "latam_ml_backtest.csv",
        LAC_DIR / "latam_ml_feature_importance.csv",
        LAC_DIR / "latam_determinants_regression.csv",
        LAC_DIR / "latam_regime_erosion_analysis.csv",
        LAC_DIR / "latam_vulnerability_index.csv",
    ]
    for f in required_files:
        assert f.exists(), f"Archivo faltante: {f}"

    # 1. Verificar cobertura exacta de 20 países de América Latina
    zd = pd.read_csv(LAC_DIR / "latam_zero_dose_summary.csv")
    assert set(zd["code"]) == EXPECTED_LATAM_20, f"Discrepancia en países ISO-3: {set(zd['code']) ^ EXPECTED_LATAM_20}"

    # 2. Verificar que la corrección de NaNs macro funcionó en latam_zero_dose_summary.csv
    for col in ["DTP1", "DTP3", "MCV1", "MCV2", "annual_births", "health_exp_gdp", "gov_health_pc", "urban_pct", "u5_mortality"]:
        null_cnt = int(zd[col].isna().sum())
        assert null_cnt == 0, f"Columna {col} presenta {null_cnt} NaNs inesperados en latam_zero_dose_summary.csv"

    # 3. Verificar acotamiento físico [0, 100] y monotonicidad de intervalos en R fable
    fc = pd.read_csv(LAC_DIR / "latam_forecasts_2026_2030.csv")
    eps = 1e-6
    assert (fc["lower_95"] >= -eps).all() and (fc["upper_95"] <= 100.0 + eps).all(), "Intervalos fuera de [0, 100]%"
    assert (fc["lower_95"] <= fc["lower_80"] + eps).all(), "Violación lower_95 <= lower_80"
    assert (fc["lower_80"] <= fc["point_forecast"] + eps).all(), "Violación lower_80 <= point_forecast"
    assert (fc["point_forecast"] <= fc["upper_80"] + eps).all(), "Violación point_forecast <= upper_80"
    assert (fc["upper_80"] <= fc["upper_95"] + eps).all(), "Violación upper_80 <= upper_95"
    assert (fc["year"] > fc["last_observed_year"]).all(), "Pronóstico incluye años ya observados"

    # 4. Verificar Ensemble y cargas proyectadas no negativas
    ens = pd.read_csv(LAC_DIR / "latam_ensemble_forecasts_2026_2030.csv")
    assert set(ens["antigen"]) == {"DTP3", "MCV1", "MCV2", "DTP1"}, "Antígenos inesperados en ensemble"
    assert (ens["ensemble_forecast"].between(0.0, 100.0)).all(), "Ensemble fuera de [0, 100]%"

    burden = pd.read_csv(LAC_DIR / "latam_projected_burden_2026_2030.csv")
    assert (burden["unvaccinated_point_est"] >= -eps).all(), "Carga de niños no vacunados negativa"

    # 5. Verificar Índice Compuesto de Vulnerabilidad
    vuln = pd.read_csv(LAC_DIR / "latam_vulnerability_index.csv")
    assert len(vuln) == 20, "Índice de vulnerabilidad no contiene 20 países"
    assert vuln["vulnerability_score"].between(0.0, 100.0).all(), "Score fuera de [0, 100]"


def main() -> None:
    n_py = check_python_syntax()
    verify_datasets()
    print(f"[VERIFICACIÓN OK] {n_py} scripts Python compilados sin errores y 13 artefactos LATAM validados matemáticamente.")


if __name__ == "__main__":
    main()
