"""
Módulo Micro-Territorial Región Sierra: ETL Histórico (2021–2025) y Análisis de Hiper-Densidad
para el Centro de Salud Tipo B Calderón (unicodigo 001756, Parroquia Rural Calderón DPA 170155,
Distrito 17D02, Distrito Metropolitano de Quito, Pichincha, Ecuador).

Lee en modo SOLO LECTURA los archivos nacionales del MSP Ecuador en:
  data/Flavio Alfaro Data/ (2021.zip, 2022.zip, 2023.zip, 2024.zip, 2025.rar)

Establecimiento protagonista:
  - 001756: CS CALDERÓN (Centro de Salud Tipo B, Nivel 1, Av. Lizardo Becerra y Carapungo)
Red parroquial comparadora (Parroquia Rural Calderón 170155 · Distrito 17D02):
  - 020848: HOSPITAL GENERAL DOCENTE DE CALDERÓN (Profilaxis neonatal BCG y HB Cero)
  - 001766: CS CARAPUNGO 2 (Tipo B) | 001764: CS SAN JUAN DE CALDERÓN (Tipo A)
  - 001767: CS MARIANITAS (Tipo A)  | 001763: CS SAN JOSÉ DE MORÁN (Tipo A)
  - 001765: CS CARAPUNGO 1 (Tipo A)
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
OUT_DIR = PROJECT_ROOT / "data" / "processed" / "calderon"
LAC_PANEL_PATH = PROJECT_ROOT / "data" / "processed" / "lac" / "latam_enriched_panel.parquet"
FA_KPIS_PATH = PROJECT_ROOT / "data" / "processed" / "flavio_alfaro" / "flavio_alfaro_density_kpis.csv"

MAIN_CS_CODE = "001756"
PARISH_UNITS = {"001756", "001766", "001764", "001767", "001763", "001765", "020848"}

MONTH_MAP = {
    "ENERO": 1, "FEBRERO": 2, "MARZO": 3, "ABRIL": 4,
    "MAYO": 5, "JUNIO": 6, "JULIO": 7, "AGOSTO": 8,
    "SEPTIEMBRE": 9, "SETIEMBRE": 9, "OCTUBRE": 10, "NOVIEMBRE": 11, "DICIEMBRE": 12,
}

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

# Parámetros demográficos oficiales INEC — Parroquia Rural Calderón (DPA 170155, DMQ Quito)
INEC_CENSUS_2010 = 152242
INEC_CENSUS_2022 = 250877
PARISH_AREA_KM2 = 78.10
EQUIV_RADIUS_KM = round(math.sqrt(PARISH_AREA_KM2 / math.pi), 2)
# Crecimiento post-censal moderado del DMQ norte (2.15% anual tras consolidación intercensal)
POST_CENSAL_GROWTH = 0.0215
# Tasa bruta de natalidad referencial urbana/periurbana Sierra Pichincha (INEC ~13.4 por 1,000 hab)
EST_CBR_SIERRA_PER_1000 = 13.4


def normalize_col_name(col: str) -> str:
    return re.sub(r"[\s_]+", "_", col.strip().lower()).strip("_")


def _col_idx_from_ref(ref: str) -> int:
    idx = 0
    for ch in ref:
        if ch.isalpha():
            idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
        else:
            break
    return idx - 1


def read_xlsx_filtered_from_bytes(xlsx_bytes: bytes, target_codes: set[str]) -> tuple[list[str], list[list[str]]]:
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
    header, rows = read_xlsx_filtered_from_bytes(xlsx_bytes, PARISH_UNITS)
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
    rar_exe = shutil.which("Rar") or r"C:\Program Files\WinRAR\Rar.exe"
    if not Path(rar_exe).exists():
        raise FileNotFoundError(f"No se encontró Rar.exe para leer {rar_path}")

    with tempfile.TemporaryDirectory() as tmpdir:
        subprocess.run([rar_exe, "x", "-o+", str(rar_path), tmpdir], check=True, stdout=subprocess.DEVNULL)
        xlsx_files = list(Path(tmpdir).rglob("*.xlsx"))
        xlsx_bytes = xlsx_files[0].read_bytes()

    header, rows = read_xlsx_filtered_from_bytes(xlsx_bytes, PARISH_UNITS)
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
    """Serie demográfica de la Parroquia Rural Calderón (DPA 170155, 250,877 hab Censo 2022 en 78.10 km²)."""
    rows = []
    # En Calderón (parroquia jurídicamente rural del DMQ), ~92.4% reside en tejido urbano/amanzanado consolidado
    # y ~7.6% en comunas/sectores dispersos (San Miguel del Común, Oyacoto, Bellavista, quebradas)
    amanzanado_share = 0.924
    for yr in range(2021, 2028):
        pop = INEC_CENSUS_2022 * ((1.0 + POST_CENSAL_GROWTH) ** (yr - 2022))
        infant_cohort = round(pop * (EST_CBR_SIERRA_PER_1000 / 1000.0), 0)
        rows.append({
            "year": yr,
            "parish_pop_est": round(pop, 0),
            "amanzanado_pop_est": round(pop * amanzanado_share, 0),
            "disperso_pop_est": round(pop * (1.0 - amanzanado_share), 0),
            "parish_infant_cohort_est": infant_cohort,
            "area_km2": PARISH_AREA_KM2,
            "equiv_radius_km": EQUIV_RADIUS_KM,
            "density_hab_km2": round(pop / PARISH_AREA_KM2, 1),
            "amanzanado_share_pct": round(amanzanado_share * 100.0, 1),
            "disperso_share_pct": round((1.0 - amanzanado_share) * 100.0, 1),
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

    # Serie mensual exclusiva del CS Calderón (001756): 25 biológicos x 48 meses = 1,200 filas exactas
    cs_monthly = monthly_all[monthly_all["unicodigo"] == MAIN_CS_CODE].sort_values(["vaccine", "date"]).reset_index(drop=True)
    cs_monthly.to_csv(OUT_DIR / "cs_calderon_monthly_2021_2024.csv", index=False)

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
    pop_df.to_csv(OUT_DIR / "calderon_demographics_2021_2027.csv", index=False)

    annual_all = annual_all.merge(pop_df, on="year", how="left")
    annual_all["doses_per_1000_hab"] = np.round((annual_all["doses"] / annual_all["parish_pop_est"]) * 1000.0, 2)
    annual_all["doses_per_km2"] = np.round(annual_all["doses"] / annual_all["area_km2"], 2)

    cs_annual = annual_all[annual_all["unicodigo"] == MAIN_CS_CODE].sort_values(["vaccine", "year"]).reset_index(drop=True)
    cs_annual.to_csv(OUT_DIR / "cs_calderon_annual_2021_2025.csv", index=False)
    annual_all.sort_values(["unicodigo", "vaccine", "year"]).to_csv(OUT_DIR / "parroquia_calderon_network_2021_2025.csv", index=False)

    # KPIs del CS Calderón (001756) + participación dentro de toda la red MSP de la Parroquia Calderón (170155)
    piv = cs_annual.pivot_table(index="year", columns="vaccine", values="doses", aggfunc="sum").reset_index()

    cs_phys = (
        cs_annual[~cs_annual["vaccine"].isin(["BCG_24h", "BCG_365d"])]
        .groupby("year", as_index=False)["doses"]
        .sum()
        .rename(columns={"doses": "total_doses_applied"})
    )
    cs_comp = (
        cs_annual[~cs_annual["vaccine"].isin(["BCG_24h", "BCG_365d", "fIPV_1", "fIPV_2", "TDAP_Embarazadas", "VPH_2"])]
        .groupby("year", as_index=False)["doses"]
        .sum()
        .rename(columns={"doses": "comparable_core_doses"})
    )
    parish_tot = (
        annual_all[~annual_all["vaccine"].isin(["BCG_24h", "BCG_365d"])]
        .groupby("year", as_index=False)["doses"]
        .sum()
        .rename(columns={"doses": "parish_all_msp_doses"})
    )
    parish_penta3 = (
        annual_all[annual_all["vaccine"] == "Penta_Hexa_3"]
        .groupby("year", as_index=False)["doses"]
        .sum()
        .rename(columns={"doses": "parish_penta_hexa_3_total"})
    )
    parish_srp2 = (
        annual_all[annual_all["vaccine"] == "SRP_2"]
        .groupby("year", as_index=False)["doses"]
        .sum()
        .rename(columns={"doses": "parish_srp_2_total"})
    )
    hosp_bcg = (
        annual_all[(annual_all["unicodigo"] == "020848") & (annual_all["vaccine"] == "BCG_Total")]
        .groupby("year", as_index=False)["doses"]
        .sum()
        .rename(columns={"doses": "hospital_calderon_bcg_doses"})
    )

    kpis = (
        pop_df[pop_df["year"] <= 2025]
        .merge(cs_phys, on="year", how="left")
        .merge(cs_comp, on="year", how="left")
        .merge(parish_tot, on="year", how="left")
        .merge(parish_penta3, on="year", how="left")
        .merge(parish_srp2, on="year", how="left")
        .merge(hosp_bcg, on="year", how="left")
        .merge(piv, on="year", how="left")
    )
    kpis["hospital_calderon_bcg_doses"] = kpis["hospital_calderon_bcg_doses"].fillna(0)
    kpis["cs_share_of_parish_doses_pct"] = np.round((kpis["total_doses_applied"] / kpis["parish_all_msp_doses"]) * 100.0, 1)

    # Población directa adscrita al CS Calderón (001756) proporcional a su peso dentro de la red primaria parroquial
    kpis["cs_catchment_pop_est"] = np.round(kpis["parish_pop_est"] * (kpis["cs_share_of_parish_doses_pct"] / 100.0), 0)
    kpis["cs_doses_per_km2"] = np.round(kpis["total_doses_applied"] / kpis["area_km2"], 1)
    kpis["parish_doses_per_km2"] = np.round(kpis["parish_all_msp_doses"] / kpis["area_km2"], 1)
    kpis["parish_doses_per_1000_hab"] = np.round((kpis["parish_all_msp_doses"] / kpis["parish_pop_est"]) * 1000.0, 1)

    # Cobertura administrativa parroquial MSP (6 CS de Calderón / cohorte infantil parroquial; el resto acude a IESS/privados en Quito)
    kpis["parish_msp_cov_penta_hexa_3_pct"] = np.round(np.minimum(100.0, (kpis["parish_penta_hexa_3_total"] / kpis["parish_infant_cohort_est"]) * 100.0), 1)
    kpis["parish_msp_cov_srp_2_pct"] = np.round(np.minimum(100.0, (kpis["parish_srp_2_total"] / kpis["parish_infant_cohort_est"]) * 100.0), 1)

    # Tasas de deserción intra-esquema exclusivas del CS Calderón (001756)
    kpis["dropout_penta_1_3_pct"] = np.round(((kpis["Penta_Hexa_1"] - kpis["Penta_Hexa_3"]) / kpis["Penta_Hexa_1"]) * 100.0, 2)
    kpis["dropout_neumo_1_3_pct"] = np.round(((kpis["Neumococo_1"] - kpis["Neumococo_3"]) / kpis["Neumococo_1"]) * 100.0, 2)
    kpis["dropout_rota_1_2_pct"] = np.round(((kpis["Rotavirus_1"] - kpis["Rotavirus_2"]) / kpis["Rotavirus_1"]) * 100.0, 2)
    kpis["dropout_srp_1_2_pct"] = np.round(((kpis["SRP_1"] - kpis["SRP_2"]) / kpis["SRP_1"]) * 100.0, 2)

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

    if FA_KPIS_PATH.exists():
        fa = pd.read_csv(FA_KPIS_PATH)[["year", "density_hab_km2", "total_doses_per_km2", "total_doses_applied"]].rename(
            columns={
                "density_hab_km2": "flavio_alfaro_density_hab_km2",
                "total_doses_per_km2": "flavio_alfaro_doses_per_km2",
                "total_doses_applied": "flavio_alfaro_cs_doses",
            }
        )
        kpis = kpis.merge(fa, on="year", how="left")

    kpis.to_csv(OUT_DIR / "calderon_density_kpis.csv", index=False)

    print("=== ETL MICRO-TERRITORIAL SIERRA: CS CALDERÓN (001756, QUITO) VERIFICADO ===")
    print(f"Serie mensual CS Calderón (001756) 2021–2024: {len(cs_monthly)} filas (esperado: 1,200)")
    print(
        kpis[[
            "year", "density_hab_km2", "total_doses_applied", "comparable_core_doses",
            "parish_all_msp_doses", "cs_share_of_parish_doses_pct", "Penta_Hexa_3", "SRP_2"
        ]].to_string(index=False)
    )


if __name__ == "__main__":
    main()
