"""
Dashboard Micro-Territorial — CS Flavio Alfaro (unicodigo 001247, Manabí, Ecuador)
Serie Histórica MSP 2021–2025 · Densidad Poblacional INEC · Benchmark WUENIC Ecuador · Plan 2026–2027.

Ejecución:
  streamlit run python/flavio_alfaro/app_flavio_alfaro_streamlit.py --server.port 8502
"""

from __future__ import annotations

from pathlib import Path
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PROC = PROJECT_ROOT / "data" / "processed" / "flavio_alfaro"

st.set_page_config(
    page_title="CS Flavio Alfaro — Vacunación y Densidad Poblacional",
    page_icon="🏥",
    layout="wide",
)


@st.cache_data
def load_data() -> dict[str, pd.DataFrame]:
    return {
        "monthly": pd.read_csv(PROC / "cs_flavio_alfaro_monthly_2021_2024.csv"),
        "annual": pd.read_csv(PROC / "cs_flavio_alfaro_annual_2021_2025.csv"),
        "hosp": pd.read_csv(PROC / "hospital_san_andres_comparator_2021_2025.csv"),
        "kpis": pd.read_csv(PROC / "flavio_alfaro_density_kpis.csv"),
        "season": pd.read_csv(PROC / "cs_fa_monthly_seasonality.csv"),
        "bt25": pd.read_csv(PROC / "cs_fa_backtest_2025.csv"),
        "fc": pd.read_csv(PROC / "cs_fa_annual_forecast_2026_2027.csv"),
        "plan26": pd.read_csv(PROC / "cs_fa_monthly_supply_plan_2026.csv"),
        "parishes": pd.read_csv(PROC / "flavio_alfaro_parish_indicators.csv"),
        "recintos": pd.read_csv(PROC / "flavio_alfaro_recintos_distance.csv"),
    }


d = load_data()
monthly_df = d["monthly"]
annual_df = d["annual"]
hosp_df = d["hosp"]
kpis_df = d["kpis"]
season_df = d["season"]
bt25_df = d["bt25"]
fc_df = d["fc"]
plan26_df = d["plan26"]
parishes_df = d["parishes"]
recintos_df = d["recintos"]
geovis_html = (PROC / "geovisualizador_flavio_alfaro.html").read_text(encoding="utf-8")

st.title("CS Flavio Alfaro (Manabí) — Vigilancia Micro-Territorial y Densidad Poblacional (2021–2027)")
st.caption(
    "Centro de Salud Tipo B Flavio Alfaro (unicodigo 001247 · Distrito 13D07 · Zona 4) | "
    "INEC Censo 2022: 26,415 hab · 1,343.43 km² · 19.66 hab/km² · 68.5% población rural dispersa · Radio medio 20.68 km."
)

st.sidebar.header("Filtros Operativos")
vaccines = sorted(annual_df["vaccine"].unique())
default_v = "Penta_Hexa_3" if "Penta_Hexa_3" in vaccines else vaccines[0]
sel_vac = st.sidebar.selectbox("Biológico / Dosis", vaccines, index=vaccines.index(default_v))

latest_row = kpis_df[kpis_df["year"] == 2025].iloc[0]
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Población Cantón (2025 est.)", f"{latest_row['canton_pop_est']:,.0f} hab", f"Cohorte <1a: ~{latest_row['target_infant_cohort_est']:.0f}")
c2.metric("Densidad Territorial", f"{latest_row['density_hab_km2']:.2f} hab/km²", f"{latest_row['rural_share_pct']:.1f}% rural (R={latest_row['equiv_catchment_radius_km']} km)")
c3.metric("Dosis Físicas CS (2025)", f"{latest_row['total_doses_applied']:,.0f}", f"{latest_row['cs_share_of_canton_doses_pct']:.1f}% del cantón")
c4.metric("Esquema Comparable (sin fIPV)", f"{latest_row['comparable_core_doses']:,.0f}", f"{latest_row['comparable_doses_per_1000_hab']:.1f} / 1,000 hab")
c5.metric("Cobertura Local Penta/Hexa 3", f"{latest_row['est_cov_penta_hexa_3_pct']:.1f}%", f"vs Ecuador WUENIC {latest_row.get('ecuador_wuenic_dtp3_pct', float('nan')):.0f}%")

tab_geo, tab1, tab2, tab3, tab4 = st.tabs([
    "🗺️ 1. Geovisualizador Territorial INEC (DPA 1305)",
    "2. Densidad Poblacional y Carga Comparable",
    "3. Cobertura Local vs. Benchmark Ecuador (WUENIC)",
    "4. Serie Mensual (1,200 obs), Estacionalidad y Deserción",
    "5. Backtest 2025 y Plan Cadena de Frío 2026–2027",
])

# --- TAB GEO: GEOVISUALIZADOR ESTILO INEC ---
with tab_geo:
    col_hdr, col_dl = st.columns([3.5, 1.0])
    with col_hdr:
        st.markdown(
            "**Geovisualizador Cartográfico y Censal del Cantón Flavio Alfaro (`DPA 1305`)** — "
            "Polígonos parroquiales oficiales (`130550 Flavio Alfaro`, `130551 San Francisco de Novillo`, `130552 Zapallo`), "
            "5 mapas base, selector coroplético, anillos de captación (`5`, `12` y `20.68 km`), `114` recintos rurales verificados y cédula dinámica al hacer clic."
        )
    with col_dl:
        st.download_button(
            label="⬇️ Descargar WebGIS (.html)",
            data=geovis_html,
            file_name="geovisualizador_flavio_alfaro_1305.html",
            mime="text/html",
            width="stretch",
        )

    components.html(geovis_html, height=690, scrolling=False)

    cg1, cg2 = st.columns([1.15, 1.0])
    with cg1:
        st.subheader("Indicadores Censales y de Prioridad Extramural por Parroquia DPA")
        st.dataframe(
            parishes_df[[
                "dpa_parroquia", "nombre", "area_km2", "pop_2022", "pop_2025",
                "density_2025", "rural_pct", "infant_cohort_2025", "dist_cabecera_cs_km",
                "outreach_priority_score", "outreach_tier"
            ]],
            width="stretch",
        )
    with cg2:
        st.subheader("114 Recintos y Comunidades Rurales según Distancia al CS 001247")
        st.dataframe(
            recintos_df[["name", "parish_name", "dist_cs_km", "est_road_km", "est_travel_min", "strategy"]],
            width="stretch",
        )

# --- TAB 1: DENSIDAD POBLACIONAL Y CARGA COMPARABLE ---
with tab1:
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Dosis Físicas vs. Esquema Comparable (Efecto Transición Hexavalente 2025)")
        fig_dens = go.Figure()
        fig_dens.add_trace(go.Bar(
            x=kpis_df["year"], y=kpis_df["total_doses_applied"],
            name="Inyecciones físicas totales (incl. fIPV 2021–2024)", marker_color="#9ecae1",
        ))
        fig_dens.add_trace(go.Bar(
            x=kpis_df["year"], y=kpis_df["comparable_core_doses"],
            name="Esquema regular comparable (sin fIPV suelto)", marker_color="#1f77b4",
        ))
        fig_dens.add_trace(go.Scatter(
            x=kpis_df["year"], y=kpis_df["comparable_doses_per_1000_hab"],
            name="Dosis comparables / 1,000 hab", yaxis="y2", mode="lines+markers", line=dict(color="#d62728", width=3),
        ))
        fig_dens.update_layout(
            barmode="group",
            yaxis=dict(title="Dosis anuales"),
            yaxis2=dict(title="Dosis comparables / 1,000 hab", overlaying="y", side="right"),
            legend=dict(orientation="h", y=-0.24), height=430, margin=dict(l=0, r=0, t=10, b=0),
        )
        st.plotly_chart(fig_dens, width="stretch")

    with col2:
        st.subheader("Dispersión Rural del Cantón Flavio Alfaro (1,343.43 km²)")
        urb_rur = pd.DataFrame({
            "Territorio": ["Rural Dispersa — Novillo, Zapallo y recintos (68.5%)", "Urbana — Cabecera Flavio Alfaro (31.5%)"],
            "Habitantes": [int(latest_row["rural_pop_est"]), int(latest_row["urban_pop_est"])],
        })
        fig_pie = px.pie(urb_rur, names="Territorio", values="Habitantes", hole=0.45, color_discrete_sequence=["#ff7f0e", "#2ca02c"])
        fig_pie.update_layout(height=430, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=-0.2))
        st.plotly_chart(fig_pie, width="stretch")

    st.info(
        "Hallazgo de auditoría de datos: La reducción aparente de inyecciones físicas en 2025 (6,139 vs. 6,793 en 2024) "
        "se explica por el cambio nacional del MSP de Pentavalente + fIPV separado (721 dosis fIPV en 2024) a Hexavalente combinada. "
        "En esquemas completados reales, Penta/Hexa 3 subió de 319 (2024) a 383 (2025, +20.1%) y SRP 2 de 312 a 343 (+9.9%)."
    )
    st.dataframe(
        kpis_df[[
            "year", "canton_pop_est", "target_infant_cohort_est", "density_hab_km2", "rural_density_hab_km2",
            "total_doses_applied", "comparable_core_doses", "cs_share_of_canton_doses_pct",
            "total_doses_per_1000_hab", "total_doses_per_km2", "completed_infants_per_100_km2",
        ]],
        width="stretch",
    )

# --- TAB 2: COBERTURA LOCAL VS BENCHMARK ECUADOR WUENIC ---
with tab2:
    c_b1, c_b2 = st.columns(2)
    with c_b1:
        st.subheader("Cobertura Local Estimada CS Flavio Alfaro vs. Ecuador Nacional (WUENIC)")
        if "ecuador_wuenic_dtp3_pct" in kpis_df.columns:
            cmp_df = pd.DataFrame({
                "Año": list(kpis_df["year"]) * 4,
                "Serie": (
                    ["CS Flavio Alfaro · Penta/Hexa 3 (est.)"] * len(kpis_df)
                    + ["Ecuador Nacional · DTP3 (WUENIC)"] * len(kpis_df)
                    + ["CS Flavio Alfaro · SRP 2 (est.)"] * len(kpis_df)
                    + ["Ecuador Nacional · MCV2 (OMS)"] * len(kpis_df)
                ),
                "Cobertura (%)": pd.concat([
                    kpis_df["est_cov_penta_hexa_3_pct"],
                    kpis_df["ecuador_wuenic_dtp3_pct"],
                    kpis_df["est_cov_srp_2_pct"],
                    kpis_df["ecuador_wuenic_mcv2_pct"],
                ], ignore_index=True),
            })
            fig_cmp = px.line(cmp_df, x="Año", y="Cobertura (%)", color="Serie", markers=True)
            fig_cmp.add_hline(y=90, line_dash="dash", line_color="red", annotation_text="Meta IA2030 DTP3 (90%)")
            fig_cmp.update_layout(height=420, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=-0.26))
            st.plotly_chart(fig_cmp, width="stretch")

    with c_b2:
        st.subheader(f"Evolución Anual de {sel_vac} (2021–2025) y División Hospital San Andrés")
        sub_a = annual_df[annual_df["vaccine"] == sel_vac].sort_values("year")
        sub_h = hosp_df[hosp_df["vaccine"] == sel_vac].sort_values("year")
        both_u = pd.concat([
            sub_a[["year", "doses"]].assign(Unidad="CS Flavio Alfaro (001247 · Ambulatorio)"),
            sub_h[["year", "doses"]].assign(Unidad="Hospital Básico San Andrés (001413 · Neonatal)"),
        ], ignore_index=True)
        fig_u = px.bar(both_u, x="year", y="doses", color="Unidad", barmode="group", text="doses",
                       labels={"year": "Año", "doses": "Dosis aplicadas"})
        fig_u.update_layout(height=420, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=-0.24))
        st.plotly_chart(fig_u, width="stretch")

# --- TAB 3: SERIE MENSUAL, ESTACIONALIDAD Y DESERCIÓN ---
with tab3:
    sub_m = monthly_df[monthly_df["vaccine"] == sel_vac].sort_values("date")
    c_m1, c_m2 = st.columns(2)
    with c_m1:
        st.subheader(f"Serie Mensual Verificada de {sel_vac} (2021–2024)")
        if sub_m.empty:
            st.info("Este biológico solo se reporta de forma desagregada en el esquema 2025.")
        else:
            fig_m = px.line(sub_m, x="date", y="doses", markers=True, labels={"date": "Mes", "doses": "Dosis"})
            fig_m.update_layout(height=390, margin=dict(l=0, r=0, t=10, b=0))
            st.plotly_chart(fig_m, width="stretch")

    with c_m2:
        st.subheader("Evolución de la Deserción Intra-Esquema (2021–2025)")
        drop_melt = kpis_df.melt(
            id_vars=["year"],
            value_vars=["dropout_penta_1_3_pct", "dropout_neumo_1_3_pct", "dropout_rota_1_2_pct", "dropout_srp_1_2_pct"],
            var_name="esquema", value_name="desercion_pct",
        )
        drop_melt["esquema"] = drop_melt["esquema"].map({
            "dropout_penta_1_3_pct": "Penta/Hexa 1 → 3",
            "dropout_neumo_1_3_pct": "Neumococo 1 → 3",
            "dropout_rota_1_2_pct": "Rotavirus 1 → 2",
            "dropout_srp_1_2_pct": "SRP 1 → 2",
        })
        fig_dr = px.line(drop_melt, x="year", y="desercion_pct", color="esquema", markers=True,
                         labels={"year": "Año", "desercion_pct": "Deserción (%)", "esquema": "Trazador"})
        fig_dr.add_hline(y=10, line_dash="dash", line_color="red", annotation_text="Umbral alerta 10%")
        fig_dr.add_hline(y=0, line_dash="dot", line_color="gray")
        fig_dr.update_layout(height=390, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=-0.24))
        st.plotly_chart(fig_dr, width="stretch")

    if not sub_m.empty:
        piv_hm = sub_m.pivot(index="year", columns="month", values="doses")
        fig_hm = px.imshow(
            piv_hm, text_auto=True, aspect="auto", color_continuous_scale="Blues",
            title=f"Mapa de Calor Mensual (Año × Mes) — {sel_vac}",
            labels=dict(x="Mes (1=Ene .. 12=Dic)", y="Año", color="Dosis"),
        )
        fig_hm.update_layout(height=280, margin=dict(l=0, r=0, t=35, b=0))
        st.plotly_chart(fig_hm, width="stretch")

# --- TAB 4: BACKTEST 2025 Y PLAN CADENA DE FRÍO 2026–2027 ---
with tab4:
    fc_v = fc_df[fc_df["vaccine"] == sel_vac]
    hist_v = annual_df[annual_df["vaccine"] == sel_vac].sort_values("year")
    plan_v = plan26_df[plan26_df["vaccine"] == sel_vac].sort_values("month")
    bt_v = bt25_df[bt25_df["vaccine"] == sel_vac]

    if fc_v.empty:
        st.info("Selecciona uno de los 13 biológicos trazadores regulares para visualizar pronóstico y plan de cadena de frío.")
    else:
        c_f1, c_f2 = st.columns([1.2, 1.0])
        with c_f1:
            sel_mod = st.radio("Modelo anual R fable", sorted(fc_v[".model"].unique()), horizontal=True)
            fc_m = fc_v[fc_v[".model"] == sel_mod].sort_values("year")

            fig_fc = go.Figure()
            fig_fc.add_trace(go.Scatter(
                x=pd.concat([fc_m["year"], fc_m["year"][::-1]]),
                y=pd.concat([fc_m["upper_80"], fc_m["lower_80"][::-1]]),
                fill="toself", fillcolor="rgba(31, 119, 180, 0.22)",
                line=dict(color="rgba(255,255,255,0)"), name="IC 80%",
            ))
            fig_fc.add_trace(go.Scatter(
                x=hist_v["year"], y=hist_v["doses"], mode="lines+markers",
                name="Observado MSP (2021–2025)", line=dict(color="#1f77b4", width=2.5),
            ))
            anchor_x = pd.concat([pd.Series([int(hist_v["year"].iloc[-1])]), fc_m["year"]], ignore_index=True)
            anchor_y = pd.concat([pd.Series([int(hist_v["doses"].iloc[-1])]), fc_m["point_doses"]], ignore_index=True)
            fig_fc.add_trace(go.Scatter(
                x=anchor_x, y=anchor_y, mode="lines+markers",
                name=f"Pronóstico 2026–2027 ({sel_mod})", line=dict(color="#ff7f0e", width=2.5, dash="dot"),
            ))
            fig_fc.update_layout(
                title=f"Demanda Proyectada 2026–2027 — {sel_vac}",
                xaxis_title="Año", yaxis_title="Dosis anuales", height=390, margin=dict(l=0, r=0, t=35, b=0),
            )
            st.plotly_chart(fig_fc, width="stretch")

        with c_f2:
            st.subheader(f"Plan Mensual de Abastecimiento 2026 ({sel_vac})")
            if not plan_v.empty:
                fig_pl = go.Figure()
                fig_pl.add_trace(go.Bar(x=plan_v["month"], y=plan_v["expected_month_doses"], name="Demanda esperada", marker_color="#1f77b4"))
                fig_pl.add_trace(go.Scatter(x=plan_v["month"], y=plan_v["cold_chain_stock_buffer10"], mode="lines+markers", name="Stock +10% reserva", line=dict(color="#d62728", width=2)))
                fig_pl.update_layout(xaxis_title="Mes 2026 (1–12)", yaxis_title="Dosis", height=355, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=-0.25))
                st.plotly_chart(fig_pl, width="stretch")

        c_t1, c_t2 = st.columns(2)
        with c_t1:
            st.subheader("Backtest Fuera de Muestra sobre 2025 Real (48 meses -> Suma 2025)")
            st.dataframe(bt_v, width="stretch")
        with c_t2:
            st.subheader("Tabla de Pronóstico y Presión Demográfica (2026–2027)")
            st.dataframe(fc_m[[
                "vaccine", ".model", "year", "point_doses", "lower_80", "upper_80",
                "proj_local_cov_pct", "proj_doses_per_1000_hab", "bt_2025_ape_pct"
            ]], width="stretch")
