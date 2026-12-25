"""
Fase 2: Motor Analítico Epidemiológico (Alcance Internacional).
Transforma el dataset crudo WUENIC (OWID) en series tidy con métricas operativas
de salud pública: brechas IA2030, caídas interanuales (YoY), alertas de retroceso
y recuperación post-pandemia (2019 vs. valle 2020-2022 vs. último año disponible).
"""

from __future__ import annotations

import json
from pathlib import Path
import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RAW_CSV = PROJECT_ROOT / "data" / "raw" / "vaccination-coverage-who-unicef.csv"
RAW_META = PROJECT_ROOT / "data" / "raw" / "vaccination-coverage-who-unicef.metadata.json"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"

ANTIGEN_LABELS = {
    "coverage__antigen_dtpcv3": ("DTP3", "Diphtheria-Tetanus-Pertussis (3rd dose)", 90.0),
    "coverage__antigen_mcv1": ("MCV1", "Measles-Containing Vaccine (1st dose)", 95.0),
    "coverage__antigen_pol3": ("Pol3", "Polio (3rd dose)", 90.0),
    "coverage__antigen_rcv1": ("RCV1", "Rubella-Containing Vaccine (1st dose)", 90.0),
    "coverage__antigen_hepb3": ("HepB3", "Hepatitis B (3rd dose)", 90.0),
    "coverage__antigen_hib3": ("Hib3", "Haemophilus influenzae type b (3rd dose)", 90.0),
    "coverage__antigen_rotac": ("RotaC", "Rotavirus (completed series)", 90.0),
    "coverage__antigen_pcvc": ("PCVc", "Pneumococcal Conjugate (final dose)", 90.0),
    "coverage__antigen_ipv1": ("IPV1", "Inactivated Polio Vaccine (1st dose)", 90.0),
}


def classify_entity(entity: str, code: object) -> str:
    """Clasifica cada entidad en país soberano/territorio o tipo de agregado internacional."""
    if pd.notna(code) and isinstance(code, str) and len(code) == 3 and not code.startswith("OWID_"):
        return "country"
    if entity == "World":
        return "global"
    if entity.endswith("(WHO)"):
        return "who_region"
    if entity.endswith("(UNICEF)"):
        return "unicef_region"
    if "income" in entity.lower():
        return "income_group"
    return "continent"


def classify_recovery(cov_2019: float, cov_latest: float, latest_year: int) -> str:
    """Clasifica la recuperación post-COVID-19 respecto a la línea base 2019."""
    if latest_year <= 2019 or pd.isna(cov_2019) or pd.isna(cov_latest):
        return "No 2019 Baseline"
    diff = cov_latest - cov_2019
    if diff >= 0:
        return "Recovered / Above 2019"
    if diff >= -3:
        return "Near Baseline (-3 to 0 pp)"
    return "Lagging / Deteriorating (<-3 pp)"


def main() -> None:
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(RAW_CSV)
    meta = json.loads(RAW_META.read_text(encoding="utf-8"))

    df["entity_type"] = [classify_entity(e, c) for e, c in zip(df["entity"], df["code"])]
    antigen_cols = [c for c in df.columns if c.startswith("coverage__antigen_")]

    long_df = df.melt(
        id_vars=["entity", "code", "entity_type", "year"],
        value_vars=antigen_cols,
        var_name="antigen_col",
        value_name="coverage",
    ).dropna(subset=["coverage"]).copy()

    long_df["year"] = long_df["year"].astype(int)
    long_df["coverage"] = long_df["coverage"].astype(float)

    # Enriquecer con metadatos operativos
    long_df["antigen"] = long_df["antigen_col"].map(lambda c: ANTIGEN_LABELS[c][0])
    long_df["antigen_name"] = long_df["antigen_col"].map(lambda c: ANTIGEN_LABELS[c][1])
    long_df["ia2030_target"] = long_df["antigen_col"].map(lambda c: ANTIGEN_LABELS[c][2])
    long_df["owid_title"] = long_df["antigen_col"].map(
        lambda c: meta.get("columns", {}).get(c, {}).get("titleShort", "")
    )

    long_df = long_df.sort_values(["entity", "antigen", "year"]).reset_index(drop=True)

    # Métricas de brecha y variación interanual respetando continuidad temporal exacta
    grp = long_df.groupby(["entity", "antigen"], sort=False)
    long_df["prev_year"] = grp["year"].shift(1)
    long_df["prev_coverage"] = grp["coverage"].shift(1)
    is_consecutive = (long_df["year"] - long_df["prev_year"]) == 1

    long_df["yoy_delta"] = np.where(
        is_consecutive, long_df["coverage"] - long_df["prev_coverage"], np.nan
    )
    long_df["prev_yoy_delta"] = grp["yoy_delta"].shift(1)
    long_df["gap_to_target"] = np.maximum(0.0, long_df["ia2030_target"] - long_df["coverage"])
    long_df["meets_ia2030"] = long_df["coverage"] >= long_df["ia2030_target"]

    # Clasificación de alertas de retroceso
    conditions = [
        long_df["yoy_delta"] <= -5.0,
        long_df["yoy_delta"] <= -3.0,
        (long_df["yoy_delta"] < 0.0) & (long_df["prev_yoy_delta"] < 0.0),
        long_df["yoy_delta"] < 0.0,
    ]
    choices = [
        "Critical Drop (<=-5 pp)",
        "Moderate Drop (-5 to -3 pp)",
        "Sustained Decline (>=2 yrs)",
        "Minor Dip (-3 to 0 pp)",
    ]
    long_df["alert_level"] = np.select(conditions, choices, default="Stable or Gain")

    long_out_cols = [
        "entity", "code", "entity_type", "year", "antigen", "antigen_col",
        "antigen_name", "coverage", "ia2030_target", "gap_to_target",
        "meets_ia2030", "yoy_delta", "alert_level",
    ]
    long_clean = long_df[long_out_cols]
    long_clean.to_parquet(PROCESSED_DIR / "wuenic_long.parquet", index=False)
    long_clean.to_csv(PROCESSED_DIR / "wuenic_long.csv", index=False)

    # Scorecard del último año disponible por entidad x antígeno
    latest = (
        long_clean.sort_values("year")
        .groupby(["entity", "code", "entity_type", "antigen", "antigen_name", "ia2030_target"], dropna=False)
        .tail(1)
        .rename(columns={
            "year": "latest_year",
            "coverage": "latest_coverage",
            "gap_to_target": "latest_gap",
            "meets_ia2030": "latest_meets_ia2030",
            "yoy_delta": "latest_yoy_delta",
            "alert_level": "latest_alert_level",
        })
    )

    cov_2019 = (
        long_clean[long_clean["year"] == 2019][["entity", "antigen", "coverage"]]
        .rename(columns={"coverage": "cov_2019"})
    )
    trough_20_22 = (
        long_clean[long_clean["year"].between(2020, 2022)]
        .groupby(["entity", "antigen"], as_index=False)["coverage"]
        .min()
        .rename(columns={"coverage": "min_cov_2020_2022"})
    )

    scorecard = (
        latest.merge(cov_2019, on=["entity", "antigen"], how="left")
        .merge(trough_20_22, on=["entity", "antigen"], how="left")
    )
    scorecard["delta_vs_2019"] = scorecard["latest_coverage"] - scorecard["cov_2019"]
    scorecard["recovery_status"] = [
        classify_recovery(c19, clat, yr)
        for c19, clat, yr in zip(
            scorecard["cov_2019"], scorecard["latest_coverage"], scorecard["latest_year"]
        )
    ]

    scorecard = scorecard.sort_values(["entity_type", "antigen", "latest_gap"], ascending=[True, True, False])
    scorecard.to_csv(PROCESSED_DIR / "country_antigen_scorecard.csv", index=False)

    print(f"Series tidy guardadas: {len(long_clean)} filas -> data/processed/wuenic_long.parquet")
    print(f"Scorecard generado: {len(scorecard)} pares entidad-antígeno -> data/processed/country_antigen_scorecard.csv")


if __name__ == "__main__":
    main()
