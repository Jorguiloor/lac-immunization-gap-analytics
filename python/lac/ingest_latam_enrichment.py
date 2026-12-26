"""
Ingesta y enriquecimiento multivariado reproducible para América Latina (20 países).
Incluye caché crudo local en data/raw/lac/ con manifiesto SHA-256 y soporte --skip-download.

Fuentes integradas:
  1. WUENIC (OWID) — 9 antígenos base (1980–2025)
  2. OMS GHO API — DTP1 (niños Cero Dosis y deserción DTP1->DTP3) y MCV2 (deserción MCV1->MCV2)
  3. OWID / UN WPP — Nacimientos anuales históricos y proyectados (1980–2030)
  4. Banco Mundial WDI API — Gasto en salud (% PIB y público per cápita), PIB per cápita PPP,
     urbanización, mortalidad <5 años y población total.

Salidas en data/processed/lac/:
  - latam_enriched_panel.parquet / .csv (panel país-año 1980–2030)
  - latam_weighted_trends.csv (cobertura LATAM ponderada por nacimientos vs promedio simple 1980–2025)
  - latam_zero_dose_summary.csv (último año sin NaNs silenciosos en covariables macro, con año ref.)
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import numpy as np
import pandas as pd
import requests

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RAW_LAC_DIR = PROJECT_ROOT / "data" / "raw" / "lac"
LAC_DIR = PROJECT_ROOT / "data" / "processed" / "lac"

LATAM_ISO3 = [
    "ARG", "BOL", "BRA", "CHL", "COL", "CRI", "CUB", "DOM", "ECU", "SLV",
    "GTM", "HTI", "HND", "MEX", "NIC", "PAN", "PRY", "PER", "URY", "VEN",
]

WB_INDICATORS = {
    "health_exp_gdp": "SH.XPD.CHEX.GD.ZS",
    "gov_health_pc": "SH.XPD.GHED.PC.CD",
    "gdp_pc_ppp": "NY.GDP.PCAP.PP.KD",
    "urban_pct": "SP.URB.TOTL.IN.ZS",
    "u5_mortality": "SH.DYN.MORT",
    "pop_total": "SP.POP.TOTL",
}

OWID_BIRTHS_URL = (
    "https://ourworldindata.org/grapher/number-of-births-per-year.csv"
    "?v=1&csvType=full&useColumnShortNames=true"
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch_or_load_bytes(url: str, cache_path: Path, skip_download: bool, timeout: int = 45) -> bytes:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if skip_download and cache_path.exists():
        return cache_path.read_bytes()
    r = requests.get(
        url,
        headers={"User-Agent": "lac-immunization-gap-analytics/2.0"},
        timeout=timeout,
    )
    r.raise_for_status()
    data = r.content
    cache_path.write_bytes(data)
    return data


def load_world_bank(skip_download: bool, manifest_files: dict) -> pd.DataFrame:
    """Descarga o lee de caché los indicadores WDI del Banco Mundial (1980–2025)."""
    iso_str = ";".join(LATAM_ISO3)
    frames = []
    for col_name, ind_code in WB_INDICATORS.items():
        url = (
            f"https://api.worldbank.org/v2/country/{iso_str}/indicator/{ind_code}"
            "?format=json&per_page=2000&date=1980:2025"
        )
        cache_file = RAW_LAC_DIR / f"wb_{col_name}.json"
        raw_bytes = fetch_or_load_bytes(url, cache_file, skip_download, timeout=35)
        manifest_files[cache_file.name] = {"url": url, "sha256": sha256_bytes(raw_bytes), "bytes": len(raw_bytes)}

        payload = json.loads(raw_bytes.decode("utf-8"))
        rows = payload[1] if isinstance(payload, list) and len(payload) > 1 and payload[1] else []
        rec = [
            {
                "code": item["countryiso3code"],
                "year": int(item["date"]),
                col_name: float(item["value"]) if item["value"] is not None else np.nan,
            }
            for item in rows
            if item.get("countryiso3code") in LATAM_ISO3
        ]
        frames.append(pd.DataFrame(rec))

    out = frames[0]
    for f in frames[1:]:
        out = out.merge(f, on=["code", "year"], how="outer")
    return out


def load_who_gho(indicator: str, col_name: str, skip_download: bool, manifest_files: dict) -> pd.DataFrame:
    """Descarga o lee de caché un indicador OData de la OMS (GHO)."""
    url = f"https://ghoapi.azureedge.net/api/{indicator}"
    cache_file = RAW_LAC_DIR / f"who_{col_name.lower()}.json"
    raw_bytes = fetch_or_load_bytes(url, cache_file, skip_download, timeout=45)
    manifest_files[cache_file.name] = {"url": url, "sha256": sha256_bytes(raw_bytes), "bytes": len(raw_bytes)}

    rows = json.loads(raw_bytes.decode("utf-8")).get("value", [])
    rec = [
        {
            "code": item.get("SpatialDim"),
            "year": int(item["TimeDim"]),
            col_name: float(item["NumericValue"]),
        }
        for item in rows
        if item.get("SpatialDim") in LATAM_ISO3 and item.get("NumericValue") is not None
    ]
    df = pd.DataFrame(rec)
    if df.empty:
        return pd.DataFrame(columns=["code", "year", col_name])
    return df.groupby(["code", "year"], as_index=False)[col_name].mean()


def load_owid_births(skip_download: bool, manifest_files: dict) -> pd.DataFrame:
    """Descarga o lee de caché nacimientos anuales históricos y proyectados (1980–2030)."""
    cache_file = RAW_LAC_DIR / "owid_births.csv"
    raw_bytes = fetch_or_load_bytes(OWID_BIRTHS_URL, cache_file, skip_download, timeout=45)
    manifest_files[cache_file.name] = {
        "url": OWID_BIRTHS_URL,
        "sha256": sha256_bytes(raw_bytes),
        "bytes": len(raw_bytes),
    }

    df = pd.read_csv(io.StringIO(raw_bytes.decode("utf-8")))
    df = df[(df["code"].isin(LATAM_ISO3)) & (df["year"].between(1980, 2030))].copy()
    est_col = "births__sex_all__age_all__variant_estimates"
    proj_col = "births__sex_all__age_all__variant_medium__projected"
    df["annual_births"] = df[est_col].combine_first(df[proj_col])
    df["births_source"] = np.where(df[est_col].notna(), "UN_WPP_Estimate", "UN_WPP_Projected")
    return df[["code", "year", "annual_births", "births_source"]]


def build_weighted_regional_trends(panel: pd.DataFrame, antigens: list[str]) -> pd.DataFrame:
    """Calcula la serie anual 1980–2025 de América Latina: ponderada por nacimientos vs promedio simple."""
    hist = panel[panel["year"] <= 2025].copy()
    rows = []
    for ag in antigens:
        if ag not in hist.columns:
            continue
        sub = hist.dropna(subset=[ag, "annual_births"])
        for yr, grp in sub.groupby("year"):
            if grp["annual_births"].sum() <= 0:
                continue
            w_mean = float((grp[ag] * grp["annual_births"]).sum() / grp["annual_births"].sum())
            s_mean = float(grp[ag].mean())
            unvax = float((grp["annual_births"] * (1.0 - grp[ag] / 100.0)).sum())
            rows.append({
                "antigen": ag,
                "year": int(yr),
                "n_countries": int(len(grp)),
                "total_births": float(grp["annual_births"].sum()),
                "weighted_coverage": round(w_mean, 2),
                "simple_mean_coverage": round(s_mean, 2),
                "weighting_bias_pp": round(s_mean - w_mean, 2),
                "unvaccinated_children_est": round(unvax, 0),
            })
    return pd.DataFrame(rows).sort_values(["antigen", "year"]).reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Enriquecimiento multivariado LATAM con caché crudo.")
    parser.add_argument("--skip-download", action="store_true", help="Usa caché en data/raw/lac/ si existe.")
    args = parser.parse_args()

    LAC_DIR.mkdir(parents=True, exist_ok=True)
    RAW_LAC_DIR.mkdir(parents=True, exist_ok=True)
    manifest_files: dict = {}

    print("1/4 Cargando serie base WUENIC de América Latina...")
    latam_long = pd.read_parquet(LAC_DIR / "latam_wuenic_long.parquet")
    entity_map = latam_long[["code", "entity", "subregion_lac"]].drop_duplicates()

    wide_cov = (
        latam_long.pivot_table(index=["code", "year"], columns="antigen", values="coverage")
        .reset_index()
    )

    print("2/4 Cargando DTP1 y MCV2 (WHO GHO API / caché)...")
    dtp1_df = load_who_gho("VACCINECOVERAGE_DTP1", "DTP1", args.skip_download, manifest_files)
    mcv2_df = load_who_gho("MCV2", "MCV2", args.skip_download, manifest_files)

    print("3/4 Cargando nacimientos anuales 1980–2030 (OWID UN WPP / caché)...")
    births_df = load_owid_births(args.skip_download, manifest_files)

    print("4/4 Cargando covariables macro y salud (Banco Mundial WDI / caché)...")
    wb_df = load_world_bank(args.skip_download, manifest_files)

    manifest = {
        "updated_at_utc": datetime.now(timezone.utc).isoformat(),
        "skip_download_used": args.skip_download,
        "files": manifest_files,
    }
    (RAW_LAC_DIR / "manifest_lac.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Construir panel unificado país-año (1980–2030)
    panel = (
        births_df.merge(wide_cov, on=["code", "year"], how="outer")
        .merge(dtp1_df, on=["code", "year"], how="outer")
        .merge(mcv2_df, on=["code", "year"], how="outer")
        .merge(wb_df, on=["code", "year"], how="outer")
        .merge(entity_map, on="code", how="left")
    )
    panel = panel[panel["year"].between(1980, 2030)].sort_values(["code", "year"]).reset_index(drop=True)

    # Indicadores epidemiológicos avanzados: Cero Dosis, Deserción DTP1->DTP3 y MCV1->MCV2
    panel["zero_dose_pct"] = np.where(panel["DTP1"].notna(), np.maximum(0.0, 100.0 - panel["DTP1"]), np.nan)
    panel["dropout_dtp1_dtp3_pct"] = np.where(
        (panel["DTP1"].notna()) & (panel["DTP3"].notna()) & (panel["DTP1"] > 0),
        ((panel["DTP1"] - panel["DTP3"]) / panel["DTP1"]) * 100.0,
        np.nan,
    )
    panel["dropout_mcv1_mcv2_pct"] = np.where(
        (panel["MCV1"].notna()) & (panel["MCV2"].notna()) & (panel["MCV1"] > 0),
        ((panel["MCV1"] - panel["MCV2"]) / panel["MCV1"]) * 100.0,
        np.nan,
    )

    # Cargas absolutas estimadas de niños susceptibles / no vacunados
    for col_ag, col_out in [
        ("DTP1", "zero_dose_children_est"),
        ("DTP3", "unvaccinated_dtp3_est"),
        ("MCV1", "unvaccinated_mcv1_est"),
        ("MCV2", "unvaccinated_mcv2_est"),
    ]:
        panel[col_out] = np.where(
            panel[col_ag].notna() & panel["annual_births"].notna(),
            panel["annual_births"] * (1.0 - panel[col_ag] / 100.0),
            np.nan,
        )

    panel.to_parquet(LAC_DIR / "latam_enriched_panel.parquet", index=False)
    panel.to_csv(LAC_DIR / "latam_enriched_panel.csv", index=False)

    # Serie regional ponderada vs simple (1980–2025) para todos los antígenos + DTP1 y MCV2
    all_ags = sorted(list(latam_long["antigen"].unique()) + ["DTP1", "MCV2"])
    weighted_trends = build_weighted_regional_trends(panel, all_ags)
    weighted_trends.to_csv(LAC_DIR / "latam_weighted_trends.csv", index=False)

    # Resumen del último año observado por país sin NaNs artificiales por rezago de publicación WDI (2024 vs 2025)
    obs = panel[panel["DTP3"].notna()].sort_values(["code", "year"]).copy()
    macro_cols = ["health_exp_gdp", "gov_health_pc", "gdp_pc_ppp", "urban_pct", "u5_mortality"]

    # Guardar año del último dato de gasto en salud antes de forward-fill dentro del país
    last_macro_yr = (
        obs.dropna(subset=["health_exp_gdp"])
        .groupby("code", as_index=False)["year"]
        .max()
        .rename(columns={"year": "macro_ref_year"})
    )
    for c in macro_cols:
        obs[c] = obs.groupby("code")[c].ffill()

    latest_zd = (
        obs.groupby("code", as_index=False)
        .tail(1)
        .merge(last_macro_yr, on="code", how="left")
    )
    summary_cols = [
        "entity", "code", "subregion_lac", "year", "macro_ref_year", "annual_births",
        "DTP1", "DTP3", "MCV1", "MCV2",
        "zero_dose_pct", "dropout_dtp1_dtp3_pct", "dropout_mcv1_mcv2_pct",
        "zero_dose_children_est", "unvaccinated_dtp3_est", "unvaccinated_mcv1_est", "unvaccinated_mcv2_est",
        "health_exp_gdp", "gov_health_pc", "gdp_pc_ppp", "urban_pct", "u5_mortality",
    ]
    latest_zd = latest_zd[summary_cols].sort_values("unvaccinated_dtp3_est", ascending=False)
    latest_zd.to_csv(LAC_DIR / "latam_zero_dose_summary.csv", index=False)

    w_dtp3 = (latest_zd["DTP3"] * latest_zd["annual_births"]).sum() / latest_zd["annual_births"].sum()
    w_mcv2 = (latest_zd["MCV2"] * latest_zd["annual_births"]).sum() / latest_zd["annual_births"].sum()
    print(f"\nPanel enriquecido guardado: {len(panel)} filas | Tendencias ponderadas: {len(weighted_trends)} filas")
    print(f"LATAM 2025 ponderado por nacimientos -> DTP3: {w_dtp3:.2f}% | MCV2 (2ª dosis sarampión): {w_mcv2:.2f}%")
    print(
        f"Carga 2025 -> Sin DTP3: {latest_zd['unvaccinated_dtp3_est'].sum():,.0f} | "
        f"Cero Dosis: {latest_zd['zero_dose_children_est'].sum():,.0f} | "
        f"Sin MCV2: {latest_zd['unvaccinated_mcv2_est'].sum():,.0f}"
    )


if __name__ == "__main__":
    main()
