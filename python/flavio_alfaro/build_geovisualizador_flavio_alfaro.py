"""
Generador Cartográfico y Geovisualizador Territorial (Estilo INEC Censo Ecuador)
exclusivo para el Cantón Flavio Alfaro (DPA 1305, Manabí) y sus 3 parroquias:
  - 130550: Flavio Alfaro (Cabecera cantonal + periferia rural matriz)
  - 130551: San Francisco de Novillo (Parroquia rural)
  - 130552: Zapallo (Parroquia rural)

Integra:
  1. Polígonos reales de límites parroquiales (OpenStreetMap / DPA Ecuador) con caché local.
  2. Recintos y comunidades rurales reales filtrados espacialmente (Point-in-Polygon) dentro
     de cada parroquia, calculando distancia Haversine y vial estimada al CS Flavio Alfaro (001247).
  3. Indicadores demográficos INEC Censo 2022 + proyección 2025, densidad poblacional (hab/km²),
     cohorte infantil <1 año, demanda de dosis 2025–2026 e Índice de Prioridad Extramural.
  4. Aplicación WebGIS autocontenida HTML5/Leaflet inspirada en https://geovisualizador.inec.gob.ec/.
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

USER_AGENT = "lac-immunization-gap-analytics-geovisualizador/1.0"

# Coordenadas oficiales verificadas de los 2 establecimientos MSP del Cantón Flavio Alfaro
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

# Datos censales oficiales INEC Censo 2022 por Parroquia DPA del Cantón Flavio Alfaro (1305)
# Suma exacta cantonal: 19,956 + 2,770 + 3,689 = 26,415 hab | 980.43 + 261.12 + 101.88 = 1,343.43 km²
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
    """Algoritmo Ray-Casting para verificar si (lon, lat) cae dentro de un anillo poligonal."""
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
    """Aligera vértices redundantes preservando topología y cierre exacto del anillo."""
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
        time.sleep(1.1)  # Respetar política de cortesía de Nominatim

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
    endpoints = [
        "https://overpass.kumi.systems/api/interpreter",
        "https://overpass-api.de/api/interpreter",
    ]
    elems = []
    for ep in endpoints:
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


def generate_inec_html(
    geojson_obj: dict,
    units: list[dict],
    recintos: list[dict],
    kpis_2025: dict,
    plan_2026: list[dict],
) -> str:
    """Construye la aplicación WebGIS autocontenida inspirada en geovisualizador.inec.gob.ec."""
    gj_json = json.dumps(geojson_obj, ensure_ascii=False)
    units_json = json.dumps(units, ensure_ascii=False)
    rec_json = json.dumps(recintos, ensure_ascii=False)
    kpis_json = json.dumps(kpis_2025, ensure_ascii=False)
    plan_json = json.dumps(plan_2026, ensure_ascii=False)

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>Geovisualizador Territorial INEC · MSP — Cantón Flavio Alfaro (1305)</title>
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

  /* Barra Institucional Superior Estilo Geovisualizador INEC */
  .topbar {{
    height: 54px; background: linear-gradient(90deg, var(--inec-navy) 0%, var(--inec-blue) 100%);
    color: #fff; display: flex; align-items: center; justify-content: space-between;
    padding: 0 16px; border-bottom: 3px solid var(--inec-cyan); z-index: 1000;
  }}
  .brand {{ display: flex; align-items: center; gap: 12px; }}
  .badge-dpa {{
    background: var(--inec-cyan); color: #061a2e; font-weight: 800; font-size: 12px;
    padding: 4px 8px; border-radius: 4px; letter-spacing: 0.5px;
  }}
  .brand-title {{ font-size: 15px; font-weight: 700; line-height: 1.15; }}
  .brand-sub {{ font-size: 11px; color: #b8d4f2; }}

  .nav-filters {{ display: flex; align-items: center; gap: 8px; }}
  .nav-filters select, .nav-filters input {{
    background: rgba(255,255,255,0.12); color: #fff; border: 1px solid rgba(255,255,255,0.28);
    padding: 5px 9px; border-radius: 4px; font-size: 12px; outline: none;
  }}
  .nav-filters select option {{ color: #111; background: #fff; }}
  .nav-filters input::placeholder {{ color: #cbdcf0; }}
  .btn-reset {{
    background: var(--inec-cyan); color: #04182b; border: none; padding: 6px 10px;
    border-radius: 4px; font-size: 12px; font-weight: 700; cursor: pointer;
  }}
  .btn-reset:hover {{ filter: brightness(1.08); }}

  /* Layout Principal: Panel Capas Izquierdo + Mapa Central + Inspector Estadístico Derecho */
  .workspace {{ display: flex; flex: 1; position: relative; overflow: hidden; }}
  #map {{ flex: 1; height: 100%; z-index: 1; }}

  .left-panel {{
    width: 285px; background: var(--panel-bg); border-right: 1px solid #d5dfe8;
    padding: 12px; overflow-y: auto; z-index: 500; box-shadow: 2px 0 10px rgba(0,0,0,0.12);
  }}
  .right-panel {{
    width: 335px; background: var(--panel-bg); border-left: 1px solid #d5dfe8;
    padding: 14px; overflow-y: auto; z-index: 500; box-shadow: -2px 0 10px rgba(0,0,0,0.12);
  }}

  .sec-title {{
    font-size: 11px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.6px;
    color: var(--inec-blue); margin: 10px 0 6px 0; border-bottom: 1px solid #e3eaf2; padding-bottom: 4px;
  }}
  .sec-title:first-child {{ margin-top: 0; }}

  .control-select {{
    width: 100%; padding: 7px 8px; border: 1px solid #bcccdc; border-radius: 5px;
    font-size: 12.5px; font-weight: 600; color: #102a43; background: #f8fbff; margin-bottom: 8px;
  }}
  .layer-item {{
    display: flex; align-items: center; gap: 8px; font-size: 12.5px; color: #243b53;
    padding: 4px 0; cursor: pointer;
  }}
  .layer-item input {{ accent-color: var(--inec-blue); cursor: pointer; }}

  .legend-box {{
    background: #f4f7fb; border: 1px solid #dde6f0; border-radius: 6px; padding: 8px 10px; margin-top: 6px;
  }}
  .legend-row {{ display: flex; align-items: center; gap: 8px; font-size: 11.5px; color: #334e68; margin: 4px 0; }}
  .swatch {{ width: 15px; height: 15px; border-radius: 3px; border: 1px solid rgba(0,0,0,0.2); flex-shrink: 0; }}
  .dot-swatch {{ width: 11px; height: 11px; border-radius: 50%; display: inline-block; flex-shrink: 0; }}

  /* Tarjetas KPI Estilo Censo INEC */
  .dpa-header {{
    background: linear-gradient(135deg, #0b2545, #1b4965); color: #fff;
    padding: 11px 12px; border-radius: 7px; margin-bottom: 10px;
  }}
  .dpa-code {{ font-size: 11px; color: #89c2d9; font-weight: 700; text-transform: uppercase; }}
  .dpa-name {{ font-size: 17px; font-weight: 800; margin-top: 2px; }}
  .dpa-type {{ font-size: 11.5px; color: #d9ed92; margin-top: 2px; }}

  .kpi-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 10px; }}
  .kpi-card {{
    background: #f0f5fa; border-left: 3.5px solid var(--inec-cyan);
    padding: 7px 9px; border-radius: 5px;
  }}
  .kpi-card.warn {{ border-left-color: var(--inec-gold); }}
  .kpi-card.crit {{ border-left-color: var(--inec-red); }}
  .kpi-card.ok {{ border-left-color: var(--inec-green); }}
  .kpi-lbl {{ font-size: 10.5px; color: #486581; font-weight: 600; }}
  .kpi-val {{ font-size: 16px; font-weight: 800; color: #102a43; margin-top: 2px; }}
  .kpi-sub {{ font-size: 10px; color: #627d98; }}

  .bar-row {{ margin: 6px 0; }}
  .bar-lbl {{ display: flex; justify-content: space-between; font-size: 11.5px; color: #243b53; margin-bottom: 2px; }}
  .bar-track {{ height: 8px; background: #e1e8f0; border-radius: 4px; overflow: hidden; }}
  .bar-fill {{ height: 100%; border-radius: 4px; background: var(--inec-blue); }}

  .mini-table {{ width: 100%; border-collapse: collapse; font-size: 11.5px; margin-top: 6px; }}
  .mini-table th {{ background: #e6eff8; color: #102a43; text-align: left; padding: 5px 6px; font-weight: 700; }}
  .mini-table td {{ padding: 5px 6px; border-bottom: 1px solid #edf2f7; color: #243b53; }}
  .mini-table tr:hover {{ background: #f8fbff; cursor: pointer; }}

  /* Pulso animado para el CS Flavio Alfaro 001247 */
  .pulse-cs {{
    width: 18px; height: 18px; border-radius: 50%; background: #e63946;
    border: 2.5px solid #fff; box-shadow: 0 0 0 rgba(230,57,70, 0.7);
    animation: pulse 1.8s infinite;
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
    border-radius: 5px; padding: 6px 8px; font-size: 12px;
  }}
</style>
</head>
<body>

<div class="topbar">
  <div class="brand">
    <span class="badge-dpa">DPA 1305 · MANABÍ</span>
    <div>
      <div class="brand-title">GEOVISUALIZADOR TERRITORIAL Y VACUNAL — CANTÓN FLAVIO ALFARO</div>
      <div class="brand-sub">Cartografía Censal INEC 2022 · Red Primaria MSP Distrito 13D07 (CS Flavio Alfaro 001247)</div>
    </div>
  </div>
  <div class="nav-filters">
    <select id="parishJump" title="Ir a Parroquia DPA">
      <option value="ALL">1305 · Todo el Cantón Flavio Alfaro</option>
      <option value="130550">130550 · Parroquia Flavio Alfaro (Matriz)</option>
      <option value="130551">130551 · Parroquia San Francisco de Novillo</option>
      <option value="130552">130552 · Parroquia Zapallo</option>
    </select>
    <input type="text" id="recintoSearch" list="recintoList" placeholder="Buscar recinto o unidad MSP..."/>
    <datalist id="recintoList"></datalist>
    <button class="btn-reset" onclick="resetCantonView()">Vista Cantonal</button>
  </div>
</div>

<div class="workspace">
  <!-- PANEL IZQUIERDO DE CAPAS Y TEMÁTICAS (ESTILO INEC) -->
  <div class="left-panel">
    <div class="sec-title">1. Indicador Coroplético (INEC / MSP)</div>
    <select id="metricSelect" class="control-select" onchange="updateChoropleth()">
      <option value="density_2025">Densidad Poblacional (hab/km² · 2025)</option>
      <option value="pop_2025">Población Total Proyectada (2025)</option>
      <option value="rural_pct">Porcentaje Población Rural Dispersa (%)</option>
      <option value="infant_cohort_2025">Cohorte Objetivo &lt; 1 Año (Nacidos est.)</option>
      <option value="outreach_priority_score">Índice Prioridad Brigada Extramural (0–100)</option>
    </select>

    <div id="legendContainer" class="legend-box"></div>

    <div class="sec-title">2. Mapa Base Cartográfico</div>
    <select id="basemapSelect" class="control-select" onchange="switchBasemap()">
      <option value="inec_topo">INEC Institucional · Topográfico (Esri)</option>
      <option value="inec_gray">INEC Censal Claro · Gris Limpio (Esri)</option>
      <option value="osm">Vial y Toponimia (OpenStreetMap E38)</option>
      <option value="topo">Relieve y Curvas de Nivel (OpenTopoMap)</option>
      <option value="sat">Satelital Alta Resolución (Esri Imagery)</option>
      <option value="dark">Modo Oscuro Analítico (Esri Dark Canvas)</option>
    </select>

    <div class="sec-title">3. Capas Geoespaciales Activas</div>
    <label class="layer-item"><input type="checkbox" id="chkParishes" checked onchange="toggleLayers()"/> Límites Parroquiales DPA (3)</label>
    <label class="layer-item"><input type="checkbox" id="chkUnits" checked onchange="toggleLayers()"/> Unidades Operativas MSP (001247 / 001413)</label>
    <label class="layer-item"><input type="checkbox" id="chkRings" checked onchange="toggleLayers()"/> Anillos Captación CS (5, 12 y 20.68 km)</label>
    <label class="layer-item"><input type="checkbox" id="chkRecintos" checked onchange="toggleLayers()"/> Recintos y Comunidades Rurales OSM</label>
    <label class="layer-item"><input type="checkbox" id="chkLines" checked onchange="toggleLayers()"/> Vectores Extramurales hacia CS 001247</label>
    <label class="layer-item"><input type="checkbox" id="chkHeat" onchange="toggleLayers()"/> Mapa de Calor de Demanda Rural</label>

    <div class="sec-title">4. Simbología Operativa MSP</div>
    <div class="legend-box">
      <div class="legend-row"><span class="dot-swatch" style="background:#e63946;border:2px solid #900;"></span> <b>CS Flavio Alfaro (001247)</b> · 97.4% dosis</div>
      <div class="legend-row"><span class="dot-swatch" style="background:#1d3557;border-radius:2px;"></span> <b>Hosp. Básico San Andrés (001413)</b> · BCG/HB</div>
      <div class="legend-row"><span class="dot-swatch" style="background:#2a9d8f;"></span> Recinto cercano (&lt; 10 km al CS)</div>
      <div class="legend-row"><span class="dot-swatch" style="background:#f4a261;"></span> Recinto distancia media (10–20 km)</div>
      <div class="legend-row"><span class="dot-swatch" style="background:#e63946;"></span> Recinto remoto (&gt; 20 km · Brigada móvil)</div>
    </div>
  </div>

  <!-- LIENZO CENTRAL WEBGIS -->
  <div id="map"></div>

  <!-- PANEL DERECHO: CÉDULA CENSAL Y VACUNAL DINÁMICA -->
  <div class="right-panel" id="inspectorPanel"></div>
</div>

<script>
const GEOJSON_DATA = {gj_json};
const HEALTH_UNITS = {units_json};
const RECINTOS = {rec_json};
const CANTON_KPIS = {kpis_json};
const PLAN_2026 = {plan_json};

const map = L.map('map', {{ zoomControl: true }}).setView([-0.335, -79.845], 10);

const BASEMAPS = {{
  inec_topo: L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{{z}}/{{y}}/{{x}}', {{ attribution: '© INEC DPA / Esri World Topo' }}),
  inec_gray: L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{{z}}/{{y}}/{{x}}', {{ attribution: '© INEC DPA / Esri Light Gray' }}),
  osm: L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{ attribution: '© OpenStreetMap' }}),
  topo: L.tileLayer('https://{{s}}.tile.opentopomap.org/{{z}}/{{x}}/{{y}}.png', {{ attribution: '© OpenTopoMap' }}),
  sat: L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}', {{ attribution: '© Esri Satellite' }}),
  dark: L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{{z}}/{{y}}/{{x}}', {{ attribution: '© Esri Dark Gray' }})
}};
let currentBase = BASEMAPS.inec_topo.addTo(map);

function switchBasemap() {{
  const val = document.getElementById('basemapSelect').value;
  map.removeLayer(currentBase);
  currentBase = BASEMAPS[val].addTo(map);
}}

const METRIC_CONFIG = {{
  density_2025: {{
    label: 'Densidad Poblacional (hab/km²)',
    unit: 'hab/km²',
    bins: [15, 25, 35],
    colors: ['#d8f3dc', '#74c69d', '#2d6a4f', '#081c15'],
    labels: ['< 15 hab/km² (Muy dispersa)', '15 – 25 hab/km² (Baja)', '25 – 35 hab/km² (Moderada)', '> 35 hab/km² (Mayor densidad rural)']
  }},
  pop_2025: {{
    label: 'Población Proyectada 2025',
    unit: 'hab',
    bins: [3000, 5000, 15000],
    colors: ['#deebf7', '#9ecae1', '#3182bd', '#08519c'],
    labels: ['< 3,000 hab', '3,000 – 5,000 hab', '5,000 – 15,000 hab', '> 15,000 hab (Parroquia Matriz)']
  }},
  rural_pct: {{
    label: 'Población Rural Dispersa (%)',
    unit: '%',
    bins: [60, 80, 95],
    colors: ['#fff3b0', '#f4a261', '#e76f51', '#9e2a2b'],
    labels: ['< 60% rural', '60% – 80% rural', '80% – 95% rural', '100% Parroquia Rural']
  }},
  infant_cohort_2025: {{
    label: 'Cohorte Objetivo < 1 Año (2025)',
    unit: 'niños',
    bins: [50, 70, 200],
    colors: ['#f2f0f7', '#cbc9e2', '#9e9ac8', '#54278f'],
    labels: ['< 50 niños/año', '50 – 70 niños/año', '70 – 200 niños/año', '> 200 niños/año']
  }},
  outreach_priority_score: {{
    label: 'Prioridad Brigada Extramural (0–100)',
    unit: 'pts',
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

let selectedDpa = 'ALL';
let parishLayer = null;
const unitsGroup = L.layerGroup().addTo(map);
const ringsGroup = L.layerGroup().addTo(map);
const recintosGroup = L.layerGroup().addTo(map);
const linesGroup = L.layerGroup().addTo(map);

const heatPoints = RECINTOS.map(r => [r.lat, r.lon, Math.min(1.0, 0.35 + r.dist_cs_km / 30.0)]);
const heatLayer = L.heatLayer(heatPoints, {{ radius: 26, blur: 18, maxZoom: 13 }});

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
        fillOpacity: isSel ? 0.68 : 0.52
      }};
    }},
    onEachFeature: (feature, layer) => {{
      const p = feature.properties;
      layer.bindTooltip(
        `<div class="parish-tooltip"><b>DPA ${{p.dpa_parroquia}} · ${{p.nombre}}</b><br/>` +
        `Población 2025: <b>${{p.pop_2025.toLocaleString()}} hab</b><br/>` +
        `Densidad: <b>${{p.density_2025}} hab/km²</b> (${{p.area_km2}} km²)<br/>` +
        `Cohorte &lt;1 año: <b>~${{p.infant_cohort_2025}} niños</b></div>`,
        {{ sticky: true }}
      );
      layer.on('click', () => {{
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
  let html = `<div style="font-size:11.5px;font-weight:700;color:#102a43;margin-bottom:5px;">${{cfg.label}}</div>`;
  for (let i = 0; i < cfg.colors.length; i++) {{
    html += `<div class="legend-row"><span class="swatch" style="background:${{cfg.colors[i]}}"></span><span>${{cfg.labels[i]}}</span></div>`;
  }}
  document.getElementById('legendContainer').innerHTML = html;
}}

function updateChoropleth() {{
  renderLegend();
  buildParishLayer();
}}

// Anillos de captación desde CS Flavio Alfaro (001247)
const csUnit = HEALTH_UNITS[0];
[
  {{ r: 5000, c: '#2a9d8f', lbl: 'Anillo 5 km (Captación Urbana y Periurbana directa)' }},
  {{ r: 12000, c: '#f4a261', lbl: 'Anillo 12 km (Zona Rural Intermedia)' }},
  {{ r: 20680, c: '#e63946', lbl: 'Radio Equivalente Cantonal Req = 20.68 km (1,343.43 km²)' }}
].forEach(ring => {{
  L.circle([csUnit.lat, csUnit.lon], {{
    radius: ring.r, color: ring.c, weight: 1.8, dashArray: '6,6', fill: false
  }}).bindTooltip(ring.lbl).addTo(ringsGroup);
}});

// Marcadores de Unidades de Salud MSP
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

// Marcadores de Recintos y Vectores Extramurales
const datalist = document.getElementById('recintoList');
RECINTOS.forEach(r => {{
  const opt = document.createElement('option');
  opt.value = `${{r.name}} (${{r.parish_name}})`;
  datalist.appendChild(opt);

  const col = r.dist_cs_km < 10 ? '#2a9d8f' : (r.dist_cs_km <= 20 ? '#f4a261' : '#e63946');
  const radius = r.place_type === 'town' ? 7 : (r.place_type === 'village' ? 6 : 4.5);
  const cm = L.circleMarker([r.lat, r.lon], {{
    radius, fillColor: col, color: '#0b2545', weight: 1.2, fillOpacity: 0.9
  }}).addTo(recintosGroup);

  cm.bindTooltip(
    `<b>${{r.name}}</b> (${{r.parish_name}})<br/>` +
    `Distancia lineal al CS 001247: <b>${{r.dist_cs_km}} km</b> (~${{r.est_road_km}} km vial · ${{r.est_travel_min}} min)`
  );
  cm.on('click', () => renderRecintoInspector(r));

  if (r.place_type === 'village' || r.dist_cs_km >= 18) {{
    L.polyline([[csUnit.lat, csUnit.lon], [r.lat, r.lon]], {{
      color: col, weight: 1.2, opacity: 0.55, dashArray: '3,6'
    }}).addTo(linesGroup);
  }}
}});

function toggleLayers() {{
  const checks = [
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
      <td>${{p.pop_2025.toLocaleString()}}</td>
      <td><b>${{p.density_2025}}</b></td>
      <td>~${{p.infant_cohort_2025}}</td>
    </tr>`;
  }});

  document.getElementById('inspectorPanel').innerHTML = `
    <div class="dpa-header">
      <div class="dpa-code">CÉDULA TERRITORIAL INEC · DPA 1305</div>
      <div class="dpa-name">Cantón Flavio Alfaro</div>
      <div class="dpa-type">Provincia de Manabí · Zona 4 · Distrito 13D07</div>
    </div>
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-lbl">Población 2025 (Censo 22)</div><div class="kpi-val">${{k.canton_pop_est.toLocaleString()}}</div><div class="kpi-sub">26,415 en Censo 2022</div></div>
      <div class="kpi-card warn"><div class="kpi-lbl">Densidad Territorial</div><div class="kpi-val">${{k.density_hab_km2}}</div><div class="kpi-sub">hab/km² en 1,343.43 km²</div></div>
      <div class="kpi-card crit"><div class="kpi-lbl">Dispersión Rural</div><div class="kpi-val">${{k.rural_share_pct}}%</div><div class="kpi-sub">18,353 hab rurales dispersos</div></div>
      <div class="kpi-card ok"><div class="kpi-lbl">Cobertura Local Hexa 3</div><div class="kpi-val">${{k.est_cov_penta_hexa_3_pct}}%</div><div class="kpi-sub">vs ${{(k.ecuador_wuenic_dtp3_pct||77)}}% Ecuador WUENIC</div></div>
    </div>

    <div class="sec-title">Desempeño CS Flavio Alfaro (001247 · Corte 2025)</div>
    <div class="bar-row">
      <div class="bar-lbl"><span>Concentración cantonal en CS 001247</span><b>${{k.cs_share_of_canton_doses_pct}}% (6,139 dosis)</b></div>
      <div class="bar-track"><div class="bar-fill" style="width:${{k.cs_share_of_canton_doses_pct}}%;background:#2a9d8f;"></div></div>
    </div>
    <div class="bar-row">
      <div class="bar-lbl"><span>Penta / Hexavalente 3ª Dosis (383 niños)</span><b>${{k.est_cov_penta_hexa_3_pct}}%</b></div>
      <div class="bar-track"><div class="bar-fill" style="width:${{k.est_cov_penta_hexa_3_pct}}%;"></div></div>
    </div>
    <div class="bar-row">
      <div class="bar-lbl"><span>Sarampión 2ª Dosis · SRP 2 (343 niños)</span><b>${{k.est_cov_srp_2_pct}}%</b></div>
      <div class="bar-track"><div class="bar-fill" style="width:${{k.est_cov_srp_2_pct}}%;background:#00a8e8;"></div></div>
    </div>

    <div class="sec-title">Desagregación Parroquial DPA (Clic para enfocar)</div>
    <table class="mini-table">
      <thead><tr><th>Parroquia DPA</th><th>Pob. 25</th><th>hab/km²</th><th>&lt;1a</th></tr></thead>
      <tbody>${{rowsHtml}}</tbody>
    </table>
    <div style="font-size:11px;color:#627d98;margin-top:10px;">
      💡 <b>Interacción estilo Geovisualizador INEC:</b> Haz clic sobre cualquier parroquia, recinto rural o establecimiento MSP en el mapa para inspeccionar su cédula micro-territorial.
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
      <div class="kpi-card"><div class="kpi-lbl">Población 2025</div><div class="kpi-val">${{p.pop_2025.toLocaleString()}}</div><div class="kpi-sub">Censo 2022: ${{p.pop_2022.toLocaleString()}}</div></div>
      <div class="kpi-card warn"><div class="kpi-lbl">Densidad Parroquial</div><div class="kpi-val">${{p.density_2025}}</div><div class="kpi-sub">hab/km² (${{p.area_km2}} km²)</div></div>
      <div class="kpi-card crit"><div class="kpi-lbl">Ruralidad</div><div class="kpi-val">${{p.rural_pct}}%</div><div class="kpi-sub">Urb: ${{p.urban_pop_2025.toLocaleString()}} · Rur: ${{p.rural_pop_2025.toLocaleString()}}</div></div>
      <div class="kpi-card ok"><div class="kpi-lbl">Distancia Cabecera→CS</div><div class="kpi-val">${{p.dist_cabecera_cs_km}} km</div><div class="kpi-sub">~${{p.est_travel_min}} min por vía</div></div>
    </div>
    <div class="sec-title">Demanda Vacunal Asignada por Densidad Demográfica</div>
    <table class="mini-table">
      <tr><td>Cohorte estimada &lt; 1 año (2025)</td><td><b>~${{p.infant_cohort_2025}} niños</b></td></tr>
      <tr><td>Meta Hexavalente 3 (≥90% IA2030)</td><td><b>${{p.target_hexa3_doses}} dosis/año</b></td></tr>
      <tr><td>Meta Sarampión SRP 2 (≥95% IA2030)</td><td><b>${{p.target_srp2_doses}} dosis/año</b></td></tr>
      <tr><td>Recintos cartografiados en polígono</td><td><b>${{p.n_recintos_osm}} comunidades</b></td></tr>
      <tr><td>Prioridad Brigada Móvil Extramural</td><td><b>${{p.outreach_priority_score}} / 100 (${{p.outreach_tier}})</b></td></tr>
    </table>
    <button class="btn-reset" style="margin-top:12px;width:100%;" onclick="resetCantonView()">← Volver al Resumen Cantonal (1305)</button>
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
    <div style="font-size:12px;color:#243b53;margin-bottom:8px;">
      <b>Dirección:</b> ${{u.direccion}}<br/>
      <b>Coordenadas GPS:</b> ${{u.lat}}, ${{u.lon}}<br/>
      <b>Rol Territorial:</b> ${{u.rol_vacunal}}
    </div>
    ${{u.unicodigo === '001247' ? `
      <div class="sec-title">Plan Cadena de Frío 2026 (R fable +10% reserva)</div>
      <table class="mini-table">
        <thead><tr><th>Biológico</th><th>2026 Est.</th><th>Mes Pico (Stock)</th></tr></thead>
        <tbody>${{planRows}}</tbody>
      </table>
    ` : `
      <div class="sec-title">Complementariedad Neonatal Cantonal</div>
      <div style="font-size:12px;color:#334e68;">
        En 2025 aplicó <b>84 dosis de BCG</b> y <b>82 dosis de HB Cero</b> a recién nacidos, derivando el seguimiento de 2, 4, 6, 12 y 18 meses al <b>CS Flavio Alfaro (001247)</b>.
      </div>
    `}}
    <button class="btn-reset" style="margin-top:12px;width:100%;" onclick="resetCantonView()">← Volver al Resumen Cantonal</button>
  `;
}}

function renderRecintoInspector(r) {{
  document.getElementById('inspectorPanel').innerHTML = `
    <div class="dpa-header" style="background:linear-gradient(135deg,#1b4332,#2d6a4f);">
      <div class="dpa-code">COMUNIDAD / RECINTO · DPA ${{r.dpa_parroquia}}</div>
      <div class="dpa-name">${{r.name}}</div>
      <div class="dpa-type">Parroquia ${{r.parish_name}} · Tipo OSM: ${{r.place_type}}</div>
    </div>
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-lbl">Distancia Lineal al CS</div><div class="kpi-val">${{r.dist_cs_km}} km</div><div class="kpi-sub">a CS 001247</div></div>
      <div class="kpi-card warn"><div class="kpi-lbl">Ruta Vial Estimada</div><div class="kpi-val">~${{r.est_road_km}} km</div><div class="kpi-sub">Factor sinuosidad 1.35x</div></div>
      <div class="kpi-card crit"><div class="kpi-lbl">Tiempo Traslado Est.</div><div class="kpi-val">~${{r.est_travel_min}} min</div><div class="kpi-sub">Transporte rural mixto</div></div>
      <div class="kpi-card ok"><div class="kpi-lbl">Modalidad Sugerida</div><div class="kpi-val" style="font-size:12.5px;">${{r.strategy}}</div><div class="kpi-sub">Microplanificación OPS</div></div>
    </div>
    <button class="btn-reset" style="margin-top:10px;width:100%;" onclick="resetCantonView()">← Volver al Resumen Cantonal</button>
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
  updateChoropleth();
  if (parishLayer) map.fitBounds(parishLayer.getBounds(), {{ padding: [18, 18] }});
  renderCantonInspector();
}}

document.getElementById('parishJump').addEventListener('change', e => jumpToParish(e.target.value));
document.getElementById('recintoSearch').addEventListener('change', e => {{
  const val = e.target.value.toLowerCase();
  const found = RECINTOS.find(r => `${{r.name}} (${{r.parish_name}})`.toLowerCase() === val || r.name.toLowerCase() === val);
  if (found) {{
    map.setView([found.lat, found.lon], 13);
    renderRecintoInspector(found);
  }}
}});

updateChoropleth();
resetCantonView();
</script>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Construye el Geovisualizador Territorial estilo INEC de Flavio Alfaro.")
    parser.add_argument("--skip-download", action="store_true", help="Usa polígonos cacheados en data/raw/flavio_alfaro_gis/.")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    kpis_df = pd.read_csv(OUT_DIR / "flavio_alfaro_density_kpis.csv")
    plan_df = pd.read_csv(OUT_DIR / "cs_fa_monthly_supply_plan_2026.csv")

    k2025 = kpis_df[kpis_df["year"] == 2025].iloc[0].to_dict()
    growth_factor_22_25 = float(k2025["canton_pop_est"]) / 26415.0

    geoms = fetch_parish_polygons(args.skip_download)
    raw_places = fetch_osm_places(args.skip_download)

    cs_lat, cs_lon = HEALTH_UNITS[0]["lat"], HEALTH_UNITS[0]["lon"]

    # Filtrar estrictamente los recintos que caen dentro de los 3 polígonos parroquiales del Cantón Flavio Alfaro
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

    # Asegurar que las cabeceras de Novillo y Zapallo estén siempre presentes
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

    # Construir GeoJSON enriquecido e indicadores parroquiales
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

        # Score 0-100 de prioridad extramural combinando ruralidad, distancia al CS 001247 y dispersión
        priority_score = round(
            min(100.0, 0.40 * rural_pct + 1.8 * dist_cab + max(0.0, 35.0 - dens_25) * 0.6),
            1,
        )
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

    # Resumen de plan cadena de frío 2026 para el inspector del CS 001247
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
    html_str = generate_inec_html(geojson_obj, HEALTH_UNITS, recintos, clean_kpis, plan_summary)
    html_path = OUT_DIR / "geovisualizador_flavio_alfaro.html"
    html_path.write_text(html_str, encoding="utf-8")

    print(f"=== GEOVISUALIZADOR TERRITORIAL FLAVIO ALFARO GENERADO ===")
    print(f"Parroquias DPA cartografiadas: {len(features)} (130550, 130551, 130552)")
    print(f"Recintos rurales verificados dentro de polígonos: {len(recintos)}")
    print(f"WebGIS HTML autocontenido: {html_path}")


if __name__ == "__main__":
    main()
