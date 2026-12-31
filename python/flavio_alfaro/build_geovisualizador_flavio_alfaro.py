"""
ETL Geoespacial 100% Python (Nivel Manzana y Vivienda/Edificación) para el Cantón Flavio Alfaro (DPA 1305).
Integra directamente la cartografía censal oficial del GeoServer de INEC (`geonode.inec.gob.ec`, motor de
`geovisualizador.inec.gob.ec`) con las huellas satelitales de cada casa/edificación (2026 ML Building Footprints).

Capas oficiales generadas en data/processed/flavio_alfaro/ (0 archivos HTML):
  1. flavio_alfaro_parishes.geojson        -> 3 Parroquias oficiales INEC (`geonode:parroquias`: 130550, 130551, 130552)
  2. flavio_alfaro_inec_sectores.geojson   -> 108 Sectores Censales oficiales INEC (`geonode:sec_anoni_ecu`: Amanzanado vs Disperso 999)
  3. flavio_alfaro_inec_manzanas.geojson   -> 297 Manzanas Censales oficiales INEC (`geonode:manzanas`, 15 dígitos) con conteo exacto de casas
  4. flavio_alfaro_buildings.parquet       -> ~16,000 casas/edificaciones individuales con polígono de techo, área m², manzana y sector INEC
  5. flavio_alfaro_urban_rural.geojson     -> Polígonos residenciales OSM complementarios
  6. flavio_alfaro_streets.geojson         -> 29 calles urbanas con nombre y distancia al CS 001247
  7. flavio_alfaro_health_units.csv        -> Unidades MSP 001247 y 001413
  8. flavio_alfaro_parish_indicators.csv   -> Resumen censal y de edificaciones por parroquia DPA
  9. flavio_alfaro_recintos_distance.csv   -> 114 recintos rurales verificados espacialmente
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
RAW_GIS_DIR = PROJECT_ROOT / "data" / "raw" / "flavio_alfaro_gis"
OUT_DIR = PROJECT_ROOT / "data" / "processed" / "flavio_alfaro"

USER_AGENT = "lac-immunization-gap-analytics-inec-gis/4.0"

INEC_WFS_URL = "https://geonode.inec.gob.ec/geoserver/ows"
MS_BUILDINGS_2026_SHARD_URL = (
    "https://minedbuildings.z5.web.core.windows.net/global-buildings/2026-02-03/"
    "global-buildings.geojsonl/RegionName=Ecuador/quadkey=210001110/"
    "part-00053-4feead82-d499-422b-94cb-c036c212127a.c000.csv.gz"
)

HEALTH_UNITS = [
    {
        "unicodigo": "001247",
        "nombre": "Centro de Salud Tipo B Flavio Alfaro",
        "tipo": "CENTRO DE SALUD TIPO B",
        "nivel": "Nivel 1 · Atención Primaria Ambulatoria",
        "institucion": "MSP",
        "distrito": "13D07",
        "parroquia_dpa": "130550",
        "direccion": "Calles Rafael Alcívar y Sucre / Amazonas (junto al Mercado Central)",
        "lat": -0.40518,
        "lon": -79.90559,
        "rol_vacunal": "Eje rector cantonal (97.4% de dosis 2025): Hexavalente, Neumococo, Rotavirus, SRP 1/2, Fiebre Amarilla, Varicela, DPT, bOPV, VPH, TDAP.",
    },
    {
        "unicodigo": "001413",
        "nombre": "Hospital Básico San Andrés",
        "tipo": "HOSPITAL BÁSICO",
        "nivel": "Nivel 2 · Atención Hospitalaria y Neonatal",
        "institucion": "MSP",
        "distrito": "13D07",
        "parroquia_dpa": "130550",
        "direccion": "Av. Carlos Alberto Aray, junto a la Vía E38",
        "lat": -0.40424,
        "lon": -79.90988,
        "rol_vacunal": "Profilaxis neonatal intrahospitalaria en partos institucionales (BCG y Hepatitis B Cero dentro de las primeras 24 horas).",
    },
]

PARISH_METADATA = {
    "130550": {
        "dpa_parroquia": "130550",
        "nombre": "Flavio Alfaro",
        "tipo_parroquia": "Urbana (Cabecera Cantonal) y Periferia Rural Matriz",
        "cabecera_nombre": "Ciudad de Flavio Alfaro",
        "cabecera_lat": -0.40461,
        "cabecera_lon": -79.90491,
        "pop_2022": 19956,
        "urban_pop_2022": 8312,
        "rural_pop_2022": 11644,
        "area_km2": 980.43,
    },
    "130551": {
        "dpa_parroquia": "130551",
        "nombre": "San Francisco de Novillo",
        "tipo_parroquia": "Parroquia Rural",
        "cabecera_nombre": "Cabecera Parroquial Novillo",
        "cabecera_lat": -0.21478,
        "cabecera_lon": -79.84814,
        "pop_2022": 2770,
        "urban_pop_2022": 0,
        "rural_pop_2022": 2770,
        "area_km2": 261.12,
    },
    "130552": {
        "dpa_parroquia": "130552",
        "nombre": "Zapallo",
        "tipo_parroquia": "Parroquia Rural",
        "cabecera_nombre": "Cabecera Parroquial Zapallo",
        "cabecera_lat": -0.44687,
        "cabecera_lon": -79.99394,
        "pop_2022": 3689,
        "urban_pop_2022": 0,
        "rural_pop_2022": 3689,
        "area_km2": 101.88,
    },
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def polygon_area_m2(ring: list[list[float]]) -> float:
    """Calcula el área aproximada en metros cuadrados de una huella de vivienda en latitud ecuatorial."""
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
    """Retorna (min_lon, min_lat, max_lon, max_lat) para indexación espacial rápida."""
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


def fetch_inec_wfs_layer(type_name: str, cql_filter: str, cache_name: str, skip_download: bool) -> dict:
    """Descarga y cachea una capa oficial WFS del GeoServer de INEC (geonode.inec.gob.ec)."""
    RAW_GIS_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = RAW_GIS_DIR / cache_name
    if skip_download and cache_path.exists():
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
        timeout=45,
        verify=False,
    )
    r.raise_for_status()
    data = r.json()
    cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def ensure_buildings_shard(skip_download: bool) -> Path:
    """Garantiza la existencia en caché del shard 2026 de edificaciones (QuadKey 210001110)."""
    RAW_GIS_DIR.mkdir(parents=True, exist_ok=True)
    gz_path = RAW_GIS_DIR / "ms_buildings_210001110.csv.gz"
    if skip_download and gz_path.exists():
        return gz_path
    if not gz_path.exists():
        r = requests.get(MS_BUILDINGS_2026_SHARD_URL, headers={"User-Agent": USER_AGENT}, timeout=60)
        r.raise_for_status()
        gz_path.write_bytes(r.content)
    return gz_path


def fetch_osm_places(skip_download: bool) -> list[dict]:
    RAW_GIS_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = RAW_GIS_DIR / "osm_places_1305.json"
    if cache_path.exists() and skip_download:
        return json.loads(cache_path.read_text(encoding="utf-8"))
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    q = '[out:json][timeout:25];(node["place"~"town|village|hamlet|locality"](-0.55,-80.06,-0.09,-79.60););out body;'
    for ep in ["https://overpass.kumi.systems/api/interpreter", "https://overpass-api.de/api/interpreter"]:
        try:
            r = requests.post(ep, data={"data": q}, headers={"User-Agent": USER_AGENT}, timeout=25)
            if r.status_code == 200 and r.json().get("elements"):
                elems = r.json()["elements"]
                cache_path.write_text(json.dumps(elems, ensure_ascii=False), encoding="utf-8")
                return elems
        except requests.RequestException:
            continue
    return []


def fetch_urban_rural_and_streets(skip_download: bool) -> dict:
    RAW_GIS_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = RAW_GIS_DIR / "osm_urban_rural_streets_1305.json"
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    q = """
    [out:json][timeout:25];
    (
      way["landuse"="residential"](-0.55,-80.06,-0.09,-79.60);
      way["highway"]["name"](-0.422,-79.925,-0.388,-79.888);
    );
    out body; >; out skel qt;
    """
    for ep in ["https://overpass.kumi.systems/api/interpreter", "https://overpass-api.de/api/interpreter"]:
        try:
            r = requests.post(ep, data={"data": q}, headers={"User-Agent": USER_AGENT}, timeout=30)
            if r.status_code == 200 and r.json().get("elements"):
                payload = r.json()
                cache_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                return payload
        except requests.RequestException:
            continue
    return {"elements": []}


def extract_urban_rural_and_streets_geojson(raw_osm: dict, parish_geoms: dict[str, dict]) -> tuple[dict, dict]:
    nodes = {
        el["id"]: [round(float(el["lon"]), 6), round(float(el["lat"]), 6)]
        for el in raw_osm.get("elements", [])
        if el.get("type") == "node"
    }
    town_lat, town_lon = -0.40461, -79.90491
    cs_lat, cs_lon = HEALTH_UNITS[0]["lat"], HEALTH_UNITS[0]["lon"]

    res_features = []
    streets_map: dict[str, list[list[list[float]]]] = {}

    for el in raw_osm.get("elements", []):
        if el.get("type") != "way":
            continue
        tags = el.get("tags", {})
        nds = [nodes[nid] for nid in el.get("nodes", []) if nid in nodes]
        if len(nds) < 2:
            continue

        if tags.get("landuse") == "residential" and len(nds) >= 4:
            clon = sum(p[0] for p in nds) / len(nds)
            clat = sum(p[1] for p in nds) / len(nds)
            matched_dpa = next((dpa for dpa, g in parish_geoms.items() if point_in_geom(clon, clat, g)), None)
            if matched_dpa is None:
                continue
            is_urban = (matched_dpa == "130550") and (haversine_km(town_lat, town_lon, clat, clon) <= 2.6)
            ring = [list(p) for p in nds]
            if ring[0] != ring[-1]:
                ring.append(ring[0])
            res_features.append({
                "type": "Feature",
                "properties": {
                    "osm_id": el["id"],
                    "zone_type": "URBANA" if is_urban else "RURAL",
                    "zone_label": "Zona Urbana Consolidada (Cabecera)" if is_urban else "Núcleo Poblado Rural",
                    "dpa_parroquia": matched_dpa,
                    "parish_name": PARISH_METADATA[matched_dpa]["nombre"],
                    "dist_cs_km": round(haversine_km(cs_lat, cs_lon, clat, clon), 2),
                },
                "geometry": {"type": "Polygon", "coordinates": [ring]},
            })
        elif "highway" in tags and tags.get("name"):
            streets_map.setdefault(tags["name"].strip(), []).append([list(p) for p in nds])

    street_features = []
    for name, segments in sorted(streets_map.items()):
        all_pts = [pt for seg in segments for pt in seg]
        clon = round(sum(p[0] for p in all_pts) / len(all_pts), 6)
        clat = round(sum(p[1] for p in all_pts) / len(all_pts), 6)
        street_features.append({
            "type": "Feature",
            "properties": {
                "name": name,
                "center_lat": clat,
                "center_lon": clon,
                "dist_cs_m": int(round(haversine_km(cs_lat, cs_lon, clat, clon) * 1000)),
            },
            "geometry": {"type": "MultiLineString", "coordinates": segments},
        })

    return (
        {"type": "FeatureCollection", "features": res_features},
        {"type": "FeatureCollection", "features": street_features},
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="ETL GIS Oficial INEC + ~16,000 Casas en Python puro.")
    parser.add_argument("--skip-download", action="store_true", help="Usa caché en data/raw/flavio_alfaro_gis/.")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    kpis_df = pd.read_csv(OUT_DIR / "flavio_alfaro_density_kpis.csv")
    k2025 = kpis_df[kpis_df["year"] == 2025].iloc[0].to_dict()
    growth_factor_22_25 = float(k2025["canton_pop_est"]) / 26415.0

    # 1. Descargar las 3 capas censales oficiales del GeoServer de INEC (1305 Flavio Alfaro)
    print("1/4 Cargando cartografía oficial INEC WFS (Parroquias, 108 Sectores y 297 Manzanas)...")
    inec_par_raw = fetch_inec_wfs_layer("geonode:parroquias", "code LIKE '1305%'", "inec_wfs_parroquias_1305.json", args.skip_download)
    inec_sec_raw = fetch_inec_wfs_layer("geonode:sec_anoni_ecu", "sector LIKE '1305%'", "inec_wfs_sectores_1305.json", args.skip_download)
    inec_mzn_raw = fetch_inec_wfs_layer("geonode:manzanas", "manzanas LIKE '1305%'", "inec_wfs_manzanas_1305.json", args.skip_download)

    parish_geoms: dict[str, dict] = {}
    parish_bboxes: dict[str, tuple[float, float, float, float]] = {}
    for feat in inec_par_raw["features"]:
        dpa = str(feat["properties"]["code"]).strip()
        if dpa in PARISH_METADATA:
            g = round_geom_coords(feat["geometry"], decimals=5)
            parish_geoms[dpa] = g
            parish_bboxes[dpa] = geom_bbox(g)

    # Indexar espacialmente los 108 Sectores Censales y las 297 Manzanas Censales de INEC
    sector_index = []
    for feat in inec_sec_raw["features"]:
        sec_code = str(feat["properties"]["sector"]).strip()
        g = round_geom_coords(feat["geometry"], decimals=6)
        sector_index.append((sec_code, geom_bbox(g), g))

    manzana_index = []
    for feat in inec_mzn_raw["features"]:
        mzn_code = str(feat["properties"]["manzanas"]).strip()
        g = round_geom_coords(feat["geometry"], decimals=6)
        manzana_index.append((mzn_code, geom_bbox(g), g))

    # 2. Procesar y clasificar cada una de las ~16,000 casas reales dentro del Cantón Flavio Alfaro
    print("2/4 Cruzando cada casa/edificación satelital (2026) con Manzanas y Sectores INEC...")
    gz_path = ensure_buildings_shard(args.skip_download)
    cs_lat, cs_lon = HEALTH_UNITS[0]["lat"], HEALTH_UNITS[0]["lon"]

    canton_min_lon = min(b[0] for b in parish_bboxes.values())
    canton_min_lat = min(b[1] for b in parish_bboxes.values())
    canton_max_lon = max(b[2] for b in parish_bboxes.values())
    canton_max_lat = max(b[3] for b in parish_bboxes.values())

    buildings_rows = []
    mzn_house_counts: dict[str, int] = {m[0]: 0 for m in manzana_index}
    sec_house_counts: dict[str, int] = {s[0]: 0 for s in sector_index}
    par_house_counts: dict[str, int] = {k: 0 for k in PARISH_METADATA}

    b_idx = 0
    with gzip.open(gz_path, "rt", encoding="utf-8") as f:
        for line in f:
            obj = json.loads(line)
            ring = obj["geometry"]["coordinates"][0]
            # Centroide rápido de vértices del techo
            n_pts = len(ring) - 1 if len(ring) > 1 else 1
            clon = sum(p[0] for p in ring[:n_pts]) / n_pts
            clat = sum(p[1] for p in ring[:n_pts]) / n_pts

            if not (canton_min_lon <= clon <= canton_max_lon and canton_min_lat <= clat <= canton_max_lat):
                continue

            # Verificar Manzana INEC primero (muy rápido por bbox pequeño)
            matched_mzn = None
            for m_code, mb, mg in manzana_index:
                if mb[0] <= clon <= mb[2] and mb[1] <= clat <= mb[3]:
                    if point_in_geom(clon, clat, mg):
                        matched_mzn = m_code
                        break

            # Verificar Sector Censal INEC
            matched_sec = None
            if matched_mzn is not None:
                # Los primeros 12 dígitos de la manzana INEC corresponden a su sector censal
                cand_sec = matched_mzn[:12]
                if cand_sec in sec_house_counts:
                    matched_sec = cand_sec
            if matched_sec is None:
                for s_code, sb, sg in sector_index:
                    if sb[0] <= clon <= sb[2] and sb[1] <= clat <= sb[3]:
                        if point_in_geom(clon, clat, sg):
                            matched_sec = s_code
                            break

            # Determinar Parroquia DPA oficial
            matched_dpa = None
            if matched_mzn and matched_mzn[:6] in PARISH_METADATA:
                matched_dpa = matched_mzn[:6]
            elif matched_sec and matched_sec[:6] in PARISH_METADATA:
                matched_dpa = matched_sec[:6]
            else:
                for dpa, pb in parish_bboxes.items():
                    if pb[0] <= clon <= pb[2] and pb[1] <= clat <= pb[3]:
                        if point_in_geom(clon, clat, parish_geoms[dpa]):
                            matched_dpa = dpa
                            break

            if matched_dpa is None:
                continue

            b_idx += 1
            par_house_counts[matched_dpa] += 1
            if matched_mzn:
                mzn_house_counts[matched_mzn] = mzn_house_counts.get(matched_mzn, 0) + 1
            if matched_sec:
                sec_house_counts[matched_sec] = sec_house_counts.get(matched_sec, 0) + 1

            # Clasificación Censal Oficial INEC según código DPA de 12/15 dígitos
            is_amanzanado = (matched_mzn is not None) or (matched_sec is not None and matched_sec[6:9] != "999")
            if is_amanzanado and matched_dpa == "130550":
                inec_zone = "URBANO_AMANZANADO"
            elif is_amanzanado:
                inec_zone = "CABECERA_RURAL_AMANZANADA"
            else:
                inec_zone = "RURAL_DISPERSO"

            compact_ring = [[round(p[0], 6), round(p[1], 6)] for p in ring]
            area_m2 = polygon_area_m2(compact_ring)
            dist_km = haversine_km(cs_lat, cs_lon, clat, clon)

            buildings_rows.append({
                "building_id": f"FA-VIV-{b_idx:05d}",
                "dpa_parroquia": matched_dpa,
                "parish_name": PARISH_METADATA[matched_dpa]["nombre"],
                "inec_sector": matched_sec or f"{matched_dpa}999000",
                "inec_manzana": matched_mzn or "DISPERSO",
                "inec_zone": inec_zone,
                "lat": round(clat, 6),
                "lon": round(clon, 6),
                "area_m2": area_m2,
                "dist_cs_m": int(round(dist_km * 1000)),
                "dist_cs_km": round(dist_km, 2),
                "coords_json": json.dumps(compact_ring),
            })

    buildings_df = pd.DataFrame(buildings_rows)
    buildings_df.to_parquet(OUT_DIR / "flavio_alfaro_buildings.parquet", index=False)

    # 3. Exportar GeoJSON oficial de las 297 Manzanas INEC y los 108 Sectores INEC enriquecidos con conteo real de casas
    print("3/4 Construyendo GeoJSON oficial de 297 Manzanas INEC y 108 Sectores Censales...")
    mzn_features = []
    for m_code, mb, mg in manzana_index:
        dpa = m_code[:6] if m_code[:6] in PARISH_METADATA else "130550"
        clon, clat = (mb[0] + mb[2]) * 0.5, (mb[1] + mb[3]) * 0.5
        n_viv = mzn_house_counts.get(m_code, 0)
        zone_lbl = "Urbano Amanzanado (Cabecera)" if dpa == "130550" else "Cabecera Parroquial Rural Amanzanada"
        mzn_features.append({
            "type": "Feature",
            "properties": {
                "manzana_id": m_code,
                "sector_id": m_code[:12],
                "dpa_parroquia": dpa,
                "parish_name": PARISH_METADATA[dpa]["nombre"],
                "zone_label": zone_lbl,
                "n_edificaciones": n_viv,
                "center_lat": round(clat, 6),
                "center_lon": round(clon, 6),
                "dist_cs_m": int(round(haversine_km(cs_lat, cs_lon, clat, clon) * 1000)),
            },
            "geometry": mg,
        })
    (OUT_DIR / "flavio_alfaro_inec_manzanas.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": mzn_features}, ensure_ascii=False), encoding="utf-8"
    )

    sec_features = []
    for s_code, sb, sg in sector_index:
        dpa = s_code[:6] if s_code[:6] in PARISH_METADATA else "130550"
        is_disp = s_code[6:9] == "999"
        clon, clat = (sb[0] + sb[2]) * 0.5, (sb[1] + sb[3]) * 0.5
        n_viv = sec_house_counts.get(s_code, 0)
        sec_features.append({
            "type": "Feature",
            "properties": {
                "sector_id": s_code,
                "dpa_parroquia": dpa,
                "parish_name": PARISH_METADATA[dpa]["nombre"],
                "tipo_sector": "Sector Rural Disperso (999)" if is_disp else "Sector Urbano / Amanzanado",
                "is_disperso": is_disp,
                "n_edificaciones": n_viv,
                "center_lat": round(clat, 6),
                "center_lon": round(clon, 6),
                "dist_cs_km": round(haversine_km(cs_lat, cs_lon, clat, clon), 2),
            },
            "geometry": sg,
        })
    (OUT_DIR / "flavio_alfaro_inec_sectores.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": sec_features}, ensure_ascii=False), encoding="utf-8"
    )

    # 4. Capas complementarias OSM (calles con nombre, recintos y parroquias enriquecidas)
    print("4/4 Exportando calles con nombre, recintos rurales e indicadores parroquiales...")
    raw_places = fetch_osm_places(args.skip_download)
    raw_urban_rural = fetch_urban_rural_and_streets(args.skip_download)
    urban_rural_gj, streets_gj = extract_urban_rural_and_streets_geojson(raw_urban_rural, parish_geoms)

    (OUT_DIR / "flavio_alfaro_urban_rural.geojson").write_text(json.dumps(urban_rural_gj, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "flavio_alfaro_streets.geojson").write_text(json.dumps(streets_gj, ensure_ascii=False), encoding="utf-8")
    pd.DataFrame(HEALTH_UNITS).to_csv(OUT_DIR / "flavio_alfaro_health_units.csv", index=False)

    recintos: list[dict] = []
    seen_names: set[tuple[str, str]] = set()
    for el in raw_places:
        tags = el.get("tags", {})
        name = (tags.get("name") or "").strip()
        lat, lon = el.get("lat"), el.get("lon")
        if not name or lat is None or lon is None:
            continue
        matched_dpa = next((dpa for dpa, g in parish_geoms.items() if point_in_geom(float(lon), float(lat), g)), None)
        if matched_dpa is None or (matched_dpa, name.upper()) in seen_names:
            continue
        seen_names.add((matched_dpa, name.upper()))
        dist_km = round(haversine_km(cs_lat, cs_lon, float(lat), float(lon)), 2)
        road_km = round(dist_km * 1.35, 1)
        recintos.append({
            "name": name,
            "place_type": tags.get("place", "hamlet"),
            "dpa_parroquia": matched_dpa,
            "parish_name": PARISH_METADATA[matched_dpa]["nombre"],
            "lat": round(float(lat), 5),
            "lon": round(float(lon), 5),
            "dist_cs_km": dist_km,
            "est_road_km": road_km,
            "est_travel_min": max(5, int(round((road_km / 32.0) * 60))),
            "strategy": (
                "Demanda intramural directa"
                if dist_km < 8.0
                else ("Brigada quincenal / canalización" if dist_km <= 18.0 else "Brigada móvil rural prioritaria")
            ),
        })

    recintos = sorted(recintos, key=lambda x: (-x["dist_cs_km"], x["name"]))
    pd.DataFrame(recintos).to_csv(OUT_DIR / "flavio_alfaro_recintos_distance.csv", index=False)

    features = []
    parish_rows = []
    for dpa, meta in PARISH_METADATA.items():
        pop_25 = int(round(meta["pop_2022"] * growth_factor_22_25))
        urb_25 = int(round(meta["urban_pop_2022"] * growth_factor_22_25))
        rur_25 = pop_25 - urb_25
        dens_25 = round(pop_25 / meta["area_km2"], 2)
        rural_pct = round((rur_25 / pop_25) * 100.0, 1)
        infants_25 = int(round(pop_25 * 0.0158))
        dist_cab = round(haversine_km(cs_lat, cs_lon, meta["cabecera_lat"], meta["cabecera_lon"]), 2)
        n_rec = sum(1 for r in recintos if r["dpa_parroquia"] == dpa)
        n_mzn = sum(1 for m in mzn_features if m["properties"]["dpa_parroquia"] == dpa)
        n_sec = sum(1 for s in sec_features if s["properties"]["dpa_parroquia"] == dpa)
        n_viv = par_house_counts[dpa]
        priority_score = round(min(100.0, 0.40 * rural_pct + 1.8 * dist_cab + max(0.0, 35.0 - dens_25) * 0.6), 1)
        tier = (
            "Crítica (Brigada Móvil Mensual)"
            if priority_score >= 70
            else ("Alta (Barrido Rural)" if priority_score >= 50 else "Moderada (Intramural + Periferia)")
        )

        props = {
            "dpa_parroquia": dpa,
            "nombre": meta["nombre"],
            "tipo_parroquia": meta["tipo_parroquia"],
            "area_km2": meta["area_km2"],
            "pop_2022": meta["pop_2022"],
            "pop_2025": pop_25,
            "urban_pop_2025": urb_25,
            "rural_pop_2025": rur_25,
            "density_2022": round(meta["pop_2022"] / meta["area_km2"], 2),
            "density_2025": dens_25,
            "rural_pct": rural_pct,
            "infant_cohort_2025": infants_25,
            "target_hexa3_doses": int(math.ceil(infants_25 * 0.90)),
            "target_srp2_doses": int(math.ceil(infants_25 * 0.95)),
            "dist_cabecera_cs_km": dist_cab,
            "est_travel_min": max(5, int(round((dist_cab * 1.35 / 35.0) * 60))),
            "n_sectores_inec": n_sec,
            "n_manzanas_inec": n_mzn,
            "n_edificaciones": n_viv,
            "n_recintos_osm": n_rec,
            "outreach_priority_score": priority_score,
            "outreach_tier": tier,
        }
        parish_rows.append(props)
        features.append({"type": "Feature", "properties": props, "geometry": parish_geoms[dpa]})

    (OUT_DIR / "flavio_alfaro_parishes.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False), encoding="utf-8"
    )
    pd.DataFrame(parish_rows).to_csv(OUT_DIR / "flavio_alfaro_parish_indicators.csv", index=False)

    zone_counts = buildings_df["inec_zone"].value_counts().to_dict()
    print("=== CARTOGRAFÍA OFICIAL INEC + EDIFICACIONES GENERADA EN 100% PYTHON ===")
    print(f"Parroquias INEC: {len(features)} | Sectores INEC: {len(sec_features)} | Manzanas INEC: {len(mzn_features)}")
    print(f"Total Casas / Edificaciones individuales cartografiadas: {len(buildings_df):,} -> {zone_counts}")


if __name__ == "__main__":
    main()
