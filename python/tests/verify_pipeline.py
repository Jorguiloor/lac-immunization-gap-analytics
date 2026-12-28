"""
Suite automatizada de verificación multi-escala (código, integridad de esquemas y cotas matemáticas)
para lac-immunization-gap-analytics:
  - Módulo Regional América Latina (20 países, 13 artefactos)
  - Módulo Micro-Territorial CS Flavio Alfaro 001247, Manabí (8 artefactos)
"""

from __future__ import annotations

import py_compile
from pathlib import Path
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LAC_DIR = PROJECT_ROOT / "data" / "processed" / "lac"
FA_DIR = PROJECT_ROOT / "data" / "processed" / "flavio_alfaro"

EXPECTED_LATAM_20 = {
    "ARG", "BOL", "BRA", "CHL", "COL", "CRI", "CUB", "DOM", "ECU", "SLV",
    "GTM", "HTI", "HND", "MEX", "NIC", "PAN", "PRY", "PER", "URY", "VEN",
}


def check_python_syntax() -> int:
    py_files = [p for p in PROJECT_ROOT.rglob("*.py") if ".venv" not in p.parts]
    for p in py_files:
        py_compile.compile(str(p), doraise=True)
    return len(py_files)


def verify_latam_datasets() -> int:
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
        assert f.exists(), f"Archivo LATAM faltante: {f}"

    zd = pd.read_csv(LAC_DIR / "latam_zero_dose_summary.csv")
    assert set(zd["code"]) == EXPECTED_LATAM_20, f"Discrepancia ISO-3 LATAM: {set(zd['code']) ^ EXPECTED_LATAM_20}"

    for col in ["DTP1", "DTP3", "MCV1", "MCV2", "annual_births", "health_exp_gdp", "gov_health_pc", "urban_pct", "u5_mortality"]:
        assert int(zd[col].isna().sum()) == 0, f"Columna {col} contiene NaNs en latam_zero_dose_summary.csv"

    fc = pd.read_csv(LAC_DIR / "latam_forecasts_2026_2030.csv")
    eps = 1e-6
    assert (fc["lower_95"] >= -eps).all() and (fc["upper_95"] <= 100.0 + eps).all(), "Intervalos LATAM fuera de [0, 100]%"
    assert (fc["lower_95"] <= fc["lower_80"] + eps).all(), "Violación lower_95 <= lower_80"
    assert (fc["lower_80"] <= fc["point_forecast"] + eps).all(), "Violación lower_80 <= point_forecast"
    assert (fc["point_forecast"] <= fc["upper_80"] + eps).all(), "Violación point_forecast <= upper_80"
    assert (fc["upper_80"] <= fc["upper_95"] + eps).all(), "Violación upper_80 <= upper_95"
    assert (fc["year"] > fc["last_observed_year"]).all(), "Pronóstico LATAM incluye años observados"

    ens = pd.read_csv(LAC_DIR / "latam_ensemble_forecasts_2026_2030.csv")
    assert (ens["ensemble_forecast"].between(0.0, 100.0)).all(), "Ensemble LATAM fuera de [0, 100]%"

    vuln = pd.read_csv(LAC_DIR / "latam_vulnerability_index.csv")
    assert len(vuln) == 20 and vuln["vulnerability_score"].between(0.0, 100.0).all()
    return len(required_files)


def verify_flavio_alfaro_datasets() -> int:
    if not FA_DIR.exists():
        return 0

    required_fa = [
        FA_DIR / "cs_flavio_alfaro_monthly_2021_2024.csv",
        FA_DIR / "cs_flavio_alfaro_annual_2021_2025.csv",
        FA_DIR / "hospital_san_andres_comparator_2021_2025.csv",
        FA_DIR / "flavio_alfaro_demographics_2021_2027.csv",
        FA_DIR / "flavio_alfaro_density_kpis.csv",
        FA_DIR / "cs_fa_monthly_seasonality.csv",
        FA_DIR / "cs_fa_backtest_2025.csv",
        FA_DIR / "cs_fa_annual_forecast_2026_2027.csv",
        FA_DIR / "cs_fa_monthly_supply_plan_2026.csv",
        FA_DIR / "flavio_alfaro_parishes.geojson",
        FA_DIR / "flavio_alfaro_urban_rural.geojson",
        FA_DIR / "flavio_alfaro_streets.geojson",
        FA_DIR / "flavio_alfaro_health_units.csv",
        FA_DIR / "flavio_alfaro_parish_indicators.csv",
        FA_DIR / "flavio_alfaro_recintos_distance.csv",
    ]
    for f in required_fa:
        assert f.exists(), f"Archivo Flavio Alfaro faltante: {f}"

    html_leftovers = [p for p in PROJECT_ROOT.rglob("*.html") if ".venv" not in p.parts and ".git" not in p.parts]
    assert len(html_leftovers) == 0, f"Se detectaron archivos HTML no permitidos: {html_leftovers}"

    p_ind = pd.read_csv(FA_DIR / "flavio_alfaro_parish_indicators.csv")
    assert set(p_ind["dpa_parroquia"].astype(str)) == {"130550", "130551", "130552"}
    assert int(p_ind["pop_2022"].sum()) == 26415, "Suma parroquial Censo 2022 != 26,415"
    assert abs(float(p_ind["area_km2"].sum()) - 1343.43) < 0.05, "Suma área parroquial != 1,343.43 km2"

    m = pd.read_csv(FA_DIR / "cs_flavio_alfaro_monthly_2021_2024.csv")
    # 25 biológicos x 48 meses = 1,200 registros exactos tras corregir erratas MSP 2021 ('ffipv_2', 'bcg_364_dias', 'hb_ 24 horas')
    assert len(m) == 1200, f"Se esperaban 1,200 filas mensuales (25 vacunas x 48 meses), encontradas: {len(m)}"
    assert set(m["unicodigo"].astype(str).str.zfill(6)) == {"001247"}
    assert (m["doses"] >= 0).all()

    k = pd.read_csv(FA_DIR / "flavio_alfaro_density_kpis.csv")
    assert list(k["year"]) == [2021, 2022, 2023, 2024, 2025]
    assert k["fIPV_2"].loc[k["year"] == 2021].notna().all(), "fIPV_2 en 2021 sigue nulo"
    assert (k["density_hab_km2"].between(19.0, 21.0)).all()
    assert (k["cs_share_of_canton_doses_pct"] > 85.0).all()

    fc = pd.read_csv(FA_DIR / "cs_fa_annual_forecast_2026_2027.csv")
    assert (fc["lower_95"] <= fc["lower_80"]).all()
    assert (fc["lower_80"] <= fc["point_doses"]).all()
    assert (fc["point_doses"] <= fc["upper_80"]).all()
    assert (fc["upper_80"] <= fc["upper_95"]).all()

    return len(required_fa)


def main() -> None:
    n_py = check_python_syntax()
    n_lac = verify_latam_datasets()
    n_fa = verify_flavio_alfaro_datasets()
    print(
        f"[VERIFICACIÓN MULTI-ESCALA OK] {n_py} scripts Python compilados | "
        f"{n_lac} artefactos LATAM + {n_fa} artefactos CS Flavio Alfaro validados matemáticamente."
    )


if __name__ == "__main__":
    main()
