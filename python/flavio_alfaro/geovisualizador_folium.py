"""
Geovisualizador Territorial y Censal Estilo INEC (DPA 1305 — Cantón Flavio Alfaro)
100% en Python (`folium` + `streamlit-folium` + `pydeck` / MapLibre GL), sin plantillas HTML manuales.

Arquitectura anti-parpadeo de alta estabilidad:
  - Aislamiento reactivo con `@st.fragment` (los clics en el mapa NO recargan el resto del dashboard).
  - Renderizado vectorial en HTML5 `<canvas>` (`prefer_canvas=True`) para mover miles de casas a 60 FPS.
  - Desacoplamiento entre `fa_sector_anchor` (malla vecinal cargada) y `fa_pinned_point` (casa resaltada vía `feature_group_to_add`),
    evitando que el `<iframe>` de Leaflet se reinicie o pierda el zoom al hacer clic de casa en casa.
  - Detección de flanco (`edge-trigger`) en buscador, parroquias y `on_change` para eliminar bucles de `st.rerun()`.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import folium
from folium.plugins import HeatMap
import numpy as np
import pandas as pd
import pydeck as pdk
import streamlit as st
from streamlit_folium import st_folium


MAP_KEY_FA = "flavio_alfaro_inec_house_level_folium"

METRIC_SPECS = {
    "density_2025": {
        "label": "Densidad Poblacional (hab/km² · 2025)",
        "bins": [15.0, 25.0, 35.0],
        "colors": ["#ecdcb0", "#dfbc59", "#c38f01", "#7a5900"],
    },
    "n_edificaciones": {
        "label": "Total Edificaciones / Casas Cartografiadas",
        "bins": [2100.0, 3000.0, 8000.0],
        "colors": ["#c1d5e5", "#96b5cf", "#1f67a3", "#0b2545"],
    },
    "rural_pct": {
        "label": "Población Rural Dispersa (%)",
        "bins": [60.0, 80.0, 95.0],
        "colors": ["#d7c0ba", "#d17f6b", "#c52700", "#780000"],
    },
    "infant_cohort_2025": {
        "label": "Cohorte Objetivo < 1 Año (Nacidos est.)",
        "bins": [50.0, 70.0, 200.0],
        "colors": ["#b8d9c9", "#64a284", "#2d6a4f", "#015029"],
    },
    "outreach_priority_score": {
        "label": "Prioridad Brigada Extramural (0–100)",
        "bins": [40.0, 60.0, 75.0],
        "colors": ["#ccece6", "#feb24c", "#fd8d3c", "#bd0026"],
    },
}

BASEMAP_SPECS = {
    "Satelital Híbrido + Calles (Ver Cada Casa z=21)": {
        "tiles": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        "attr": "Esri World Imagery",
        "hybrid_labels": True,
    },
    "INEC Institucional · Topográfico (Esri)": {
        "tiles": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
        "attr": "INEC GeoNode / Esri World Topo",
        "hybrid_labels": False,
    },
    "Vial Urbano y Manzanas (OpenStreetMap)": {
        "tiles": "OpenStreetMap",
        "attr": "OpenStreetMap",
        "hybrid_labels": False,
    },
    "INEC Censal Claro · Gris Limpio (Esri)": {
        "tiles": "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        "attr": "Esri Light Gray",
        "hybrid_labels": False,
    },
    "Relieve Rural (OpenTopoMap)": {
        "tiles": "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
        "attr": "OpenTopoMap",
        "hybrid_labels": False,
    },
}

HOUSE_ZONE_COLORS_HEX = {
    "URBANO_AMANZANADO": ("#00e5ff", "#0077b6", "Urbano Amanzanado (Cabecera INEC)"),
    "CABECERA_RURAL_AMANZANADA": ("#52b788", "#1b4332", "Cabecera Parroquial Rural Amanzanada"),
    "RURAL_DISPERSO": ("#ffb703", "#c85a17", "Vivienda Rural Dispersa (Sector 999 INEC)"),
}

HOUSE_ZONE_COLORS_RGB = {
    "URBANO_AMANZANADO": [0, 195, 255, 200],
    "CABECERA_RURAL_AMANZANADA": [82, 183, 136, 205],
    "RURAL_DISPERSO": [235, 175, 45, 205],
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
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > lat) != (yj > lat)) and (lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def point_in_geom(lon: float, lat: float, geom: dict) -> bool:
    if geom["type"] == "Polygon":
        return point_in_ring(lon, lat, geom["coordinates"][0])
    if geom["type"] == "MultiPolygon":
        return any(point_in_ring(lon, lat, poly[0]) for poly in geom["coordinates"])
    return False


def color_for_value(val: float, metric_key: str) -> str:
    spec = METRIC_SPECS[metric_key]
    bins, cols = spec["bins"], spec["colors"]
    if val >= bins[2]:
        return cols[3]
    if val >= bins[1]:
        return cols[2]
    if val >= bins[0]:
        return cols[1]
    return cols[0]


@st.cache_data
def load_gis_layers(proc_dir: Path) -> dict:
    parishes_gj = json.loads((proc_dir / "flavio_alfaro_parishes.geojson").read_text(encoding="utf-8"))
    sectores_gj = json.loads((proc_dir / "flavio_alfaro_inec_sectores.geojson").read_text(encoding="utf-8"))
    manzanas_gj = json.loads((proc_dir / "flavio_alfaro_inec_manzanas.geojson").read_text(encoding="utf-8"))
    streets_gj = json.loads((proc_dir / "flavio_alfaro_streets.geojson").read_text(encoding="utf-8"))
    buildings_df = pd.read_parquet(proc_dir / "flavio_alfaro_buildings.parquet")
    buildings_df["coords"] = buildings_df["coords_json"].map(json.loads)
    buildings_df["fill_rgb"] = buildings_df["inec_zone"].map(HOUSE_ZONE_COLORS_RGB)
    units_df = pd.read_csv(proc_dir / "flavio_alfaro_health_units.csv", dtype={"unicodigo": str})
    parishes_df = pd.read_csv(proc_dir / "flavio_alfaro_parish_indicators.csv", dtype={"dpa_parroquia": str})
    recintos_df = pd.read_csv(proc_dir / "flavio_alfaro_recintos_distance.csv", dtype={"dpa_parroquia": str})
    return {
        "parishes_gj": parishes_gj,
        "sectores_gj": sectores_gj,
        "manzanas_gj": manzanas_gj,
        "streets_gj": streets_gj,
        "buildings_df": buildings_df,
        "units_df": units_df,
        "parishes_df": parishes_df,
        "recintos_df": recintos_df,
    }


def select_viewport_houses_geojson(
    buildings_df: pd.DataFrame,
    center_lat: float,
    center_lon: float,
    max_houses: int,
) -> tuple[dict, int, float]:
    """Selecciona las `max_houses` casas reales más cercanas al ancla vecinal y retorna su radio efectivo en km."""
    d2 = (buildings_df["lat"] - center_lat) ** 2 + (buildings_df["lon"] - center_lon) ** 2
    sub = buildings_df.iloc[np.argsort(d2.to_numpy())[:max_houses]]
    furthest_row = sub.iloc[-1]
    mesh_radius_km = haversine_km(center_lat, center_lon, float(furthest_row["lat"]), float(furthest_row["lon"]))

    features = []
    for row in sub.itertuples(index=False):
        fill_hex, border_hex, zone_desc = HOUSE_ZONE_COLORS_HEX.get(
            row.inec_zone, ("#ffb703", "#c85a17", "Rural Disperso")
        )
        features.append({
            "type": "Feature",
            "properties": {
                "building_id": row.building_id,
                "parish_name": row.parish_name,
                "inec_sector": row.inec_sector,
                "inec_manzana": row.inec_manzana,
                "zone_desc": zone_desc,
                "area_m2": row.area_m2,
                "dist_cs_label": f"{row.dist_cs_m} m" if row.dist_cs_m < 1000 else f"{row.dist_cs_km} km",
                "fill_hex": fill_hex,
                "border_hex": border_hex,
            },
            "geometry": {"type": "Polygon", "coordinates": [row.coords]},
        })
    return {"type": "FeatureCollection", "features": features}, len(features), max(0.8, mesh_radius_km)


def inspect_clicked_house_or_point(
    lat: float,
    lon: float,
    gis: dict,
    cs_lat: float,
    cs_lon: float,
) -> dict:
    """Identifica en Python la casa exacta (`FA-VIV-XXXXX`), manzana INEC (15 díg) y sector INEC (12 díg) al hacer clic."""
    bdf: pd.DataFrame = gis["buildings_df"]
    d_deg = np.sqrt((bdf["lat"] - lat) ** 2 + (bdf["lon"] - lon) ** 2)
    min_idx = int(np.argmin(d_deg.to_numpy()))
    cand = bdf.iloc[min_idx]
    cand_dist_m = haversine_km(lat, lon, float(cand["lat"]), float(cand["lon"])) * 1000.0
    in_roof = point_in_ring(lon, lat, cand["coords"]) or (cand_dist_m <= 28.0)

    matched_mzn = None
    for mf in gis["manzanas_gj"]["features"]:
        if point_in_geom(lon, lat, mf["geometry"]):
            matched_mzn = mf["properties"]
            break

    matched_sec = None
    for sf in gis["sectores_gj"]["features"]:
        if point_in_geom(lon, lat, sf["geometry"]):
            matched_sec = sf["properties"]
            break

    matched_parish = None
    for pf in gis["parishes_gj"]["features"]:
        if point_in_geom(lon, lat, pf["geometry"]):
            matched_parish = pf["properties"]
            break

    if in_roof:
        b_id = str(cand["building_id"])
        b_area = float(cand["area_m2"])
        inec_zone = str(cand["inec_zone"])
        mzn_code = str(cand["inec_manzana"])
        sec_code = str(cand["inec_sector"])
        plat, plon = float(cand["lat"]), float(cand["lon"])
        roof_coords = cand["coords"]
    else:
        b_id = f"Predio sin techo a <28m (casa más cercana: {cand['building_id']} a {int(round(cand_dist_m))} m)"
        b_area = 0.0
        mzn_code = matched_mzn["manzana_id"] if matched_mzn else "DISPERSO"
        sec_code = matched_sec["sector_id"] if matched_sec else "Fuera de sector"
        if matched_mzn:
            inec_zone = "URBANO_AMANZANADO" if matched_mzn["dpa_parroquia"] == "130550" else "CABECERA_RURAL_AMANZANADA"
        else:
            inec_zone = "RURAL_DISPERSO"
        plat, plon = lat, lon
        roof_coords = None

    _, _, zone_label = HOUSE_ZONE_COLORS_HEX.get(inec_zone, ("", "", "Rural Disperso"))

    nearest_street, min_st_m = None, 999999.0
    for st_f in gis["streets_gj"]["features"]:
        sp = st_f["properties"]
        dm = haversine_km(plat, plon, sp["center_lat"], sp["center_lon"]) * 1000.0
        if dm < min_st_m:
            min_st_m, nearest_street = dm, sp["name"]

    rec_df = gis["recintos_df"]
    rec_dists = [(haversine_km(plat, plon, float(r["lat"]), float(r["lon"])), r["name"]) for _, r in rec_df.iterrows()]
    min_rec_km, nearest_rec = min(rec_dists, key=lambda x: x[0]) if rec_dists else (0.0, "N/D")

    dist_cs_km = haversine_km(plat, plon, cs_lat, cs_lon)
    walk_min = max(2, int(round((dist_cs_km * 1.25 / 4.5) * 60)))
    drive_min = max(2, int(round((dist_cs_km * 1.35 / 32.0) * 60)))

    return {
        "matched_house": in_roof,
        "building_id": b_id,
        "roof_coords": roof_coords,
        "area_m2": b_area,
        "lat": plat,
        "lon": plon,
        "parish_dpa": matched_parish["dpa_parroquia"] if matched_parish else (str(cand["dpa_parroquia"]) if in_roof else "N/A"),
        "parish_name": matched_parish["nombre"] if matched_parish else (str(cand["parish_name"]) if in_roof else "Fuera del cantón"),
        "inec_sector": sec_code,
        "inec_manzana": mzn_code,
        "manzana_houses": matched_mzn["n_edificaciones"] if matched_mzn else None,
        "sector_houses": matched_sec["n_edificaciones"] if matched_sec else None,
        "inec_zone": inec_zone,
        "zone_label": zone_label,
        "reference": (
            f"Calle {nearest_street} (~{int(round(min_st_m))} m)"
            if inec_zone == "URBANO_AMANZANADO" and nearest_street
            else f"Recinto {nearest_rec} (~{min_rec_km:.2f} km)"
        ),
        "dist_cs_label": f"{int(round(dist_cs_km * 1000))} m" if dist_cs_km < 1.0 else f"{dist_cs_km:.2f} km",
        "time_label": f"{walk_min} min a pie" if dist_cs_km < 2.0 else f"{drive_min} min vehículo",
        "strategy": (
            "Captación intramural directa / barrido por manzana INEC"
            if inec_zone != "RURAL_DISPERSO"
            else ("Visita domiciliaria rural / canalización" if dist_cs_km <= 15.0 else "Brigada móvil extramural sector 999")
        ),
    }


def _fly_to_fa(lat: float, lon: float, zoom: int, recenter_mesh: bool = True) -> None:
    seq = int(st.session_state.get("fa_nav_seq", 0)) + 1
    st.session_state["fa_nav_seq"] = seq
    jitter = (seq % 2) * 1e-7
    anc = st.session_state["fa_sector_anchor"]
    rad_km = float(st.session_state.get("fa_mesh_radius_km", 2.5))
    if recenter_mesh and haversine_km(lat, lon, anc[0], anc[1]) > max(0.8, rad_km * 0.75):
        st.session_state["fa_sector_anchor"] = (round(lat, 4), round(lon, 4))
        st.session_state["fa_init_center"] = [round(lat, 6), round(lon, 6)]
        st.session_state["fa_init_zoom"] = zoom
        st.session_state["fa_dyn_center"] = None
        st.session_state["fa_dyn_zoom"] = None
    else:
        st.session_state["fa_dyn_center"] = [round(lat, 6) + jitter, round(lon, 6)]
        st.session_state["fa_dyn_zoom"] = zoom


def _on_fa_map_click() -> None:
    ev = st.session_state.get(MAP_KEY_FA) or {}
    lc = ev.get("last_clicked")
    if not lc or lc.get("lat") is None or lc.get("lng") is None:
        return
    pt = (round(float(lc["lat"]), 6), round(float(lc["lng"]), 6))
    if pt == st.session_state.get("fa_last_raw_click"):
        return
    st.session_state["fa_last_raw_click"] = pt
    st.session_state["fa_pinned_point"] = pt

    anc = st.session_state["fa_sector_anchor"]
    rad_km = float(st.session_state.get("fa_mesh_radius_km", 2.5))
    if haversine_km(pt[0], pt[1], anc[0], anc[1]) > max(0.9, rad_km * 0.85):
        st.session_state["fa_sector_anchor"] = (round(pt[0], 4), round(pt[1], 4))
        st.session_state["fa_init_center"] = [pt[0], pt[1]]
        st.session_state["fa_init_zoom"] = 18
        st.session_state["fa_dyn_center"] = None
        st.session_state["fa_dyn_zoom"] = None


def render_pydeck_all_houses(
    gis: dict,
    center_lat: float,
    center_lon: float,
    zoom: int,
    extrude_3d: bool,
    enable_3d_click: bool,
) -> None:
    """Renderiza en GPU WebGL (MapLibre GL) TODAS las ~16,000 casas de Flavio Alfaro."""
    bdf = gis["buildings_df"]
    mzn_gj = gis["manzanas_gj"]
    sec_gj = gis["sectores_gj"]
    units_df = gis["units_df"]

    sec_layer = pdk.Layer(
        "GeoJsonLayer",
        sec_gj,
        stroked=True,
        filled=False,
        get_line_color=[11, 37, 69, 140],
        get_line_width=25,
        line_width_min_pixels=1,
        pickable=False,
    )
    mzn_layer = pdk.Layer(
        "GeoJsonLayer",
        mzn_gj,
        stroked=True,
        filled=True,
        get_fill_color=[0, 168, 232, 35],
        get_line_color=[0, 119, 182, 220],
        get_line_width=4,
        line_width_min_pixels=1.5,
        pickable=enable_3d_click,
    )
    houses_layer = pdk.Layer(
        "PolygonLayer",
        data=bdf[["building_id", "parish_name", "inec_sector", "inec_manzana", "inec_zone", "area_m2", "dist_cs_km", "coords", "fill_rgb"]],
        get_polygon="coords",
        filled=True,
        stroked=True,
        extruded=extrude_3d,
        get_elevation="area_m2 > 250 ? 9 : 5",
        get_fill_color="fill_rgb",
        get_line_color=[255, 255, 255, 210],
        line_width_min_pixels=1,
        pickable=True,
        auto_highlight=True,
    )
    units_layer = pdk.Layer(
        "ScatterplotLayer",
        data=units_df,
        get_position="[lon, lat]",
        get_fill_color=[230, 57, 70, 255],
        get_line_color=[255, 255, 255, 255],
        get_radius=45,
        radius_min_pixels=7,
        stroked=True,
        line_width_min_pixels=2,
        pickable=True,
    )

    view_state = pdk.ViewState(
        latitude=center_lat,
        longitude=center_lon,
        zoom=max(11, zoom),
        pitch=45 if extrude_3d else 0,
        bearing=0,
    )
    deck = pdk.Deck(
        layers=[sec_layer, mzn_layer, houses_layer, units_layer],
        initial_view_state=view_state,
        map_provider="carto",
        map_style="road",
        tooltip={
            "html": (
                "<b>Casa / Edificación:</b> {building_id}<br/>"
                "<b>Parroquia:</b> {parish_name}<br/>"
                "<b>Manzana INEC:</b> {inec_manzana}<br/>"
                "<b>Sector INEC:</b> {inec_sector} ({inec_zone})<br/>"
                "<b>Área techo:</b> {area_m2} m² · <b>Dist. CS:</b> {dist_cs_km} km"
            ),
            "style": {"backgroundColor": "#0b2545", "color": "white", "fontSize": "12px"},
        },
    )
    if enable_3d_click:
        sel_state = st.pydeck_chart(
            deck,
            height=580,
            width="stretch",
            on_select="rerun",
            selection_mode="single-object",
            key="fa_pydeck_all_houses_interactive",
        )
        objs = sel_state.selection.get("objects", {}) if hasattr(sel_state, "selection") and sel_state.selection else {}
        for obj_list in objs.values():
            if obj_list and isinstance(obj_list[0], dict):
                item = obj_list[0]
                if "coords" in item and item["coords"]:
                    pt = item["coords"][0]
                    st.session_state["fa_pinned_point"] = (float(pt[1]), float(pt[0]))
                elif "lat" in item and "lon" in item:
                    st.session_state["fa_pinned_point"] = (float(item["lat"]), float(item["lon"]))
    else:
        st.pydeck_chart(deck, height=580, width="stretch", key="fa_pydeck_all_houses_smooth")


@st.fragment
def _render_flavio_alfaro_map_fragment(gis: dict) -> None:
    parishes_gj = gis["parishes_gj"]
    sectores_gj = gis["sectores_gj"]
    manzanas_gj = gis["manzanas_gj"]
    streets_gj = gis["streets_gj"]
    buildings_df = gis["buildings_df"]
    units_df = gis["units_df"]
    recintos_df = gis["recintos_df"]

    cs_row = units_df[units_df["unicodigo"] == "001247"].iloc[0]
    cs_lat, cs_lon = round(float(cs_row["lat"]), 6), round(float(cs_row["lon"]), 6)

    if "fa_sector_anchor" not in st.session_state:
        st.session_state["fa_sector_anchor"] = (round(cs_lat, 4), round(cs_lon, 4))
        st.session_state["fa_init_center"] = [cs_lat, cs_lon]
        st.session_state["fa_init_zoom"] = 16
        st.session_state["fa_dyn_center"] = None
        st.session_state["fa_dyn_zoom"] = None
        st.session_state["fa_nav_seq"] = 0
        st.session_state["fa_mesh_radius_km"] = 2.5
        st.session_state["fa_basemap"] = "Satelital Híbrido + Calles (Ver Cada Casa z=21)"
        st.session_state["fa_transparent_parish"] = True
        st.session_state["fa_pinned_point"] = (cs_lat, cs_lon)
        st.session_state["fa_last_raw_click"] = None
        st.session_state["fa_last_sel_place"] = None
        st.session_state["fa_last_dpa"] = "ALL"

    total_houses = len(buildings_df)

    nav1, nav2, nav3, nav4 = st.columns([1.25, 1.85, 0.95, 0.85])
    with nav1:
        parish_opts = {
            "ALL": "1305 · Todo el Cantón Flavio Alfaro",
            "130550": "130550 · Flavio Alfaro (Matriz)",
            "130551": "130551 · San Francisco de Novillo",
            "130552": "130552 · Zapallo",
        }
        sel_dpa = st.selectbox("Jurisdicción DPA INEC", list(parish_opts.keys()), format_func=lambda k: parish_opts[k])

    with nav2:
        search_items = ["(Buscar Manzana INEC 15 díg, Calle Urbana o Recinto Rural...)"]
        search_coords: dict[str, tuple[float, float, int]] = {}
        for mf in manzanas_gj["features"]:
            mp = mf["properties"]
            lbl = f"🟦 Manzana INEC {mp['manzana_id']} ({mp['parish_name']} · {mp['n_edificaciones']} casas)"
            search_items.append(lbl)
            search_coords[lbl] = (mp["center_lat"], mp["center_lon"], 19)
        for sf in streets_gj["features"]:
            p = sf["properties"]
            lbl = f"🏙️ Calle Urbana: {p['name']} ({p['dist_cs_m']} m al CS)"
            search_items.append(lbl)
            search_coords[lbl] = (p["center_lat"], p["center_lon"], 19)
        for _, r in recintos_df.iterrows():
            lbl = f"🌿 Recinto Rural: {r['name']} ({r['parish_name']} · {r['dist_cs_km']} km)"
            search_items.append(lbl)
            search_coords[lbl] = (float(r["lat"]), float(r["lon"]), 17)
        sel_place = st.selectbox("Buscador INEC (297 Manzanas + 29 Calles + 114 Recintos)", search_items)

    with nav3:
        st.write("")
        if st.button("🏠 Ver Casas Cabecera (z=18)", width="stretch"):
            st.session_state["fa_basemap"] = "Satelital Híbrido + Calles (Ver Cada Casa z=21)"
            st.session_state["fa_transparent_parish"] = True
            st.session_state["fa_pinned_point"] = (cs_lat, cs_lon)
            _fly_to_fa(cs_lat, cs_lon, 18, recenter_mesh=True)

    with nav4:
        st.write("")
        if st.button("🌐 Vista Cantonal", width="stretch"):
            st.session_state["fa_basemap"] = "INEC Institucional · Topográfico (Esri)"
            st.session_state["fa_transparent_parish"] = False
            _fly_to_fa(-0.335, -79.845, 11, recenter_mesh=False)

    if sel_place != st.session_state.get("fa_last_sel_place"):
        st.session_state["fa_last_sel_place"] = sel_place
        if sel_place in search_coords:
            plat, plon, pzoom = search_coords[sel_place]
            st.session_state["fa_basemap"] = "Satelital Híbrido + Calles (Ver Cada Casa z=21)"
            st.session_state["fa_transparent_parish"] = True
            st.session_state["fa_pinned_point"] = (plat, plon)
            _fly_to_fa(plat, plon, pzoom, recenter_mesh=True)

    if sel_dpa != st.session_state.get("fa_last_dpa"):
        st.session_state["fa_last_dpa"] = sel_dpa
        if sel_dpa != "ALL":
            p_centers = {"130550": (cs_lat, cs_lon), "130551": (-0.21478, -79.84814), "130552": (-0.44687, -79.99394)}
            plat, plon = p_centers[sel_dpa]
            st.session_state["fa_pinned_point"] = (plat, plon)
            _fly_to_fa(plat, plon, 16, recenter_mesh=True)

    col_ctrl, col_map, col_insp = st.columns([1.08, 2.32, 1.25])

    with col_ctrl:
        st.markdown("#### Motor y Capas INEC")
        engine_mode = st.radio(
            "Modo de Visualización Python",
            [
                "🗺️ Satelital + Casas (Folium Estable · Sin Recarga)",
                f"🏙️ WebGL 3D · Las {total_houses:,} Casas (MapLibre)",
            ],
        )

        metric_key = st.selectbox(
            "Coroplético Parroquial",
            list(METRIC_SPECS.keys()),
            format_func=lambda k: METRIC_SPECS[k]["label"],
        )
        basemap_names = list(BASEMAP_SPECS.keys())
        bm_idx = basemap_names.index(st.session_state["fa_basemap"]) if st.session_state["fa_basemap"] in basemap_names else 0
        sel_basemap = st.selectbox("Mapa Base (Zoom z=21)", basemap_names, index=bm_idx)
        st.session_state["fa_basemap"] = sel_basemap

        transparent_fill = st.toggle(
            "Parroquia transparente (ver casas)",
            value=st.session_state["fa_transparent_parish"],
        )
        st.session_state["fa_transparent_parish"] = transparent_fill

        st.markdown("**Capas Censales Oficiales INEC**")
        show_houses = st.checkbox(f"🏠 Edificaciones / Cada Casa ({total_houses:,})", value=True)
        max_houses_focus = st.slider("Casas cargadas en malla activa", 800, 4400, 2200, step=400)
        show_manzanas = st.checkbox("🟦 Manzanas Censales INEC (297)", value=True)
        show_sectores = st.checkbox("📐 Sectores Censales INEC (108)", value=False)
        show_streets = st.checkbox("🛣️ Calles Urbanas con Nombre (29)", value=True)
        show_parishes = st.checkbox("🗺️ Límites Parroquiales DPA (3)", value=True)
        show_units = st.checkbox("🏥 Unidades MSP (001247 / 001413)", value=True)
        show_recintos = st.checkbox("🌿 Recintos Rurales (114)", value=True)
        show_heat = st.checkbox("🔥 Mapa de Calor de Viviendas", value=False)

    anchor_lat, anchor_lon = st.session_state["fa_sector_anchor"]
    pinned_lat, pinned_lon = st.session_state["fa_pinned_point"]
    inspected_info = inspect_clicked_house_or_point(pinned_lat, pinned_lon, gis, cs_lat, cs_lon)

    with col_map:
        if engine_mode.startswith("🏙️"):
            cw1, cw2 = st.columns(2)
            with cw1:
                extrude_3d = st.toggle("Extrusión 3D de techos (MapLibre)", value=True)
            with cw2:
                enable_3d_click = st.toggle("Clic para fijar cédula en 3D", value=False)
            render_pydeck_all_houses(
                gis,
                anchor_lat,
                anchor_lon,
                int(st.session_state["fa_init_zoom"]),
                extrude_3d,
                enable_3d_click,
            )
            st.caption(
                f"🏙️ **Motor WebGL MapLibre (`pydeck` fluido):** Mostrando simultáneamente las **{total_houses:,} casas individuales** "
                "y **297 manzanas oficiales INEC** de todo el cantón."
            )
        else:
            bm_cfg = BASEMAP_SPECS[sel_basemap]
            fmap = folium.Map(
                location=st.session_state["fa_init_center"],
                zoom_start=int(st.session_state["fa_init_zoom"]),
                tiles=None,
                max_zoom=21,
                control_scale=True,
                prefer_canvas=True,
            )
            if bm_cfg["tiles"] == "OpenStreetMap":
                folium.TileLayer("OpenStreetMap", max_native_zoom=19, max_zoom=21).add_to(fmap)
            else:
                folium.TileLayer(
                    tiles=bm_cfg["tiles"], attr=bm_cfg["attr"], name=sel_basemap, max_native_zoom=19, max_zoom=21
                ).add_to(fmap)
                if bm_cfg["hybrid_labels"]:
                    folium.TileLayer(
                        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}",
                        attr="Esri Streets", overlay=True, max_native_zoom=19, max_zoom=21,
                    ).add_to(fmap)
                    folium.TileLayer(
                        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}",
                        attr="Esri Places", overlay=True, max_native_zoom=19, max_zoom=21,
                    ).add_to(fmap)

            if show_parishes:
                folium.GeoJson(
                    parishes_gj,
                    name="Parroquias INEC",
                    style_function=lambda f: {
                        "fillColor": color_for_value(float(f["properties"][metric_key]), metric_key),
                        "color": "#00a8e8" if sel_dpa == f["properties"]["dpa_parroquia"] else "#0b2545",
                        "weight": 3.2 if sel_dpa == f["properties"]["dpa_parroquia"] else 2.0,
                        "fillOpacity": 0.03 if transparent_fill else 0.45,
                    },
                    tooltip=folium.GeoJsonTooltip(
                        fields=["dpa_parroquia", "nombre", "n_edificaciones", "n_manzanas_inec", "n_sectores_inec", "density_2025"],
                        aliases=["DPA:", "Parroquia:", "Casas Cartografiadas:", "Manzanas INEC:", "Sectores INEC:", "Densidad (hab/km²):"],
                    ),
                ).add_to(fmap)

            if show_sectores:
                folium.GeoJson(
                    sectores_gj,
                    name="Sectores Censales INEC (108)",
                    style_function=lambda f: {
                        "fillColor": "#dfbc59" if f["properties"]["is_disperso"] else "#00a8e8",
                        "color": "#8d6e00" if f["properties"]["is_disperso"] else "#0077b6",
                        "weight": 1.3,
                        "dashArray": "4, 4",
                        "fillOpacity": 0.05 if transparent_fill else 0.22,
                    },
                    tooltip=folium.GeoJsonTooltip(
                        fields=["sector_id", "tipo_sector", "parish_name", "n_edificaciones"],
                        aliases=["Sector Censal INEC:", "Clasificación:", "Parroquia:", "Casas en Sector:"],
                    ),
                ).add_to(fmap)

            if show_manzanas:
                folium.GeoJson(
                    manzanas_gj,
                    name="Manzanas Censales INEC (297)",
                    style_function=lambda f: {
                        "fillColor": "#00a8e8" if f["properties"]["dpa_parroquia"] == "130550" else "#52b788",
                        "color": "#00b4d8" if f["properties"]["dpa_parroquia"] == "130550" else "#2d6a4f",
                        "weight": 1.6,
                        "fillOpacity": 0.12 if transparent_fill else 0.35,
                    },
                    tooltip=folium.GeoJsonTooltip(
                        fields=["manzana_id", "zone_label", "parish_name", "n_edificaciones", "dist_cs_m"],
                        aliases=["Manzana INEC (15 díg):", "Zona:", "Parroquia:", "Casas en Manzana:", "Dist. CS (m):"],
                    ),
                ).add_to(fmap)

            shown_houses_cnt = 0
            if show_houses:
                houses_gj, shown_houses_cnt, mesh_rad_km = select_viewport_houses_geojson(
                    buildings_df, anchor_lat, anchor_lon, max_houses_focus
                )
                st.session_state["fa_mesh_radius_km"] = mesh_rad_km
                folium.GeoJson(
                    houses_gj,
                    name="Casas / Edificaciones Individuales",
                    style_function=lambda f: {
                        "fillColor": f["properties"]["fill_hex"],
                        "color": f["properties"]["border_hex"],
                        "weight": 1.3,
                        "fillOpacity": 0.52,
                    },
                    tooltip=folium.GeoJsonTooltip(
                        fields=["building_id", "zone_desc", "inec_manzana", "inec_sector", "area_m2", "dist_cs_label"],
                        aliases=["ID Casa:", "Zona INEC:", "Manzana INEC:", "Sector INEC:", "Área Techo (m²):", "Distancia al CS:"],
                    ),
                ).add_to(fmap)

            if show_streets:
                folium.GeoJson(
                    streets_gj,
                    name="Calles Urbanas",
                    style_function=lambda _: {"color": "#ffffff", "weight": 2.2, "opacity": 0.75},
                    tooltip=folium.GeoJsonTooltip(fields=["name", "dist_cs_m"], aliases=["Calle:", "Dist. CS (m):"]),
                ).add_to(fmap)

            if show_recintos:
                for _, r in recintos_df.iterrows():
                    dk = float(r["dist_cs_km"])
                    col = "#2a9d8f" if dk < 10.0 else ("#f4a261" if dk <= 20.0 else "#e63946")
                    folium.CircleMarker(
                        location=[float(r["lat"]), float(r["lon"])],
                        radius=4.5, color="#0b2545", weight=1.0, fill=True, fill_color=col, fill_opacity=0.9,
                        tooltip=f"Recinto {r['name']} ({r['parish_name']}) · {dk} km al CS",
                    ).add_to(fmap)

            if show_heat:
                HeatMap(
                    buildings_df[["lat", "lon"]].iloc[::2].to_numpy().tolist(),
                    radius=14, blur=12, max_zoom=15,
                ).add_to(fmap)

            if show_units:
                for _, u in units_df.iterrows():
                    is_cs = u["unicodigo"] == "001247"
                    folium.CircleMarker(
                        location=[float(u["lat"]), float(u["lon"])],
                        radius=10.0 if is_cs else 8.0,
                        color="#ffffff", weight=2.5, fill=True,
                        fill_color="#e63946" if is_cs else "#1d3557", fill_opacity=1.0,
                        tooltip=f"MSP {u['unicodigo']} · {u['nombre']}",
                    ).add_to(fmap)

            fg_sel = folium.FeatureGroup(name="Casa Seleccionada")
            if inspected_info["roof_coords"] is not None:
                folium.Polygon(
                    locations=[[pt[1], pt[0]] for pt in inspected_info["roof_coords"]],
                    color="#ff006e",
                    weight=3.2,
                    fill=True,
                    fill_color="#ffbe0b",
                    fill_opacity=0.65,
                    tooltip=f"🏠 {inspected_info['building_id']} ({inspected_info['area_m2']} m²)",
                ).add_to(fg_sel)
            folium.CircleMarker(
                location=[inspected_info["lat"], inspected_info["lon"]],
                radius=8.0,
                color="#ffffff",
                weight=2.5,
                fill=True,
                fill_color="#ff006e",
                fill_opacity=1.0,
                tooltip=f"📍 {inspected_info['building_id']}",
            ).add_to(fg_sel)

            st_folium(
                fmap,
                height=580,
                use_container_width=True,
                returned_objects=["last_clicked"],
                feature_group_to_add=fg_sel,
                center=st.session_state["fa_dyn_center"],
                zoom=st.session_state["fa_dyn_zoom"],
                on_change=_on_fa_map_click,
                key=MAP_KEY_FA,
            )
            st.caption(
                f"⚡ **Modo Canvas Estable sin parpadeo:** Dibujando **{shown_houses_cnt:,} casas individuales** alrededor del sector activo "
                "(haz zoom libremente y haz clic de casa en casa sin que el mapa se reinicie ni pierda tu ubicación)."
            )

    with col_insp:
        st.markdown("#### 🏠 Cédula de Vivienda / Casa INEC")
        if inspected_info["inec_zone"] == "URBANO_AMANZANADO":
            st.info(f"**🏙️ {inspected_info['zone_label']}**\n\n**ID:** `{inspected_info['building_id']}`")
        elif inspected_info["inec_zone"] == "CABECERA_RURAL_AMANZANADA":
            st.success(f"**🏘️ {inspected_info['zone_label']}**\n\n**ID:** `{inspected_info['building_id']}`")
        else:
            st.warning(f"**🌿 {inspected_info['zone_label']}**\n\n**ID:** `{inspected_info['building_id']}`")

        k1, k2 = st.columns(2)
        k1.metric("Distancia al CS", inspected_info["dist_cs_label"])
        k2.metric("Área Techo", f"{inspected_info['area_m2']:.1f} m²" if inspected_info["area_m2"] > 0 else "Predio")

        mzn_extra = f" ({inspected_info['manzana_houses']} casas)" if inspected_info["manzana_houses"] is not None else ""
        sec_extra = f" ({inspected_info['sector_houses']} casas)" if inspected_info["sector_houses"] is not None else ""
        st.markdown(
            f"- **Parroquia DPA:** `{inspected_info['parish_dpa']}` · {inspected_info['parish_name']}\n"
            f"- **Manzana INEC:** `{inspected_info['inec_manzana']}`{mzn_extra}\n"
            f"- **Sector Censal INEC:** `{inspected_info['inec_sector']}`{sec_extra}\n"
            f"- **Referencia:** {inspected_info['reference']}\n"
            f"- **Traslado al CS:** {inspected_info['time_label']}\n"
            f"- **GPS:** `{inspected_info['lat']:.6f}, {inspected_info['lon']:.6f}`\n"
            f"- **Acción MSP:** {inspected_info['strategy']}"
        )
        b1, b2 = st.columns(2)
        with b1:
            if st.button("🛰️ Zoom Casa (z=20)", width="stretch"):
                st.session_state["fa_basemap"] = "Satelital Híbrido + Calles (Ver Cada Casa z=21)"
                st.session_state["fa_transparent_parish"] = True
                _fly_to_fa(inspected_info["lat"], inspected_info["lon"], 20, recenter_mesh=False)
        with b2:
            st.link_button(
                "Google Maps ↗",
                f"https://www.google.com/maps?q={inspected_info['lat']:.6f},{inspected_info['lon']:.6f}",
                width="stretch",
            )
        if st.button("🔄 Centrar malla de casas en este punto", width="stretch"):
            st.session_state["fa_sector_anchor"] = (round(inspected_info["lat"], 4), round(inspected_info["lon"], 4))
            st.session_state["fa_init_center"] = [inspected_info["lat"], inspected_info["lon"]]
            st.session_state["fa_init_zoom"] = 18
            st.session_state["fa_dyn_center"] = None
            st.session_state["fa_dyn_zoom"] = None


def render_geovisualizador_tab(proc_dir: Path, latest_kpis: pd.Series) -> None:
    """Renderiza el Geovisualizador Censal INEC + ~16,000 Casas 100% en Python."""
    gis = load_gis_layers(proc_dir)
    sectores_gj = gis["sectores_gj"]
    manzanas_gj = gis["manzanas_gj"]
    buildings_df = gis["buildings_df"]
    parishes_df = gis["parishes_df"]
    recintos_df = gis["recintos_df"]

    total_houses = len(buildings_df)
    zone_vc = buildings_df["inec_zone"].value_counts()
    n_urb_h = int(zone_vc.get("URBANO_AMANZANADO", 0))
    n_cab_rur_h = int(zone_vc.get("CABECERA_RURAL_AMANZANADA", 0))
    n_disp_h = int(zone_vc.get("RURAL_DISPERSO", 0))

    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Casas / Edificaciones Reales", f"{total_houses:,}", "Polígonos individuales de techo")
    s2.metric("Casas Urbanas Amanzanadas", f"{n_urb_h:,}", f"+ {n_cab_rur_h:,} en cabeceras rurales")
    s3.metric("Casas Rurales Dispersas (999)", f"{n_disp_h:,}", f"{100 * n_disp_h / total_houses:.1f}% de edificaciones")
    s4.metric("Cartografía Oficial INEC WFS", f"{len(manzanas_gj['features'])} Manzanas", f"{len(sectores_gj['features'])} Sectores Censales")

    _render_flavio_alfaro_map_fragment(gis)

    cg1, cg2 = st.columns([1.2, 1.0])
    with cg1:
        st.subheader("Cartografía Censal Oficial INEC y Conteo de Casas por Parroquia DPA")
        st.dataframe(
            parishes_df[[
                "dpa_parroquia", "nombre", "n_sectores_inec", "n_manzanas_inec", "n_edificaciones",
                "pop_2022", "pop_2025", "density_2025", "rural_pct", "outreach_priority_score", "outreach_tier",
            ]],
            width="stretch",
        )
    with cg2:
        st.subheader("114 Recintos Rurales y Tiempos de Traslado al CS 001247")
        st.dataframe(
            recintos_df[["name", "parish_name", "dist_cs_km", "est_road_km", "est_travel_min", "strategy"]],
            width="stretch",
        )
