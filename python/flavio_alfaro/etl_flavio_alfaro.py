"""
Módulo Micro-Territorial: ETL Histórico (2021–2025) y Análisis de Densidad Poblacional
para el Centro de Salud Tipo B Flavio Alfaro (unicodigo 001247, Manabí, Ecuador).

Lee en modo SOLO LECTURA los archivos originales del MSP Ecuador en:
  data/Flavio Alfaro Data/ (2021.zip, 2022.zip, 2023.zip, 2024.zip, 2025.rar)

Mejoras de verificación e ingeniería de datos implementadas:
1. Indexación exacta por coordenada XML de celda Excel (evita corrimiento en filas dispersas).
2. Corrección de variantes/erratas de encabezados MSP 2021 ('hb_ 24 horas', 'bcg_364_dias', 'ffipv_2').
3. Separación entre dosis físicas totales y dosis comparables interanuales (controlando la transición
   nacional 2025 de Pentavalente + fIPV separado -> Hexavalente combinado).
4. Modelado demográfico y de densidad poblacional (INEC Censos 2010 y 2022: 26,415 hab, 1,343.43 km²,
   19.66 hab/km², 68.5% rural dispersa, radio equivalente 20.68 km) y cruce contra el benchmark
   nacional WUENIC de Ecuador.
"""

from __future__ import annotations

import io
import math
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE_DIR = PROJECT_ROOT / "data" / "Flavio Alfaro Data"
OUT_DIR = PROJECT_ROOT / "data" / "processed" / "flavio_alfaro"
LAC_PANEL_PATH = PROJECT_ROOT / "data" / "processed" / "lac" / "latam_enriched_panel.parquet"

MONTH_MAP = {
    "ENERO": 1, "FEBRERO": 2, "MARZO": 3, "ABRIL": 4,
    "MAYO": 5, "JUNIO": 6, "JULIO": 7, "AGOSTO": 8,
    "SEPTIEMBRE": 9, "SETIEMBRE": 9, "OCTUBRE": 10, "NOVIEMBRE": 11, "DICIEMBRE": 12,
}

# Incluye todas las variantes reales de nombres de columnas detectadas en auditoría 2021–2024
WIDE_VACCINE_ALIASES: dict[str, tuple[str, str]] = {
    "bcg_24": ("BCG_24h", "menor de 1 año"),
    "bcg_365": ("BCG_365d", "menor de 1 año"),
    "bcg_364_dias": ("BCG_365d", "menor de 1 año"),
    "hb_24": ("HB_Cero", "menor de 1 año"),
    "hb_24_horas": ("HB_Cero", "menor de 1 año"),
    "rota_1": ("Rotavirus_1", "menor de 1 año"),
    "rota_2": ("Rotavirus_2", "menor de 1 año"),
    "fipv_1": ("fIPV_1", "menor de 1 año"),
    "fipv_2": ("fIPV_2", "menor de 1 año"),
    "ffipv_2": ("fIPV_2", "menor de 1 año"),
    "neumo_1": ("Neumococo_1", "menor de 1 año"),
    "neumo_2": ("Neumococo_2", "menor de 1 año"),
    "neumo_3": ("Neumococo_3", "menor de 1 año"),
    "penta_1": ("Penta_Hexa_1", "menor de 1 año"),
    "penta_2": ("Penta_Hexa_2", "menor de 1 año"),
    "penta_3": ("Penta_Hexa_3", "menor de 1 año"),
    "bopv_3": ("bOPV_3", "menor de 1 año"),
    "srp_1": ("SRP_1", "12 a 23 meses"),
    "srp_2": ("SRP_2", "12 a 23 meses"),
    "fa": ("Fiebre_Amarilla", "12 a 23 meses"),
    "varicela": ("Varicela", "12 a 23 meses"),
    "bopv_4": ("bOPV_4", "12 a 23 meses"),
    "dpt_4": ("DPT_4", "12 a 23 meses"),
    "bopv_5": ("bOPV_5", "5 años"),
    "dpt_5": ("DPT_5", "5 años"),
    "hpv_9a_1d": ("VPH_1", "9 años"),
    "hpv_9a_2d": ("VPH_2", "9 años"),
    "dt_3": ("dT_Adulto", "15 años"),
}

# Parámetros demográficos oficiales INEC — Cantón Flavio Alfaro (Manabí)
INEC_CENSUS_2010 = 25004
INEC_CENSUS_2022 = 26415
INEC_URBAN_2022 = 8312
CANTON_AREA_KM2 = 1343.43
EQUIV_CATCHMENT_RADIUS_KM = round(math.sqrt(CANTON_AREA_KM2 / math.pi), 2)
ANNUAL_GROWTH_RATE = (INEC_CENSUS_2022 / INEC_CENSUS_2010) ** (1.0 / 12.0) - 1.0
# Tasa bruta de natalidad referencial cantonal/Manabí rural (por 1,000 hab) para estimar cohorte <1 año
EST_CRUDE_BIRTH_RATE_PER_1000 = 15.8


def normalize_col_name(col: str) -> str:
    """Normaliza espacios múltiples, saltos de línea y mayúsculas en encabezados Excel MSP."""
    cleaned = re.sub(r"[\s_]+", "_", col.strip().lower()).strip("_")
    return cleaned


def _col_idx_from_ref(ref: str) -> int:
    idx = 0
    for ch in ref:
        if ch.isalpha():
            idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
        else:
            break
    return idx - 1


def read_xlsx_filtered_from_bytes(xlsx_bytes: bytes, target_codes: set[str]) -> tuple[list[str], list[list[str]]]:
    """Lee un archivo .xlsx en memoria respetando coordenadas XML y filtrando unicodigos."""
    ns = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as xz:
        ss: list[str] = []
        if "xl/sharedStrings.xml" in xz.namelist():
            ss_xml = ET.fromstring(xz.read("xl/sharedStrings.xml"))
            for si in ss_xml.findall(".//main:si", ns):
                ss.append("".join(t.text or "" for t in si.findall(".//main:t", ns)))

        s1_xml = ET.fromstring(xz.read("xl/worksheets/sheet1.xml"))
        header: list[str] = []
        rows_out: list[list[str]] = []

        for idx, row in enumerate(s1_xml.findall(".//main:row", ns)):
            row_map: dict[int, str] = {}
            max_col = -1
            for c in row.findall("main:c", ns):
                col_i = _col_idx_from_ref(c.attrib.get("r", "A1"))
                max_col = max(max_col, col_i)
                t = c.attrib.get("t")
                v = c.find("main:v", ns)
                if v is None or v.text is None:
                    row_map[col_i] = ""
                elif t == "s":
                    row_map[col_i] = ss[int(v.text)]
                else:
                    row_map[col_i] = v.text

            if idx == 0:
                header = [row_map.get(i, "").strip() for i in range(max_col + 1)]
            else:
                vals = [row_map.get(i, "") for i in range(len(header))]
                if any(str(x).strip().zfill(6) in target_codes or str(x).strip() in target_codes for x in vals[:3]):
                    rows_out.append(vals)
    return header, rows_out


def parse_wide_year(year: int, xlsx_bytes: bytes) -> pd.DataFrame:
    """Normaliza los archivos anchos mensuales 2021–2024 recuperando las 25 columnas de biológicos."""
    header, rows = read_xlsx_filtered_from_bytes(xlsx_bytes, {"001247", "001413"})
    norm_header = [normalize_col_name(h) for h in header]
    df = pd.DataFrame(rows, columns=norm_header).rename(columns={"uni_codigo": "unicodigo", "uni_nombre": "uninombre"})
    df["year"] = year
    df["unicodigo"] = df["unicodigo"].astype(str).str.strip().str.zfill(6)
    df["uninombre"] = df["uninombre"].astype(str).str.strip()
    df["mes_num"] = df["mes"].astype(str).str.strip().str.upper().map(MONTH_MAP)
    df["date"] = pd.to_datetime(dict(year=df["year"], month=df["mes_num"], day=1))

    matched_std_vaccines = set()
    long_rows = []
    for raw_col, (std_vac, age_grp) in WIDE_VACCINE_ALIASES.items():
        if raw_col not in df.columns or std_vac in matched_std_vaccines:
            continue
        matched_std_vaccines.add(std_vac)
        vals = pd.to_numeric(df[raw_col], errors="coerce").fillna(0).astype(int)
        for (_, r), v in zip(df.iterrows(), vals):
            long_rows.append({
                "year": year,
                "month": int(r["mes_num"]),
                "date": r["date"],
                "unicodigo": r["unicodigo"],
                "establecimiento": r["uninombre"],
                "vaccine": std_vac,
                "age_group": age_grp,
                "doses": int(v),
            })
    return pd.DataFrame(long_rows)


def parse_2025_rar(rar_path: Path) -> pd.DataFrame:
    """Extrae temporalmente 2025.rar (solo lectura) y normaliza su formato largo anual."""
    rar_exe = shutil.which("Rar") or r"C:\Program Files\WinRAR\Rar.exe"
    if not Path(rar_exe).exists():
        raise FileNotFoundError(f"No se encontró Rar.exe para leer {rar_path}")

    with tempfile.TemporaryDirectory() as tmpdir:
        subprocess.run([rar_exe, "x", "-o+", str(rar_path), tmpdir], check=True, stdout=subprocess.DEVNULL)
        xlsx_files = list(Path(tmpdir).rglob("*.xlsx"))
        if not xlsx_files:
            raise FileNotFoundError("No se encontró archivo .xlsx dentro de 2025.rar")
        xlsx_bytes = xlsx_files[0].read_bytes()

    header, rows = read_xlsx_filtered_from_bytes(xlsx_bytes, {"001247", "001413"})
    norm_header = [normalize_col_name(h) for h in header]
    df = pd.DataFrame(rows, columns=norm_header)
    df["unicodigo"] = df["unicodigo"].astype(str).str.strip().str.zfill(6)
    df["uninombre"] = df["uninombre"].astype(str).str.strip()
    df["numero_dosis"] = pd.to_numeric(df["numero_dosis"], errors="coerce").fillna(0).astype(int)
    df["vacdosis"] = df["vacdosis"].astype(str).str.strip()
    df["nombre_vacuna"] = df["nombre_vacuna"].astype(str).str.strip()
    pop_col = "población" if "población" in df.columns else [c for c in df.columns if c.startswith("poblaci")][0]
    df["age_group"] = df[pop_col].astype(str).str.strip()

    mapping = {
        ("BCG", "1"): "BCG_Total",
        ("HB Cero", "1"): "HB_Cero",
        ("Hexavalente", "1"): "Penta_Hexa_1",
        ("Hexavalente", "2"): "Penta_Hexa_2",
        ("Hexavalente", "3"): "Penta_Hexa_3",
        ("Neumococo", "1"): "Neumococo_1",
        ("Neumococo", "2"): "Neumococo_2",
        ("Neumococo", "3"): "Neumococo_3",
        ("Rotavirus", "1"): "Rotavirus_1",
        ("Rotavirus", "2"): "Rotavirus_2",
        ("bOPV", "3"): "bOPV_3",
        ("bOPV", "4"): "bOPV_4",
        ("bOPV", "5"): "bOPV_5",
        ("DPT", "4"): "DPT_4",
        ("DPT", "5"): "DPT_5",
        ("SRP", "1"): "SRP_1",
        ("SRP", "2"): "SRP_2",
        ("Fiebre Amarilla Completo", "1"): "Fiebre_Amarilla",
        ("Varicela", "1"): "Varicela",
        ("VPH", "1"): "VPH_1",
        ("dT Adulto", "1"): "dT_Adulto",
        ("TDAP", "1"): "TDAP_Embarazadas",
    }
    df["vaccine"] = [mapping.get((nv, vd), f"{nv}_{vd}") for nv, vd in zip(df["nombre_vacuna"], df["vacdosis"])]
    return pd.DataFrame({
        "year": 2025,
        "unicodigo": df["unicodigo"],
        "establecimiento": df["uninombre"],
        "vaccine": df["vaccine"],
        "age_group": df["age_group"],
        "doses": df["numero_dosis"],
    })


def build_population_table() -> pd.DataFrame:
    """Genera serie demográfica, de densidad territorial y cohorte infantil estimada (2021–2027)."""
    rows = []
    urban_share = INEC_URBAN_2022 / INEC_CENSUS_2022
    for yr in range(2021, 2028):
        pop = INEC_CENSUS_2022 * ((1.0 + ANNUAL_GROWTH_RATE) ** (yr - 2022))
        infant_cohort = round(pop * (EST_CRUDE_BIRTH_RATE_PER_1000 / 1000.0), 0)
        rows.append({
            "year": yr,
            "canton_pop_est": round(pop, 0),
            "urban_pop_est": round(pop * urban_share, 0),
            "rural_pop_est": round(pop * (1.0 - urban_share), 0),
            "target_infant_cohort_est": infant_cohort,
            "area_km2": CANTON_AREA_KM2,
            "equiv_catchment_radius_km": EQUIV_CATCHMENT_RADIUS_KM,
            "density_hab_km2": round(pop / CANTON_AREA_KM2, 2),
            "rural_density_hab_km2": round((pop * (1.0 - urban_share)) / CANTON_AREA_KM2, 2),
            "rural_share_pct": round((1.0 - urban_share) * 100.0, 1),
        })
    return pd.DataFrame(rows)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    monthly_frames = []
    for yr in [2021, 2022, 2023, 2024]:
        with zipfile.ZipFile(SOURCE_DIR / f"{yr}.zip", "r") as z:
            xlsx_name = [n for n in z.namelist() if n.endswith(".xlsx")][0]
            monthly_frames.append(parse_wide_year(yr, z.read(xlsx_name)))

    monthly_all = pd.concat(monthly_frames, ignore_index=True)

    cs_monthly = monthly_all[monthly_all["unicodigo"] == "001247"].sort_values(["vaccine", "date"]).reset_index(drop=True)
    cs_monthly.to_csv(OUT_DIR / "cs_flavio_alfaro_monthly_2021_2024.csv", index=False)

    annual_21_24 = (
        monthly_all.groupby(["year", "unicodigo", "establecimiento", "vaccine", "age_group"], as_index=False)["doses"]
        .sum()
    )
    annual_2025 = parse_2025_rar(SOURCE_DIR / "2025.rar")
    annual_all = pd.concat([annual_21_24, annual_2025], ignore_index=True)

    bcg_sum = (
        annual_all[annual_all["vaccine"].isin(["BCG_24h", "BCG_365d"])]
        .groupby(["year", "unicodigo", "establecimiento", "age_group"], as_index=False)["doses"]
        .sum()
    )
    bcg_sum["vaccine"] = "BCG_Total"
    annual_all = pd.concat([annual_all, bcg_sum], ignore_index=True)

    pop_df = build_population_table()
    pop_df.to_csv(OUT_DIR / "flavio_alfaro_demographics_2021_2027.csv", index=False)

    annual_all = annual_all.merge(pop_df, on="year", how="left")
    annual_all["doses_per_1000_hab"] = np.round((annual_all["doses"] / annual_all["canton_pop_est"]) * 1000.0, 2)
    annual_all["doses_per_100_km2"] = np.round((annual_all["doses"] / annual_all["area_km2"]) * 100.0, 2)

    cs_annual = annual_all[annual_all["unicodigo"] == "001247"].sort_values(["vaccine", "year"]).reset_index(drop=True)
    hosp_annual = annual_all[annual_all["unicodigo"] == "001413"].sort_values(["vaccine", "year"]).reset_index(drop=True)

    cs_annual.to_csv(OUT_DIR / "cs_flavio_alfaro_annual_2021_2025.csv", index=False)
    hosp_annual.to_csv(OUT_DIR / "hospital_san_andres_comparator_2021_2025.csv", index=False)

    # KPIs anuales verificados: separa inyecciones físicas totales vs esquema comparable (sin fIPV suelto ni TDAP)
    piv = cs_annual.pivot_table(index="year", columns="vaccine", values="doses", aggfunc="sum").reset_index()

    physical_doses = (
        cs_annual[~cs_annual["vaccine"].isin(["BCG_24h", "BCG_365d"])]
        .groupby("year", as_index=False)["doses"]
        .sum()
        .rename(columns={"doses": "total_doses_applied"})
    )
    comparable_doses = (
        cs_annual[~cs_annual["vaccine"].isin(["BCG_24h", "BCG_365d", "fIPV_1", "fIPV_2", "TDAP_Embarazadas", "VPH_2"])]
        .groupby("year", as_index=False)["doses"]
        .sum()
        .rename(columns={"doses": "comparable_core_doses"})
    )
    canton_total = (
        annual_all[~annual_all["vaccine"].isin(["BCG_24h", "BCG_365d"])]
        .groupby("year", as_index=False)["doses"]
        .sum()
        .rename(columns={"doses": "canton_all_units_doses"})
    )
    canton_bcg = (
        annual_all[annual_all["vaccine"] == "BCG_Total"]
        .groupby("year", as_index=False)["doses"]
        .sum()
        .rename(columns={"doses": "canton_bcg_births_proxy"})
    )

    kpis = (
        pop_df[pop_df["year"] <= 2025]
        .merge(physical_doses, on="year", how="left")
        .merge(comparable_doses, on="year", how="left")
        .merge(canton_total, on="year", how="left")
        .merge(canton_bcg, on="year", how="left")
        .merge(piv, on="year", how="left")
    )

    # Participación territorial del CS 001247 sobre todo el cantón Flavio Alfaro
    kpis["cs_share_of_canton_doses_pct"] = np.round((kpis["total_doses_applied"] / kpis["canton_all_units_doses"]) * 100.0, 1)
    kpis["total_doses_per_1000_hab"] = np.round((kpis["total_doses_applied"] / kpis["canton_pop_est"]) * 1000.0, 1)
    kpis["comparable_doses_per_1000_hab"] = np.round((kpis["comparable_core_doses"] / kpis["canton_pop_est"]) * 1000.0, 1)
    kpis["total_doses_per_km2"] = np.round(kpis["total_doses_applied"] / kpis["area_km2"], 2)
    kpis["completed_infants_per_100_km2"] = np.round((kpis["Penta_Hexa_3"] / kpis["area_km2"]) * 100.0, 2)

    # Cobertura administrativa local estimada (%) sobre la cohorte demográfica infantil (<1 año)
    kpis["est_cov_penta_hexa_1_pct"] = np.round(np.minimum(100.0, (kpis["Penta_Hexa_1"] / kpis["target_infant_cohort_est"]) * 100.0), 1)
    kpis["est_cov_penta_hexa_3_pct"] = np.round(np.minimum(100.0, (kpis["Penta_Hexa_3"] / kpis["target_infant_cohort_est"]) * 100.0), 1)
    kpis["est_cov_srp_1_pct"] = np.round(np.minimum(100.0, (kpis["SRP_1"] / kpis["target_infant_cohort_est"]) * 100.0), 1)
    kpis["est_cov_srp_2_pct"] = np.round(np.minimum(100.0, (kpis["SRP_2"] / kpis["target_infant_cohort_est"]) * 100.0), 1)

    # Tasas de deserción intra-esquema
    kpis["dropout_penta_1_3_pct"] = np.round(((kpis["Penta_Hexa_1"] - kpis["Penta_Hexa_3"]) / kpis["Penta_Hexa_1"]) * 100.0, 2)
    kpis["dropout_neumo_1_3_pct"] = np.round(((kpis["Neumococo_1"] - kpis["Neumococo_3"]) / kpis["Neumococo_1"]) * 100.0, 2)
    kpis["dropout_rota_1_2_pct"] = np.round(((kpis["Rotavirus_1"] - kpis["Rotavirus_2"]) / kpis["Rotavirus_1"]) * 100.0, 2)
    kpis["dropout_srp_1_2_pct"] = np.round(((kpis["SRP_1"] - kpis["SRP_2"]) / kpis["SRP_1"]) * 100.0, 2)

    # Cruzar con el benchmark nacional WUENIC de Ecuador (módulo LATAM) si está disponible
    if LAC_PANEL_PATH.exists():
        ecu = pd.read_parquet(LAC_PANEL_PATH)
        ecu = ecu[(ecu["code"] == "ECU") & (ecu["year"].between(2021, 2025))][
            ["year", "DTP1", "DTP3", "MCV1", "MCV2"]
        ].rename(columns={
            "DTP1": "ecuador_wuenic_dtp1_pct",
            "DTP3": "ecuador_wuenic_dtp3_pct",
            "MCV1": "ecuador_wuenic_mcv1_pct",
            "MCV2": "ecuador_wuenic_mcv2_pct",
        })
        kpis = kpis.merge(ecu, on="year", how="left")

    kpis.to_csv(OUT_DIR / "flavio_alfaro_density_kpis.csv", index=False)

    print("=== ETL MICRO-TERRITORIAL CS FLAVIO ALFARO (001247) VERIFICADO ===")
    print(f"Serie mensual 2021–2024: {len(cs_monthly)} filas (25 biológicos x 48 meses = 1,200 esperado)")
    print(
        kpis[[
            "year", "density_hab_km2", "total_doses_applied", "comparable_core_doses",
            "cs_share_of_canton_doses_pct", "est_cov_penta_hexa_3_pct", "est_cov_srp_2_pct", "fIPV_2"
        ]].to_string(index=False)
    )


if __name__ == "__main__":
    main()
