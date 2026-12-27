"""
Generador Cartográfico y Geovisualizador Territorial (Estilo INEC Censo Ecuador)
exclusivo para el Cantón Flavio Alfaro (DPA 1305, Manabí) con diferenciación
URBANA vs. RURAL y modo de verificación domiciliaria hasta nivel vivienda (zoom 21).

Integra:
  1. Polígonos reales de límites parroquiales DPA (130550, 130551, 130552).
  2. Diferenciación espacial real URBANA vs. RURAL mediante polígonos residenciales OSM
     (Cabecera Cantonal Urbana vs. Núcleos Poblados Rurales dispersos) + 66 calles urbanas con nombre.
  3. 114 recintos rurales verificados espacialmente (Point-in-Polygon) con distancia al CS 001247.
  4. Zoom domiciliario hasta nivel vivienda (z=19–21) con mapa Satelital Híbrido (Esri Imagery +
     etiquetas viales), transparencia automática de polígonos al acercar (z>=15) y pin interactivo
     de verificación domiciliaria (Zona Urbana/Rural, Parroquia DPA, calle/recinto más cercano y ruta al CS).
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
import pandas as pd
import requests

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RAW_GIS_DIR = PROJECT_ROOT / "data" / "raw" / "flavio_alfaro_gis"
OUT_DIR = PROJECT_ROOT / "data" / "processed" / "flavio_alfaro"

USER_AGENT = "lac-immunization-gap-analytics-geovisualizador/2.0"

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
        "osm_query": "Parroquia Flavio Alfaro, Flavio Alfaro, Manabi, Ecuador",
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
        "osm_query": "Parroquia San Francisco de Novillo, Flavio Alfaro, Manabi, Ecuador",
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
        "osm_query": "Parroquia Zapallo, Flavio Alfaro, Manabi, Ecuador",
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


def point_in_ring(lon: float, lat: float, ring: list[list[float]]) -> bool:
    inside = False
    n = len(ring)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        intersect = ((yi > lat) != (yj > lat)) and (lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi)
        if intersect:
            inside = not inside
        j = i
    return inside


def point_in_geojson_geom(lon: float, lat: float, geom: dict) -> bool:
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])
    if gtype == "Polygon" and coords:
        return point_in_ring(lon, lat, coords[0])
    if gtype == "MultiPolygon":
        return any(poly and point_in_ring(lon, lat, poly[0]) for poly in coords)
    return False


def simplify_ring(ring: list[list[float]], step: int = 2) -> list[list[float]]:
    if len(ring) <= 120:
        return [[round(pt[0], 5), round(pt[1], 5)] for pt in ring]
    pts = [[round(pt[0], 5), round(pt[1], 5)] for pt in ring[::step]]
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    return pts


def fetch_parish_polygons(skip_download: bool) -> dict[str, dict]:
    RAW_GIS_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = RAW_GIS_DIR / "osm_parishes_1305.json"
    if skip_download and cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    geoms: dict[str, dict] = {}
    for dpa, meta in PARISH_METADATA.items():
        r = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": meta["osm_query"], "format": "json", "polygon_geojson": 1, "limit": 3},
            headers={"User-Agent": USER_AGENT},
            timeout=30,
        )
        r.raise_for_status()
        chosen = None
        for item in r.json():
            g = item.get("geojson", {})
            if g.get("type") in ("Polygon", "MultiPolygon"):
                chosen = g
                break
        if chosen is None:
            raise RuntimeError(f"No se obtuvo polígono para {meta['osm_query']}")

        if chosen["type"] == "Polygon":
            chosen["coordinates"] = [simplify_ring(ring, step=2) for ring in chosen["coordinates"]]
        elif chosen["type"] == "MultiPolygon":
            chosen["coordinates"] = [[simplify_ring(ring, step=2) for ring in poly] for poly in chosen["coordinates"]]
        geoms[dpa] = chosen
        time.sleep(1.1)

    cache_path.write_text(json.dumps(geoms, ensure_ascii=False), encoding="utf-8")
    return geoms


def fetch_osm_places(skip_download: bool) -> list[dict]:
    RAW_GIS_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = RAW_GIS_DIR / "osm_places_1305.json"
    if skip_download and cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    overpass_q = """
    [out:json][timeout:25];
    (
      node["place"~"town|village|hamlet|locality"](-0.55,-80.06,-0.09,-79.60);
    );
    out body;
    """
    elems = []
    for ep in ["https://overpass.kumi.systems/api/interpreter", "https://overpass-api.de/api/interpreter"]:
        try:
            r = requests.post(ep, data={"data": overpass_q}, headers={"User-Agent": USER_AGENT}, timeout=25)
            if r.status_code == 200:
                elems = r.json().get("elements", [])
                if elems:
                    break
        except requests.RequestException:
            continue

    cache_path.write_text(json.dumps(elems, ensure_ascii=False), encoding="utf-8")
    return elems


def fetch_urban_rural_and_streets(skip_download: bool) -> dict:
    """Descarga polígonos residenciales (urbano vs rural) y calles urbanas con nombre en Flavio Alfaro."""
    RAW_GIS_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = RAW_GIS_DIR / "osm_urban_rural_streets_1305.json"
    if skip_download and cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    q = """
    [out:json][timeout:25];
    (
      way["landuse"="residential"](-0.55,-80.06,-0.09,-79.60);
      way["highway"]["name"](-0.422,-79.925,-0.388,-79.888);
    );
    out body;
    >;
    out skel qt;
    """
    payload = {"elements": []}
    for ep in ["https://overpass.kumi.systems/api/interpreter", "https://overpass-api.de/api/interpreter"]:
        try:
            r = requests.post(ep, data={"data": q}, headers={"User-Agent": USER_AGENT}, timeout=30)
            if r.status_code == 200:
                payload = r.json()
                if payload.get("elements"):
                    break
        except requests.RequestException:
            continue

    cache_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload


def extract_urban_rural_layers(raw_osm: dict, parish_geoms: dict[str, dict]) -> tuple[dict, list[dict]]:
    """Convierte ways OSM en GeoJSON de manchas urbanas/rurales (filtradas al cantón) y listado de calles."""
    nodes = {
        el["id"]: (round(float(el["lon"]), 6), round(float(el["lat"]), 6))
        for el in raw_osm.get("elements", [])
        if el.get("type") == "node"
    }
    town_lat, town_lon = -0.40461, -79.90491

    res_features = []
    streets_map: dict[str, list[list[float]]] = {}

    for el in raw_osm.get("elements", []):
        if el.get("type") != "way":
            continue
        tags = el.get("tags", {})
        nds = [nodes[nid] for nid in el.get("nodes", []) if nid in nodes]
        if len(nds) < 2:
            continue

        # Polígonos residenciales -> clasificar Urbano Consolidado vs Núcleo Rural Disperso
        if tags.get("landuse") == "residential" and len(nds) >= 4:
            clon = sum(p[0] for p in nds) / len(nds)
            clat = sum(p[1] for p in nds) / len(nds)
            matched_dpa = None
            for dpa, geom in parish_geoms.items():
                if point_in_geojson_geom(clon, clat, geom):
                    matched_dpa = dpa
                    break
            if matched_dpa is None:
                continue

            dist_town = haversine_km(town_lat, town_lon, clat, clon)
            is_urban = (matched_dpa == "130550") and (dist_town <= 2.6)
            ring = [[p[0], p[1]] for p in nds]
            if ring[0] != ring[-1]:
                ring.append(ring[0])

            res_features.append({
                "type": "Feature",
                "properties": {
                    "osm_id": el["id"],
                    "zone_type": "URBANA" if is_urban else "RURAL",
                    "dpa_parroquia": matched_dpa,
                    "parish_name": PARISH_METADATA[matched_dpa]["nombre"],
                    "dist_cs_km": round(haversine_km(HEALTH_UNITS[0]["lat"], HEALTH_UNITS[0]["lon"], clat, clon), 2),
                },
                "geometry": {"type": "Polygon", "coordinates": [ring]},
            })

        # Calles con nombre en la cabecera urbana
        elif "highway" in tags and tags.get("name"):
            st_name = tags["name"].strip()
            coords = [[p[1], p[0]] for p in nds]  # Leaflet [lat, lon]
            streets_map.setdefault(st_name, []).append(coords)

    streets_list = []
    for name, segments in sorted(streets_map.items()):
        all_pts = [pt for seg in segments for pt in seg]
        clat = round(sum(p[0] for p in all_pts) / len(all_pts), 6)
        clon = round(sum(p[1] for p in all_pts) / len(all_pts), 6)
        streets_list.append({
            "name": name,
            "lat": clat,
            "lon": clon,
            "dist_cs_m": int(round(haversine_km(HEALTH_UNITS[0]["lat"], HEALTH_UNITS[0]["lon"], clat, clon) * 1000)),
            "segments": segments,
        })

    return {"type": "FeatureCollection", "features": res_features}, streets_list


def generate_inec_html(
    geojson_obj: dict,
    urban_rural_gj: dict,
    streets: list[dict],
    units: list[dict],
    recintos: list[dict],
    kpis_2025: dict,
    plan_2026: list[dict],
) -> str:
    gj_json = json.dumps(geojson_obj, ensure_ascii=False)
    ur_json = json.dumps(urban_rural_gj, ensure_ascii=False)
    st_json = json.dumps(streets, ensure_ascii=False)
    units_json = json.dumps(units, ensure_ascii=False)
    rec_json = json.dumps(recintos, ensure_ascii=False)
    kpis_json = json.dumps(kpis_2025, ensure_ascii=False)
    plan_json = json.dumps(plan_2026, ensure_ascii=False)

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>Geovisualizador Territorial INEC · Urbano/Rural y Domicilios — Flavio Alfaro (1305)</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="https://unpkg.com/leaflet.heat@0.2.0/dist/leaflet-heat.js"></script>
<style>
  :root {{
    --inec-navy: #0b2545;
    --inec-blue: #134074;
    --inec-cyan: #00a8e8;
    --inec-gold: #f4a261;
    --inec-red: #e63946;
    --inec-green: #2a9d8f;
    --panel-bg: rgba(255, 255, 255, 0.96);
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; font-family: 'Segoe UI', system-ui, -apple-system, sans-serif; }}
  body {{ display: flex; flex-direction: column; height: 100vh; overflow: hidden; background: #0b2545; }}

  .topbar {{
    height: 54px; background: linear-gradient(90deg, var(--inec-navy) 0%, var(--inec-blue) 100%);
    color: #fff; display: flex; align-items: center; justify-content: space-between;
    padding: 0 14px; border-bottom: 3px solid var(--inec-cyan); z-index: 1000; gap: 8px;
  }}
  .brand {{ display: flex; align-items: center; gap: 10px; min-width: 240px; }}
  .badge-dpa {{
    background: var(--inec-cyan); color: #061a2e; font-weight: 800; font-size: 11px;
    padding: 4px 7px; border-radius: 4px; letter-spacing: 0.4px; white-space: nowrap;
  }}
  .brand-title {{ font-size: 14px; font-weight: 700; line-height: 1.15; }}
  .brand-sub {{ font-size: 10.5px; color: #b8d4f2; }}

  .nav-filters {{ display: flex; align-items: center; gap: 6px; flex-wrap: nowrap; }}
  .nav-filters select, .nav-filters input {{
    background: rgba(255,255,255,0.12); color: #fff; border: 1px solid rgba(255,255,255,0.28);
    padding: 5px 8px; border-radius: 4px; font-size: 11.5px; outline: none;
  }}
  .nav-filters select option {{ color: #111; background: #fff; }}
  .nav-filters input::placeholder {{ color: #cbdcf0; }}
  .btn-nav {{
    background: var(--inec-cyan); color: #04182b; border: none; padding: 6px 9px;
    border-radius: 4px; font-size: 11.5px; font-weight: 700; cursor: pointer; white-space: nowrap;
  }}
  .btn-nav.urban {{ background: #2a9d8f; color: #fff; }}
  .btn-nav.pin-off {{ background: #f4a261; color: #1d1d1d; }}
  .btn-nav.pin-on {{ background: #e63946; color: #fff; box-shadow: 0 0 0 2px #fff inset; }}
  .btn-nav:hover {{ filter: brightness(1.08); }}

  .workspace {{ display: flex; flex: 1; position: relative; overflow: hidden; }}
  #map {{ flex: 1; height: 100%; z-index: 1; }}
  #map.pin-cursor {{ cursor: crosshair !important; }}

  .left-panel {{
    width: 280px; background: var(--panel-bg); border-right: 1px solid #d5dfe8;
    padding: 11px; overflow-y: auto; z-index: 500; box-shadow: 2px 0 10px rgba(0,0,0,0.12);
  }}
  .right-panel {{
    width: 335px; background: var(--panel-bg); border-left: 1px solid #d5dfe8;
    padding: 13px; overflow-y: auto; z-index: 500; box-shadow: -2px 0 10px rgba(0,0,0,0.12);
  }}

  .sec-title {{
    font-size: 10.5px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.6px;
    color: var(--inec-blue); margin: 9px 0 5px 0; border-bottom: 1px solid #e3eaf2; padding-bottom: 3px;
  }}
  .sec-title:first-child {{ margin-top: 0; }}

  .control-select {{
    width: 100%; padding: 6px 8px; border: 1px solid #bcccdc; border-radius: 5px;
    font-size: 12px; font-weight: 600; color: #102a43; background: #f8fbff; margin-bottom: 6px;
  }}
  .layer-item {{
    display: flex; align-items: center; gap: 7px; font-size: 12px; color: #243b53;
    padding: 3px 0; cursor: pointer;
  }}
  .layer-item input {{ accent-color: var(--inec-blue); cursor: pointer; }}

  .legend-box {{
    background: #f4f7fb; border: 1px solid #dde6f0; border-radius: 6px; padding: 7px 9px; margin-top: 5px;
  }}
  .legend-row {{ display: flex; align-items: center; gap: 7px; font-size: 11px; color: #334e68; margin: 3px 0; }}
  .swatch {{ width: 14px; height: 14px; border-radius: 3px; border: 1px solid rgba(0,0,0,0.25); flex-shrink: 0; }}
  .dot-swatch {{ width: 10px; height: 10px; border-radius: 50%; display: inline-block; flex-shrink: 0; }}

  .zoom-badge {{
    position: absolute; bottom: 14px; left: 294px; z-index: 600;
    background: rgba(11,37,69,0.88); color: #fff; padding: 5px 10px; border-radius: 5px;
    font-size: 11px; font-weight: 600; border: 1px solid #00a8e8; pointer-events: none;
  }}

  .dpa-header {{
    background: linear-gradient(135deg, #0b2545, #1b4965); color: #fff;
    padding: 10px 12px; border-radius: 7px; margin-bottom: 9px;
  }}
  .dpa-code {{ font-size: 10.5px; color: #89c2d9; font-weight: 700; text-transform: uppercase; }}
  .dpa-name {{ font-size: 16.5px; font-weight: 800; margin-top: 2px; }}
  .dpa-type {{ font-size: 11px; color: #d9ed92; margin-top: 2px; }}

  .kpi-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 7px; margin-bottom: 9px; }}
  .kpi-card {{
    background: #f0f5fa; border-left: 3.5px solid var(--inec-cyan);
    padding: 6px 8px; border-radius: 5px;
  }}
  .kpi-card.warn {{ border-left-color: var(--inec-gold); }}
  .kpi-card.crit {{ border-left-color: var(--inec-red); }}
  .kpi-card.ok {{ border-left-color: var(--inec-green); }}
  .kpi-lbl {{ font-size: 10px; color: #486581; font-weight: 600; }}
  .kpi-val {{ font-size: 15px; font-weight: 800; color: #102a43; margin-top: 1px; }}
  .kpi-sub {{ font-size: 9.5px; color: #627d98; }}

  .bar-row {{ margin: 5px 0; }}
  .bar-lbl {{ display: flex; justify-content: space-between; font-size: 11px; color: #243b53; margin-bottom: 2px; }}
  .bar-track {{ height: 7px; background: #e1e8f0; border-radius: 4px; overflow: hidden; }}
  .bar-fill {{ height: 100%; border-radius: 4px; background: var(--inec-blue); }}

  .mini-table {{ width: 100%; border-collapse: collapse; font-size: 11px; margin-top: 5px; }}
  .mini-table th {{ background: #e6eff8; color: #102a43; text-align: left; padding: 5px; font-weight: 700; }}
  .mini-table td {{ padding: 5px; border-bottom: 1px solid #edf2f7; color: #243b53; }}
  .mini-table tr:hover {{ background: #f8fbff; cursor: pointer; }}

  .zone-pill {{
    display: inline-block; padding: 3px 8px; border-radius: 12px; font-size: 11px; font-weight: 800; margin-top: 4px;
  }}
  .zone-pill.urb {{ background: #00a8e8; color: #04182b; }}
  .zone-pill.rur {{ background: #f4a261; color: #2b1400; }}

  .pulse-cs {{
    width: 18px; height: 18px; border-radius: 50%; background: #e63946;
    border: 2.5px solid #fff; box-shadow: 0 0 0 rgba(230,57,70, 0.7); animation: pulse 1.8s infinite;
  }}
  .hosp-marker {{
    width: 16px; height: 16px; border-radius: 4px; background: #1d3557;
    border: 2px solid #fff; box-shadow: 0 1px 5px rgba(0,0,0,0.4);
  }}
  @keyframes pulse {{
    0% {{ box-shadow: 0 0 0 0 rgba(230, 57, 70, 0.75); }}
    70% {{ box-shadow: 0 0 0 14px rgba(230, 57, 70, 0); }}
    100% {{ box-shadow: 0 0 0 0 rgba(230, 57, 70, 0); }}
  }}
  .parish-tooltip {{
    background: rgba(11, 37, 69, 0.92); color: #fff; border: 1px solid #00a8e8;
    border-radius: 5px; padding: 6px 8px; font-size: 11.5px;
  }}
</style>
</head>
<body>

<div class="topbar">
  <div class="brand">
    <span class="badge-dpa">DPA 1305 · MANABÍ</span>
    <div>
      <div class="brand-title">GEOVISUALIZADOR URBANO / RURAL Y DOMICILIARIO — FLAVIO ALFARO</div>
      <div class="brand-sub">INEC Censo 2022 · Red MSP 13D07 (CS 001247) · Zoom nivel vivienda (z=21)</div>
    </div>
  </div>
  <div class="nav-filters">
    <select id="parishJump" title="Ir a Parroquia DPA">
      <option value="ALL">1305 · Todo el Cantón</option>
      <option value="130550">130550 · Flavio Alfaro</option>
      <option value="130551">130551 · San Fco. de Novillo</option>
      <option value="130552">130552 · Zapallo</option>
    </select>
    <input type="text" id="globalSearch" list="searchList" placeholder="Buscar calle urbana o recinto..."/>
    <datalist id="searchList"></datalist>
    <button class="btn-nav urban" onclick="zoomToUrbanDomicilios()" title="Acercar a la cabecera urbana en satélite nivel vivienda">🏠 Zona Urbana</button>
    <button id="btnPinMode" class="btn-nav pin-off" onclick="togglePinMode()" title="Activa clic en el mapa para verificar cualquier domicilio">📍 Verificar Domicilio</button>
    <button class="btn-nav" onclick="resetCantonView()">Vista Cantonal</button>
  </div>
</div>

<div class="workspace">
  <div class="left-panel">
    <div class="sec-title">1. Coroplético Parroquial (Zoom &lt; 15)</div>
    <select id="metricSelect" class="control-select" onchange="updateChoropleth()">
      <option value="density_2025">Densidad Poblacional (hab/km² · 2025)</option>
      <option value="rural_pct">Porcentaje Población Rural Dispersa (%)</option>
      <option value="pop_2025">Población Total Proyectada (2025)</option>
      <option value="infant_cohort_2025">Cohorte Objetivo &lt; 1 Año (Nacidos est.)</option>
      <option value="outreach_priority_score">Índice Prioridad Brigada Extramural (0–100)</option>
    </select>
    <div id="legendContainer" class="legend-box"></div>

    <div class="sec-title">2. Mapa Base (Hasta Zoom Domicilio z=21)</div>
    <select id="basemapSelect" class="control-select" onchange="switchBasemap()">
      <option value="sat_hybrid">Satelital Híbrido + Calles (Ver Domicilios)</option>
      <option value="inec_topo" selected>INEC Institucional · Topográfico (Esri)</option>
      <option value="osm">Vial Urbano y Manzanas (OpenStreetMap)</option>
      <option value="inec_gray">INEC Censal Claro · Gris Limpio (Esri)</option>
      <option value="topo">Relieve Rural (OpenTopoMap)</option>
      <option value="dark">Modo Oscuro Analítico (Esri Dark)</option>
    </select>

    <div class="sec-title">3. Capas Urbano / Rural y MSP</div>
    <label class="layer-item"><input type="checkbox" id="chkUrban" checked onchange="toggleLayers()"/> <b style="color:#0077b6;">Zona Urbana Consolidada</b> (Cabecera · 31.5%)</label>
    <label class="layer-item"><input type="checkbox" id="chkRuralClusters" checked onchange="toggleLayers()"/> <b style="color:#c85a17;">Núcleos Poblados Rurales</b> (Dispersos · 68.5%)</label>
    <label class="layer-item"><input type="checkbox" id="chkStreets" checked onchange="toggleLayers()"/> Red Vial Urbana con Nombre (66 calles)</label>
    <label class="layer-item"><input type="checkbox" id="chkParishes" checked onchange="toggleLayers()"/> Límites Parroquiales DPA (3)</label>
    <label class="layer-item"><input type="checkbox" id="chkUnits" checked onchange="toggleLayers()"/> Unidades MSP (001247 / 001413)</label>
    <label class="layer-item"><input type="checkbox" id="chkRings" checked onchange="toggleLayers()"/> Anillos Captación CS (5, 12 y 20.68 km)</label>
    <label class="layer-item"><input type="checkbox" id="chkRecintos" checked onchange="toggleLayers()"/> Recintos Rurales OSM (114)</label>
    <label class="layer-item"><input type="checkbox" id="chkLines" onchange="toggleLayers()"/> Vectores Extramurales hacia CS 001247</label>
    <label class="layer-item"><input type="checkbox" id="chkHeat" onchange="toggleLayers()"/> Mapa de Calor de Demanda Rural</label>

    <div class="sec-title">4. Simbología Urbano vs. Rural</div>
    <div class="legend-box">
      <div class="legend-row"><span class="swatch" style="background:rgba(0,168,232,0.45);border:2px solid #0077b6;"></span> <b>Área Urbana Cabecera</b> (8,312 hab)</div>
      <div class="legend-row"><span class="swatch" style="background:rgba(244,162,97,0.55);border:2px solid #c85a17;"></span> <b>Núcleos Rurales Dispersos</b> (18,103 hab)</div>
      <div class="legend-row"><span class="dot-swatch" style="background:#e63946;border:2px solid #900;"></span> <b>CS Flavio Alfaro (001247)</b></div>
      <div class="legend-row"><span class="dot-swatch" style="background:#1d3557;border-radius:2px;"></span> <b>Hosp. Básico San Andrés (001413)</b></div>
    </div>
  </div>

  <div id="map"></div>
  <div id="zoomBadge" class="zoom-badge">Zoom: 10 · Escala Cantonal (acerca a z≥15 para vista de calles y domicilios)</div>

  <div class="right-panel" id="inspectorPanel"></div>
</div>

<script>
const GEOJSON_DATA = {gj_json};
const URBAN_RURAL_GJ = {ur_json};
const STREETS_DATA = {st_json};
const HEALTH_UNITS = {units_json};
const RECINTOS = {rec_json};
const CANTON_KPIS = {kpis_json};
const PLAN_2026 = {plan_json};

const map = L.map('map', {{ zoomControl: true, maxZoom: 21 }}).setView([-0.335, -79.845], 10);

const esriSat = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}', {{
  attribution: '© Esri World Imagery', maxNativeZoom: 19, maxZoom: 21
}});
const esriLabels = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{{z}}/{{y}}/{{x}}', {{
  maxNativeZoom: 19, maxZoom: 21, opacity: 0.85
}});
const esriPlaces = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{{z}}/{{y}}/{{x}}', {{
  maxNativeZoom: 19, maxZoom: 21
}});

const BASEMAPS = {{
  sat_hybrid: L.layerGroup([esriSat, esriLabels, esriPlaces]),
  inec_topo: L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{{z}}/{{y}}/{{x}}', {{ attribution: '© INEC DPA / Esri Topo', maxNativeZoom: 19, maxZoom: 21 }}),
  osm: L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{ attribution: '© OpenStreetMap', maxNativeZoom: 19, maxZoom: 21 }}),
  inec_gray: L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{{z}}/{{y}}/{{x}}', {{ attribution: '© Esri Light Gray', maxNativeZoom: 16, maxZoom: 21 }}),
  topo: L.tileLayer('https://{{s}}.tile.opentopomap.org/{{z}}/{{x}}/{{y}}.png', {{ attribution: '© OpenTopoMap', maxNativeZoom: 17, maxZoom: 21 }}),
  dark: L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{{z}}/{{y}}/{{x}}', {{ attribution: '© Esri Dark Gray', maxNativeZoom: 16, maxZoom: 21 }})
}};
let currentBase = BASEMAPS.inec_topo.addTo(map);

function switchBasemap(forcedKey) {{
  const val = forcedKey || document.getElementById('basemapSelect').value;
  document.getElementById('basemapSelect').value = val;
  map.removeLayer(currentBase);
  currentBase = BASEMAPS[val].addTo(map);
}}

const METRIC_CONFIG = {{
  density_2025: {{
    label: 'Densidad Poblacional (hab/km²)',
    bins: [15, 25, 35],
    colors: ['#d8f3dc', '#74c69d', '#2d6a4f', '#081c15'],
    labels: ['< 15 hab/km² (Muy dispersa)', '15 – 25 hab/km² (Baja)', '25 – 35 hab/km² (Moderada)', '> 35 hab/km² (Mayor densidad rural)']
  }},
  rural_pct: {{
    label: 'Población Rural Dispersa (%)',
    bins: [60, 80, 95],
    colors: ['#fff3b0', '#f4a261', '#e76f51', '#9e2a2b'],
    labels: ['< 60% rural', '60% – 80% rural', '80% – 95% rural', '100% Parroquia Rural']
  }},
  pop_2025: {{
    label: 'Población Proyectada 2025',
    bins: [3000, 5000, 15000],
    colors: ['#deebf7', '#9ecae1', '#3182bd', '#08519c'],
    labels: ['< 3,000 hab', '3,000 – 5,000 hab', '5,000 – 15,000 hab', '> 15,000 hab (Parroquia Matriz)']
  }},
  infant_cohort_2025: {{
    label: 'Cohorte Objetivo < 1 Año (2025)',
    bins: [50, 70, 200],
    colors: ['#f2f0f7', '#cbc9e2', '#9e9ac8', '#54278f'],
    labels: ['< 50 niños/año', '50 – 70 niños/año', '70 – 200 niños/año', '> 200 niños/año']
  }},
  outreach_priority_score: {{
    label: 'Prioridad Brigada Extramural (0–100)',
    bins: [40, 60, 75],
    colors: ['#ccece6', '#feb24c', '#fd8d3c', '#bd0026'],
    labels: ['< 40 (Acceso cercano al CS)', '40 – 60 (Prioridad media)', '60 – 75 (Alta prioridad rural)', '> 75 (Brigada móvil crítica)']
  }}
}};

function getColor(val, metric) {{
  const cfg = METRIC_CONFIG[metric];
  if (val >= cfg.bins[2]) return cfg.colors[3];
  if (val >= cfg.bins[1]) return cfg.colors[2];
  if (val >= cfg.bins[0]) return cfg.colors[1];
  return cfg.colors[0];
}}

function haversineKm(lat1, lon1, lat2, lon2) {{
  const R = 6371;
  const dLat = (lat2 - lat1) * Math.PI / 180;
  const dLon = (lon2 - lon1) * Math.PI / 180;
  const a = Math.sin(dLat/2)**2 + Math.cos(lat1*Math.PI/180)*Math.cos(lat2*Math.PI/180)*Math.sin(dLon/2)**2;
  return 2 * R * Math.asin(Math.sqrt(a));
}}

function pointInRing(lon, lat, ring) {{
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {{
    const xi = ring[i][0], yi = ring[i][1];
    const xj = ring[j][0], yj = ring[j][1];
    const intersect = ((yi > lat) !== (yj > lat)) && (lon < (xj - xi) * (lat - yi) / ((yj - yi) || 1e-12) + xi);
    if (intersect) inside = !inside;
  }}
  return inside;
}}

let selectedDpa = 'ALL';
let pinMode = false;
let domicilioMarker = null;
let parishLayer = null;

const urbanGroup = L.layerGroup().addTo(map);
const ruralClustersGroup = L.layerGroup().addTo(map);
const streetsGroup = L.layerGroup().addTo(map);
const unitsGroup = L.layerGroup().addTo(map);
const ringsGroup = L.layerGroup().addTo(map);
const recintosGroup = L.layerGroup().addTo(map);
const linesGroup = L.layerGroup();

const heatPoints = RECINTOS.map(r => [r.lat, r.lon, Math.min(1.0, 0.35 + r.dist_cs_km / 30.0)]);
const heatLayer = L.heatLayer(heatPoints, {{ radius: 26, blur: 18, maxZoom: 13 }});

// 1. Capas reales URBANA vs NÚCLEOS RURALES (polígonos residenciales OSM)
URBAN_RURAL_GJ.features.forEach(feat => {{
  const isUrb = feat.properties.zone_type === 'URBANA';
  const lyr = L.geoJSON(feat, {{
    style: {{
      fillColor: isUrb ? '#00a8e8' : '#f4a261',
      color: isUrb ? '#0077b6' : '#c85a17',
      weight: isUrb ? 2.2 : 1.5,
      fillOpacity: isUrb ? 0.32 : 0.42
    }}
  }});
  lyr.bindTooltip(
    isUrb
      ? `<b>ZONA URBANA CONSOLIDADA</b><br/>Cabecera Cantonal Flavio Alfaro (8,312 hab · 31.5%)`
      : `<b>NÚCLEO POBLADO RURAL</b><br/>Parroquia ${{feat.properties.parish_name}} · ${{feat.properties.dist_cs_km}} km al CS 001247`
  );
  if (isUrb) lyr.addTo(urbanGroup);
  else lyr.addTo(ruralClustersGroup);
}});

// 2. Red Vial Urbana con Nombre (66 calles buscables)
const datalist = document.getElementById('searchList');
STREETS_DATA.forEach(st => {{
  const opt = document.createElement('option');
  opt.value = `Calle: ${{st.name}} (Zona Urbana)`;
  datalist.appendChild(opt);

  st.segments.forEach(seg => {{
    L.polyline(seg, {{ color: '#00b4d8', weight: 2.5, opacity: 0.75 }})
      .bindTooltip(`<b>Calle ${{st.name}}</b> (Zona Urbana · ${{st.dist_cs_m}} m al CS 001247)`)
      .addTo(streetsGroup);
  }});
}});

function getCurrentParishOpacity(isSel) {{
  const z = map.getZoom();
  if (z >= 15) return 0.03;  // Transparencia automática al acercar a nivel calle / vivienda
  return isSel ? 0.62 : 0.44;
}}

function buildParishLayer() {{
  const metric = document.getElementById('metricSelect').value;
  if (parishLayer) map.removeLayer(parishLayer);

  parishLayer = L.geoJSON(GEOJSON_DATA, {{
    style: feature => {{
      const p = feature.properties;
      const isSel = selectedDpa === p.dpa_parroquia;
      return {{
        fillColor: getColor(p[metric], metric),
        weight: isSel ? 3.5 : 2,
        opacity: 1,
        color: isSel ? '#00a8e8' : '#0b2545',
        dashArray: isSel ? '' : '4',
        fillOpacity: getCurrentParishOpacity(isSel)
      }};
    }},
    onEachFeature: (feature, layer) => {{
      const p = feature.properties;
      layer.bindTooltip(
        `<div class="parish-tooltip"><b>DPA ${{p.dpa_parroquia}} · ${{p.nombre}}</b><br/>` +
        `Urbano: <b>${{p.urban_pop_2025.toLocaleString()}}</b> · Rural: <b>${{p.rural_pop_2025.toLocaleString()}} (${{p.rural_pct}}%)</b><br/>` +
        `Densidad: <b>${{p.density_2025}} hab/km²</b></div>`,
        {{ sticky: true }}
      );
      layer.on('click', e => {{
        if (pinMode) {{
          inspectDomicilio(e.latlng.lat, e.latlng.lng);
          return;
        }}
        selectedDpa = p.dpa_parroquia;
        document.getElementById('parishJump').value = selectedDpa;
        map.fitBounds(layer.getBounds(), {{ padding: [24, 24] }});
        updateChoropleth();
        renderParishInspector(p);
      }});
    }}
  }});
  if (document.getElementById('chkParishes').checked) parishLayer.addTo(map);
}}

function renderLegend() {{
  const metric = document.getElementById('metricSelect').value;
  const cfg = METRIC_CONFIG[metric];
  let html = `<div style="font-size:11px;font-weight:700;color:#102a43;margin-bottom:4px;">${{cfg.label}}</div>`;
  for (let i = 0; i < cfg.colors.length; i++) {{
    html += `<div class="legend-row"><span class="swatch" style="background:${{cfg.colors[i]}}"></span><span>${{cfg.labels[i]}}</span></div>`;
  }}
  document.getElementById('legendContainer').innerHTML = html;
}}

function updateChoropleth() {{
  renderLegend();
  buildParishLayer();
}}

// Actualizar transparencia de polígonos y badge de escala al hacer zoom
map.on('zoomend', () => {{
  const z = map.getZoom();
  const badge = document.getElementById('zoomBadge');
  if (z >= 18) {{
    badge.innerHTML = `Zoom: ${{z}} · <b>NIVEL VIVIENDA / DOMICILIO</b> (polígonos transparentes · clic con 📍 para verificar casa)`;
  }} else if (z >= 15) {{
    badge.innerHTML = `Zoom: ${{z}} · <b>Nivel Manzana / Calles Urbanas</b> (acerca a z≥18 para techo de vivienda)`;
  }} else {{
    badge.innerHTML = `Zoom: ${{z}} · Escala Cantonal / Parroquial (acerca a z≥15 para vista de calles y domicilios)`;
  }}
  if (parishLayer) {{
    parishLayer.setStyle(feature => {{
      const isSel = selectedDpa === feature.properties.dpa_parroquia;
      return {{ fillOpacity: getCurrentParishOpacity(isSel) }};
    }});
  }}
}});

// Anillos de captación desde CS Flavio Alfaro (001247)
const csUnit = HEALTH_UNITS[0];
[
  {{ r: 5000, c: '#2a9d8f', lbl: 'Anillo 5 km (Urbano y Periurbano)' }},
  {{ r: 12000, c: '#f4a261', lbl: 'Anillo 12 km (Rural Intermedio)' }},
  {{ r: 20680, c: '#e63946', lbl: 'Radio Equivalente Cantonal Req = 20.68 km' }}
].forEach(ring => {{
  L.circle([csUnit.lat, csUnit.lon], {{
    radius: ring.r, color: ring.c, weight: 1.6, dashArray: '6,6', fill: false, interactive: false
  }}).addTo(ringsGroup);
}});

// Unidades de Salud MSP
HEALTH_UNITS.forEach(u => {{
  const icon = L.divIcon({{
    className: '',
    html: u.unicodigo === '001247' ? '<div class="pulse-cs"></div>' : '<div class="hosp-marker"></div>',
    iconSize: [18, 18], iconAnchor: [9, 9]
  }});
  const m = L.marker([u.lat, u.lon], {{ icon }}).addTo(unitsGroup);
  m.bindTooltip(`<b>MSP ${{u.unicodigo}} · ${{u.nombre}}</b><br/>${{u.nivel}}`);
  m.on('click', () => renderUnitInspector(u));
}});

// Recintos Rurales OSM (114)
RECINTOS.forEach(r => {{
  const opt = document.createElement('option');
  opt.value = `Recinto: ${{r.name}} (${{r.parish_name}})`;
  datalist.appendChild(opt);

  const col = r.dist_cs_km < 10 ? '#2a9d8f' : (r.dist_cs_km <= 20 ? '#f4a261' : '#e63946');
  const radius = r.place_type === 'town' ? 6.5 : (r.place_type === 'village' ? 5.5 : 4.2);
  const cm = L.circleMarker([r.lat, r.lon], {{
    radius, fillColor: col, color: '#0b2545', weight: 1.1, fillOpacity: 0.9
  }}).addTo(recintosGroup);

  cm.bindTooltip(`<b>${{r.name}}</b> (${{r.parish_name}})<br/>Distancia al CS 001247: <b>${{r.dist_cs_km}} km</b> (~${{r.est_travel_min}} min)`);
  cm.on('click', () => renderRecintoInspector(r));

  if (r.place_type === 'village' || r.dist_cs_km >= 18) {{
    L.polyline([[csUnit.lat, csUnit.lon], [r.lat, r.lon]], {{
      color: col, weight: 1.1, opacity: 0.5, dashArray: '3,6'
    }}).addTo(linesGroup);
  }}
}});

// Modo Verificación Domiciliaria (clic en cualquier techo/calle/predio)
function togglePinMode(forceState) {{
  pinMode = typeof forceState === 'boolean' ? forceState : !pinMode;
  const btn = document.getElementById('btnPinMode');
  const mapEl = document.getElementById('map');
  if (pinMode) {{
    btn.className = 'btn-nav pin-on';
    btn.innerText = '📍 Clic en Vivienda (ACTIVO)';
    mapEl.classList.add('pin-cursor');
  }} else {{
    btn.className = 'btn-nav pin-off';
    btn.innerText = '📍 Verificar Domicilio';
    mapEl.classList.remove('pin-cursor');
  }}
}}

map.on('click', e => {{
  if (pinMode) inspectDomicilio(e.latlng.lat, e.latlng.lng);
}});

function inspectDomicilio(lat, lon) {{
  if (domicilioMarker) map.removeLayer(domicilioMarker);
  domicilioMarker = L.marker([lat, lon], {{ draggable: true }}).addTo(map);
  domicilioMarker.on('dragend', ev => {{
    const pos = ev.target.getLatLng();
    inspectDomicilio(pos.lat, pos.lng);
  }});

  // 1. Determinar Parroquia DPA exacta
  let parish = null;
  for (const f of GEOJSON_DATA.features) {{
    const g = f.geometry;
    const hit = g.type === 'Polygon'
      ? pointInRing(lon, lat, g.coordinates[0])
      : g.coordinates.some(poly => pointInRing(lon, lat, poly[0]));
    if (hit) {{ parish = f.properties; break; }}
  }}

  // 2. Determinar Zona URBANA vs RURAL (verificando polígonos urbanos OSM o cercanía a red vial urbana)
  let inUrbanPoly = false;
  for (const uf of URBAN_RURAL_GJ.features) {{
    if (uf.properties.zone_type === 'URBANA' && pointInRing(lon, lat, uf.geometry.coordinates[0])) {{
      inUrbanPoly = true; break;
    }}
  }}
  let nearestStreet = null, minStreetDist = 99999;
  STREETS_DATA.forEach(s => {{
    const dm = haversineKm(lat, lon, s.lat, s.lon) * 1000;
    if (dm < minStreetDist) {{ minStreetDist = dm; nearestStreet = s; }}
  }});
  const isUrbanZone = inUrbanPoly || (minStreetDist <= 280);

  // 3. Recinto más cercano
  let nearestRec = null, minRecDist = 999;
  RECINTOS.forEach(r => {{
    const dk = haversineKm(lat, lon, r.lat, r.lon);
    if (dk < minRecDist) {{ minRecDist = dk; nearestRec = r; }}
  }});

  const distCsKm = haversineKm(lat, lon, csUnit.lat, csUnit.lon);
  const distCsM = Math.round(distCsKm * 1000);
  const walkMin = Math.max(2, Math.round((distCsKm * 1.25 / 4.5) * 60));
  const driveMin = Math.max(2, Math.round((distCsKm * 1.35 / 32.0) * 60));
  const gmapsUrl = `https://www.google.com/maps?q=${{lat.toFixed(6)}},${{lon.toFixed(6)}}`;

  domicilioMarker.bindPopup(
    `<b>📍 Domicilio Verificado</b><br/>` +
    `Clasificación: <b>${{isUrbanZone ? 'ZONA URBANA' : 'ZONA RURAL DISPERSA'}}</b><br/>` +
    `Distancia al CS 001247: <b>${{distCsKm < 1 ? distCsM + ' m' : distCsKm.toFixed(2) + ' km'}}</b>`
  ).openPopup();

  document.getElementById('inspectorPanel').innerHTML = `
    <div class="dpa-header" style="background:linear-gradient(135deg,#023e8a,#0077b6);">
      <div class="dpa-code">VERIFICACIÓN DOMICILIARIA · VISITA EXTRAMURAL</div>
      <div class="dpa-name">${{parish ? 'Parroquia ' + parish.nombre : 'Fuera del límite cantonal'}}</div>
      <span class="zone-pill ${{isUrbanZone ? 'urb' : 'rur'}}">${{isUrbanZone ? '🏙️ ZONA URBANA (Cabecera Cantonal)' : '🌿 ZONA RURAL DISPERSA'}}</span>
    </div>
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-lbl">Distancia al CS 001247</div><div class="kpi-val">${{distCsKm < 1 ? distCsM + ' m' : distCsKm.toFixed(2) + ' km'}}</div><div class="kpi-sub">Desde este domicilio</div></div>
      <div class="kpi-card ok"><div class="kpi-lbl">Tiempo Estimado</div><div class="kpi-val">${{distCsKm < 2 ? walkMin + ' min a pie' : driveMin + ' min auto'}}</div><div class="kpi-sub">Acceso al CS Tipo B</div></div>
      <div class="kpi-card warn"><div class="kpi-lbl">Latitud GPS</div><div class="kpi-val" style="font-size:13px;">${{lat.toFixed(6)}}</div><div class="kpi-sub">WGS84</div></div>
      <div class="kpi-card warn"><div class="kpi-lbl">Longitud GPS</div><div class="kpi-val" style="font-size:13px;">${{lon.toFixed(6)}}</div><div class="kpi-sub">WGS84</div></div>
    </div>
    <div class="sec-title">Referencia Geográfica del Domicilio</div>
    <table class="mini-table">
      <tr><td>Código DPA Parroquia</td><td><b>${{parish ? parish.dpa_parroquia : 'N/A'}}</b></td></tr>
      <tr><td>Referencia Vial / Recinto</td><td><b>${{isUrbanZone && nearestStreet ? 'Calle ' + nearestStreet.name + ' (~' + Math.round(minStreetDist) + ' m)' : (nearestRec ? nearestRec.name + ' (~' + minRecDist.toFixed(2) + ' km)' : 'N/A')}}</b></td></tr>
      <tr><td>Estrategia OPS/MSP</td><td><b>${{isUrbanZone ? 'Captación intramural / búsqueda activa barrial' : (distCsKm <= 15 ? 'Canalización rural / visita domiciliaria' : 'Brigada móvil extramural prioritaria')}}</b></td></tr>
    </table>
    <div style="display:flex;gap:6px;margin-top:10px;">
      <button class="btn-nav urban" style="flex:1;" onclick="map.setView([${{lat}},${{lon}}], 19); switchBasemap('sat_hybrid');">🛰️ Zoom Techo (z=19)</button>
      <a href="${{gmapsUrl}}" target="_blank" style="flex:1;text-align:center;text-decoration:none;background:#1d3557;color:#fff;padding:6px;border-radius:4px;font-size:11.5px;font-weight:700;">Abrir Google Maps ↗</a>
    </div>
    <div style="font-size:10.5px;color:#627d98;margin-top:8px;">
      ℹ️ Puedes <b>arrastrar el pin azul</b> sobre el techo exacto de cualquier vivienda en vista Satelital Híbrida para recalcular zona urbano/rural y distancia al CS 001247.
    </div>
    <button class="btn-nav" style="margin-top:8px;width:100%;" onclick="resetCantonView()">← Volver al Resumen Cantonal</button>
  `;
}}

function zoomToUrbanDomicilios() {{
  switchBasemap('sat_hybrid');
  map.setView([csUnit.lat, csUnit.lon], 17);
  togglePinMode(true);
  renderUnitInspector(csUnit);
}}

function toggleLayers() {{
  const checks = [
    ['chkUrban', urbanGroup],
    ['chkRuralClusters', ruralClustersGroup],
    ['chkStreets', streetsGroup],
    ['chkParishes', parishLayer],
    ['chkUnits', unitsGroup],
    ['chkRings', ringsGroup],
    ['chkRecintos', recintosGroup],
    ['chkLines', linesGroup],
    ['chkHeat', heatLayer]
  ];
  checks.forEach(([id, lyr]) => {{
    if (!lyr) return;
    if (document.getElementById(id).checked) {{
      if (!map.hasLayer(lyr)) map.addLayer(lyr);
    }} else {{
      if (map.hasLayer(lyr)) map.removeLayer(lyr);
    }}
  }});
}}

function renderCantonInspector() {{
  const k = CANTON_KPIS;
  let rowsHtml = '';
  GEOJSON_DATA.features.forEach(f => {{
    const p = f.properties;
    rowsHtml += `<tr onclick="jumpToParish('${{p.dpa_parroquia}}')">
      <td><b>${{p.dpa_parroquia}}</b> · ${{p.nombre}}</td>
      <td>${{p.urban_pop_2025.toLocaleString()}}</td>
      <td>${{p.rural_pop_2025.toLocaleString()}}</td>
      <td><b>${{p.density_2025}}</b></td>
    </tr>`;
  }});

  document.getElementById('inspectorPanel').innerHTML = `
    <div class="dpa-header">
      <div class="dpa-code">CÉDULA TERRITORIAL INEC · DPA 1305</div>
      <div class="dpa-name">Cantón Flavio Alfaro</div>
      <div class="dpa-type">Urbano: 8,427 hab (31.5%) · Rural: 18,353 hab (68.5%)</div>
    </div>
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-lbl">Población 2025 (Censo 22)</div><div class="kpi-val">${{k.canton_pop_est.toLocaleString()}}</div><div class="kpi-sub">26,415 en Censo 2022</div></div>
      <div class="kpi-card warn"><div class="kpi-lbl">Densidad Territorial</div><div class="kpi-val">${{k.density_hab_km2}}</div><div class="kpi-sub">hab/km² en 1,343.43 km²</div></div>
      <div class="kpi-card crit"><div class="kpi-lbl">Dispersión Rural</div><div class="kpi-val">${{k.rural_share_pct}}%</div><div class="kpi-sub">114 recintos cartografiados</div></div>
      <div class="kpi-card ok"><div class="kpi-lbl">Cobertura Local Hexa 3</div><div class="kpi-val">${{k.est_cov_penta_hexa_3_pct}}%</div><div class="kpi-sub">vs ${{(k.ecuador_wuenic_dtp3_pct||77)}}% Ecuador WUENIC</div></div>
    </div>

    <div class="sec-title">Desagregación Urbano vs. Rural por Parroquia DPA</div>
    <table class="mini-table">
      <thead><tr><th>Parroquia</th><th>Urbano</th><th>Rural</th><th>hab/km²</th></tr></thead>
      <tbody>${{rowsHtml}}</tbody>
    </table>

    <div class="sec-title">Verificación Domiciliaria (Estilo INEC)</div>
    <div style="font-size:11.5px;color:#334e68;line-height:1.4;">
      1. Pulsa <b>🏠 Zona Urbana</b> para acercar a la cabecera cantonal en <b>Satelital Híbrido con calles</b> (zoom hasta z=21).<br/>
      2. Activa <b>📍 Verificar Domicilio</b> y haz clic sobre cualquier casa o predio rural para verificar si pertenece a <b>Zona Urbana o Rural</b> y su distancia al CS 001247.
    </div>
  `;
}}

function renderParishInspector(p) {{
  document.getElementById('inspectorPanel').innerHTML = `
    <div class="dpa-header">
      <div class="dpa-code">PARROQUIA DPA ${{p.dpa_parroquia}} · CANTÓN 1305</div>
      <div class="dpa-name">${{p.nombre}}</div>
      <div class="dpa-type">${{p.tipo_parroquia}}</div>
    </div>
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-lbl">Población Urbana 2025</div><div class="kpi-val">${{p.urban_pop_2025.toLocaleString()}}</div><div class="kpi-sub">${{(100 - p.rural_pct).toFixed(1)}}% urbano</div></div>
      <div class="kpi-card crit"><div class="kpi-lbl">Población Rural 2025</div><div class="kpi-val">${{p.rural_pop_2025.toLocaleString()}}</div><div class="kpi-sub">${{p.rural_pct}}% rural dispersa</div></div>
      <div class="kpi-card warn"><div class="kpi-lbl">Densidad Parroquial</div><div class="kpi-val">${{p.density_2025}}</div><div class="kpi-sub">hab/km² (${{p.area_km2}} km²)</div></div>
      <div class="kpi-card ok"><div class="kpi-lbl">Cabecera → CS 001247</div><div class="kpi-val">${{p.dist_cabecera_cs_km}} km</div><div class="kpi-sub">~${{p.est_travel_min}} min por vía</div></div>
    </div>
    <div class="sec-title">Demanda Vacunal y Brigadas Extramurales</div>
    <table class="mini-table">
      <tr><td>Cohorte estimada &lt; 1 año (2025)</td><td><b>~${{p.infant_cohort_2025}} niños</b></td></tr>
      <tr><td>Meta Hexavalente 3 (≥90% IA2030)</td><td><b>${{p.target_hexa3_doses}} dosis/año</b></td></tr>
      <tr><td>Meta Sarampión SRP 2 (≥95% IA2030)</td><td><b>${{p.target_srp2_doses}} dosis/año</b></td></tr>
      <tr><td>Recintos cartografiados</td><td><b>${{p.n_recintos_osm}} comunidades</b></td></tr>
      <tr><td>Prioridad Brigada Móvil</td><td><b>${{p.outreach_priority_score}} / 100 (${{p.outreach_tier}})</b></td></tr>
    </table>
    <button class="btn-nav" style="margin-top:12px;width:100%;" onclick="resetCantonView()">← Volver al Resumen Cantonal</button>
  `;
}}

function renderUnitInspector(u) {{
  let planRows = '';
  if (u.unicodigo === '001247') {{
    PLAN_2026.forEach(pl => {{
      planRows += `<tr><td>${{pl.vaccine}}</td><td><b>${{pl.annual_2026_est}}</b></td><td>${{pl.peak_month}} (${{pl.peak_stock}} d)</td></tr>`;
    }});
  }}
  document.getElementById('inspectorPanel').innerHTML = `
    <div class="dpa-header" style="background:linear-gradient(135deg,#780000,#c1121f);">
      <div class="dpa-code">ESTABLECIMIENTO MSP · UNICÓDIGO ${{u.unicodigo}}</div>
      <div class="dpa-name">${{u.nombre}}</div>
      <div class="dpa-type">${{u.nivel}} · Distrito ${{u.distrito}}</div>
    </div>
    <div style="font-size:11.5px;color:#243b53;margin-bottom:8px;">
      <b>Dirección:</b> ${{u.direccion}}<br/>
      <b>GPS:</b> ${{u.lat}}, ${{u.lon}}<br/>
      <b>Rol Territorial:</b> ${{u.rol_vacunal}}
    </div>
    ${{u.unicodigo === '001247' ? `
      <div class="sec-title">Plan Cadena de Frío 2026 (+10% reserva)</div>
      <table class="mini-table">
        <thead><tr><th>Biológico</th><th>2026 Est.</th><th>Mes Pico (Stock)</th></tr></thead>
        <tbody>${{planRows}}</tbody>
      </table>
    ` : ''}}
    <button class="btn-nav" style="margin-top:10px;width:100%;" onclick="resetCantonView()">← Volver al Resumen Cantonal</button>
  `;
}}

function renderRecintoInspector(r) {{
  document.getElementById('inspectorPanel').innerHTML = `
    <div class="dpa-header" style="background:linear-gradient(135deg,#1b4332,#2d6a4f);">
      <div class="dpa-code">COMUNIDAD RURAL · DPA ${{r.dpa_parroquia}}</div>
      <div class="dpa-name">${{r.name}}</div>
      <span class="zone-pill rur">🌿 ZONA RURAL · Parroquia ${{r.parish_name}}</span>
    </div>
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-lbl">Distancia Lineal al CS</div><div class="kpi-val">${{r.dist_cs_km}} km</div><div class="kpi-sub">a CS 001247</div></div>
      <div class="kpi-card warn"><div class="kpi-lbl">Ruta Vial Estimada</div><div class="kpi-val">~${{r.est_road_km}} km</div><div class="kpi-sub">Factor sinuosidad 1.35x</div></div>
      <div class="kpi-card crit"><div class="kpi-lbl">Tiempo Traslado Est.</div><div class="kpi-val">~${{r.est_travel_min}} min</div><div class="kpi-sub">Transporte rural</div></div>
      <div class="kpi-card ok"><div class="kpi-lbl">Estrategia</div><div class="kpi-val" style="font-size:12px;">${{r.strategy}}</div><div class="kpi-sub">Microplanificación</div></div>
    </div>
    <button class="btn-nav urban" style="width:100%;margin-bottom:6px;" onclick="map.setView([${{r.lat}},${{r.lon}}], 17); switchBasemap('sat_hybrid');">🛰️ Acercar en Satélite (Ver Viviendas)</button>
    <button class="btn-nav" style="width:100%;" onclick="resetCantonView()">← Volver al Resumen Cantonal</button>
  `;
}}

function jumpToParish(dpa) {{
  if (dpa === 'ALL') return resetCantonView();
  selectedDpa = dpa;
  document.getElementById('parishJump').value = dpa;
  parishLayer.eachLayer(lyr => {{
    if (lyr.feature.properties.dpa_parroquia === dpa) {{
      map.fitBounds(lyr.getBounds(), {{ padding: [24, 24] }});
      renderParishInspector(lyr.feature.properties);
    }}
  }});
  updateChoropleth();
}}

function resetCantonView() {{
  selectedDpa = 'ALL';
  document.getElementById('parishJump').value = 'ALL';
  togglePinMode(false);
  updateChoropleth();
  if (parishLayer) map.fitBounds(parishLayer.getBounds(), {{ padding: [18, 18] }});
  renderCantonInspector();
}}

document.getElementById('parishJump').addEventListener('change', e => jumpToParish(e.target.value));
document.getElementById('globalSearch').addEventListener('change', e => {{
  const val = e.target.value.trim().toLowerCase();
  if (val.startsWith('calle:')) {{
    const st = STREETS_DATA.find(s => `calle: ${{s.name}} (zona urbana)`.toLowerCase() === val);
    if (st) {{
      switchBasemap('sat_hybrid');
      map.setView([st.lat, st.lon], 18);
      inspectDomicilio(st.lat, st.lon);
      return;
    }}
  }}
  const rec = RECINTOS.find(r => `recinto: ${{r.name}} (${{r.parish_name}})`.toLowerCase() === val || r.name.toLowerCase() === val);
  if (rec) {{
    switchBasemap('sat_hybrid');
    map.setView([rec.lat, rec.lon], 16);
    renderRecintoInspector(rec);
  }}
}});

updateChoropleth();
resetCantonView();
</script>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Construye el Geovisualizador Urbano/Rural y Domiciliario de Flavio Alfaro.")
    parser.add_argument("--skip-download", action="store_true", help="Usa caché en data/raw/flavio_alfaro_gis/.")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    kpis_df = pd.read_csv(OUT_DIR / "flavio_alfaro_density_kpis.csv")
    plan_df = pd.read_csv(OUT_DIR / "cs_fa_monthly_supply_plan_2026.csv")

    k2025 = kpis_df[kpis_df["year"] == 2025].iloc[0].to_dict()
    growth_factor_22_25 = float(k2025["canton_pop_est"]) / 26415.0

    geoms = fetch_parish_polygons(args.skip_download)
    raw_places = fetch_osm_places(args.skip_download)
    raw_urban_rural = fetch_urban_rural_and_streets(args.skip_download)

    urban_rural_gj, streets = extract_urban_rural_layers(raw_urban_rural, geoms)
    (OUT_DIR / "flavio_alfaro_urban_rural.geojson").write_text(
        json.dumps(urban_rural_gj, ensure_ascii=False), encoding="utf-8"
    )

    cs_lat, cs_lon = HEALTH_UNITS[0]["lat"], HEALTH_UNITS[0]["lon"]

    recintos: list[dict] = []
    seen_names: set[tuple[str, str]] = set()
    for el in raw_places:
        tags = el.get("tags", {})
        name = (tags.get("name") or "").strip()
        lat, lon = el.get("lat"), el.get("lon")
        if not name or lat is None or lon is None:
            continue

        matched_dpa = None
        for dpa, geom in geoms.items():
            if point_in_geojson_geom(float(lon), float(lat), geom):
                matched_dpa = dpa
                break
        if matched_dpa is None:
            continue

        key = (matched_dpa, name.upper())
        if key in seen_names:
            continue
        seen_names.add(key)

        dist_km = round(haversine_km(cs_lat, cs_lon, float(lat), float(lon)), 2)
        road_km = round(dist_km * 1.35, 1)
        travel_min = max(5, int(round((road_km / 32.0) * 60)))
        strategy = (
            "Demanda intramural directa"
            if dist_km < 8.0
            else ("Brigada quincenal / canalización" if dist_km <= 18.0 else "Brigada móvil rural prioritaria")
        )
        recintos.append({
            "name": name,
            "place_type": tags.get("place", "hamlet"),
            "dpa_parroquia": matched_dpa,
            "parish_name": PARISH_METADATA[matched_dpa]["nombre"],
            "lat": round(float(lat), 5),
            "lon": round(float(lon), 5),
            "dist_cs_km": dist_km,
            "est_road_km": road_km,
            "est_travel_min": travel_min,
            "strategy": strategy,
        })

    for dpa, meta in PARISH_METADATA.items():
        if not any(r["dpa_parroquia"] == dpa and meta["nombre"].upper() in r["name"].upper() for r in recintos):
            dist_km = round(haversine_km(cs_lat, cs_lon, meta["cabecera_lat"], meta["cabecera_lon"]), 2)
            road_km = round(dist_km * 1.35, 1)
            recintos.append({
                "name": meta["cabecera_nombre"],
                "place_type": "village" if dpa != "130550" else "town",
                "dpa_parroquia": dpa,
                "parish_name": meta["nombre"],
                "lat": meta["cabecera_lat"],
                "lon": meta["cabecera_lon"],
                "dist_cs_km": dist_km,
                "est_road_km": road_km,
                "est_travel_min": max(5, int(round((road_km / 32.0) * 60))),
                "strategy": "Cabecera Parroquial · Punto fijo extramural",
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
        travel_min = max(5, int(round((dist_cab * 1.35 / 35.0) * 60)))
        n_rec = sum(1 for r in recintos if r["dpa_parroquia"] == dpa)
        priority_score = round(min(100.0, 0.40 * rural_pct + 1.8 * dist_cab + max(0.0, 35.0 - dens_25) * 0.6), 1)
        tier = "Crítica (Brigada Móvil Mensual)" if priority_score >= 70 else ("Alta (Barrido Rural)" if priority_score >= 50 else "Moderada (Intramural + Periferia)")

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
            "est_travel_min": travel_min,
            "n_recintos_osm": n_rec,
            "outreach_priority_score": priority_score,
            "outreach_tier": tier,
        }
        parish_rows.append(props)
        features.append({"type": "Feature", "properties": props, "geometry": geoms[dpa]})

    geojson_obj = {"type": "FeatureCollection", "features": features}
    (OUT_DIR / "flavio_alfaro_parishes.geojson").write_text(json.dumps(geojson_obj, ensure_ascii=False), encoding="utf-8")
    pd.DataFrame(parish_rows).to_csv(OUT_DIR / "flavio_alfaro_parish_indicators.csv", index=False)

    month_names = {1: "Ene", 2: "Feb", 3: "Mar", 4: "Abr", 5: "May", 6: "Jun", 7: "Jul", 8: "Ago", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dic"}
    plan_summary = []
    for vac in ["Penta_Hexa_3", "Neumococo_3", "Rotavirus_2", "SRP_1", "SRP_2", "Fiebre_Amarilla"]:
        sub = plan_df[plan_df["vaccine"] == vac]
        if sub.empty:
            continue
        pk = sub.sort_values("cold_chain_stock_buffer10", ascending=False).iloc[0]
        plan_summary.append({
            "vaccine": vac,
            "annual_2026_est": int(pk["annual_2026_est"]),
            "peak_month": month_names.get(int(pk["month"]), str(pk["month"])),
            "peak_stock": int(pk["cold_chain_stock_buffer10"]),
        })

    clean_kpis = {k: (None if pd.isna(v) else v) for k, v in k2025.items()}
    html_str = generate_inec_html(geojson_obj, urban_rural_gj, streets, HEALTH_UNITS, recintos, clean_kpis, plan_summary)
    html_path = OUT_DIR / "geovisualizador_flavio_alfaro.html"
    html_path.write_text(html_str, encoding="utf-8")

    n_urb = sum(1 for f in urban_rural_gj["features"] if f["properties"]["zone_type"] == "URBANA")
    n_rur = sum(1 for f in urban_rural_gj["features"] if f["properties"]["zone_type"] == "RURAL")
    print("=== GEOVISUALIZADOR URBANO/RURAL Y DOMICILIARIO GENERADO ===")
    print(f"Polígonos residenciales verificados: {n_urb} Urbanos (Cabecera) + {n_rur} Núcleos Rurales")
    print(f"Calles urbanas con nombre: {len(streets)} | Recintos rurales: {len(recintos)}")
    print(f"WebGIS HTML: {html_path}")


if __name__ == "__main__":
    main()
