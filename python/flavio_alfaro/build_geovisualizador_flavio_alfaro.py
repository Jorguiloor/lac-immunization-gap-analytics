"""
ETL Geoespacial 100% Python para el Cantón Flavio Alfaro (DPA 1305, Manabí).
Sin generación de plantillas HTML/JS: produce exclusivamente capas estándar GeoJSON y CSV
que son consumidas en Python puro por `folium` y `streamlit-folium`.

Salidas en data/processed/flavio_alfaro/:
  - flavio_alfaro_parishes.geojson         (3 polígonos parroquiales DPA: 130550, 130551, 130552)
  - flavio_alfaro_urban_rural.geojson      (mancha urbana consolidada vs. 37 núcleos rurales)
  - flavio_alfaro_streets.geojson          (red vial urbana con nombre y distancia al CS 001247)
  - flavio_alfaro_health_units.csv         (unidades operativas MSP 001247 y 001413)
  - flavio_alfaro_parish_indicators.csv    (indicadores censales INEC 2022/2025 y prioridad extramural)
  - flavio_alfaro_recintos_distance.csv    (114 recintos rurales verificados por Point-in-Polygon)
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

USER_AGENT = "lac-immunization-gap-analytics-python-gis/3.0"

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


def extract_urban_rural_and_streets_geojson(raw_osm: dict, parish_geoms: dict[str, dict]) -> tuple[dict, dict]:
    """Extrae GeoJSON estándar de manchas urbano/rurales y GeoJSON MultiLineString de calles con nombre."""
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
            matched_dpa = None
            for dpa, geom in parish_geoms.items():
                if point_in_geojson_geom(clon, clat, geom):
                    matched_dpa = dpa
                    break
            if matched_dpa is None:
                continue

            dist_town = haversine_km(town_lat, town_lon, clat, clon)
            is_urban = (matched_dpa == "130550") and (dist_town <= 2.6)
            ring = [list(p) for p in nds]
            if ring[0] != ring[-1]:
                ring.append(ring[0])

            res_features.append({
                "type": "Feature",
                "properties": {
                    "osm_id": el["id"],
                    "zone_type": "URBANA" if is_urban else "RURAL",
                    "zone_label": "Zona Urbana Consolidada (Cabecera · 8,312 hab)" if is_urban else "Núcleo Poblado Rural Disperso",
                    "dpa_parroquia": matched_dpa,
                    "parish_name": PARISH_METADATA[matched_dpa]["nombre"],
                    "dist_cs_km": round(haversine_km(cs_lat, cs_lon, clat, clon), 2),
                },
                "geometry": {"type": "Polygon", "coordinates": [ring]},
            })

        elif "highway" in tags and tags.get("name"):
            st_name = tags["name"].strip()
            streets_map.setdefault(st_name, []).append([list(p) for p in nds])  # GeoJSON [lon, lat]

    street_features = []
    for name, segments in sorted(streets_map.items()):
        all_pts = [pt for seg in segments for pt in seg]
        clon = round(sum(p[0] for p in all_pts) / len(all_pts), 6)
        clat = round(sum(p[1] for p in all_pts) / len(all_pts), 6)
        dist_m = int(round(haversine_km(cs_lat, cs_lon, clat, clon) * 1000))
        street_features.append({
            "type": "Feature",
            "properties": {
                "name": name,
                "center_lat": clat,
                "center_lon": clon,
                "dist_cs_m": dist_m,
            },
            "geometry": {"type": "MultiLineString", "coordinates": segments},
        })

    return (
        {"type": "FeatureCollection", "features": res_features},
        {"type": "FeatureCollection", "features": street_features},
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="ETL GIS 100% Python (GeoJSON/CSV) para Cantón Flavio Alfaro.")
    parser.add_argument("--skip-download", action="store_true", help="Usa caché en data/raw/flavio_alfaro_gis/.")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Eliminar artefacto HTML antiguo si existiera para mantener el repositorio 100% Python + R
    legacy_html = OUT_DIR / "geovisualizador_flavio_alfaro.html"
    if legacy_html.exists():
        legacy_html.unlink()

    kpis_df = pd.read_csv(OUT_DIR / "flavio_alfaro_density_kpis.csv")
    k2025 = kpis_df[kpis_df["year"] == 2025].iloc[0].to_dict()
    growth_factor_22_25 = float(k2025["canton_pop_est"]) / 26415.0

    geoms = fetch_parish_polygons(args.skip_download)
    raw_places = fetch_osm_places(args.skip_download)
    raw_urban_rural = fetch_urban_rural_and_streets(args.skip_download)

    urban_rural_gj, streets_gj = extract_urban_rural_and_streets_geojson(raw_urban_rural, geoms)
    (OUT_DIR / "flavio_alfaro_urban_rural.geojson").write_text(
        json.dumps(urban_rural_gj, ensure_ascii=False), encoding="utf-8"
    )
    (OUT_DIR / "flavio_alfaro_streets.geojson").write_text(
        json.dumps(streets_gj, ensure_ascii=False), encoding="utf-8"
    )
    pd.DataFrame(HEALTH_UNITS).to_csv(OUT_DIR / "flavio_alfaro_health_units.csv", index=False)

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

    n_urb = sum(1 for f in urban_rural_gj["features"] if f["properties"]["zone_type"] == "URBANA")
    n_rur = sum(1 for f in urban_rural_gj["features"] if f["properties"]["zone_type"] == "RURAL")
    print("=== CAPAS GIS 100% PYTHON GENERADAS (GEOJSON + CSV, SIN HTML) ===")
    print(f"Parroquias DPA: {len(features)} | Urbano: {n_urb} + Núcleos Rurales: {n_rur}")
    print(f"Calles urbanas GeoJSON: {len(streets_gj['features'])} | Recintos rurales CSV: {len(recintos)}")


if __name__ == "__main__":
    main()
