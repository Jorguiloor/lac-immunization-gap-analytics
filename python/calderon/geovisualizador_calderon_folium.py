"""
Geovisualizador Territorial y Censal Estilo INEC (DPA 170155 — Parroquia Rural Calderón, DMQ Quito)
100% en Python (`folium` + `streamlit-folium` + `pydeck` / MapLibre GL), sin plantillas HTML manuales.

Arquitectura anti-parpadeo de alta estabilidad:
  - Aislamiento reactivo con `@st.fragment` (los clics en el mapa NO recargan las demás pestañas del dashboard).
  - Renderizado vectorial en HTML5 `<canvas>` (`prefer_canvas=True`) para mover miles de casas a 60 FPS sin saturar el DOM SVG.
  - Desacoplamiento entre `ca_sector_anchor` (malla vecinal cargada) y `ca_pinned_point` (casa seleccionada via `feature_group_to_add`),
    evitando que el `<iframe>` de Leaflet se destruya o pierda el zoom al hacer clic de casa en casa.
  - Detección de flanco (`edge-trigger`) en buscador, zonas y `on_change` para eliminar bucles de `st.rerun()`.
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


MAP_KEY_CA = "calderon_inec_house_level_folium"

SECTOR_METRIC_SPECS = {
    "n_edificaciones": {
        "label": "Densidad de Viviendas por Sector Censal INEC",
        "bins": [40.0, 90.0, 160.0],
        "colors": ["#ecdcb0", "#dfbc59", "#c38f01", "#7a5900"],
    },
    "dist_cs_km": {
        "label": "Distancia Vial/Lineal al CS Calderón 001756 (km)",
        "bins": [1.5, 3.0, 4.8],
        "colors": ["#b8d9c9", "#64a284", "#d17f6b", "#9e2a2b"],
    },
}

BASEMAP_SPECS = {
    "Satelital Híbrido + Calles (Ver Cada Casa z=21)": {
        "tiles": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        "attr": "Esri World Imagery",
        "hybrid_labels": True,
    },
    "INEC Institucional · Topográfico Sierra (Esri)": {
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
    "Relieve Andino y Quebradas (OpenTopoMap)": {
        "tiles": "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
        "attr": "OpenTopoMap",
        "hybrid_labels": False,
    },
}

HOUSE_ZONE_COLORS_HEX = {
    "AMANZANADO_CS_CALDERON": ("#00e5ff", "#0077b6", "Amanzanado Directo CS Calderón (001756)"),
    "AMANZANADO_RED_PARROQUIAL": ("#52b788", "#1b4332", "Amanzanado Red Parroquial (Carapungo / Morán / Marianitas / San Juan)"),
    "RURAL_DISPERSO": ("#ffb703", "#c85a17", "Vivienda Rural Dispersa / Comunas (Sector 999 INEC)"),
}

HOUSE_ZONE_COLORS_RGB = {
    "AMANZANADO_CS_CALDERON": [0, 195, 255, 205],
    "AMANZANADO_RED_PARROQUIAL": [82, 183, 136, 200],
    "RURAL_DISPERSO": [255, 183, 3, 220],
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


def sector_color_for_value(val: float, metric_key: str) -> str:
    spec = SECTOR_METRIC_SPECS[metric_key]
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
    parish_gj = json.loads((proc_dir / "calderon_parish.geojson").read_text(encoding="utf-8"))
    sectores_gj = json.loads((proc_dir / "calderon_inec_sectores.geojson").read_text(encoding="utf-8"))
    manzanas_gj = json.loads((proc_dir / "calderon_inec_manzanas.geojson").read_text(encoding="utf-8"))
    streets_gj = json.loads((proc_dir / "calderon_streets.geojson").read_text(encoding="utf-8"))
    buildings_df = pd.read_parquet(proc_dir / "calderon_buildings.parquet")
    buildings_df["coords"] = buildings_df["coords_json"].map(json.loads)
    buildings_df["fill_rgb"] = buildings_df["inec_zone"].map(HOUSE_ZONE_COLORS_RGB)
    units_df = pd.read_csv(proc_dir / "calderon_health_units.csv", dtype={"unicodigo": str})
    units_df["unicodigo"] = units_df["unicodigo"].str.zfill(6)
    zones_df = pd.read_csv(proc_dir / "calderon_zone_indicators.csv", dtype={"unicodigo_cabecera": str})
    barrios_df = pd.read_csv(proc_dir / "calderon_barrios_distance.csv", dtype={"nearest_cs_code": str})
    return {
        "parish_gj": parish_gj,
        "sectores_gj": sectores_gj,
        "manzanas_gj": manzanas_gj,
        "streets_gj": streets_gj,
        "buildings_df": buildings_df,
        "units_df": units_df,
        "zones_df": zones_df,
        "barrios_df": barrios_df,
    }


def select_viewport_houses_geojson(
    buildings_df: pd.DataFrame,
    center_lat: float,
    center_lon: float,
    max_houses: int,
    sel_zona: str,
) -> tuple[dict, int, float]:
    """Selecciona las `max_houses` edificaciones más cercanas al ancla vecinal y retorna su radio efectivo en km."""
    work_df = buildings_df if sel_zona == "ALL" else buildings_df[buildings_df["zona_id"] == sel_zona]
    if work_df.empty:
        work_df = buildings_df
    d2 = (work_df["lat"] - center_lat) ** 2 + (work_df["lon"] - center_lon) ** 2
    order = np.argsort(d2.to_numpy())[:max_houses]
    sub = work_df.iloc[order]
    furthest_row = sub.iloc[-1]
    mesh_radius_km = haversine_km(center_lat, center_lon, float(furthest_row["lat"]), float(furthest_row["lon"]))

    features = []
    for row in sub.itertuples(index=False):
        fill_hex, border_hex, zone_desc = HOUSE_ZONE_COLORS_HEX.get(
            row.inec_zone, ("#ffb703", "#c85a17", "Rural Disperso 999")
        )
        features.append({
            "type": "Feature",
            "properties": {
                "building_id": row.building_id,
                "zona_nombre": row.zona_nombre,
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
    return {"type": "FeatureCollection", "features": features}, len(features), max(0.35, mesh_radius_km)


def select_viewport_manzanas_geojson(
    manzanas_gj: dict,
    center_lat: float,
    center_lon: float,
    sel_zona: str,
    max_manzanas: int = 850,
) -> tuple[dict, int]:
    feats = manzanas_gj["features"]
    if sel_zona != "ALL":
        feats = [f for f in feats if f["properties"]["zona_id"] == sel_zona]
    if len(feats) > max_manzanas:
        feats = sorted(
            feats,
            key=lambda f: (f["properties"]["center_lat"] - center_lat) ** 2
            + (f["properties"]["center_lon"] - center_lon) ** 2,
        )[:max_manzanas]
    return {"type": "FeatureCollection", "features": feats}, len(feats)


def select_viewport_streets_geojson(
    streets_gj: dict,
    center_lat: float,
    center_lon: float,
    max_streets: int = 350,
) -> dict:
    feats = streets_gj["features"]
    if len(feats) > max_streets:
        feats = sorted(
            feats,
            key=lambda f: (f["properties"]["center_lat"] - center_lat) ** 2
            + (f["properties"]["center_lon"] - center_lon) ** 2,
        )[:max_streets]
    return {"type": "FeatureCollection", "features": feats}


def inspect_clicked_house_or_point(
    lat: float,
    lon: float,
    gis: dict,
    cs_lat: float,
    cs_lon: float,
) -> dict:
    """Identifica en Python la casa exacta (`CA-VIV-XXXXX`), manzana INEC (15 díg) y sector INEC (12 díg) al hacer clic."""
    bdf: pd.DataFrame = gis["buildings_df"]
    d_deg = np.sqrt((bdf["lat"] - lat) ** 2 + (bdf["lon"] - lon) ** 2)
    min_idx = int(np.argmin(d_deg.to_numpy()))
    cand = bdf.iloc[min_idx]
    cand_dist_m = haversine_km(lat, lon, float(cand["lat"]), float(cand["lon"])) * 1000.0
    in_roof = point_in_ring(lon, lat, cand["coords"]) or (cand_dist_m <= 24.0)

    matched_mzn = None
    for mf in gis["manzanas_gj"]["features"]:
        mp = mf["properties"]
        if abs(mp["center_lat"] - lat) <= 0.008 and abs(mp["center_lon"] - lon) <= 0.008:
            if point_in_geom(lon, lat, mf["geometry"]):
                matched_mzn = mp
                break

    matched_sec = None
    for sf in gis["sectores_gj"]["features"]:
        sp = sf["properties"]
        if abs(sp["center_lat"] - lat) <= 0.025 and abs(sp["center_lon"] - lon) <= 0.025:
            if point_in_geom(lon, lat, sf["geometry"]):
                matched_sec = sp
                break

    if in_roof:
        b_id = str(cand["building_id"])
        b_area = float(cand["area_m2"])
        inec_zone = str(cand["inec_zone"])
        mzn_code = str(cand["inec_manzana"])
        sec_code = str(cand["inec_sector"])
        zona_nombre = str(cand["zona_nombre"])
        plat, plon = float(cand["lat"]), float(cand["lon"])
        roof_coords = cand["coords"]
    else:
        b_id = f"Predio libre a <24m (casa más cercana: {cand['building_id']} a {int(round(cand_dist_m))} m)"
        b_area = 0.0
        mzn_code = matched_mzn["manzana_id"] if matched_mzn else "DISPERSO_999"
        sec_code = matched_sec["sector_id"] if matched_sec else "Fuera de polígono"
        zona_nombre = (
            matched_mzn["zona_nombre"]
            if matched_mzn
            else (matched_sec["zona_nombre"] if matched_sec else str(cand["zona_nombre"]))
        )
        if matched_mzn:
            inec_zone = (
                "AMANZANADO_CS_CALDERON"
                if matched_mzn["nearest_cs_code"] == "001756"
                else "AMANZANADO_RED_PARROQUIAL"
            )
        else:
            inec_zone = "RURAL_DISPERSO"
        plat, plon = lat, lon
        roof_coords = None

    _, _, zone_label = HOUSE_ZONE_COLORS_HEX.get(inec_zone, ("", "", "Rural Disperso 999"))

    nearest_street, min_st_m = None, 999999.0
    for st_f in gis["streets_gj"]["features"]:
        sp = st_f["properties"]
        if abs(sp["center_lat"] - plat) <= 0.012 and abs(sp["center_lon"] - plon) <= 0.012:
            dm = haversine_km(plat, plon, sp["center_lat"], sp["center_lon"]) * 1000.0
            if dm < min_st_m:
                min_st_m, nearest_street = dm, sp["name"]

    barrios_df = gis["barrios_df"]
    b_dists = [(haversine_km(plat, plon, float(r["lat"]), float(r["lon"])), r["name"]) for _, r in barrios_df.iterrows()]
    min_bar_km, nearest_barrio = min(b_dists, key=lambda x: x[0]) if b_dists else (0.0, "Calderón")

    dist_cs_km = haversine_km(plat, plon, cs_lat, cs_lon)
    walk_min = max(2, int(round((dist_cs_km * 1.25 / 4.5) * 60)))
    drive_min = max(3, int(round((dist_cs_km * 1.28 / 24.0) * 60)))

    return {
        "matched_house": in_roof,
        "building_id": b_id,
        "roof_coords": roof_coords,
        "area_m2": b_area,
        "lat": plat,
        "lon": plon,
        "zona_nombre": zona_nombre,
        "inec_sector": sec_code,
        "inec_manzana": mzn_code,
        "manzana_houses": matched_mzn["n_edificaciones"] if matched_mzn else None,
        "sector_houses": matched_sec["n_edificaciones"] if matched_sec else None,
        "inec_zone": inec_zone,
        "zone_label": zone_label,
        "reference": (
            f"{nearest_street} (~{int(round(min_st_m))} m) · {nearest_barrio}"
            if nearest_street and min_st_m < 900
            else f"Barrio / Comuna {nearest_barrio} (~{min_bar_km:.2f} km)"
        ),
        "dist_cs_label": f"{int(round(dist_cs_km * 1000))} m" if dist_cs_km < 1.0 else f"{dist_cs_km:.2f} km",
        "time_label": f"{walk_min} min a pie" if dist_cs_km < 1.6 else f"{drive_min} min transporte urbano",
        "strategy": (
            "Captación intramural directa + micro-barrido por manzana CS Calderón (001756)"
            if inec_zone == "AMANZANADO_CS_CALDERON"
            else (
                "Brigada extramural en Comunas / Sector Disperso 999 (Distrito 17D02)"
                if inec_zone == "RURAL_DISPERSO"
                else f"Adscripción territorial en red parroquial ({zona_nombre})"
            )
        ),
    }


def _fly_to_ca(lat: float, lon: float, zoom: int, recenter_mesh: bool = True) -> None:
    """Mueve la cámara de Leaflet dinámicamente sin recargar el iframe cuando la malla ya cubre el punto."""
    seq = int(st.session_state.get("ca_nav_seq", 0)) + 1
    st.session_state["ca_nav_seq"] = seq
    jitter = (seq % 2) * 1e-7
    anc = st.session_state["ca_sector_anchor"]
    rad_km = float(st.session_state.get("ca_mesh_radius_km", 0.85))
    if recenter_mesh and haversine_km(lat, lon, anc[0], anc[1]) > max(0.30, rad_km * 0.75):
        st.session_state["ca_sector_anchor"] = (round(lat, 4), round(lon, 4))
        st.session_state["ca_init_center"] = [round(lat, 6), round(lon, 6)]
        st.session_state["ca_init_zoom"] = zoom
        st.session_state["ca_dyn_center"] = None
        st.session_state["ca_dyn_zoom"] = None
    else:
        st.session_state["ca_dyn_center"] = [round(lat, 6) + jitter, round(lon, 6)]
        st.session_state["ca_dyn_zoom"] = zoom


def _on_calderon_map_click() -> None:
    """Callback ejecutado ANTES de renderizar el fragmento: procesa el clic en 1 solo pase sin st.rerun()."""
    ev = st.session_state.get(MAP_KEY_CA) or {}
    lc = ev.get("last_clicked")
    if not lc or lc.get("lat") is None or lc.get("lng") is None:
        return
    pt = (round(float(lc["lat"]), 6), round(float(lc["lng"]), 6))
    if pt == st.session_state.get("ca_last_raw_click"):
        return
    st.session_state["ca_last_raw_click"] = pt
    st.session_state["ca_pinned_point"] = pt

    anc = st.session_state["ca_sector_anchor"]
    rad_km = float(st.session_state.get("ca_mesh_radius_km", 0.85))
    # Solo desplaza la malla vecinal si el usuario hizo clic fuera del área actualmente cargada
    if haversine_km(pt[0], pt[1], anc[0], anc[1]) > max(0.35, rad_km * 0.85):
        st.session_state["ca_sector_anchor"] = (round(pt[0], 4), round(pt[1], 4))
        st.session_state["ca_init_center"] = [pt[0], pt[1]]
        st.session_state["ca_init_zoom"] = 18
        st.session_state["ca_dyn_center"] = None
        st.session_state["ca_dyn_zoom"] = None


def render_pydeck_houses(
    gis: dict,
    center_lat: float,
    center_lon: float,
    zoom: int,
    extrude_3d: bool,
    sel_zona: str,
    max_webgl_houses: int,
    enable_3d_click: bool,
) -> int:
    """Renderiza en GPU WebGL (MapLibre GL) decenas de miles de casas individuales + 2,687 manzanas INEC."""
    bdf = gis["buildings_df"]
    work_df = bdf if sel_zona == "ALL" else bdf[bdf["zona_id"] == sel_zona]
    if len(work_df) > max_webgl_houses:
        d2 = (work_df["lat"] - center_lat) ** 2 + (work_df["lon"] - center_lon) ** 2
        work_df = work_df.iloc[np.argsort(d2.to_numpy())[:max_webgl_houses]]

    mzn_gj = gis["manzanas_gj"]
    sec_gj = gis["sectores_gj"]
    units_df = gis["units_df"]

    sec_layer = pdk.Layer(
        "GeoJsonLayer",
        sec_gj,
        stroked=True,
        filled=False,
        get_line_color=[11, 37, 69, 130],
        get_line_width=14,
        line_width_min_pixels=1,
        pickable=False,
    )
    mzn_layer = pdk.Layer(
        "GeoJsonLayer",
        mzn_gj,
        stroked=True,
        filled=True,
        get_fill_color=[0, 168, 232, 28],
        get_line_color=[0, 119, 182, 190],
        get_line_width=3,
        line_width_min_pixels=1,
        pickable=enable_3d_click,
    )
    houses_layer = pdk.Layer(
        "PolygonLayer",
        data=work_df[[
            "building_id", "zona_nombre", "inec_sector", "inec_manzana",
            "inec_zone", "area_m2", "dist_cs_km", "coords", "fill_rgb",
        ]],
        get_polygon="coords",
        filled=True,
        stroked=True,
        extruded=extrude_3d,
        get_elevation="area_m2 > 260 ? 11 : 6",
        get_fill_color="fill_rgb",
        get_line_color=[255, 255, 255, 200],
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
        get_radius=55,
        radius_min_pixels=7,
        stroked=True,
        line_width_min_pixels=2,
        pickable=True,
    )

    view_state = pdk.ViewState(
        latitude=center_lat,
        longitude=center_lon,
        zoom=max(12, zoom),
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
                "<b>Zona MSP:</b> {zona_nombre}<br/>"
                "<b>Manzana INEC:</b> {inec_manzana}<br/>"
                "<b>Sector INEC:</b> {inec_sector} ({inec_zone})<br/>"
                "<b>Área techo:</b> {area_m2} m² · <b>Dist. CS 001756:</b> {dist_cs_km} km"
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
            key="ca_pydeck_all_houses_interactive",
        )
        objs = sel_state.selection.get("objects", {}) if hasattr(sel_state, "selection") and sel_state.selection else {}
        for obj_list in objs.values():
            if obj_list and isinstance(obj_list[0], dict):
                item = obj_list[0]
                if "coords" in item and item["coords"]:
                    pt = item["coords"][0]
                    st.session_state["ca_pinned_point"] = (float(pt[1]), float(pt[0]))
                elif "lat" in item and "lon" in item:
                    st.session_state["ca_pinned_point"] = (float(item["lat"]), float(item["lon"]))
    else:
        st.pydeck_chart(deck, height=580, width="stretch", key="ca_pydeck_all_houses_smooth")
    return len(work_df)


@st.fragment
def _render_calderon_map_fragment(gis: dict) -> None:
    parish_gj = gis["parish_gj"]
    sectores_gj = gis["sectores_gj"]
    manzanas_gj = gis["manzanas_gj"]
    streets_gj = gis["streets_gj"]
    buildings_df = gis["buildings_df"]
    units_df = gis["units_df"]
    barrios_df = gis["barrios_df"]

    cs_row = units_df[units_df["unicodigo"] == "001756"].iloc[0]
    cs_lat, cs_lon = round(float(cs_row["lat"]), 6), round(float(cs_row["lon"]), 6)

    if "ca_sector_anchor" not in st.session_state:
        st.session_state["ca_sector_anchor"] = (round(cs_lat, 4), round(cs_lon, 4))
        st.session_state["ca_init_center"] = [cs_lat, cs_lon]
        st.session_state["ca_init_zoom"] = 17
        st.session_state["ca_dyn_center"] = None
        st.session_state["ca_dyn_zoom"] = None
        st.session_state["ca_nav_seq"] = 0
        st.session_state["ca_mesh_radius_km"] = 0.85
        st.session_state["ca_basemap"] = "Satelital Híbrido + Calles (Ver Cada Casa z=21)"
        st.session_state["ca_transparent_parish"] = True
        st.session_state["ca_pinned_point"] = (cs_lat, cs_lon)
        st.session_state["ca_last_raw_click"] = None
        st.session_state["ca_last_sel_place"] = None
        st.session_state["ca_last_zona"] = "ALL"

    total_houses = len(buildings_df)
    n_streets = len(streets_gj["features"])
    n_barrios = len(barrios_df)

    nav1, nav2, nav3, nav4 = st.columns([1.3, 1.8, 0.95, 0.85])
    with nav1:
        zone_opts = {"ALL": "170155 · Toda la Parroquia Rural Calderón (6 Zonas MSP)"}
        zone_centers: dict[str, tuple[float, float]] = {}
        for _, u in units_df[units_df["is_primary_cs"] == True].iterrows():
            zone_opts[str(u["zona_id"])] = f"{u['unicodigo']} · {u['zona_nombre']}"
            zone_centers[str(u["zona_id"])] = (float(u["lat"]), float(u["lon"]))
        sel_zona = st.selectbox("Zona Operativa MSP / Jurisdicción INEC", list(zone_opts.keys()), format_func=lambda k: zone_opts[k])

    with nav2:
        default_search = "(Buscar Manzana INEC 15 díg, Calle/Avenida, Barrio/Comuna o CS MSP...)"
        search_items = [default_search]
        search_coords: dict[str, tuple[float, float, int]] = {}
        for _, u in units_df.iterrows():
            lbl = f"🏥 MSP {u['unicodigo']} · {u['nombre']} ({int(u['doses_2025']):,} dosis 2025)"
            search_items.append(lbl)
            search_coords[lbl] = (float(u["lat"]), float(u["lon"]), 18)
        for _, r in barrios_df.iterrows():
            lbl = f"🏘️ Barrio/Comuna: {r['name']} ({r['dist_cs_km']} km al CS 001756)"
            search_items.append(lbl)
            search_coords[lbl] = (float(r["lat"]), float(r["lon"]), 17)
        for sf in streets_gj["features"]:
            p = sf["properties"]
            lbl = f"🛣️ Calle/Av.: {p['name']} ({p['dist_cs_m']} m al CS 001756)"
            search_items.append(lbl)
            search_coords[lbl] = (p["center_lat"], p["center_lon"], 18)
        for mf in manzanas_gj["features"]:
            mp = mf["properties"]
            lbl = f"🟦 Manzana INEC {mp['manzana_id']} ({mp['n_edificaciones']} casas · {mp['dist_cs_m']} m)"
            search_items.append(lbl)
            search_coords[lbl] = (mp["center_lat"], mp["center_lon"], 19)
        sel_place = st.selectbox(
            f"Buscador INEC ({len(manzanas_gj['features']):,} Manzanas + {n_streets} Calles + {n_barrios} Barrios/Comunas)",
            search_items,
        )

    with nav3:
        st.write("")
        if st.button("🏠 Ver Casas CS 001756 (z=18)", width="stretch"):
            st.session_state["ca_basemap"] = "Satelital Híbrido + Calles (Ver Cada Casa z=21)"
            st.session_state["ca_transparent_parish"] = True
            st.session_state["ca_pinned_point"] = (cs_lat, cs_lon)
            _fly_to_ca(cs_lat, cs_lon, 18, recenter_mesh=True)

    with nav4:
        st.write("")
        if st.button("🌐 Vista Parroquial", width="stretch"):
            st.session_state["ca_basemap"] = "INEC Institucional · Topográfico Sierra (Esri)"
            st.session_state["ca_transparent_parish"] = False
            _fly_to_ca(-0.0835, -78.4235, 13, recenter_mesh=False)

    # Edge-trigger: solo dispara cuando el usuario CAMBIA realmente el elemento seleccionado en el buscador o zona
    if sel_place != st.session_state.get("ca_last_sel_place"):
        st.session_state["ca_last_sel_place"] = sel_place
        if sel_place in search_coords:
            plat, plon, pzoom = search_coords[sel_place]
            st.session_state["ca_basemap"] = "Satelital Híbrido + Calles (Ver Cada Casa z=21)"
            st.session_state["ca_transparent_parish"] = True
            st.session_state["ca_pinned_point"] = (plat, plon)
            _fly_to_ca(plat, plon, pzoom, recenter_mesh=True)

    if sel_zona != st.session_state.get("ca_last_zona"):
        st.session_state["ca_last_zona"] = sel_zona
        if sel_zona != "ALL":
            zlat, zlon = zone_centers[sel_zona]
            st.session_state["ca_pinned_point"] = (zlat, zlon)
            st.session_state["ca_sector_anchor"] = (round(zlat, 4), round(zlon, 4))
            st.session_state["ca_init_center"] = [zlat, zlon]
            st.session_state["ca_init_zoom"] = 16
            st.session_state["ca_dyn_center"] = None
            st.session_state["ca_dyn_zoom"] = None

    col_ctrl, col_map, col_insp = st.columns([1.08, 2.32, 1.25])

    with col_ctrl:
        st.markdown("#### Motor y Capas INEC")
        engine_mode = st.radio(
            "Modo de Visualización Python",
            [
                "🗺️ Satelital + Casas (Folium Estable · Sin Recarga)",
                f"🏙️ WebGL 3D · Malla Masiva ({total_houses:,} Casas)",
            ],
        )

        sector_metric = st.selectbox(
            "Coroplético por Sector Censal INEC",
            list(SECTOR_METRIC_SPECS.keys()),
            format_func=lambda k: SECTOR_METRIC_SPECS[k]["label"],
        )
        basemap_names = list(BASEMAP_SPECS.keys())
        bm_idx = basemap_names.index(st.session_state["ca_basemap"]) if st.session_state["ca_basemap"] in basemap_names else 0
        sel_basemap = st.selectbox("Mapa Base (Zoom z=21)", basemap_names, index=bm_idx)
        st.session_state["ca_basemap"] = sel_basemap

        transparent_fill = st.toggle(
            "Sectores transparentes (ver techos de casas)",
            value=st.session_state["ca_transparent_parish"],
        )
        st.session_state["ca_transparent_parish"] = transparent_fill

        st.markdown("**Capas Censales Oficiales INEC**")
        show_houses = st.checkbox(f"🏠 Edificaciones / Cada Casa ({total_houses:,})", value=True)
        max_houses_focus = st.slider("Casas cargadas en malla activa", 800, 4400, 2000, step=400)
        show_manzanas = st.checkbox(f"🟦 Manzanas Censales INEC ({len(manzanas_gj['features']):,})", value=True)
        show_sectores = st.checkbox(f"📐 Sectores Censales INEC ({len(sectores_gj['features'])})", value=False)
        show_streets = st.checkbox(f"🛣️ Calles cercanas al foco ({n_streets} total)", value=False)
        show_parish = st.checkbox("🗺️ Límite Parroquial DPA 170155", value=True)
        show_units = st.checkbox("🏥 Red 7 Unidades MSP (Distrito 17D02)", value=True)
        show_barrios = st.checkbox(f"🏘️ Barrios y Comunas ({n_barrios})", value=True)
        show_heat = st.checkbox("🔥 Mapa de Calor de Hiper-Densidad", value=False)

    anchor_lat, anchor_lon = st.session_state["ca_sector_anchor"]
    pinned_lat, pinned_lon = st.session_state["ca_pinned_point"]
    inspected_info = inspect_clicked_house_or_point(pinned_lat, pinned_lon, gis, cs_lat, cs_lon)

    with col_map:
        if engine_mode.startswith("🏙️"):
            c_w1, c_w2, c_w3 = st.columns([1.1, 1.0, 0.9])
            with c_w1:
                extrude_3d = st.toggle("Extrusión 3D de techos (MapLibre)", value=True)
            with c_w2:
                enable_3d_click = st.toggle("Clic para fijar cédula en 3D", value=False)
            with c_w3:
                max_wgl = st.slider("Casas en GPU", 8000, total_houses, min(20000, total_houses), step=4000)
            n_rendered = render_pydeck_houses(
                gis,
                anchor_lat,
                anchor_lon,
                int(st.session_state["ca_init_zoom"]),
                extrude_3d,
                sel_zona,
                max_wgl,
                enable_3d_click,
            )
            st.caption(
                f"🏙️ **Motor WebGL MapLibre (`pydeck` fluido sin recargas accidentales):** Rotación, paneo y *tooltips* 100% en GPU sobre "
                f"**{n_rendered:,} casas individuales** y **{len(manzanas_gj['features']):,} manzanas INEC**."
            )
        else:
            bm_cfg = BASEMAP_SPECS[sel_basemap]
            # prefer_canvas=True dibuja miles de casas en un solo <canvas> HTML5 a 60 FPS sin congelar el navegador
            fmap = folium.Map(
                location=st.session_state["ca_init_center"],
                zoom_start=int(st.session_state["ca_init_zoom"]),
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

            if show_parish:
                folium.GeoJson(
                    parish_gj,
                    name="Parroquia Rural Calderón (170155)",
                    style_function=lambda _: {
                        "fillColor": "#00a8e8",
                        "color": "#0b2545",
                        "weight": 3.0,
                        "fillOpacity": 0.02 if transparent_fill else 0.12,
                    },
                    tooltip=folium.GeoJsonTooltip(
                        fields=["dpa_parroquia", "nombre", "pop_2022", "density_2025", "n_manzanas_inec", "n_edificaciones"],
                        aliases=["DPA:", "Parroquia:", "Censo 2022:", "Densidad 2025 (hab/km²):", "Manzanas INEC:", "Casas Cartografiadas:"],
                    ),
                ).add_to(fmap)

            if show_sectores or not transparent_fill:
                folium.GeoJson(
                    sectores_gj,
                    name="Sectores Censales INEC (534)",
                    style_function=lambda f: {
                        "fillColor": (
                            "#ffb703"
                            if f["properties"]["is_disperso"] and transparent_fill
                            else sector_color_for_value(float(f["properties"][sector_metric]), sector_metric)
                        ),
                        "color": "#c85a17" if f["properties"]["is_disperso"] else "#0077b6",
                        "weight": 1.3,
                        "dashArray": "4, 4",
                        "fillOpacity": 0.08 if transparent_fill else 0.48,
                    },
                    tooltip=folium.GeoJsonTooltip(
                        fields=["sector_id", "tipo_sector", "zona_nombre", "n_edificaciones", "dist_cs_km"],
                        aliases=["Sector INEC:", "Clasificación:", "Zona MSP:", "Casas en Sector:", "Dist. CS 001756 (km):"],
                    ),
                ).add_to(fmap)

            shown_mzn_cnt = 0
            if show_manzanas:
                sub_mzn_gj, shown_mzn_cnt = select_viewport_manzanas_geojson(
                    manzanas_gj, anchor_lat, anchor_lon, sel_zona, max_manzanas=850
                )
                folium.GeoJson(
                    sub_mzn_gj,
                    name="Manzanas Censales INEC",
                    style_function=lambda f: {
                        "fillColor": "#00a8e8" if f["properties"]["nearest_cs_code"] == "001756" else "#52b788",
                        "color": "#00b4d8" if f["properties"]["nearest_cs_code"] == "001756" else "#2d6a4f",
                        "weight": 1.4,
                        "fillOpacity": 0.11 if transparent_fill else 0.30,
                    },
                    tooltip=folium.GeoJsonTooltip(
                        fields=["manzana_id", "zone_label", "n_edificaciones", "dist_cs_m"],
                        aliases=["Manzana INEC (15 díg):", "Adscripción:", "Casas en Manzana:", "Dist. CS 001756 (m):"],
                    ),
                ).add_to(fmap)

            shown_houses_cnt = 0
            if show_houses:
                houses_gj, shown_houses_cnt, mesh_rad_km = select_viewport_houses_geojson(
                    buildings_df, anchor_lat, anchor_lon, max_houses_focus, sel_zona
                )
                st.session_state["ca_mesh_radius_km"] = mesh_rad_km
                folium.GeoJson(
                    houses_gj,
                    name="Casas / Edificaciones Individuales",
                    style_function=lambda f: {
                        "fillColor": f["properties"]["fill_hex"],
                        "color": f["properties"]["border_hex"],
                        "weight": 1.2,
                        "fillOpacity": 0.52,
                    },
                    tooltip=folium.GeoJsonTooltip(
                        fields=["building_id", "zone_desc", "inec_manzana", "inec_sector", "area_m2", "dist_cs_label"],
                        aliases=["ID Casa:", "Zona INEC/MSP:", "Manzana INEC:", "Sector INEC:", "Área Techo (m²):", "Dist. CS 001756:"],
                    ),
                ).add_to(fmap)

            if show_streets:
                sub_streets_gj = select_viewport_streets_geojson(streets_gj, anchor_lat, anchor_lon, max_streets=350)
                folium.GeoJson(
                    sub_streets_gj,
                    name="Calles Cercanas",
                    style_function=lambda _: {"color": "#ffffff", "weight": 2.0, "opacity": 0.72},
                    tooltip=folium.GeoJsonTooltip(fields=["name", "dist_cs_m"], aliases=["Calle/Av.:", "Dist. CS 001756 (m):"]),
                ).add_to(fmap)

            if show_barrios:
                for _, r in barrios_df.iterrows():
                    is_direct = str(r["nearest_cs_code"]).zfill(6) == "001756"
                    folium.CircleMarker(
                        location=[float(r["lat"]), float(r["lon"])],
                        radius=4.8,
                        color="#0b2545",
                        weight=1.0,
                        fill=True,
                        fill_color="#00b4d8" if is_direct else "#f4a261",
                        fill_opacity=0.9,
                        tooltip=f"{r['name']} ({r['zona_nombre']}) · {r['dist_cs_km']} km al CS 001756",
                    ).add_to(fmap)

            if show_heat:
                HeatMap(buildings_df[["lat", "lon"]].iloc[::3].to_numpy().tolist(), radius=13, blur=11, max_zoom=15).add_to(fmap)

            if show_units:
                for _, u in units_df.iterrows():
                    uc = str(u["unicodigo"]).zfill(6)
                    is_main = uc == "001756"
                    is_hosp = uc == "020848"
                    folium.CircleMarker(
                        location=[float(u["lat"]), float(u["lon"])],
                        radius=10.5 if is_main else (8.5 if is_hosp else 7.5),
                        color="#ffffff",
                        weight=2.5,
                        fill=True,
                        fill_color="#e63946" if is_main else ("#6a4c93" if is_hosp else "#1d3557"),
                        fill_opacity=1.0,
                        tooltip=f"MSP {uc} · {u['nombre']} ({int(u['doses_2025']):,} dosis 2025)",
                    ).add_to(fmap)

            # Capa dinámica ultraligera (~1 KB): actualiza el pin y el borde de la casa clicada SIN recargar el mapa base ni perder tu zoom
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
                center=st.session_state["ca_dyn_center"],
                zoom=st.session_state["ca_dyn_zoom"],
                on_change=_on_calderon_map_click,
                key=MAP_KEY_CA,
            )
            st.caption(
                f"⚡ **Modo Canvas Estable sin parpadeo:** Malla activa de **{shown_houses_cnt:,} casas** y **{shown_mzn_cnt:,} manzanas INEC** "
                "(puedes hacer zoom libremente con la rueda y hacer clic de casa en casa sin que el mapa se reinicie; si haces clic en un barrio lejano, "
                "la malla vecinal se desplaza automáticamente hacia allá)."
            )

    with col_insp:
        st.markdown("#### 🏠 Cédula de Vivienda / Casa INEC")
        if inspected_info["inec_zone"] == "AMANZANADO_CS_CALDERON":
            st.info(f"**🏙️ {inspected_info['zone_label']}**\n\n**ID:** `{inspected_info['building_id']}`")
        elif inspected_info["inec_zone"] == "AMANZANADO_RED_PARROQUIAL":
            st.success(f"**🏘️ {inspected_info['zone_label']}**\n\n**ID:** `{inspected_info['building_id']}`")
        else:
            st.warning(f"**🌿 {inspected_info['zone_label']}**\n\n**ID:** `{inspected_info['building_id']}`")

        k1, k2 = st.columns(2)
        k1.metric("Dist. CS 001756", inspected_info["dist_cs_label"])
        k2.metric("Área Techo", f"{inspected_info['area_m2']:.1f} m²" if inspected_info["area_m2"] > 0 else "Predio")

        mzn_extra = f" ({inspected_info['manzana_houses']} casas)" if inspected_info["manzana_houses"] is not None else ""
        sec_extra = f" ({inspected_info['sector_houses']} casas)" if inspected_info["sector_houses"] is not None else ""
        st.markdown(
            f"- **Parroquia DPA:** `170155` · Calderón (DMQ Quito)\n"
            f"- **Zona MSP:** {inspected_info['zona_nombre']}\n"
            f"- **Manzana INEC:** `{inspected_info['inec_manzana']}`{mzn_extra}\n"
            f"- **Sector Censal INEC:** `{inspected_info['inec_sector']}`{sec_extra}\n"
            f"- **Referencia Vial:** {inspected_info['reference']}\n"
            f"- **Traslado al CS 001756:** {inspected_info['time_label']}\n"
            f"- **GPS:** `{inspected_info['lat']:.6f}, {inspected_info['lon']:.6f}`\n"
            f"- **Acción MSP:** {inspected_info['strategy']}"
        )
        b1, b2 = st.columns(2)
        with b1:
            if st.button("🛰️ Zoom Casa (z=20)", width="stretch"):
                st.session_state["ca_basemap"] = "Satelital Híbrido + Calles (Ver Cada Casa z=21)"
                st.session_state["ca_transparent_parish"] = True
                _fly_to_ca(inspected_info["lat"], inspected_info["lon"], 20, recenter_mesh=False)
        with b2:
            st.link_button(
                "Google Maps ↗",
                f"https://www.google.com/maps?q={inspected_info['lat']:.6f},{inspected_info['lon']:.6f}",
                width="stretch",
            )
        if st.button("🔄 Centrar malla de casas en este punto", width="stretch"):
            st.session_state["ca_sector_anchor"] = (round(inspected_info["lat"], 4), round(inspected_info["lon"], 4))
            st.session_state["ca_init_center"] = [inspected_info["lat"], inspected_info["lon"]]
            st.session_state["ca_init_zoom"] = 18
            st.session_state["ca_dyn_center"] = None
            st.session_state["ca_dyn_zoom"] = None


def render_geovisualizador_calderon_tab(proc_dir: Path, latest_kpis: pd.Series) -> None:
    """Renderiza el Geovisualizador Censal INEC (DPA 170155 Calderón, Quito) a nivel de casa 100% en Python."""
    gis = load_gis_layers(proc_dir)
    sectores_gj = gis["sectores_gj"]
    manzanas_gj = gis["manzanas_gj"]
    buildings_df = gis["buildings_df"]
    zones_df = gis["zones_df"]
    barrios_df = gis["barrios_df"]

    total_houses = len(buildings_df)
    zone_vc = buildings_df["inec_zone"].value_counts()
    n_cs_main_h = int(zone_vc.get("AMANZANADO_CS_CALDERON", 0))
    n_red_h = int(zone_vc.get("AMANZANADO_RED_PARROQUIAL", 0))
    n_disp_h = int(zone_vc.get("RURAL_DISPERSO", 0))

    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Casas / Edificaciones Reales", f"{total_houses:,}", "Polígonos satelitales 2026 en DPA 170155")
    s2.metric("Amanzanado CS Calderón 001756", f"{n_cs_main_h:,}", f"+ {n_red_h:,} en red Carapungo/Morán/San Juan")
    s3.metric("Casas Comunas / Disperso (999)", f"{n_disp_h:,}", f"{100 * n_disp_h / max(1, total_houses):.1f}% rural disperso Sierra")
    s4.metric("Cartografía Oficial INEC WFS", f"{len(manzanas_gj['features']):,} Manzanas", f"{len(sectores_gj['features'])} Sectores Censales")

    _render_calderon_map_fragment(gis)

    cg1, cg2 = st.columns([1.25, 0.95])
    with cg1:
        st.subheader("Cartografía Censal Oficial INEC, Viviendas y Dosis MSP por Zona Operativa (Calderón 170155)")
        st.dataframe(
            zones_df[[
                "unicodigo_cabecera", "zona_nombre", "n_sectores_inec", "n_manzanas_inec",
                "n_edificaciones", "n_edificaciones_dispersas_999", "pop_2025_est",
                "msp_doses_2025", "penta_hexa_3_2025", "srp_2_2025", "outreach_tier",
            ]],
            width="stretch",
        )
    with cg2:
        st.subheader("Barrios, Ciudadelas y Comunas Ancestrales de Calderón — Distancia al CS 001756")
        st.dataframe(
            barrios_df[["name", "zona_nombre", "dist_cs_km", "est_road_km", "est_travel_min", "strategy"]],
            width="stretch",
        )
