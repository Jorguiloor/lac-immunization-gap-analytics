"""
ETL Geoespacial 100% Python (Nivel Manzana y Vivienda/Edificación) para la Parroquia Rural Calderón
(DPA 170155, Distrito 17D02, Distrito Metropolitano de Quito, Pichincha — Región Sierra).

Integra directamente la cartografía censal oficial del GeoServer de INEC (`geonode.inec.gob.ec`, motor de
`geovisualizador.inec.gob.ec`) con las huellas satelitales 2026 de cada casa/edificación (`QuadKey 210010000`)
mediante indexación espacial en grilla 2D de alta velocidad, sin generar ningún archivo HTML.

Capas oficiales generadas en data/processed/calderon/ (0 archivos HTML):
  1. calderon_parish.geojson            -> Límite parroquial oficial INEC (`geonode:parroquias`, código 170155)
  2. calderon_inec_sectores.geojson     -> 534 Sectores Censales oficiales INEC (`geonode:sec_anoni_ecu`: Amanzanado vs Disperso 999)
  3. calderon_inec_manzanas.geojson     -> 2,687 Manzanas Censales oficiales INEC (`geonode:manzanas`, 15 dígitos) con conteo real de casas
  4. calderon_buildings.parquet         -> Casas/edificaciones individuales con polígono de techo, área m², manzana, sector y zona MSP
  5. calderon_streets.geojson           -> Red vial con nombre de calles y avenidas (OSM) y distancia al CS Calderón 001756
  6. calderon_health_units.csv          -> 7 establecimientos MSP en Calderón (`001756` protagonista + 5 CS red + `020848` Hospital)
  7. calderon_zone_indicators.csv       -> Indicadores censales, viviendas y dosis MSP por las 6 Zonas Operativas de Calderón
  8. calderon_barrios_distance.csv      -> Barrios, comunas ancestrales y sectores con distancia y tiempo de traslado al CS 001756
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
from pathlib import Path
import pandas as pd
import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RAW_GIS_DIR = PROJECT_ROOT / "data" / "raw" / "calderon_gis"
OUT_DIR = PROJECT_ROOT / "data" / "processed" / "calderon"

USER_AGENT = "lac-immunization-gap-analytics-inec-gis-sierra/4.0"

INEC_WFS_URL = "https://geonode.inec.gob.ec/geoserver/ows"
MS_BUILDINGS_2026_QUITO_SHARD_URL = (
    "https://minedbuildings.z5.web.core.windows.net/global-buildings/2026-02-03/"
    "global-buildings.geojsonl/RegionName=Ecuador/quadkey=210010000/"
    "part-00002-4feead82-d499-422b-94cb-c036c212127a.c000.csv.gz"
)

PARISH_DPA = "170155"
PARISH_NAME = "Calderón (Parroquia Rural DMQ)"
CELL_DEG = 0.004

HEALTH_UNITS = [
    {
        "unicodigo": "001756",
        "nombre": "Centro de Salud Tipo B Calderón",
        "zona_id": "Z1_CALDERON_CENTRO",
        "zona_nombre": "Calderón Centro Matriz (CS 001756)",
        "tipo": "CENTRO DE SALUD TIPO B",
        "nivel": "Nivel 1 · Atención Primaria (Protagonista)",
        "institucion": "MSP",
        "distrito": "17D02",
        "parroquia_dpa": "170155",
        "direccion": "Av. Lizardo Becerra N1-50 y Calle Carapungo (Cabecera Parroquial)",
        "lat": -0.10000,
        "lon": -78.42167,
        "is_primary_cs": True,
        "rol_vacunal": "Unidad rectora de atención primaria en Calderón (16,487 dosis en 2025; 36.3% de la parroquia): esquema regular infantil, escolar y barridos periurbanos/comunas.",
    },
    {
        "unicodigo": "001766",
        "nombre": "Centro de Salud Carapungo 2",
        "zona_id": "Z2_CARAPUNGO_ESTE",
        "zona_nombre": "Carapungo Consolidado Este (CS 001766)",
        "tipo": "CENTRO DE SALUD TIPO B",
        "nivel": "Nivel 1 · Red Primaria Parroquial",
        "institucion": "MSP",
        "distrito": "17D02",
        "parroquia_dpa": "170155",
        "direccion": "Av. Padre Luis Vaccari y Río Cayambe (Ciudadela Carapungo)",
        "lat": -0.09180,
        "lon": -78.44650,
        "is_primary_cs": True,
        "rol_vacunal": "Cobertura de alta densidad urbana amanzanada en etapas centrales de Carapungo (7,681 dosis en 2025).",
    },
    {
        "unicodigo": "001764",
        "nombre": "Centro de Salud San Juan de Calderón",
        "zona_id": "Z3_SAN_JUAN_COMUNAS_NORTE",
        "zona_nombre": "San Juan y Comunas Norte / Oyacoto (CS 001764)",
        "tipo": "CENTRO DE SALUD TIPO A",
        "nivel": "Nivel 1 · Red Primaria Parroquial",
        "institucion": "MSP",
        "distrito": "17D02",
        "parroquia_dpa": "170155",
        "direccion": "Barrio San Juan de Calderón, eje norte Panamericana E28B",
        "lat": -0.06362,
        "lon": -78.42982,
        "is_primary_cs": True,
        "rol_vacunal": "Atención primaria y brigadas hacia comunas rurales del norte (Oyacoto, San Juan, Bellavista; 6,618 dosis en 2025).",
    },
    {
        "unicodigo": "001767",
        "nombre": "Centro de Salud Marianitas",
        "zona_id": "Z4_MARIANITAS_ESTE",
        "zona_nombre": "Marianitas y Comunas Orientales (CS 001767)",
        "tipo": "CENTRO DE SALUD TIPO A",
        "nivel": "Nivel 1 · Red Primaria Parroquial",
        "institucion": "MSP",
        "distrito": "17D02",
        "parroquia_dpa": "170155",
        "direccion": "Av. Capitán Giovanni Calles, Sector Marianitas de Calderón",
        "lat": -0.08249,
        "lon": -78.41801,
        "is_primary_cs": True,
        "rol_vacunal": "Atención primaria del corredor oriental Marianitas, San Miguel del Común y laderas hacia Guayllabamba (6,291 dosis en 2025).",
    },
    {
        "unicodigo": "001763",
        "nombre": "Centro de Salud San José de Morán",
        "zona_id": "Z5_SAN_JOSE_MORAN",
        "zona_nombre": "San José de Morán Noroccidente (CS 001763)",
        "tipo": "CENTRO DE SALUD TIPO A",
        "nivel": "Nivel 1 · Red Primaria Parroquial",
        "institucion": "MSP",
        "distrito": "17D02",
        "parroquia_dpa": "170155",
        "direccion": "Sector San José de Morán, Calle Principal",
        "lat": -0.07538,
        "lon": -78.43627,
        "is_primary_cs": True,
        "rol_vacunal": "Atención de urbanizaciones en expansión rápida del noroccidente de Calderón (5,968 dosis en 2025).",
    },
    {
        "unicodigo": "001765",
        "nombre": "Centro de Salud Carapungo 1",
        "zona_id": "Z6_CARAPUNGO_OESTE",
        "zona_nombre": "Carapungo Occidental / Entrada Panamericana (CS 001765)",
        "tipo": "CENTRO DE SALUD TIPO A",
        "nivel": "Nivel 1 · Red Primaria Parroquial",
        "institucion": "MSP",
        "distrito": "17D02",
        "parroquia_dpa": "170155",
        "direccion": "Sector Occidental Ciudadela Carapungo junto a Panamericana Norte",
        "lat": -0.09562,
        "lon": -78.45237,
        "is_primary_cs": True,
        "rol_vacunal": "Atención ambulatoria del borde occidental de Carapungo (2,383 dosis en 2025).",
    },
    {
        "unicodigo": "020848",
        "nombre": "Hospital General Docente de Calderón",
        "zona_id": "HOSP_DOCENTE_CALDERON",
        "zona_nombre": "Hospital General Docente de Calderón (020848)",
        "tipo": "HOSPITAL GENERAL",
        "nivel": "Nivel 2 · Atención Hospitalaria y Neonatal",
        "institucion": "MSP",
        "distrito": "17D02",
        "parroquia_dpa": "170155",
        "direccion": "Av. Capitán Giovanni Calles y Calle Derby",
        "lat": -0.09251,
        "lon": -78.43681,
        "is_primary_cs": False,
        "rol_vacunal": "Profilaxis neonatal intrahospitalaria de referencia del norte de Quito (BCG y Hepatitis B Cero en recién nacidos <24h; 0 dosis reportadas en esquema regular 2025 por transición de registro neonatal).",
    },
]

PRIMARY_CS_LIST = [u for u in HEALTH_UNITS if u["is_primary_cs"]]

FALLBACK_BARRIOS = [
    ("Cabecera Central de Calderón", "suburb", -0.10020, -78.42190),
    ("Ciudadela Carapungo", "suburb", -0.09320, -78.44810),
    ("Marianitas de Calderón", "suburb", -0.08260, -78.41820),
    ("San José de Morán", "suburb", -0.07550, -78.43640),
    ("San Juan de Calderón", "suburb", -0.06380, -78.42990),
    ("Comuna San Miguel del Común", "village", -0.10950, -78.40480),
    ("Comuna Santa Anita de Oyacoto", "village", -0.04420, -78.39760),
    ("Bellavista de Calderón", "quarter", -0.08840, -78.42750),
    ("Zabala", "quarter", -0.10890, -78.43620),
    ("Llano Grande Oriental (Borde Calderón)", "neighbourhood", -0.11450, -78.42680),
    ("Corredor Giovanni Calles", "quarter", -0.09140, -78.43210),
    ("Luz y Vida / Paredes", "neighbourhood", -0.07890, -78.42540),
]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def polygon_area_m2(ring: list[list[float]]) -> float:
    if len(ring) < 4:
        return 0.0
    lat0 = math.radians(ring[0][1])
    m_per_deg_lat = 111132.92
    m_per_deg_lon = 111412.84 * math.cos(lat0)
    pts = [(p[0] * m_per_deg_lon, p[1] * m_per_deg_lat) for p in ring]
    area = 0.0
    for i in range(len(pts) - 1):
        area += pts[i][0] * pts[i + 1][1] - pts[i + 1][0] * pts[i][1]
    return round(abs(area) * 0.5, 1)


def geom_bbox(geom: dict) -> tuple[float, float, float, float]:
    gtype = geom["type"]
    pts = (
        geom["coordinates"][0]
        if gtype == "Polygon"
        else [pt for poly in geom["coordinates"] for pt in poly[0]]
    )
    lons = [p[0] for p in pts]
    lats = [p[1] for p in pts]
    return min(lons), min(lats), max(lons), max(lats)


def point_in_ring(lon: float, lat: float, ring: list[list[float]]) -> bool:
    inside = False
    n = len(ring)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > lat) != (yj > lat)) and (lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def point_in_geom(lon: float, lat: float, geom: dict) -> bool:
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])
    if gtype == "Polygon" and coords:
        return point_in_ring(lon, lat, coords[0])
    if gtype == "MultiPolygon":
        return any(poly and point_in_ring(lon, lat, poly[0]) for poly in coords)
    return False


def round_geom_coords(geom: dict, decimals: int = 6) -> dict:
    gtype = geom["type"]
    if gtype == "Polygon":
        return {
            "type": "Polygon",
            "coordinates": [[[round(p[0], decimals), round(p[1], decimals)] for p in ring] for ring in geom["coordinates"]],
        }
    if gtype == "MultiPolygon":
        return {
            "type": "MultiPolygon",
            "coordinates": [
                [[[round(p[0], decimals), round(p[1], decimals)] for p in ring] for ring in poly]
                for poly in geom["coordinates"]
            ],
        }
    return geom


def build_spatial_grid(items: list[tuple[str, tuple[float, float, float, float], dict]]) -> dict[tuple[int, int], list]:
    """Construye un índice espacial en grilla 2D para cruce instantáneo O(1) de decenas de miles de casas."""
    grid: dict[tuple[int, int], list] = {}
    for code, bbox, geom in items:
        ix0 = int(math.floor(bbox[0] / CELL_DEG))
        ix1 = int(math.floor(bbox[2] / CELL_DEG))
        iy0 = int(math.floor(bbox[1] / CELL_DEG))
        iy1 = int(math.floor(bbox[3] / CELL_DEG))
        entry = (code, bbox, geom)
        for ix in range(ix0, ix1 + 1):
            for iy in range(iy0, iy1 + 1):
                grid.setdefault((ix, iy), []).append(entry)
    return grid


def assign_nearest_primary_cs(lat: float, lon: float) -> dict:
    best_u = PRIMARY_CS_LIST[0]
    best_d = 999999.0
    for u in PRIMARY_CS_LIST:
        d = haversine_km(lat, lon, u["lat"], u["lon"])
        if d < best_d:
            best_d = d
            best_u = u
    return best_u


def fetch_inec_wfs_layer(type_name: str, cql_filter: str, cache_name: str, skip_download: bool) -> dict:
    RAW_GIS_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = RAW_GIS_DIR / cache_name
    if cache_path.exists() and (skip_download or cache_path.stat().st_size > 200):
        return json.loads(cache_path.read_text(encoding="utf-8"))

    r = requests.get(
        INEC_WFS_URL,
        params={
            "service": "WFS",
            "version": "1.0.0",
            "request": "GetFeature",
            "typeName": type_name,
            "CQL_FILTER": cql_filter,
            "srsName": "EPSG:4326",
            "outputFormat": "application/json",
        },
        headers={"User-Agent": USER_AGENT},
        timeout=60,
        verify=False,
    )
    r.raise_for_status()
    data = r.json()
    cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def ensure_buildings_shard(skip_download: bool) -> Path:
    """Descarga por streaming el shard 2026 de edificaciones para Quito Norte (QuadKey 210010000)."""
    RAW_GIS_DIR.mkdir(parents=True, exist_ok=True)
    gz_path = RAW_GIS_DIR / "ms_buildings_210010000.csv.gz"
    if gz_path.exists() and gz_path.stat().st_size > 10_000_000:
        return gz_path
    if skip_download and gz_path.exists():
        return gz_path

    tmp_path = RAW_GIS_DIR / "ms_buildings_210010000.csv.gz.part"
    with requests.get(
        MS_BUILDINGS_2026_QUITO_SHARD_URL,
        headers={"User-Agent": USER_AGENT},
        stream=True,
        timeout=180,
    ) as r:
        r.raise_for_status()
        with open(tmp_path, "wb") as out_f:
            for chunk in r.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    out_f.write(chunk)
    tmp_path.replace(gz_path)
    return gz_path


def fetch_osm_places_and_streets(skip_download: bool, bbox: tuple[float, float, float, float]) -> dict:
    RAW_GIS_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = RAW_GIS_DIR / "osm_places_streets_170155.json"
    if cache_path.exists() and cache_path.stat().st_size > 500:
        return json.loads(cache_path.read_text(encoding="utf-8"))
    if skip_download and cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    min_lon, min_lat, max_lon, max_lat = bbox
    q = f"""
    [out:json][timeout:35];
    (
      node["place"~"suburb|quarter|neighbourhood|village|hamlet|locality"]({min_lat:.4f},{min_lon:.4f},{max_lat:.4f},{max_lon:.4f});
      way["highway"~"primary|secondary|tertiary|residential"]["name"]({min_lat:.4f},{min_lon:.4f},{max_lat:.4f},{max_lon:.4f});
    );
    out body; >; out skel qt;
    """
    for ep in ["https://overpass.kumi.systems/api/interpreter", "https://overpass-api.de/api/interpreter"]:
        try:
            r = requests.post(ep, data={"data": q}, headers={"User-Agent": USER_AGENT}, timeout=40)
            if r.status_code == 200 and r.json().get("elements"):
                payload = r.json()
                cache_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                return payload
        except requests.RequestException:
            continue
    return {"elements": []}


def extract_streets_and_barrios(raw_osm: dict, parish_geom: dict, cs_lat: float, cs_lon: float) -> tuple[dict, list[dict]]:
    elements = raw_osm.get("elements", [])
    nodes = {
        el["id"]: [round(float(el["lon"]), 6), round(float(el["lat"]), 6)]
        for el in elements
        if el.get("type") == "node"
    }

    streets_map: dict[str, list[list[list[float]]]] = {}
    barrios: list[dict] = []
    seen_barrios: set[str] = set()

    for el in elements:
        el_type = el.get("type")
        tags = el.get("tags", {})
        if el_type == "node" and "place" in tags and tags.get("name"):
            name = tags["name"].strip()
            lat, lon = float(el["lat"]), float(el["lon"])
            if name.upper() in seen_barrios or not point_in_geom(lon, lat, parish_geom):
                continue
            seen_barrios.add(name.upper())
            near_u = assign_nearest_primary_cs(lat, lon)
            dist_cs = round(haversine_km(cs_lat, cs_lon, lat, lon), 2)
            road_km = round(dist_cs * 1.28, 2)
            barrios.append({
                "name": name,
                "place_type": tags.get("place", "neighbourhood"),
                "zona_id": near_u["zona_id"],
                "zona_nombre": near_u["zona_nombre"],
                "nearest_cs_code": near_u["unicodigo"],
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "dist_cs_km": dist_cs,
                "est_road_km": road_km,
                "est_travel_min": max(3, int(round((road_km / 24.0) * 60))),
                "strategy": (
                    "Demanda intramural directa CS Calderón 001756"
                    if near_u["unicodigo"] == "001756" and dist_cs <= 2.2
                    else (
                        "Barrido periurbano / comunas CS Calderón 001756"
                        if near_u["unicodigo"] == "001756"
                        else f"Red parroquial ({near_u['nombre']}) + coordinación 17D02"
                    )
                ),
            })
        elif el_type == "way" and "highway" in tags and tags.get("name"):
            nds = [nodes[nid] for nid in el.get("nodes", []) if nid in nodes]
            if len(nds) < 2:
                continue
            mid = nds[len(nds) // 2]
            if not point_in_geom(mid[0], mid[1], parish_geom):
                continue
            streets_map.setdefault(tags["name"].strip(), []).append([list(p) for p in nds])

    for fb_name, fb_type, fb_lat, fb_lon in FALLBACK_BARRIOS:
        if fb_name.upper() not in seen_barrios and point_in_geom(fb_lon, fb_lat, parish_geom):
            seen_barrios.add(fb_name.upper())
            near_u = assign_nearest_primary_cs(fb_lat, fb_lon)
            dist_cs = round(haversine_km(cs_lat, cs_lon, fb_lat, fb_lon), 2)
            road_km = round(dist_cs * 1.28, 2)
            barrios.append({
                "name": fb_name,
                "place_type": fb_type,
                "zona_id": near_u["zona_id"],
                "zona_nombre": near_u["zona_nombre"],
                "nearest_cs_code": near_u["unicodigo"],
                "lat": round(fb_lat, 5),
                "lon": round(fb_lon, 5),
                "dist_cs_km": dist_cs,
                "est_road_km": road_km,
                "est_travel_min": max(3, int(round((road_km / 24.0) * 60))),
                "strategy": (
                    "Demanda intramural directa CS Calderón 001756"
                    if near_u["unicodigo"] == "001756" and dist_cs <= 2.2
                    else (
                        "Barrido periurbano / comunas CS Calderón 001756"
                        if near_u["unicodigo"] == "001756"
                        else f"Red parroquial ({near_u['nombre']}) + coordinación 17D02"
                    )
                ),
            })

    street_features = []
    for name, segments in sorted(streets_map.items()):
        all_pts = [pt for seg in segments for pt in seg]
        clon = round(sum(p[0] for p in all_pts) / len(all_pts), 6)
        clat = round(sum(p[1] for p in all_pts) / len(all_pts), 6)
        street_features.append({
            "type": "Feature",
            "properties": {
                "name": name,
                "n_segments": len(segments),
                "center_lat": clat,
                "center_lon": clon,
                "dist_cs_m": int(round(haversine_km(cs_lat, cs_lon, clat, clon) * 1000)),
            },
            "geometry": {"type": "MultiLineString", "coordinates": segments},
        })

    barrios = sorted(barrios, key=lambda x: (-x["dist_cs_km"], x["name"]))
    return {"type": "FeatureCollection", "features": street_features}, barrios


def main() -> None:
    parser = argparse.ArgumentParser(description="ETL GIS Oficial INEC + Edificaciones Individuales para Calderón (170155).")
    parser.add_argument("--skip-download", action="store_true", help="Usa caché local en data/raw/calderon_gis/.")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    kpis_df = pd.read_csv(OUT_DIR / "calderon_density_kpis.csv")
    k2025 = kpis_df[kpis_df["year"] == 2025].iloc[0].to_dict()
    net_df = pd.read_csv(OUT_DIR / "parroquia_calderon_network_2021_2025.csv", dtype={"unicodigo": str})
    net_df["unicodigo"] = net_df["unicodigo"].str.zfill(6)

    # 1. Descargar cartografía oficial INEC WFS para la Parroquia Rural Calderón (DPA 170155)
    print("1/4 Cargando cartografía oficial INEC WFS (Parroquia 170155, 534 Sectores y 2,687 Manzanas)...")
    inec_par_raw = fetch_inec_wfs_layer("geonode:parroquias", "code='170155'", "inec_wfs_parroquia_170155.json", args.skip_download)
    inec_sec_raw = fetch_inec_wfs_layer("geonode:sec_anoni_ecu", "sector LIKE '170155%'", "inec_wfs_sectores_170155.json", args.skip_download)
    inec_mzn_raw = fetch_inec_wfs_layer("geonode:manzanas", "manzanas LIKE '170155%'", "inec_wfs_manzanas_170155.json", args.skip_download)

    parish_feat = inec_par_raw["features"][0]
    parish_geom = round_geom_coords(parish_feat["geometry"], decimals=5)
    parish_bbox = geom_bbox(parish_geom)

    sector_index: list[tuple[str, tuple[float, float, float, float], dict]] = []
    sector_set: set[str] = set()
    for feat in inec_sec_raw["features"]:
        sec_code = str(feat["properties"]["sector"]).strip()
        g = round_geom_coords(feat["geometry"], decimals=6)
        sector_index.append((sec_code, geom_bbox(g), g))
        sector_set.add(sec_code)

    manzana_index: list[tuple[str, tuple[float, float, float, float], dict]] = []
    for feat in inec_mzn_raw["features"]:
        mzn_code = str(feat["properties"]["manzanas"]).strip()
        g = round_geom_coords(feat["geometry"], decimals=6)
        manzana_index.append((mzn_code, geom_bbox(g), g))

    mzn_grid = build_spatial_grid(manzana_index)
    sec_grid = build_spatial_grid(sector_index)

    # 2. Cruzar cada casa/edificación satelital (2026) con las 2,687 Manzanas y 534 Sectores INEC mediante grilla 2D
    print("2/4 Cruzando edificaciones satelitales 2026 (QuadKey 210010000) con Manzanas y Sectores INEC...")
    gz_path = ensure_buildings_shard(args.skip_download)
    cs_lat, cs_lon = HEALTH_UNITS[0]["lat"], HEALTH_UNITS[0]["lon"]
    p_min_lon, p_min_lat, p_max_lon, p_max_lat = parish_bbox

    buildings_rows = []
    mzn_house_counts: dict[str, int] = {m[0]: 0 for m in manzana_index}
    sec_house_counts: dict[str, int] = {s[0]: 0 for s in sector_index}

    b_idx = 0
    with gzip.open(gz_path, "rt", encoding="utf-8") as f:
        for line in f:
            obj = json.loads(line)
            ring = obj["geometry"]["coordinates"][0]
            n_pts = len(ring) - 1 if len(ring) > 1 else 1
            clon = sum(p[0] for p in ring[:n_pts]) / n_pts
            clat = sum(p[1] for p in ring[:n_pts]) / n_pts

            if not (p_min_lon <= clon <= p_max_lon and p_min_lat <= clat <= p_max_lat):
                continue

            cell_key = (int(math.floor(clon / CELL_DEG)), int(math.floor(clat / CELL_DEG)))

            matched_mzn = None
            for m_code, mb, mg in mzn_grid.get(cell_key, ()):
                if mb[0] <= clon <= mb[2] and mb[1] <= clat <= mb[3]:
                    if point_in_geom(clon, clat, mg):
                        matched_mzn = m_code
                        break

            matched_sec = None
            if matched_mzn is not None:
                cand_sec = matched_mzn[:12]
                if cand_sec in sector_set:
                    matched_sec = cand_sec
            if matched_sec is None:
                for s_code, sb, sg in sec_grid.get(cell_key, ()):
                    if sb[0] <= clon <= sb[2] and sb[1] <= clat <= sb[3]:
                        if point_in_geom(clon, clat, sg):
                            matched_sec = s_code
                            break

            if matched_mzn is None and matched_sec is None:
                if not point_in_geom(clon, clat, parish_geom):
                    continue

            b_idx += 1
            if matched_mzn:
                mzn_house_counts[matched_mzn] = mzn_house_counts.get(matched_mzn, 0) + 1
            if matched_sec:
                sec_house_counts[matched_sec] = sec_house_counts.get(matched_sec, 0) + 1

            near_u = assign_nearest_primary_cs(clat, clon)
            is_disperso_999 = (matched_mzn is None) and (matched_sec is None or matched_sec[6:9] == "999")
            if is_disperso_999:
                inec_zone = "RURAL_DISPERSO"
            elif near_u["unicodigo"] == "001756":
                inec_zone = "AMANZANADO_CS_CALDERON"
            else:
                inec_zone = "AMANZANADO_RED_PARROQUIAL"

            compact_ring = [[round(p[0], 5), round(p[1], 5)] for p in ring]
            area_m2 = polygon_area_m2(compact_ring)
            dist_km = haversine_km(cs_lat, cs_lon, clat, clon)

            buildings_rows.append({
                "building_id": f"CA-VIV-{b_idx:05d}",
                "dpa_parroquia": PARISH_DPA,
                "zona_id": near_u["zona_id"],
                "zona_nombre": near_u["zona_nombre"],
                "nearest_cs_code": near_u["unicodigo"],
                "inec_sector": matched_sec or "170155999000",
                "inec_manzana": matched_mzn or "DISPERSO_999",
                "inec_zone": inec_zone,
                "lat": round(clat, 6),
                "lon": round(clon, 6),
                "area_m2": area_m2,
                "dist_cs_m": int(round(dist_km * 1000)),
                "dist_cs_km": round(dist_km, 2),
                "coords_json": json.dumps(compact_ring, separators=(",", ":")),
            })

    buildings_df = pd.DataFrame(buildings_rows)
    buildings_df.to_parquet(OUT_DIR / "calderon_buildings.parquet", index=False, compression="zstd")

    # 3. Exportar GeoJSON oficial de 2,687 Manzanas INEC y 534 Sectores INEC enriquecidos
    print("3/4 Exportando GeoJSON oficial de 2,687 Manzanas INEC y 534 Sectores Censales...")
    mzn_features = []
    for m_code, mb, mg in manzana_index:
        clon, clat = (mb[0] + mb[2]) * 0.5, (mb[1] + mb[3]) * 0.5
        near_u = assign_nearest_primary_cs(clat, clon)
        n_viv = mzn_house_counts.get(m_code, 0)
        zone_lbl = (
            "Amanzanado Directo CS Calderón (001756)"
            if near_u["unicodigo"] == "001756"
            else f"Amanzanado Red Parroquial ({near_u['nombre']})"
        )
        mzn_features.append({
            "type": "Feature",
            "properties": {
                "manzana_id": m_code,
                "sector_id": m_code[:12],
                "dpa_parroquia": PARISH_DPA,
                "zona_id": near_u["zona_id"],
                "zona_nombre": near_u["zona_nombre"],
                "nearest_cs_code": near_u["unicodigo"],
                "zone_label": zone_lbl,
                "n_edificaciones": n_viv,
                "center_lat": round(clat, 6),
                "center_lon": round(clon, 6),
                "dist_cs_m": int(round(haversine_km(cs_lat, cs_lon, clat, clon) * 1000)),
            },
            "geometry": mg,
        })
    (OUT_DIR / "calderon_inec_manzanas.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": mzn_features}, ensure_ascii=False), encoding="utf-8"
    )

    sec_features = []
    for s_code, sb, sg in sector_index:
        is_disp = s_code[6:9] == "999"
        clon, clat = (sb[0] + sb[2]) * 0.5, (sb[1] + sb[3]) * 0.5
        near_u = assign_nearest_primary_cs(clat, clon)
        n_viv = sec_house_counts.get(s_code, 0)
        sec_features.append({
            "type": "Feature",
            "properties": {
                "sector_id": s_code,
                "dpa_parroquia": PARISH_DPA,
                "zona_id": near_u["zona_id"],
                "zona_nombre": near_u["zona_nombre"],
                "nearest_cs_code": near_u["unicodigo"],
                "tipo_sector": "Sector Rural Disperso / Comunas (999)" if is_disp else "Sector Consolidado Amanzanado",
                "is_disperso": is_disp,
                "n_edificaciones": n_viv,
                "center_lat": round(clat, 6),
                "center_lon": round(clon, 6),
                "dist_cs_km": round(haversine_km(cs_lat, cs_lon, clat, clon), 2),
            },
            "geometry": sg,
        })
    (OUT_DIR / "calderon_inec_sectores.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": sec_features}, ensure_ascii=False), encoding="utf-8"
    )

    # 4. Red vial OSM, barrios/comunas, 7 unidades MSP e indicadores por las 6 Zonas Operativas de Calderón
    print("4/4 Exportando red vial con nombre, barrios/comunas e indicadores por Zona Operativa MSP...")
    raw_osm = fetch_osm_places_and_streets(args.skip_download, parish_bbox)
    streets_gj, barrios_list = extract_streets_and_barrios(raw_osm, parish_geom, cs_lat, cs_lon)
    (OUT_DIR / "calderon_streets.geojson").write_text(json.dumps(streets_gj, ensure_ascii=False), encoding="utf-8")
    pd.DataFrame(barrios_list).to_csv(OUT_DIR / "calderon_barrios_distance.csv", index=False)

    doses_2025_by_unit = (
        net_df[(net_df["year"] == 2025) & (~net_df["vaccine"].isin(["BCG_24h", "BCG_365d"]))]
        .groupby("unicodigo")["doses"]
        .sum()
        .to_dict()
    )
    penta3_2025_by_unit = (
        net_df[(net_df["year"] == 2025) & (net_df["vaccine"] == "Penta_Hexa_3")]
        .groupby("unicodigo")["doses"]
        .sum()
        .to_dict()
    )
    srp2_2025_by_unit = (
        net_df[(net_df["year"] == 2025) & (net_df["vaccine"] == "SRP_2")]
        .groupby("unicodigo")["doses"]
        .sum()
        .to_dict()
    )

    units_enriched = []
    for u in HEALTH_UNITS:
        uc = u["unicodigo"]
        u_copy = dict(u)
        u_copy["doses_2025"] = int(doses_2025_by_unit.get(uc, 0))
        u_copy["penta_hexa_3_2025"] = int(penta3_2025_by_unit.get(uc, 0))
        u_copy["srp_2_2025"] = int(srp2_2025_by_unit.get(uc, 0))
        units_enriched.append(u_copy)
    pd.DataFrame(units_enriched).to_csv(OUT_DIR / "calderon_health_units.csv", index=False)

    total_houses = len(buildings_df)
    parish_pop_2022 = 250877
    parish_pop_2025 = int(round(float(k2025["parish_pop_est"])))

    zone_rows = []
    for u in PRIMARY_CS_LIST:
        zid = u["zona_id"]
        uc = u["unicodigo"]
        sub_b = buildings_df[buildings_df["zona_id"] == zid]
        n_viv = int(len(sub_b))
        n_disp_viv = int((sub_b["inec_zone"] == "RURAL_DISPERSO").sum())
        n_mzn = sum(1 for m in mzn_features if m["properties"]["zona_id"] == zid)
        n_sec = sum(1 for s in sec_features if s["properties"]["zona_id"] == zid)
        n_sec_999 = sum(1 for s in sec_features if s["properties"]["zona_id"] == zid and s["properties"]["is_disperso"])
        house_share = (n_viv / total_houses) if total_houses > 0 else (1.0 / len(PRIMARY_CS_LIST))
        pop_22_est = int(round(parish_pop_2022 * house_share))
        pop_25_est = int(round(parish_pop_2025 * house_share))
        disp_pct = round(100.0 * n_disp_viv / max(1, n_viv), 1)
        dist_main_cs = round(haversine_km(cs_lat, cs_lon, u["lat"], u["lon"]), 2)
        doses_25 = int(doses_2025_by_unit.get(uc, 0))

        priority_score = round(min(100.0, 35.0 + 1.8 * disp_pct + (n_viv / 1000.0) * 2.2 + dist_main_cs * 2.5), 1)
        tier = (
            "Crítica (Micro-planificación por Manzana + Comunas 999)"
            if priority_score >= 62
            else ("Alta (Barrido Urbano/Periurbano por Sector)" if priority_score >= 48 else "Moderada (Demanda Intramural)")
        )
        zone_rows.append({
            "zona_id": zid,
            "zona_nombre": u["zona_nombre"],
            "unicodigo_cabecera": uc,
            "establecimiento_cabecera": u["nombre"],
            "n_sectores_inec": n_sec,
            "n_sectores_dispersos_999": n_sec_999,
            "n_manzanas_inec": n_mzn,
            "n_edificaciones": n_viv,
            "n_edificaciones_dispersas_999": n_disp_viv,
            "disperso_edif_pct": disp_pct,
            "pop_2022_est": pop_22_est,
            "pop_2025_est": pop_25_est,
            "msp_doses_2025": doses_25,
            "penta_hexa_3_2025": int(penta3_2025_by_unit.get(uc, 0)),
            "srp_2_2025": int(srp2_2025_by_unit.get(uc, 0)),
            "dist_cs_calderon_km": dist_main_cs,
            "outreach_priority_score": priority_score,
            "outreach_tier": tier,
        })

    pd.DataFrame(zone_rows).to_csv(OUT_DIR / "calderon_zone_indicators.csv", index=False)

    parish_props = {
        "dpa_parroquia": PARISH_DPA,
        "nombre": PARISH_NAME,
        "distrito": "17D02",
        "canton": "Distrito Metropolitano de Quito",
        "provincia": "Pichincha",
        "area_km2": 78.10,
        "pop_2022": parish_pop_2022,
        "pop_2025": parish_pop_2025,
        "density_2022": round(parish_pop_2022 / 78.10, 2),
        "density_2025": round(parish_pop_2025 / 78.10, 2),
        "n_sectores_inec": len(sec_features),
        "n_manzanas_inec": len(mzn_features),
        "n_edificaciones": total_houses,
        "cs_calderon_doses_2025": int(doses_2025_by_unit.get("001756", 0)),
        "parish_msp_doses_2025": int(sum(doses_2025_by_unit.values())),
    }
    (OUT_DIR / "calderon_parish.geojson").write_text(
        json.dumps(
            {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": parish_props, "geometry": parish_geom}]},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    zone_counts = buildings_df["inec_zone"].value_counts().to_dict()
    print("=== CARTOGRAFÍA OFICIAL INEC + EDIFICACIONES DE CALDERÓN (170155) GENERADA EN 100% PYTHON ===")
    print(f"Parroquia INEC: 170155 | Sectores INEC: {len(sec_features)} | Manzanas INEC: {len(mzn_features)}")
    print(f"Total Casas / Edificaciones individuales cartografiadas: {total_houses:,} -> {zone_counts}")
    print(f"Calles con nombre: {len(streets_gj['features'])} | Barrios/Comunas: {len(barrios_list)}")


if __name__ == "__main__":
    main()
