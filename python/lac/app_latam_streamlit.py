"""
Dashboard Ejecutivo y Epidemiológico para América Latina (20 países)
Serie WUENIC (OWID 1980–2025) + OMS GHO (DTP1/MCV2) + UN WPP (Nacimientos) + Banco Mundial (WDI).

Ejecución:
  streamlit run python/lac/app_latam_streamlit.py
"""

from __future__ import annotations

from pathlib import Path
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LAC_DIR = PROJECT_ROOT / "data" / "processed" / "lac"

st.set_page_config(
    page_title="LATAM Immunization Gap & Forecast (WUENIC)",
    page_icon="💉",
    layout="wide",
)


@st.cache_data
def load_data() -> dict[str, pd.DataFrame]:
    base_long = pd.read_parquet(LAC_DIR / "latam_wuenic_long.parquet")
    panel = pd.read_parquet(LAC_DIR / "latam_enriched_panel.parquet")

    # Integrar DTP1 y MCV2 al explorador largo para que el selector cubra los 11 antígenos
    extra_rows = []
    for ag, ag_name, target in [
        ("DTP1", "Diphtheria-Tetanus-Pertussis (1st dose / Zero-Dose inverse)", 90.0),
        ("MCV2", "Measles-Containing Vaccine (2nd dose)", 95.0),
    ]:
        sub = panel[panel["year"] <= 2025][["entity", "code", "subregion_lac", "year", ag]].dropna(subset=[ag]).copy()
        sub = sub.sort_values(["code", "year"])
        sub["antigen"] = ag
        sub["antigen_name"] = ag_name
        sub["coverage"] = sub[ag]
        sub["ia2030_target"] = target
        sub["gap_to_target"] = (target - sub["coverage"]).clip(lower=0.0)
        sub["meets_ia2030"] = sub["coverage"] >= target
        sub["yoy_delta"] = sub.groupby("code")["coverage"].diff()
        sub["alert_level"] = "Stable or Gain"
        sub.loc[sub["yoy_delta"] < 0, "alert_level"] = "Minor Dip (-3 to 0 pp)"
        sub.loc[sub["yoy_delta"] <= -3, "alert_level"] = "Moderate Drop (-5 to -3 pp)"
        sub.loc[sub["yoy_delta"] <= -5, "alert_level"] = "Critical Drop (<=-5 pp)"
        extra_rows.append(sub[
            ["entity", "code", "subregion_lac", "year", "antigen", "antigen_name",
             "coverage", "ia2030_target", "gap_to_target", "meets_ia2030", "yoy_delta", "alert_level"]
        ])

    full_long = pd.concat([base_long[extra_rows[0].columns], *extra_rows], ignore_index=True)
    full_long = full_long.drop_duplicates(subset=["code", "antigen", "year"]).sort_values(["entity", "antigen", "year"])

    # Scorecard ampliado a los 11 antígenos
    base_sc = pd.read_csv(LAC_DIR / "latam_scorecard.csv")
    extra_sc_list = []
    for extra_df in extra_rows:
        lat = extra_df.sort_values("year").groupby("code", as_index=False).tail(1).rename(columns={
            "year": "latest_year",
            "coverage": "latest_coverage",
            "gap_to_target": "latest_gap",
            "meets_ia2030": "latest_meets_ia2030",
            "yoy_delta": "latest_yoy_delta",
            "alert_level": "latest_alert_level",
        })
        c19 = extra_df[extra_df["year"] == 2019][["code", "coverage"]].rename(columns={"coverage": "cov_2019"})
        lat = lat.merge(c19, on="code", how="left")
        lat["delta_vs_2019"] = lat["latest_coverage"] - lat["cov_2019"]
        lat["recovery_status"] = "Recovered / Above 2019"
        lat.loc[lat["delta_vs_2019"] < 0, "recovery_status"] = "Near Baseline (-3 to 0 pp)"
        lat.loc[lat["delta_vs_2019"] < -3, "recovery_status"] = "Lagging / Deteriorating (<-3 pp)"
        extra_sc_list.append(lat)

    common_sc_cols = [
        "entity", "code", "subregion_lac", "antigen", "antigen_name", "ia2030_target",
        "latest_year", "latest_coverage", "latest_gap", "latest_meets_ia2030",
        "latest_yoy_delta", "latest_alert_level", "cov_2019", "delta_vs_2019", "recovery_status",
    ]
    full_sc = pd.concat([base_sc[common_sc_cols], *[x[common_sc_cols] for x in extra_sc_list]], ignore_index=True)

    return {
        "long": full_long,
        "panel": panel,
        "scorecard": full_sc,
        "weighted": pd.read_csv(LAC_DIR / "latam_weighted_trends.csv"),
        "benchmarks": pd.read_csv(LAC_DIR / "latam_benchmarks.csv"),
        "forecasts": pd.read_csv(LAC_DIR / "latam_forecasts_2026_2030.csv"),
        "ensemble": pd.read_csv(LAC_DIR / "latam_ensemble_forecasts_2026_2030.csv"),
        "backtest": pd.read_csv(LAC_DIR / "latam_backtest_metrics.csv"),
        "calib": pd.read_csv(LAC_DIR / "latam_interval_calibration.csv"),
        "zero_dose": pd.read_csv(LAC_DIR / "latam_zero_dose_summary.csv"),
        "vuln": pd.read_csv(LAC_DIR / "latam_vulnerability_index.csv"),
        "burden": pd.read_csv(LAC_DIR / "latam_projected_burden_2026_2030.csv"),
        "ml_bt": pd.read_csv(LAC_DIR / "latam_ml_backtest.csv"),
        "ml_imp": pd.read_csv(LAC_DIR / "latam_ml_feature_importance.csv"),
        "fe_reg": pd.read_csv(LAC_DIR / "latam_determinants_regression.csv"),
        "regime_reg": pd.read_csv(LAC_DIR / "latam_regime_erosion_analysis.csv"),
    }


data = load_data()
long_df = data["long"]
panel_df = data["panel"]
scorecard = data["scorecard"]
weighted_df = data["weighted"]
benchmarks = data["benchmarks"]
forecasts = data["forecasts"]
ensemble_df = data["ensemble"]
backtest = data["backtest"]
calib_df = data["calib"]
zero_dose = data["zero_dose"]
vuln_df = data["vuln"]
burden = data["burden"]
ml_bt = data["ml_bt"]
ml_imp = data["ml_imp"]
fe_reg = data["fe_reg"]
regime_reg = data["regime_reg"]

st.title("Vigilancia Epidemiológica y Pronóstico Vacunal en América Latina (1980–2030)")
st.caption(
    "Fuentes integradas: OMS/UNICEF WUENIC (OWID 2026) · OMS GHO (DTP1 y MCV2) · "
    "ONU WPP (Nacimientos 1980–2030) · Banco Mundial WDI · Modelos en R (`fable`, `sandwich`) y Python (`scikit-learn`)."
)

# --- BARRA LATERAL ---
st.sidebar.header("Filtros Epidemiológicos")
antigens = sorted(scorecard["antigen"].unique())
default_ag = "DTP3" if "DTP3" in antigens else antigens[0]
selected_antigen = st.sidebar.selectbox("Antígeno trazador (11 disponibles)", antigens, index=antigens.index(default_ag))

subregions = ["Todas"] + sorted(scorecard["subregion_lac"].unique())
selected_subregion = st.sidebar.selectbox("Subregión de América Latina", subregions)

sc_ag = scorecard[scorecard["antigen"] == selected_antigen].copy()
long_ag = long_df[long_df["antigen"] == selected_antigen].copy()
bench_ag = benchmarks[benchmarks["antigen"] == selected_antigen].copy()
zd_filt = zero_dose.copy()
vuln_filt = vuln_df.copy()
burden_filt = burden.copy()

if selected_subregion != "Todas":
    sc_ag = sc_ag[sc_ag["subregion_lac"] == selected_subregion]
    long_ag = long_ag[long_ag["subregion_lac"] == selected_subregion]
    zd_filt = zd_filt[zd_filt["subregion_lac"] == selected_subregion]
    vuln_filt = vuln_filt[vuln_filt["subregion_lac"] == selected_subregion]
    burden_filt = burden_filt[burden_filt["subregion_lac"] == selected_subregion]

target_val = float(sc_ag["ia2030_target"].iloc[0]) if not sc_ag.empty else 90.0
latest_yr = int(sc_ag["latest_year"].max()) if not sc_ag.empty else 2025

# Calcular cobertura ponderada por nacimientos para la selección activa
births_lat = panel_df[panel_df["year"] == latest_yr][["code", "annual_births"]]
sc_w = sc_ag.merge(births_lat, on="code", how="left")
weighted_latest = (
    (sc_w["latest_coverage"] * sc_w["annual_births"]).sum() / sc_w["annual_births"].sum()
    if sc_w["annual_births"].sum() > 0 else sc_ag["latest_coverage"].mean()
)
unvax_latest = (sc_w["annual_births"] * (1.0 - sc_w["latest_coverage"] / 100.0)).sum()

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric(f"Países en meta (≥{target_val:.0f}%)", f"{int(sc_ag['latest_meets_ia2030'].sum())} / {len(sc_ag)}")
c2.metric(f"Cobertura ponderada ({latest_yr})", f"{weighted_latest:.1f}%", f"{weighted_latest - sc_ag['latest_coverage'].mean():+.1f} p.p. vs simple")
c3.metric(f"Mediana países ({latest_yr})", f"{sc_ag['latest_coverage'].median():.1f}%")
c4.metric(f"Niños sin {selected_antigen} ({latest_yr})", f"{unvax_latest:,.0f}")
n_alerts = int(sc_ag["latest_alert_level"].isin(["Critical Drop (<=-5 pp)", "Moderate Drop (-5 to -3 pp)", "Sustained Decline (>=2 yrs)"]).sum())
c5.metric("Países en alerta de caída", f"{n_alerts}")

tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "1. Panorama y Ponderación Demográfica",
    "2. Erosión Pre-COVID, Brechas y Caídas",
    "3. Cero Dosis, Deserción e Índice OPS",
    "4. Proyección 2026–2030 (fable + Ensemble)",
    "5. Econometría y Auditoría Estadística",
])

# --- TAB 1: PANORAMA Y PONDERACIÓN DEMOGRÁFICA ---
with tab1:
    col_map, col_trend = st.columns([1.0, 1.25])

    with col_map:
        st.subheader(f"Mapa de Cobertura {selected_antigen} ({latest_yr})")
        fig_map = px.choropleth(
            sc_ag,
            locations="code",
            color="latest_coverage",
            hover_name="entity",
            hover_data={"latest_coverage": ":.1f", "latest_gap": ":.1f", "delta_vs_2019": ":+.1f"},
            color_continuous_scale="RdYlGn",
            range_color=[50, 100],
            labels={"latest_coverage": "Cobertura (%)"},
        )
        fig_map.update_geos(
            visible=True, showcountries=True, countrycolor="rgba(120,120,120,0.4)",
            lataxis_range=[-57, 33], lonaxis_range=[-118, -34],
        )
        fig_map.update_layout(margin=dict(l=0, r=0, t=10, b=0), height=450)
        st.plotly_chart(fig_map, width="stretch")

    with col_trend:
        st.subheader(f"Serie Ponderada por Nacimientos vs. Promedio Simple ({selected_antigen})")
        # Calcular serie ponderada y simple sobre la selección activa
        long_b = long_ag.merge(panel_df[["code", "year", "annual_births"]], on=["code", "year"], how="left")
        w_rows = []
        for yr, grp in long_b.dropna(subset=["coverage", "annual_births"]).groupby("year"):
            if grp["annual_births"].sum() > 0:
                w_rows.append({"entity": "LATAM Ponderado por Nacimientos (UN WPP)", "year": yr,
                               "coverage": (grp["coverage"] * grp["annual_births"]).sum() / grp["annual_births"].sum()})
                w_rows.append({"entity": "LATAM Promedio Simple (no ponderado)", "year": yr,
                               "coverage": grp["coverage"].mean()})
        plot_series = pd.concat([pd.DataFrame(w_rows), bench_ag[["entity", "year", "coverage"]]], ignore_index=True)

        fig_trend = px.line(
            plot_series, x="year", y="coverage", color="entity",
            labels={"year": "Año", "coverage": "Cobertura (%)", "entity": "Serie"},
        )
        fig_trend.add_hline(y=target_val, line_dash="dash", line_color="red", annotation_text=f"Meta IA2030 ({target_val:.0f}%)")
        fig_trend.update_layout(margin=dict(l=0, r=0, t=10, b=0), height=450, legend=dict(orientation="h", y=-0.22))
        st.plotly_chart(fig_trend, width="stretch")

# --- TAB 2: EROSIÓN PRE-COVID, BRECHAS Y CAÍDAS ---
with tab2:
    col_gap, col_er = st.columns(2)

    with col_gap:
        st.subheader(f"Brecha frente a Meta IA2030 ({selected_antigen}, {latest_yr})")
        sc_sorted = sc_ag.sort_values("latest_gap", ascending=True)
        fig_gap = px.bar(
            sc_sorted, x="latest_gap", y="entity", color="latest_alert_level", orientation="h",
            labels={"latest_gap": "Brecha (p.p.)", "entity": "", "latest_alert_level": "Alerta YoY"},
            color_discrete_map={
                "Critical Drop (<=-5 pp)": "#d62728",
                "Moderate Drop (-5 to -3 pp)": "#ff7f0e",
                "Sustained Decline (>=2 yrs)": "#e377c2",
                "Minor Dip (-3 to 0 pp)": "#f7b6d2",
                "Stable or Gain": "#2ca02c",
            },
        )
        fig_gap.update_layout(height=500, margin=dict(l=0, r=0, t=10, b=0))
        st.plotly_chart(fig_gap, width="stretch")

    with col_er:
        st.subheader("Descomposición de Regímenes DTP3 por País (2015 → 2019 → 2022 → 2025)")
        er_melt = vuln_filt.melt(
            id_vars=["entity"],
            value_vars=["pre_covid_erosion_2015_2019", "covid_drop_2019_2022", "post_covid_rebound_2022_2025"],
            var_name="etapa", value_name="cambio_pp",
        )
        er_melt["etapa"] = er_melt["etapa"].map({
            "pre_covid_erosion_2015_2019": "1. Erosión Pre-COVID (2015→2019)",
            "covid_drop_2019_2022": "2. Choque COVID-19 (2019→2022)",
            "post_covid_rebound_2022_2025": "3. Rebote Post-COVID (2022→2025)",
        })
        fig_er = px.bar(
            er_melt, x="cambio_pp", y="entity", color="etapa", barmode="group", orientation="h",
            labels={"cambio_pp": "Cambio en DTP3 (p.p.)", "entity": "", "etapa": "Régimen"},
        )
        fig_er.add_vline(x=0, line_dash="dash", line_color="gray")
        fig_er.update_layout(height=500, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=-0.22))
        st.plotly_chart(fig_er, width="stretch")

    st.subheader("Tabla de Vigilancia Epidemiológica")
    st.dataframe(sc_ag.sort_values("latest_gap", ascending=False), width="stretch")

# --- TAB 3: CERO DOSIS, DESERCIÓN E ÍNDICE OPS ---
with tab3:
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Niños Cero Dosis (sin DTP1, 2025)", f"{zd_filt['zero_dose_children_est'].sum():,.0f}")
    k2.metric("Niños sin DTP3 (2025)", f"{zd_filt['unvaccinated_dtp3_est'].sum():,.0f}")
    k3.metric("Niños sin 2ª Dosis Sarampión (MCV2)", f"{zd_filt['unvaccinated_mcv2_est'].sum():,.0f}")
    w_mcv2 = (zd_filt["MCV2"] * zd_filt["annual_births"]).sum() / zd_filt["annual_births"].sum()
    k4.metric("Cobertura MCV2 ponderada (meta 95%)", f"{w_mcv2:.1f}%")

    c_q1, c_q2 = st.columns(2)
    with c_q1:
        st.subheader("Cuadrante Acceso vs. Retención Primaria (DTP1 → DTP3)")
        fig_quad = px.scatter(
            vuln_filt,
            x="zero_dose_pct", y="dropout_dtp1_dtp3_pct",
            size="annual_births", color="paho_action_tier", text="code", hover_name="entity",
            hover_data={"DTP1_2025": ":.1f", "DTP3_2025": ":.1f", "vulnerability_score": ":.1f"},
            labels={
                "zero_dose_pct": "Brecha de Acceso · Cero Dosis: 100 - DTP1 (%)",
                "dropout_dtp1_dtp3_pct": "Falla de Retención · Deserción DTP1→DTP3 (%)",
                "paho_action_tier": "Tipología OPS",
            },
        )
        fig_quad.add_hline(y=10, line_dash="dash", line_color="red", annotation_text="Alerta deserción 10%")
        fig_quad.add_vline(x=12, line_dash="dash", line_color="orange", annotation_text="Alerta cero dosis 12%")
        fig_quad.update_traces(textposition="top center")
        fig_quad.update_layout(height=460, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=-0.28))
        st.plotly_chart(fig_quad, width="stretch")

    with c_q2:
        st.subheader("Brecha de Protección Completa contra Sarampión (MCV1 vs. MCV2)")
        mcv_comp = zd_filt.sort_values("MCV2", ascending=True)
        fig_mcv = go.Figure()
        fig_mcv.add_trace(go.Bar(y=mcv_comp["entity"], x=mcv_comp["MCV2"], orientation="h", name="MCV2 (2ª dosis)", marker_color="#1f77b4"))
        fig_mcv.add_trace(go.Scatter(y=mcv_comp["entity"], x=mcv_comp["MCV1"], mode="markers", name="MCV1 (1ª dosis)", marker=dict(color="#ff7f0e", size=10)))
        fig_mcv.add_vline(x=95, line_dash="dash", line_color="red", annotation_text="Inmunidad rebaño (95%)")
        fig_mcv.update_layout(xaxis_title="Cobertura (%)", height=460, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=-0.2))
        st.plotly_chart(fig_mcv, width="stretch")

    st.subheader("Ranking del Índice Compuesto de Vulnerabilidad Vacunal y Tipología de Intervención OPS/PAHO")
    st.dataframe(
        vuln_filt[[
            "regional_risk_rank", "entity", "code", "subregion_lac", "vulnerability_score", "paho_action_tier",
            "DTP1_2025", "DTP3_2025", "MCV1_2025", "MCV2_2025", "zero_dose_pct", "dropout_dtp1_dtp3_pct",
            "dropout_mcv1_mcv2_pct", "slope_dtp3_2015_2025", "proj_DTP3_2030", "health_exp_gdp", "macro_ref_year"
        ]].sort_values("regional_risk_rank"),
        width="stretch",
    )

# --- TAB 4: PROYECCIÓN 2026–2030 (R FABLE + ENSEMBLE PYTHON-R + CARGA PROYECTADA) ---
with tab4:
    col_sel, col_info = st.columns([1, 2])
    with col_sel:
        countries_avail = sorted(sc_ag["entity"].unique())
        sel_country = st.selectbox("Selecciona un país de América Latina", countries_avail)

    hist_c = long_ag[long_ag["entity"] == sel_country].sort_values("year")
    fc_c = forecasts[(forecasts["entity"] == sel_country) & (forecasts["antigen"] == selected_antigen)].sort_values("year")
    ens_c = ensemble_df[(ensemble_df["entity"] == sel_country) & (ensemble_df["antigen"] == selected_antigen)].sort_values("year")
    bt_c = backtest[(backtest["entity"] == sel_country) & (backtest["antigen"] == selected_antigen)]

    if fc_c.empty:
        st.warning(f"Serie corta (<8 observaciones históricas) para {sel_country} — {selected_antigen}; no se emite extrapolación a 2030.")
    else:
        best_mod = fc_c["best_model"].iloc[0]
        rmse_val = fc_c["bt_rmse"].iloc[0]
        proj_2030_fable = fc_c[fc_c["year"] == 2030]["point_forecast"].iloc[0]
        proj_2030_ens = ens_c[ens_c["year"] == 2030]["ensemble_forecast"].iloc[0] if not ens_c.empty else proj_2030_fable

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Modelo R fable ganador", best_mod)
        m2.metric("RMSE Backtesting (2023–2025)", f"{rmse_val:.2f} p.p." if pd.notna(rmse_val) else "Serie nueva (<9 obs pre-2022)")
        m3.metric("Proyección R fable 2030", f"{proj_2030_fable:.1f}%")
        m4.metric("Proyección Ensemble R+Python 2030", f"{proj_2030_ens:.1f}% (gap {max(0.0, target_val - proj_2030_ens):.1f} p.p.)")

        # Anclar visualmente el pronóstico al último punto observado para continuidad gráfica
        last_yr_obs = int(hist_c["year"].iloc[-1])
        last_cov_obs = float(hist_c["coverage"].iloc[-1])
        anchor_x = pd.concat([pd.Series([last_yr_obs]), fc_c["year"]], ignore_index=True)
        anchor_fable = pd.concat([pd.Series([last_cov_obs]), fc_c["point_forecast"]], ignore_index=True)

        fig_fc = go.Figure()
        fig_fc.add_trace(go.Scatter(
            x=pd.concat([fc_c["year"], fc_c["year"][::-1]]),
            y=pd.concat([fc_c["upper_95"], fc_c["lower_95"][::-1]]),
            fill="toself", fillcolor="rgba(31, 119, 180, 0.14)",
            line=dict(color="rgba(255,255,255,0)"), name="IC 95% (scaled_logit)",
        ))
        fig_fc.add_trace(go.Scatter(
            x=pd.concat([fc_c["year"], fc_c["year"][::-1]]),
            y=pd.concat([fc_c["upper_80"], fc_c["lower_80"][::-1]]),
            fill="toself", fillcolor="rgba(31, 119, 180, 0.28)",
            line=dict(color="rgba(255,255,255,0)"), name="IC 80% (scaled_logit)",
        ))
        fig_fc.add_trace(go.Scatter(
            x=hist_c["year"], y=hist_c["coverage"],
            mode="lines+markers", name="Histórico observado", line=dict(color="#1f77b4", width=2.5),
        ))
        fig_fc.add_trace(go.Scatter(
            x=anchor_x, y=anchor_fable,
            mode="lines+markers", name=f"Pronóstico R fable ({best_mod})",
            line=dict(color="#ff7f0e", width=2.5, dash="dot"),
        ))
        if not ens_c.empty:
            anchor_ens_x = pd.concat([pd.Series([last_yr_obs]), ens_c["year"]], ignore_index=True)
            anchor_ens_y = pd.concat([pd.Series([last_cov_obs]), ens_c["ensemble_forecast"]], ignore_index=True)
            ml_mod_name = ens_c["ml_model"].iloc[0]
            fig_fc.add_trace(go.Scatter(
                x=anchor_ens_x, y=anchor_ens_y,
                mode="lines+markers", name=f"Ensemble Híbrido (R + Python {ml_mod_name})",
                line=dict(color="#2ca02c", width=2.5, dash="dash"),
            ))

        fig_fc.add_hline(y=target_val, line_dash="dash", line_color="red", annotation_text=f"Meta IA2030 ({target_val:.0f}%)")
        fig_fc.update_layout(
            title=f"{sel_country} — {selected_antigen}: Trayectoria Histórica y Proyección 2026–2030",
            xaxis_title="Año", yaxis_title="Cobertura (%)", yaxis_range=[0, 102], height=470,
        )
        st.plotly_chart(fig_fc, width="stretch")

    c_b1, c_b2 = st.columns(2)
    with c_b1:
        st.subheader(f"Carga Regional Proyectada sin {selected_antigen} (2026–2030)")
        b_ag = (
            burden_filt[(burden_filt["antigen"] == selected_antigen) & (burden_filt["year"] >= 2026)]
            .groupby("year", as_index=False)[["unvaccinated_point_est", "unvaccinated_best_case_80", "unvaccinated_worst_case_80"]]
            .sum()
        )
        if not b_ag.empty:
            fig_b = go.Figure()
            fig_b.add_trace(go.Scatter(
                x=pd.concat([b_ag["year"], b_ag["year"][::-1]]),
                y=pd.concat([b_ag["unvaccinated_worst_case_80"], b_ag["unvaccinated_best_case_80"][::-1]]),
                fill="toself", fillcolor="rgba(214, 39, 40, 0.16)",
                line=dict(color="rgba(255,255,255,0)"), name="Banda IC 80% (mejor–peor escenario)",
            ))
            fig_b.add_trace(go.Scatter(
                x=b_ag["year"], y=b_ag["unvaccinated_point_est"],
                mode="lines+markers", name="Niños proyectados sin vacuna", line=dict(color="#d62728", width=3),
            ))
            fig_b.update_layout(xaxis_title="Año", yaxis_title="Niños estimados", height=380, margin=dict(l=0, r=0, t=10, b=0))
            st.plotly_chart(fig_b, width="stretch")

    with c_b2:
        st.subheader(f"Países con Mayor Carga Proyectada sin {selected_antigen} en 2030")
        b_2030 = burden_filt[(burden_filt["antigen"] == selected_antigen) & (burden_filt["year"] == 2030)].sort_values("unvaccinated_point_est", ascending=True).tail(10)
        if not b_2030.empty:
            fig_topb = px.bar(
                b_2030, x="unvaccinated_point_est", y="entity", orientation="h",
                labels={"unvaccinated_point_est": "Niños proyectados sin vacuna (2030)", "entity": ""},
                color_discrete_sequence=["#d62728"],
            )
            fig_topb.update_layout(height=380, margin=dict(l=0, r=0, t=10, b=0))
            st.plotly_chart(fig_topb, width="stretch")

# --- TAB 5: ECONOMETRÍA Y AUDITORÍA ESTADÍSTICA ---
with tab5:
    col_e1, col_e2 = st.columns(2)
    with col_e1:
        st.subheader("Cambio de Régimen Epidemiológico en LATAM (R · Errores Clusterizados)")
        st.caption("Comparación intrapaís (Efectos Fijos, 2000–2025) frente a la línea base 2000–2015.")
        st.dataframe(regime_reg, width="stretch")

        st.subheader("Calibración Empírica de Intervalos R fable (Backtest 2023–2025)")
        st.caption("Porcentaje real de observaciones futuras que cayeron dentro de las bandas IC 80% e IC 95%.")
        st.dataframe(calib_df, width="stretch")

    with col_e2:
        st.subheader("Determinantes Estructurales + Regímenes (R `vcovCL` HC1, 2000–2024)")
        st.dataframe(fe_reg, width="stretch")

        st.subheader("Backtesting Recursivo Multi-Paso Python ML (h=1..3, 2023–2025)")
        st.dataframe(ml_bt, width="stretch")

    imp_ag = selected_antigen if selected_antigen in ml_imp["antigen"].unique() else "MCV1"
    imp_sub = ml_imp[ml_imp["antigen"] == imp_ag].sort_values("importance_rmse_gain", ascending=True)
    fig_imp = px.bar(
        imp_sub, x="importance_rmse_gain", y="feature", orientation="h",
        title=f"Importancia por Permutación Fuera de Muestra ({imp_ag})",
        labels={"importance_rmse_gain": "Ganancia en RMSE al permutar (p.p.)", "feature": "Covariable / Rezago"},
    )
    fig_imp.update_layout(height=340, margin=dict(l=0, r=0, t=35, b=0))
    st.plotly_chart(fig_imp, width="stretch")
