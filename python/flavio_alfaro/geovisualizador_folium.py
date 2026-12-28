"""
Componente Geovisualizador Territorial INEC (DPA 1305 — Cantón Flavio Alfaro)
implementado 100% en Python usando `folium`, `streamlit-folium` y widgets nativos de Streamlit.
Sin plantillas HTML/CSS/JavaScript manuales.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import folium
from folium.plugins import HeatMap
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium


METRIC_SPECS = {
    "density_2025": {
        "label": "Densidad Poblacional (hab/km² · 2025)",
        "bins": [15.0, 25.0, 35.0],
        "colors": ["#d8f3dc", "#74c69d", "#2d6a4f", "#081c15"],
    },
    "rural_pct": {
        "label": "Población Rural Dispersa (%)",
        "bins": [60.0, 80.0, 95.0],
        "colors": ["#fff3b0", "#f4a261", "#e76f51", "#9e2a2b"],
    },
    "pop_2025": {
        "label": "Población Total Proyectada (2025)",
        "bins": [3000.0, 5000.0, 15000.0],
        "colors": ["#deebf7", "#9ecae1", "#3182bd", "#08519c"],
    },
    "infant_cohort_2025": {
        "label": "Cohorte Objetivo < 1 Año (Nacidos est.)",
        "bins": [50.0, 70.0, 200.0],
        "colors": ["#f2f0f7", "#cbc9e2", "#9e9ac8", "#54278f"],
    },
    "outreach_priority_score": {
        "label": "Prioridad Brigada Extramural (0–100)",
        "bins": [40.0, 60.0, 75.0],
        "colors": ["#ccece6", "#feb24c", "#fd8d3c", "#bd0026"],
    },
}

BASEMAP_SPECS = {
    "Satelital Híbrido + Calles (Nivel Domicilio z=21)": {
        "tiles": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        "attr": "Esri World Imagery",
        "hybrid_labels": True,
    },
    "INEC Institucional · Topográfico (Esri)": {
        "tiles": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
        "attr": "INEC DPA / Esri World Topo",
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
def load_gis_layers(proc_dir: Path) -> tuple[dict, dict, dict, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    parishes_gj = json.loads((proc_dir / "flavio_alfaro_parishes.geojson").read_text(encoding="utf-8"))
    urban_rural_gj = json.loads((proc_dir / "flavio_alfaro_urban_rural.geojson").read_text(encoding="utf-8"))
    streets_gj = json.loads((proc_dir / "flavio_alfaro_streets.geojson").read_text(encoding="utf-8"))
    units_df = pd.read_csv(proc_dir / "flavio_alfaro_health_units.csv", dtype={"unicodigo": str})
    parishes_df = pd.read_csv(proc_dir / "flavio_alfaro_parish_indicators.csv", dtype={"dpa_parroquia": str})
    recintos_df = pd.read_csv(proc_dir / "flavio_alfaro_recintos_distance.csv", dtype={"dpa_parroquia": str})
    return parishes_gj, urban_rural_gj, streets_gj, units_df, parishes_df, recintos_df


def classify_clicked_domicilio(
    lat: float,
    lon: float,
    parishes_gj: dict,
    urban_rural_gj: dict,
    streets_gj: dict,
    recintos_df: pd.DataFrame,
    cs_lat: float,
    cs_lon: float,
) -> dict:
    """Evalúa en Python puro cualquier clic sobre el mapa: Parroquia DPA, Urbano/Rural, calle y ruta al CS."""
    matched_parish = None
    for feat in parishes_gj["features"]:
        if point_in_geom(lon, lat, feat["geometry"]):
            matched_parish = feat["properties"]
            break

    in_urban_poly = any(
        f["properties"]["zone_type"] == "URBANA" and point_in_geom(lon, lat, f["geometry"])
        for f in urban_rural_gj["features"]
    )

    nearest_street, min_st_m = None, 999999.0
    for sf in streets_gj["features"]:
        p = sf["properties"]
        dm = haversine_km(lat, lon, p["center_lat"], p["center_lon"]) * 1000.0
        if dm < min_st_m:
            min_st_m, nearest_street = dm, p["name"]

    is_urban = in_urban_poly or (min_st_m <= 280.0)

    rec_dists = [
        (haversine_km(lat, lon, float(r["lat"]), float(r["lon"])), r["name"])
        for _, r in recintos_df.iterrows()
    ]
    min_rec_km, nearest_rec = min(rec_dists, key=lambda x: x[0]) if rec_dists else (0.0, "N/D")

    dist_cs_km = haversine_km(lat, lon, cs_lat, cs_lon)
    walk_min = max(2, int(round((dist_cs_km * 1.25 / 4.5) * 60)))
    drive_min = max(2, int(round((dist_cs_km * 1.35 / 32.0) * 60)))

    return {
        "lat": lat,
        "lon": lon,
        "parish_dpa": matched_parish["dpa_parroquia"] if matched_parish else "Fuera del cantón",
        "parish_name": matched_parish["nombre"] if matched_parish else "Fuera del límite cantonal",
        "zone_type": "ZONA URBANA (Cabecera Cantonal)" if is_urban else "ZONA RURAL DISPERSA",
        "is_urban": is_urban,
        "reference": (
            f"Calle {nearest_street} (~{int(round(min_st_m))} m)"
            if is_urban and nearest_street
            else f"Recinto {nearest_rec} (~{min_rec_km:.2f} km)"
        ),
        "dist_cs_label": f"{int(round(dist_cs_km * 1000))} m" if dist_cs_km < 1.0 else f"{dist_cs_km:.2f} km",
        "time_label": f"{walk_min} min a pie" if dist_cs_km < 2.0 else f"{drive_min} min vehículo",
        "strategy": (
            "Captación intramural directa / barrido barrial"
            if is_urban
            else ("Canalización rural / visita domiciliaria" if dist_cs_km <= 15.0 else "Brigada móvil extramural prioritaria")
        ),
    }


def render_geovisualizador_tab(proc_dir: Path, latest_kpis: pd.Series) -> None:
    """Renderiza el Geovisualizador Territorial estilo INEC 100% en Python con Folium + Streamlit."""
    parishes_gj, urban_rural_gj, streets_gj, units_df, parishes_df, recintos_df = load_gis_layers(proc_dir)
    cs_row = units_df[units_df["unicodigo"] == "001247"].iloc[0]
    cs_lat, cs_lon = float(cs_row["lat"]), float(cs_row["lon"])

    if "fa_map_center" not in st.session_state:
        st.session_state["fa_map_center"] = [-0.335, -79.845]
        st.session_state["fa_map_zoom"] = 10
        st.session_state["fa_basemap"] = "INEC Institucional · Topográfico (Esri)"
        st.session_state["fa_transparent_parish"] = False
        st.session_state["fa_pinned_point"] = None

    # --- BARRA SUPERIOR DE NAVEGACIÓN ESTILO GEOVISUALIZADOR INEC (100% PYTHON) ---
    nav1, nav2, nav3, nav4 = st.columns([1.3, 1.7, 0.95, 0.85])
    with nav1:
        parish_opts = {
            "ALL": "1305 · Todo el Cantón Flavio Alfaro",
            "130550": "130550 · Parroquia Flavio Alfaro (Matriz)",
            "130551": "130551 · Parroquia San Francisco de Novillo",
            "130552": "130552 · Parroquia Zapallo",
        }
        sel_dpa = st.selectbox("Unidad Territorial DPA INEC", list(parish_opts.keys()), format_func=lambda k: parish_opts[k])

    with nav2:
        search_items = ["(Seleccionar calle urbana o recinto rural para acercar...)"]
        search_coords: dict[str, tuple[float, float, int]] = {}
        for sf in streets_gj["features"]:
            p = sf["properties"]
            lbl = f"🏙️ Calle Urbana: {p['name']} ({p['dist_cs_m']} m al CS)"
            search_items.append(lbl)
            search_coords[lbl] = (p["center_lat"], p["center_lon"], 18)
        for _, r in recintos_df.iterrows():
            lbl = f"🌿 Recinto Rural: {r['name']} ({r['parish_name']} · {r['dist_cs_km']} km)"
            search_items.append(lbl)
            search_coords[lbl] = (float(r["lat"]), float(r["lon"]), 16)
        sel_place = st.selectbox("Buscador Domiciliario (29 Calles Urbanas + 114 Recintos)", search_items)

    with nav3:
        st.write("")
        if st.button("🏠 Zona Urbana (Domicilios)", width="stretch"):
            st.session_state["fa_map_center"] = [cs_lat, cs_lon]
            st.session_state["fa_map_zoom"] = 17
            st.session_state["fa_basemap"] = "Satelital Híbrido + Calles (Nivel Domicilio z=21)"
            st.session_state["fa_transparent_parish"] = True

    with nav4:
        st.write("")
        if st.button("🌐 Vista Cantonal", width="stretch"):
            st.session_state["fa_map_center"] = [-0.335, -79.845]
            st.session_state["fa_map_zoom"] = 10
            st.session_state["fa_basemap"] = "INEC Institucional · Topográfico (Esri)"
            st.session_state["fa_transparent_parish"] = False
            st.session_state["fa_pinned_point"] = None

    if sel_place in search_coords:
        plat, plon, pzoom = search_coords[sel_place]
        st.session_state["fa_map_center"] = [plat, plon]
        st.session_state["fa_map_zoom"] = pzoom
        st.session_state["fa_basemap"] = "Satelital Híbrido + Calles (Nivel Domicilio z=21)"
        st.session_state["fa_transparent_parish"] = True
        st.session_state["fa_pinned_point"] = (plat, plon)

    # --- PANEL IZQUIERDO DE CAPAS + MAPA CENTRAL FOLIUM + PANEL DERECHO CÉDULA INEC ---
    col_ctrl, col_map, col_insp = st.columns([1.05, 2.35, 1.25])

    with col_ctrl:
        st.markdown("#### Capas Cartográficas")
        metric_key = st.selectbox(
            "Indicador Coroplético",
            list(METRIC_SPECS.keys()),
            format_func=lambda k: METRIC_SPECS[k]["label"],
        )
        basemap_names = list(BASEMAP_SPECS.keys())
        bm_idx = basemap_names.index(st.session_state["fa_basemap"]) if st.session_state["fa_basemap"] in basemap_names else 1
        sel_basemap = st.selectbox("Mapa Base (Zoom hasta z=21)", basemap_names, index=bm_idx)
        st.session_state["fa_basemap"] = sel_basemap

        transparent_fill = st.toggle(
            "Fondo transparente (ver techos/viviendas)",
            value=st.session_state["fa_transparent_parish"],
        )
        st.session_state["fa_transparent_parish"] = transparent_fill

        st.markdown("**Diferenciación Urbano / Rural**")
        show_urban = st.checkbox("Zona Urbana Consolidada (31.5%)", value=True)
        show_rural_clusters = st.checkbox("Núcleos Rurales Dispersos (68.5%)", value=True)
        show_streets = st.checkbox("Red Vial Urbana (29 calles)", value=True)
        show_parishes = st.checkbox("Límites Parroquiales DPA (3)", value=True)
        show_units = st.checkbox("Unidades MSP (001247 / 001413)", value=True)
        show_rings = st.checkbox("Anillos CS (5, 12 y 20.68 km)", value=True)
        show_recintos = st.checkbox("Recintos Rurales OSM (114)", value=True)
        show_heat = st.checkbox("Mapa de Calor Rural", value=False)

    # Ajustar centro si el usuario filtró una parroquia específica y no hay búsqueda puntual
    map_center = list(st.session_state["fa_map_center"])
    map_zoom = int(st.session_state["fa_map_zoom"])
    if sel_dpa != "ALL" and sel_place not in search_coords and map_zoom <= 11:
        p_centers = {"130550": [-0.36, -79.82], "130551": [-0.215, -79.848], "130552": [-0.447, -79.994]}
        map_center = p_centers[sel_dpa]
        map_zoom = 11

    bm_cfg = BASEMAP_SPECS[sel_basemap]
    fmap = folium.Map(
        location=map_center,
        zoom_start=map_zoom,
        tiles=None,
        max_zoom=21,
        control_scale=True,
    )
    if bm_cfg["tiles"] == "OpenStreetMap":
        folium.TileLayer("OpenStreetMap", max_native_zoom=19, max_zoom=21).add_to(fmap)
    else:
        folium.TileLayer(
            tiles=bm_cfg["tiles"],
            attr=bm_cfg["attr"],
            name=sel_basemap,
            max_native_zoom=19,
            max_zoom=21,
        ).add_to(fmap)
        if bm_cfg["hybrid_labels"]:
            folium.TileLayer(
                tiles="https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}",
                attr="Esri Streets",
                overlay=True,
                max_native_zoom=19,
                max_zoom=21,
            ).add_to(fmap)
            folium.TileLayer(
                tiles="https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}",
                attr="Esri Places",
                overlay=True,
                max_native_zoom=19,
                max_zoom=21,
            ).add_to(fmap)

    # 1. Polígonos Parroquiales DPA
    if show_parishes:
        fill_op = 0.04 if transparent_fill else 0.45

        def parish_style(feature: dict) -> dict:
            props = feature["properties"]
            is_sel = sel_dpa == props["dpa_parroquia"]
            return {
                "fillColor": color_for_value(float(props[metric_key]), metric_key),
                "color": "#00a8e8" if is_sel else "#0b2545",
                "weight": 3.5 if is_sel else 2.0,
                "fillOpacity": 0.05 if transparent_fill else (0.62 if is_sel else fill_op),
            }

        folium.GeoJson(
            parishes_gj,
            name="Parroquias DPA",
            style_function=parish_style,
            tooltip=folium.GeoJsonTooltip(
                fields=["dpa_parroquia", "nombre", "pop_2025", "density_2025", "rural_pct", "infant_cohort_2025"],
                aliases=["DPA:", "Parroquia:", "Pob. 2025:", "Densidad (hab/km²):", "Ruralidad (%):", "Cohorte <1 año:"],
                localize=True,
            ),
        ).add_to(fmap)

    # 2. Mancha Urbana Consolidada vs. Núcleos Poblados Rurales
    if show_urban or show_rural_clusters:
        filtered_ur = {
            "type": "FeatureCollection",
            "features": [
                f for f in urban_rural_gj["features"]
                if (f["properties"]["zone_type"] == "URBANA" and show_urban)
                or (f["properties"]["zone_type"] == "RURAL" and show_rural_clusters)
            ],
        }
        if filtered_ur["features"]:
            folium.GeoJson(
                filtered_ur,
                name="Urbano vs Rural",
                style_function=lambda f: {
                    "fillColor": "#00a8e8" if f["properties"]["zone_type"] == "URBANA" else "#f4a261",
                    "color": "#0077b6" if f["properties"]["zone_type"] == "URBANA" else "#c85a17",
                    "weight": 2.4 if f["properties"]["zone_type"] == "URBANA" else 1.6,
                    "fillOpacity": 0.18 if transparent_fill else 0.42,
                },
                tooltip=folium.GeoJsonTooltip(
                    fields=["zone_label", "parish_name", "dist_cs_km"],
                    aliases=["Clasificación:", "Parroquia:", "Distancia al CS (km):"],
                ),
            ).add_to(fmap)

    # 3. Red Vial Urbana con Nombre
    if show_streets:
        folium.GeoJson(
            streets_gj,
            name="Calles Urbanas",
            style_function=lambda _: {"color": "#00b4d8", "weight": 2.6, "opacity": 0.8},
            tooltip=folium.GeoJsonTooltip(
                fields=["name", "dist_cs_m"],
                aliases=["Calle Urbana:", "Distancia al CS 001247 (m):"],
            ),
        ).add_to(fmap)

    # 4. Anillos de Captación CS 001247
    if show_rings:
        for rad_m, col, lbl in [
            (5000, "#2a9d8f", "Anillo 5 km (Captación Urbana/Periurbana)"),
            (12000, "#f4a261", "Anillo 12 km (Rural Intermedio)"),
            (20680, "#e63946", "Radio Equivalente Cantonal Req = 20.68 km"),
        ]:
            folium.Circle(
                location=[cs_lat, cs_lon],
                radius=rad_m,
                color=col,
                weight=1.8,
                dash_array="6, 6",
                fill=False,
                tooltip=lbl,
            ).add_to(fmap)

    # 5. Recintos Rurales OSM (114)
    if show_recintos:
        for _, r in recintos_df.iterrows():
            dk = float(r["dist_cs_km"])
            col = "#2a9d8f" if dk < 10.0 else ("#f4a261" if dk <= 20.0 else "#e63946")
            folium.CircleMarker(
                location=[float(r["lat"]), float(r["lon"])],
                radius=5.5 if r["place_type"] in ("town", "village") else 4.0,
                color="#0b2545",
                weight=1.0,
                fill=True,
                fill_color=col,
                fill_opacity=0.9,
                tooltip=f"{r['name']} ({r['parish_name']}) · {dk} km al CS (~{r['est_travel_min']} min)",
            ).add_to(fmap)

    # 6. Mapa de Calor Rural
    if show_heat:
        heat_pts = [
            [float(r["lat"]), float(r["lon"]), min(1.0, 0.35 + float(r["dist_cs_km"]) / 30.0)]
            for _, r in recintos_df.iterrows()
        ]
        HeatMap(heat_pts, radius=24, blur=16, max_zoom=13).add_to(fmap)

    # 7. Unidades Operativas MSP (001247 y 001413)
    if show_units:
        for _, u in units_df.iterrows():
            is_cs = u["unicodigo"] == "001247"
            folium.CircleMarker(
                location=[float(u["lat"]), float(u["lon"])],
                radius=10.0 if is_cs else 8.0,
                color="#ffffff",
                weight=2.5,
                fill=True,
                fill_color="#e63946" if is_cs else "#1d3557",
                fill_opacity=1.0,
                tooltip=f"MSP {u['unicodigo']} · {u['nombre']} ({u['nivel']})",
            ).add_to(fmap)

    # 8. Pin de domicilio verificado si el usuario hizo clic
    if st.session_state["fa_pinned_point"] is not None:
        plat, plon = st.session_state["fa_pinned_point"]
        folium.CircleMarker(
            location=[plat, plon],
            radius=9.0,
            color="#ffffff",
            weight=2.5,
            fill=True,
            fill_color="#00a8e8",
            fill_opacity=1.0,
            tooltip="📍 Domicilio / Punto Verificado",
        ).add_to(fmap)

    with col_map:
        map_event = st_folium(
            fmap,
            height=580,
            width=None,
            returned_objects=["last_clicked"],
            key="flavio_alfaro_pure_python_folium",
        )
        st.caption(
            "💡 **Verificación domiciliaria 100% Python:** Haz clic sobre cualquier vivienda, calle o predio rural en el mapa "
            "para clasificar automáticamente si pertenece a **Zona Urbana o Rural**, su parroquia DPA y la distancia exacta al CS 001247."
        )

    if map_event and map_event.get("last_clicked"):
        clat = float(map_event["last_clicked"]["lat"])
        clon = float(map_event["last_clicked"]["lng"])
        if st.session_state["fa_pinned_point"] != (clat, clon):
            st.session_state["fa_pinned_point"] = (clat, clon)

    # --- PANEL DERECHO: CÉDULA CENSAL INEC Y VERIFICACIÓN DOMICILIARIA (100% PYTHON) ---
    with col_insp:
        if st.session_state["fa_pinned_point"] is not None:
            plat, plon = st.session_state["fa_pinned_point"]
            dom = classify_clicked_domicilio(
                plat, plon, parishes_gj, urban_rural_gj, streets_gj, recintos_df, cs_lat, cs_lon
            )
            st.markdown("#### 📍 Domicilio Verificado")
            if dom["is_urban"]:
                st.info(f"**🏙️ {dom['zone_type']}**\n\nParroquia: **{dom['parish_name']}** (`{dom['parish_dpa']}`)")
            else:
                st.warning(f"**🌿 {dom['zone_type']}**\n\nParroquia: **{dom['parish_name']}** (`{dom['parish_dpa']}`)")

            d1, d2 = st.columns(2)
            d1.metric("Distancia al CS", dom["dist_cs_label"])
            d2.metric("Traslado est.", dom["time_label"])
            st.markdown(f"- **Referencia:** {dom['reference']}")
            st.markdown(f"- **GPS (WGS84):** `{dom['lat']:.6f}, {dom['lon']:.6f}`")
            st.markdown(f"- **Estrategia OPS:** {dom['strategy']}")

            b1, b2 = st.columns(2)
            with b1:
                if st.button("🛰️ Techo (z=19)", width="stretch"):
                    st.session_state["fa_map_center"] = [dom["lat"], dom["lon"]]
                    st.session_state["fa_map_zoom"] = 19
                    st.session_state["fa_basemap"] = "Satelital Híbrido + Calles (Nivel Domicilio z=21)"
                    st.session_state["fa_transparent_parish"] = True
                    st.rerun()
            with b2:
                st.link_button(
                    "Google Maps ↗",
                    f"https://www.google.com/maps?q={dom['lat']:.6f},{dom['lon']:.6f}",
                    width="stretch",
                )
        elif sel_dpa != "ALL":
            prow = parishes_df[parishes_df["dpa_parroquia"] == sel_dpa].iloc[0]
            st.markdown(f"#### Cédula DPA `{sel_dpa}` · {prow['nombre']}")
            st.caption(str(prow["tipo_parroquia"]))
            p1, p2 = st.columns(2)
            p1.metric("Pob. Urbana 2025", f"{int(prow['urban_pop_2025']):,}")
            p2.metric("Pob. Rural 2025", f"{int(prow['rural_pop_2025']):,}", f"{prow['rural_pct']}% rural")
            p3, p4 = st.columns(2)
            p3.metric("Densidad 2025", f"{prow['density_2025']} hab/km²")
            p4.metric("Cohorte <1 año", f"~{int(prow['infant_cohort_2025'])} niños")
            st.markdown(
                f"- **Superficie:** `{prow['area_km2']} km²`\n"
                f"- **Meta Hexa 3 (≥90%):** `{int(prow['target_hexa3_doses'])}` dosis/año\n"
                f"- **Meta SRP 2 (≥95%):** `{int(prow['target_srp2_doses'])}` dosis/año\n"
                f"- **Prioridad Extramural:** `{prow['outreach_priority_score']}/100` (*{prow['outreach_tier']}*)"
            )
        else:
            st.markdown("#### Cédula Cantonal INEC `DPA 1305`")
            st.caption("Cantón Flavio Alfaro · Manabí · Distrito 13D07")
            m1, m2 = st.columns(2)
            m1.metric("Urbano (31.5%)", f"{int(latest_kpis['urban_pop_est']):,} hab")
            m2.metric("Rural (68.5%)", f"{int(latest_kpis['rural_pop_est']):,} hab")
            st.progress(
                min(1.0, float(latest_kpis["cs_share_of_canton_doses_pct"]) / 100.0),
                text=f"Concentración CS 001247: {latest_kpis['cs_share_of_canton_doses_pct']:.1f}% de dosis",
            )
            st.progress(
                min(1.0, float(latest_kpis["est_cov_penta_hexa_3_pct"]) / 100.0),
                text=f"Cobertura Local Hexa 3: {latest_kpis['est_cov_penta_hexa_3_pct']:.1f}% (vs 77% ECU)",
            )
            st.dataframe(
                parishes_df[["dpa_parroquia", "nombre", "urban_pop_2025", "rural_pop_2025", "density_2025"]],
                hide_index=True,
                width="stretch",
            )

    cg1, cg2 = st.columns([1.15, 1.0])
    with cg1:
        st.subheader("Indicadores Censales Urbano/Rural y Prioridad Extramural por Parroquia DPA")
        st.dataframe(
            parishes_df[[
                "dpa_parroquia", "nombre", "area_km2", "pop_2022", "pop_2025",
                "urban_pop_2025", "rural_pop_2025", "density_2025", "rural_pct",
                "infant_cohort_2025", "outreach_priority_score", "outreach_tier",
            ]],
            width="stretch",
        )
    with cg2:
        st.subheader("114 Recintos y Comunidades Rurales según Distancia al CS 001247")
        st.dataframe(
            recintos_df[["name", "parish_name", "dist_cs_km", "est_road_km", "est_travel_min", "strategy"]],
            width="stretch",
        )
