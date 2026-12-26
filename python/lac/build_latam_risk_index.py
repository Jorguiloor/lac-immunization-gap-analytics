"""
Construcción del Índice Compuesto de Vulnerabilidad Vacunal y Tipología Operativa OPS/PAHO
para los 20 países de América Latina.

Integra 5 dimensiones epidemiológicas verificables:
  1. Brecha de acceso inicial (Cero Dosis = 100 - DTP1)
  2. Falla de retención del esquema primario (Deserción DTP1 -> DTP3)
  3. Riesgo de brote de sarampión (Brecha MCV1 y MCV2 respecto a 95%)
  4. Erosión estructural de mediano plazo (Pendiente lineal DTP3 2015–2025 y cambio pre-COVID 2015->2019)
  5. Magnitud demográfica y trayectoria proyectada a 2030

Salida:
  - data/processed/lac/latam_vulnerability_index.csv
"""

from __future__ import annotations

from pathlib import Path
import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LAC_DIR = PROJECT_ROOT / "data" / "processed" / "lac"


def compute_slope(years: np.ndarray, values: np.ndarray) -> float:
    """Pendiente anual por mínimos cuadrados ordinarios (p.p. por año)."""
    mask = ~np.isnan(values)
    if mask.sum() < 3:
        return np.nan
    x = years[mask].astype(float)
    y = values[mask].astype(float)
    slope, _ = np.polyfit(x, y, 1)
    return float(slope)


def classify_paho_tier(row: pd.Series) -> str:
    """Clasifica cada país en una tipología operativa de intervención de salud pública."""
    zd = row["zero_dose_pct"]
    drop_dtp = row["dropout_dtp1_dtp3_pct"]
    dtp3 = row["DTP3_2025"]
    mcv2 = row["MCV2_2025"]

    if zd >= 15.0 and (drop_dtp >= 8.0 or dtp3 < 75.0):
        return "Tier 1: Crisis Dual (Acceso + Retención)"
    if zd >= 10.0 and drop_dtp < 8.0:
        return "Tier 2: Brecha de Acceso Inicial (Cero Dosis)"
    if drop_dtp >= 8.0:
        return "Tier 3: Falla de Retención / Deserción Primaria"
    if dtp3 < 90.0 or mcv2 < 95.0:
        return "Tier 4: Brecha Moderada o 2ª Dosis Sarampión (MCV2)"
    return "Tier 5: Desempeño Sólido Integral (IA2030)"


def minmax_clip(series: pd.Series, low: float, high: float) -> pd.Series:
    """Normaliza un indicador de riesgo en escala [0, 100] con umbrales epidemiológicos fijos."""
    return np.clip((series - low) / (high - low), 0.0, 1.0) * 100.0


def main() -> None:
    panel = pd.read_parquet(LAC_DIR / "latam_enriched_panel.parquet")
    zd = pd.read_csv(LAC_DIR / "latam_zero_dose_summary.csv")
    fc_path = LAC_DIR / "latam_forecasts_2026_2030.csv"
    fc = pd.read_csv(fc_path) if fc_path.exists() else pd.DataFrame()

    # Extraer hitos de cambio de régimen para DTP3: 2015 (pico regional), 2019 (pre-COVID), 2022 (post-COVID), 2025
    piv_dtp3 = (
        panel[panel["year"].isin([2015, 2019, 2022, 2025])]
        .pivot(index="code", columns="year", values="DTP3")
        .rename(columns={2015: "DTP3_2015", 2019: "DTP3_2019", 2022: "DTP3_2022", 2025: "DTP3_2025_chk"})
        .reset_index()
    )

    slopes = []
    sub_15_25 = panel[panel["year"].between(2015, 2025)]
    for code, grp in sub_15_25.groupby("code"):
        slopes.append({
            "code": code,
            "slope_dtp3_2015_2025": round(compute_slope(grp["year"].to_numpy(), grp["DTP3"].to_numpy()), 3),
            "slope_mcv1_2015_2025": round(compute_slope(grp["year"].to_numpy(), grp["MCV1"].to_numpy()), 3),
        })
    slopes_df = pd.DataFrame(slopes)

    out = (
        zd.rename(columns={"DTP3": "DTP3_2025", "MCV1": "MCV1_2025", "MCV2": "MCV2_2025", "DTP1": "DTP1_2025"})
        .merge(piv_dtp3[["code", "DTP3_2015", "DTP3_2019", "DTP3_2022"]], on="code", how="left")
        .merge(slopes_df, on="code", how="left")
    )

    out["pre_covid_erosion_2015_2019"] = out["DTP3_2019"] - out["DTP3_2015"]
    out["covid_drop_2019_2022"] = out["DTP3_2022"] - out["DTP3_2019"]
    out["post_covid_rebound_2022_2025"] = out["DTP3_2025"] - out["DTP3_2022"]
    out["gap_dtp3_90"] = np.maximum(0.0, 90.0 - out["DTP3_2025"])
    out["gap_mcv1_95"] = np.maximum(0.0, 95.0 - out["MCV1_2025"])
    out["gap_mcv2_95"] = np.maximum(0.0, 95.0 - out["MCV2_2025"])

    if not fc.empty:
        fc_2030 = (
            fc[(fc["year"] == 2030) & (fc["antigen"].isin(["DTP3", "MCV1"]))]
            .pivot(index="code", columns="antigen", values="point_forecast")
            .rename(columns={"DTP3": "proj_DTP3_2030", "MCV1": "proj_MCV1_2030"})
            .reset_index()
        )
        out = out.merge(fc_2030, on="code", how="left")
    else:
        out["proj_DTP3_2030"] = np.nan
        out["proj_MCV1_2030"] = np.nan

    # Índice Compuesto de Vulnerabilidad Vacunal (0 = mínimo riesgo, 100 = riesgo crítico)
    # Ponderación explícita:
    #   30% Acceso (Cero Dosis 0–40%)
    #   20% Retención primaria (Deserción DTP1->DTP3 0–25%)
    #   25% Susceptibilidad a sarampión (Promedio brecha MCV1 y MCV2 0–35 p.p.)
    #   15% Tendencia estructural 2015–2025 (pendiente -3 a +1 p.p./año invertida)
    #   10% Brecha proyectada DTP3 a 2030 (0–40 p.p.)
    s_access = minmax_clip(out["zero_dose_pct"].fillna(0), 0.0, 40.0)
    s_retention = minmax_clip(out["dropout_dtp1_dtp3_pct"].fillna(0), 0.0, 25.0)
    s_measles = minmax_clip(0.5 * out["gap_mcv1_95"] + 0.5 * out["gap_mcv2_95"].fillna(out["gap_mcv1_95"]), 0.0, 35.0)
    s_trend = minmax_clip(-out["slope_dtp3_2015_2025"].fillna(0), -1.0, 3.0)
    gap_2030 = np.maximum(0.0, 90.0 - out["proj_DTP3_2030"].fillna(out["DTP3_2025"]))
    s_proj = minmax_clip(gap_2030, 0.0, 40.0)

    out["vulnerability_score"] = np.round(
        0.30 * s_access + 0.20 * s_retention + 0.25 * s_measles + 0.15 * s_trend + 0.10 * s_proj,
        1,
    )
    out["paho_action_tier"] = out.apply(classify_paho_tier, axis=1)
    out = out.sort_values("vulnerability_score", ascending=False).reset_index(drop=True)
    out["regional_risk_rank"] = np.arange(1, len(out) + 1)

    out.to_csv(LAC_DIR / "latam_vulnerability_index.csv", index=False)
    print("=== TOP 10 PAÍSES EN ÍNDICE DE VULNERABILIDAD VACUNAL LATAM ===")
    print(
        out[[
            "regional_risk_rank", "entity", "vulnerability_score",
            "DTP3_2025", "MCV2_2025", "zero_dose_pct", "dropout_dtp1_dtp3_pct", "paho_action_tier"
        ]].head(10).to_string(index=False)
    )


if __name__ == "__main__":
    main()
