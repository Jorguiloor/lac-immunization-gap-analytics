"""
Módulo de filtrado para América Latina (20 países soberanos).
Genera una carpeta dedicada en data/processed/lac/ para el dashboard gráfico
y el modelo de proyección a largo plazo (2026–2030).
"""

from __future__ import annotations

from pathlib import Path
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
LAC_DIR = PROCESSED_DIR / "lac"

# 20 países de América Latina (definición estándar CEPAL / OPS)
LATAM_ISO3 = {
    "ARG": "South America",
    "BOL": "South America",
    "BRA": "South America",
    "CHL": "South America",
    "COL": "South America",
    "CRI": "Central America",
    "CUB": "Latin Caribbean",
    "DOM": "Latin Caribbean",
    "ECU": "South America",
    "SLV": "Central America",
    "GTM": "Central America",
    "HTI": "Latin Caribbean",
    "HND": "Central America",
    "MEX": "North/Central America",
    "NIC": "Central America",
    "PAN": "Central America",
    "PRY": "South America",
    "PER": "South America",
    "URY": "South America",
    "VEN": "South America",
}

BENCHMARK_ENTITIES = [
    "Latin America and the Caribbean (UNICEF)",
    "Americas (WHO)",
    "South America",
    "World",
]


def main() -> None:
    LAC_DIR.mkdir(parents=True, exist_ok=True)

    long_df = pd.read_parquet(PROCESSED_DIR / "wuenic_long.parquet")
    scorecard_df = pd.read_csv(PROCESSED_DIR / "country_antigen_scorecard.csv")

    # Filtrar solo los 20 países de América Latina
    latam_long = long_df[long_df["code"].isin(LATAM_ISO3)].copy()
    latam_long["subregion_lac"] = latam_long["code"].map(LATAM_ISO3)

    latam_scorecard = scorecard_df[scorecard_df["code"].isin(LATAM_ISO3)].copy()
    latam_scorecard["subregion_lac"] = latam_scorecard["code"].map(LATAM_ISO3)

    # Guardar benchmarks regionales/globales por separado para referencia en gráficos
    benchmarks_long = long_df[long_df["entity"].isin(BENCHMARK_ENTITIES)].copy()

    latam_long.to_parquet(LAC_DIR / "latam_wuenic_long.parquet", index=False)
    latam_long.to_csv(LAC_DIR / "latam_wuenic_long.csv", index=False)
    latam_scorecard.to_csv(LAC_DIR / "latam_scorecard.csv", index=False)
    benchmarks_long.to_csv(LAC_DIR / "latam_benchmarks.csv", index=False)

    print(
        f"Filtrado América Latina completado: {latam_long['code'].nunique()} países | "
        f"{len(latam_long)} filas -> {LAC_DIR}"
    )


if __name__ == "__main__":
    main()
