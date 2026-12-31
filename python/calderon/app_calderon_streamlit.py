"""
Dashboard Micro-Territorial Región Sierra — CS Calderón (unicodigo 001756, Distrito 17D02, Quito, Ecuador)
Serie Histórica MSP 2021–2025 · Hiper-Densidad INEC (3,212 hab/km²) vs. Costa Rural · Benchmark WUENIC · Plan 2026–2027.

Ejecución:
  streamlit run python/calderon/app_calderon_streamlit.py --server.port 8503
"""

from __future__ import annotations

from pathlib import Path
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from geovisualizador_calderon_folium import render_geovisualizador_calderon_tab

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PROC = PROJECT_ROOT / "data" / "processed" / "calderon"

st.set_page_config(
    page_title="CS Calderón (Quito) — Vacunación, Hiper-Densidad Sierra y Geovisualizador INEC",
    page_icon="🏔️",
    layout="wide",
)


@st.cache_data
def load_data() -> dict[str, pd.DataFrame]:
    net = pd.read_csv(PROC / "parroquia_calderon_network_2021_2025.csv", dtype={"unicodigo": str})
    net["unicodigo"] = net["unicodigo"].str.zfill(6)
    return {
        "monthly": pd.read_csv(PROC / "cs_calderon_monthly_2021_2024.csv"),
        "annual": pd.read_csv(PROC / "cs_calderon_annual_2021_2025.csv"),
        "network": net,
        "kpis": pd.read_csv(PROC / "calderon_density_kpis.csv"),
        "season": pd.read_csv(PROC / "cs_calderon_monthly_seasonality.csv"),
        "bt25": pd.read_csv(PROC / "cs_calderon_backtest_2025.csv"),
        "fc": pd.read_csv(PROC / "cs_calderon_annual_forecast_2026_2027.csv"),
        "plan26": pd.read_csv(PROC / "cs_calderon_monthly_supply_plan_2026.csv"),
    }


d = load_data()
monthly_df = d["monthly"]
annual_df = d["annual"]
network_df = d["network"]
kpis_df = d["kpis"]
season_df = d["season"]
bt25_df = d["bt25"]
fc_df = d["fc"]
plan26_df = d["plan26"]

st.title("CS Calderón (Distrito 17D02 Quito · Sierra) — Vigilancia Micro-Territorial e Hiper-Densidad (2021–2027)")
st.caption(
    "Centro de Salud Tipo B Calderón (unicodigo 001756 · Parroquia Rural Calderón DPA 170155 · Pichincha) | "
    "INEC Censo 2022: 250,877 hab (la parroquia rural más poblada del Ecuador) · 78.10 km² · 3,212.3 hab/km² · Radio equiv. 4.99 km."
)

st.sidebar.header("Filtros Operativos (Sierra 17D02)")
vaccines = sorted(annual_df["vaccine"].unique())
default_v = "Penta_Hexa_3" if "Penta_Hexa_3" in vaccines else vaccines[0]
sel_vac = st.sidebar.selectbox("Biológico / Dosis", vaccines, index=vaccines.index(default_v))

latest_row = kpis_df[kpis_df["year"] == 2025].iloc[0]
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric(
    "Población Calderón (2025 est.)",
    f"{latest_row['parish_pop_est']:,.0f} hab",
    f"Cohorte <1a: ~{latest_row['parish_infant_cohort_est']:,.0f}",
)
c2.metric(
    "Hiper-Densidad Sierra",
    f"{latest_row['density_hab_km2']:,.1f} hab/km²",
    f"167× Costa Flavio Alfaro ({latest_row.get('flavio_alfaro_density_hab_km2', 20.4):.1f})",
)
c3.metric(
    "Dosis CS Calderón 001756 (2025)",
    f"{latest_row['total_doses_applied']:,.0f}",
    f"{latest_row['cs_share_of_parish_doses_pct']:.1f}% de red MSP parroquial",
)
c4.metric(
    "Densidad Operativa Vacunal",
    f"{latest_row['cs_doses_per_km2']:,.1f} dosis/km²",
    f"Red 170155: {latest_row['parish_doses_per_km2']:,.1f} dosis/km²",
)
c5.metric(
    "Trazadores CS 001756 (2025)",
    f"Hexa3: {int(latest_row['Penta_Hexa_3'])} | SRP2: {int(latest_row['SRP_2'])}",
    f"SRP2 +33.0% vs 2024 ({int(kpis_df[kpis_df['year']==2024]['SRP_2'].iloc[0])})",
)

tab_geo, tab1, tab2, tab3, tab4 = st.tabs([
    "🗺️ 1. Geovisualizador Territorial INEC (DPA 170155)",
    "2. Hiper-Densidad Sierra vs. Rural Disperso Costa",
    "3. CS Calderón (001756), Red 17D02 y Benchmark Ecuador",
    "4. Serie Mensual (1,200 obs), Estacionalidad y Deserción",
    "5. Backtest 2025 (4.67% MAPE) y Plan Cadena de Frío 2026–2027",
])

# --- TAB GEO: GEOVISUALIZADOR INEC A NIVEL DE CASA (100% PYTHON) ---
with tab_geo:
    render_geovisualizador_calderon_tab(PROC, latest_row)

# --- TAB 1: HIPER-DENSIDAD SIERRA VS COSTA RURAL ---
with tab1:
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Dosis Físicas vs. Esquema Comparable en CS Calderón 001756 (2021–2025)")
        fig_dens = go.Figure()
        fig_dens.add_trace(go.Bar(
            x=kpis_df["year"],
            y=kpis_df["total_doses_applied"],
            name="Inyecciones físicas CS 001756 (incl. fIPV y VPH 2d 2021–2024)",
            marker_color="#9ecae1",
        ))
        fig_dens.add_trace(go.Bar(
            x=kpis_df["year"],
            y=kpis_df["comparable_core_doses"],
            name="Esquema regular comparable (sin fIPV suelto ni VPH_2)",
            marker_color="#1f77b4",
        ))
        fig_dens.add_trace(go.Scatter(
            x=kpis_df["year"],
            y=kpis_df["cs_doses_per_km2"],
            name="Dosis CS 001756 / km²",
            yaxis="y2",
            mode="lines+markers",
            line=dict(color="#d62728", width=3),
        ))
        fig_dens.update_layout(
            barmode="group",
            yaxis=dict(title="Dosis anuales CS 001756"),
            yaxis2=dict(title="Dosis / km² (en 78.10 km²)", overlaying="y", side="right"),
            legend=dict(orientation="h", y=-0.24),
            height=430,
            margin=dict(l=0, r=0, t=10, b=0),
        )
        st.plotly_chart(fig_dens, width="stretch")

    with col2:
        st.subheader("Contraste Territorial: Parroquia Rural Sierra (Calderón) vs. Cantón Rural Costa (Flavio Alfaro)")
        if "flavio_alfaro_doses_per_km2" in kpis_df.columns:
            contrast_df = pd.DataFrame({
                "Año": list(kpis_df["year"]) * 2,
                "Territorio Rural": (
                    ["Sierra Periurbana · CS Calderón 001756 (3,424 hab/km²)"] * len(kpis_df)
                    + ["Costa Dispersa · CS Flavio Alfaro 001247 (20.4 hab/km²)"] * len(kpis_df)
                ),
                "Dosis por km²": pd.concat([
                    kpis_df["cs_doses_per_km2"],
                    kpis_df["flavio_alfaro_doses_per_km2"],
                ], ignore_index=True),
            })
            fig_ct = px.bar(
                contrast_df,
                x="Año",
                y="Dosis por km²",
                color="Territorio Rural",
                barmode="group",
                text_auto=".1f",
                color_discrete_sequence=["#0b2545", "#dfbc59"],
            )
            fig_ct.update_layout(height=430, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=-0.24))
            st.plotly_chart(fig_ct, width="stretch")

    st.info(
        "Hallazgo epidemiológico y demográfico (Paradoja Rural de la Sierra): Aunque Calderón es jurídicamente una "
        "**Parroquia Rural** del Distrito Metropolitano de Quito (`DPA 170155`), concentra **250,877 habitantes en solo 78.10 km²** "
        "(**3,212.3 hab/km²** en el Censo 2022; **167 veces** la densidad de Flavio Alfaro en Manabí). En 2025, mientras las inyecciones "
        "físicas bajaron por la absorción nacional de `fIPV` en **Hexavalente** y el cambio de pauta escolar en `VPH`/`dT`, los esquemas "
        "infantiles clave en el **CS Calderón (`001756`) subieron**: `Penta/Hexa 3` pasó de **808 a 825 (+2.1%)** y `SRP 2` saltó de "
        "**682 a 907 (+33.0%)**, cerrando la brecha de segunda dosis de sarampión."
    )
    st.dataframe(
        kpis_df[[
            "year", "parish_pop_est", "parish_infant_cohort_est", "density_hab_km2",
            "total_doses_applied", "comparable_core_doses", "parish_all_msp_doses",
            "cs_share_of_parish_doses_pct", "cs_doses_per_km2", "parish_doses_per_km2",
        ]],
        width="stretch",
    )

# --- TAB 2: RED PARROQUIAL 17D02 Y BENCHMARK ECUADOR ---
with tab2:
    c_b1, c_b2 = st.columns(2)
    with c_b1:
        st.subheader(f"Distribución de {sel_vac} en las 7 Unidades MSP de Calderón (2021–2025)")
        sub_net = network_df[network_df["vaccine"] == sel_vac].sort_values(["year", "doses"], ascending=[True, False])
        fig_net = px.bar(
            sub_net,
            x="year",
            y="doses",
            color="establecimiento",
            barmode="stack",
            labels={"year": "Año", "doses": "Dosis aplicadas", "establecimiento": "Unidad MSP (170155)"},
        )
        fig_net.update_layout(height=430, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=-0.30))
        st.plotly_chart(fig_net, width="stretch")

    with c_b2:
        st.subheader("Cobertura MSP Parroquial (6 CS Calderón) vs. Ecuador Nacional (WUENIC)")
        if "ecuador_wuenic_dtp3_pct" in kpis_df.columns:
            cmp_df = pd.DataFrame({
                "Año": list(kpis_df["year"]) * 4,
                "Serie": (
                    ["Red MSP Calderón (6 CS) · Penta/Hexa 3 (% cohorte)"] * len(kpis_df)
                    + ["Ecuador Nacional · DTP3 (WUENIC)"] * len(kpis_df)
                    + ["Red MSP Calderón (6 CS) · SRP 2 (% cohorte)"] * len(kpis_df)
                    + ["Ecuador Nacional · MCV2 (OMS)"] * len(kpis_df)
                ),
                "Cobertura (%)": pd.concat([
                    kpis_df["parish_msp_cov_penta_hexa_3_pct"],
                    kpis_df["ecuador_wuenic_dtp3_pct"],
                    kpis_df["parish_msp_cov_srp_2_pct"],
                    kpis_df["ecuador_wuenic_mcv2_pct"],
                ], ignore_index=True),
            })
            fig_cmp = px.line(cmp_df, x="Año", y="Cobertura (%)", color="Serie", markers=True)
            fig_cmp.add_hline(y=90, line_dash="dash", line_color="red", annotation_text="Meta IA2030 (90%)")
            fig_cmp.update_layout(height=430, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=-0.28))
            st.plotly_chart(fig_cmp, width="stretch")
            st.caption(
                "Nota metropolitana DMQ: En Quito Norte (Calderón), la red MSP cubre ~68–76% de la cohorte total parroquial "
                "mientras el 15–22% restante se inmuniza en unidades del IESS y red privada metropolitana."
            )

# --- TAB 3: SERIE MENSUAL, ESTACIONALIDAD Y DESERCIÓN ---
with tab3:
    sub_m = monthly_df[monthly_df["vaccine"] == sel_vac].sort_values("date")
    c_m1, c_m2 = st.columns(2)
    with c_m1:
        st.subheader(f"Serie Mensual Verificada en CS Calderón 001756 — {sel_vac} (2021–2024)")
        if sub_m.empty:
            st.info("Este biológico solo se reporta de forma separada en el esquema anual 2025.")
        else:
            fig_m = px.line(sub_m, x="date", y="doses", markers=True, labels={"date": "Mes", "doses": "Dosis"})
            fig_m.update_layout(height=390, margin=dict(l=0, r=0, t=10, b=0))
            st.plotly_chart(fig_m, width="stretch")

    with c_m2:
        st.subheader("Evolución de la Deserción Intra-Esquema en CS Calderón 001756 (2021–2025)")
        drop_melt = kpis_df.melt(
            id_vars=["year"],
            value_vars=["dropout_penta_1_3_pct", "dropout_neumo_1_3_pct", "dropout_rota_1_2_pct", "dropout_srp_1_2_pct"],
            var_name="esquema",
            value_name="desercion_pct",
        )
        drop_melt["esquema"] = drop_melt["esquema"].map({
            "dropout_penta_1_3_pct": "Penta/Hexa 1 → 3",
            "dropout_neumo_1_3_pct": "Neumococo 1 → 3",
            "dropout_rota_1_2_pct": "Rotavirus 1 → 2",
            "dropout_srp_1_2_pct": "SRP 1 → 2",
        })
        fig_dr = px.line(
            drop_melt,
            x="year",
            y="desercion_pct",
            color="esquema",
            markers=True,
            labels={"year": "Año", "desercion_pct": "Deserción (%)", "esquema": "Trazador"},
        )
        fig_dr.add_hline(y=10, line_dash="dash", line_color="red", annotation_text="Umbral máximo aceptable (10%)")
        fig_dr.add_hline(y=0, line_dash="dot", line_color="gray")
        fig_dr.update_layout(height=390, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=-0.24))
        st.plotly_chart(fig_dr, width="stretch")

    if not sub_m.empty:
        piv_hm = sub_m.pivot(index="year", columns="month", values="doses")
        fig_hm = px.imshow(
            piv_hm,
            text_auto=True,
            aspect="auto",
            color_continuous_scale="YlGnBu",
            title=f"Mapa de Calor Mensual (Año × Mes) en CS Calderón 001756 — {sel_vac}",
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
                fill="toself",
                fillcolor="rgba(31, 119, 180, 0.22)",
                line=dict(color="rgba(255,255,255,0)"),
                name="IC 80%",
            ))
            fig_fc.add_trace(go.Scatter(
                x=hist_v["year"],
                y=hist_v["doses"],
                mode="lines+markers",
                name="Observado MSP CS 001756 (2021–2025)",
                line=dict(color="#1f77b4", width=2.5),
            ))
            anchor_x = pd.concat([pd.Series([int(hist_v["year"].iloc[-1])]), fc_m["year"]], ignore_index=True)
            anchor_y = pd.concat([pd.Series([int(hist_v["doses"].iloc[-1])]), fc_m["point_doses"]], ignore_index=True)
            fig_fc.add_trace(go.Scatter(
                x=anchor_x,
                y=anchor_y,
                mode="lines+markers",
                name=f"Pronóstico 2026–2027 ({sel_mod})",
                line=dict(color="#ff7f0e", width=2.5, dash="dot"),
            ))
            fig_fc.update_layout(
                title=f"Demanda Proyectada 2026–2027 en CS Calderón (001756) — {sel_vac}",
                xaxis_title="Año",
                yaxis_title="Dosis anuales",
                height=390,
                margin=dict(l=0, r=0, t=35, b=0),
            )
            st.plotly_chart(fig_fc, width="stretch")

        with c_f2:
            st.subheader(f"Plan Mensual de Cadena de Frío 2026 — CS Calderón ({sel_vac})")
            if not plan_v.empty:
                fig_pl = go.Figure()
                fig_pl.add_trace(go.Bar(
                    x=plan_v["month"],
                    y=plan_v["expected_month_doses"],
                    name="Demanda mensual esperada",
                    marker_color="#1f77b4",
                ))
                fig_pl.add_trace(go.Scatter(
                    x=plan_v["month"],
                    y=plan_v["cold_chain_stock_buffer10"],
                    mode="lines+markers",
                    name="Stock +10% reserva",
                    line=dict(color="#d62728", width=2),
                ))
                fig_pl.update_layout(
                    xaxis_title="Mes 2026 (1–12)",
                    yaxis_title="Dosis",
                    height=355,
                    margin=dict(l=0, r=0, t=10, b=0),
                    legend=dict(orientation="h", y=-0.25),
                )
                st.plotly_chart(fig_pl, width="stretch")

        c_t1, c_t2 = st.columns(2)
        with c_t1:
            st.subheader("Backtest Fuera de Muestra sobre 2025 Real (MAPE Global ETS: 4.67%)")
            st.dataframe(bt_v, width="stretch")
        with c_t2:
            st.subheader("Tabla de Pronóstico y Densidad Operativa (2026–2027)")
            st.dataframe(
                fc_m[[
                    "vaccine", ".model", "year", "point_doses", "lower_80", "upper_80",
                    "proj_doses_per_km2", "proj_doses_per_1000_hab", "bt_2025_ape_pct",
                ]],
                width="stretch",
            )
