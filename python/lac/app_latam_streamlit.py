"""
Dashboard Gráfico Interactivo para América Latina (20 países)
y Proyección a Largo Plazo (2026–2030).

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
def load_data() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    long_df = pd.read_parquet(LAC_DIR / "latam_wuenic_long.parquet")
    scorecard = pd.read_csv(LAC_DIR / "latam_scorecard.csv")
    benchmarks = pd.read_csv(LAC_DIR / "latam_benchmarks.csv")
    forecasts = pd.read_csv(LAC_DIR / "latam_forecasts_2026_2030.csv")
    backtest = pd.read_csv(LAC_DIR / "latam_backtest_metrics.csv")
    return long_df, scorecard, benchmarks, forecasts, backtest


long_df, scorecard, benchmarks, forecasts, backtest = load_data()

st.title("Vigilancia de Coberturas Vacunales en América Latina (OMS/UNICEF WUENIC)")
st.caption(
    "Serie anual 1980–2025 (actualización OWID 2026) · Seguimiento de brechas IA2030, "
    "caídas interanuales y pronóstico 2026–2030 (R `fable`)."
)

# Barra lateral de filtros
st.sidebar.header("Filtros Epidemiológicos")
antigens = sorted(scorecard["antigen"].unique())
default_ag = "DTP3" if "DTP3" in antigens else antigens[0]
selected_antigen = st.sidebar.selectbox("Antígeno trazador", antigens, index=antigens.index(default_ag))

subregions = ["Todas"] + sorted(scorecard["subregion_lac"].unique())
selected_subregion = st.sidebar.selectbox("Subregión de América Latina", subregions)

sc_ag = scorecard[scorecard["antigen"] == selected_antigen].copy()
long_ag = long_df[long_df["antigen"] == selected_antigen].copy()
bench_ag = benchmarks[benchmarks["antigen"] == selected_antigen].copy()

if selected_subregion != "Todas":
    sc_ag = sc_ag[sc_ag["subregion_lac"] == selected_subregion]
    long_ag = long_ag[long_ag["subregion_lac"] == selected_subregion]

target_val = float(sc_ag["ia2030_target"].iloc[0]) if not sc_ag.empty else 90.0
latest_yr = int(sc_ag["latest_year"].max()) if not sc_ag.empty else 2025

# KPIs principales
c1, c2, c3, c4 = st.columns(4)
n_total = len(sc_ag)
n_meet = int(sc_ag["latest_meets_ia2030"].sum())
c1.metric(f"Países en meta IA2030 (≥{target_val:.0f}%)", f"{n_meet} / {n_total}")
c2.metric(f"Mediana cobertura ({latest_yr})", f"{sc_ag['latest_coverage'].median():.1f}%")
c3.metric("Brecha media vs. meta", f"{sc_ag['latest_gap'].mean():.1f} p.p.")
n_alerts = int(sc_ag["latest_alert_level"].isin(["Critical Drop (<=-5 pp)", "Moderate Drop (-5 to -3 pp)", "Sustained Decline (>=2 yrs)"]).sum())
c4.metric("Países en alerta de caída", f"{n_alerts}")

tab1, tab2, tab3 = st.tabs([
    "Panorama LATAM y Metas IA2030",
    "Brechas, Caídas y Post-COVID",
    "Proyección a Largo Plazo (2026–2030)",
])

# --- TAB 1: PANORAMA LATAM ---
with tab1:
    col_map, col_trend = st.columns([1.05, 1.2])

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
            visible=True,
            showcountries=True,
            countrycolor="rgba(120,120,120,0.4)",
            lataxis_range=[-57, 33],
            lonaxis_range=[-118, -34],
        )
        fig_map.update_layout(margin=dict(l=0, r=0, t=10, b=0), height=440)
        st.plotly_chart(fig_map, use_container_width=True)

    with col_trend:
        st.subheader(f"Trayectoria Histórica {selected_antigen} vs. Benchmarks")
        latam_avg = long_ag.groupby("year", as_index=False)["coverage"].mean()
        latam_avg["entity"] = "Promedio América Latina (20 países)"

        plot_bench = pd.concat(
            [latam_avg[["entity", "year", "coverage"]], bench_ag[["entity", "year", "coverage"]]],
            ignore_index=True,
        )
        fig_trend = px.line(
            plot_bench,
            x="year",
            y="coverage",
            color="entity",
            labels={"year": "Año", "coverage": "Cobertura (%)", "entity": "Serie"},
        )
        fig_trend.add_hline(y=target_val, line_dash="dash", line_color="red", annotation_text=f"Meta IA2030 ({target_val:.0f}%)")
        fig_trend.update_layout(margin=dict(l=0, r=0, t=10, b=0), height=440, legend=dict(orientation="h", y=-0.2))
        st.plotly_chart(fig_trend, use_container_width=True)

# --- TAB 2: BRECHAS, CAÍDAS Y POST-COVID ---
with tab2:
    col_gap, col_rec = st.columns(2)

    with col_gap:
        st.subheader(f"Brecha frente a meta IA2030 ({selected_antigen}, {latest_yr})")
        sc_sorted = sc_ag.sort_values("latest_gap", ascending=True)
        fig_gap = px.bar(
            sc_sorted,
            x="latest_gap",
            y="entity",
            color="latest_alert_level",
            orientation="h",
            labels={"latest_gap": "Brecha (puntos porcentuales)", "entity": "", "latest_alert_level": "Alerta"},
            color_discrete_map={
                "Critical Drop (<=-5 pp)": "#d62728",
                "Moderate Drop (-5 to -3 pp)": "#ff7f0e",
                "Sustained Decline (>=2 yrs)": "#e377c2",
                "Minor Dip (-3 to 0 pp)": "#f7b6d2",
                "Stable or Gain": "#2ca02c",
            },
        )
        fig_gap.update_layout(height=520, margin=dict(l=0, r=0, t=10, b=0))
        st.plotly_chart(fig_gap, use_container_width=True)

    with col_rec:
        st.subheader("Recuperación Post-COVID: 2019 vs. Último Año")
        fig_rec = px.scatter(
            sc_ag.dropna(subset=["cov_2019"]),
            x="cov_2019",
            y="latest_coverage",
            color="recovery_status",
            hover_name="entity",
            text="code",
            labels={"cov_2019": "Cobertura 2019 (%)", "latest_coverage": f"Cobertura {latest_yr} (%)", "recovery_status": "Estado"},
        )
        fig_rec.add_shape(type="line", x0=40, y0=40, x1=100, y1=100, line=dict(dash="dash", color="gray"))
        fig_rec.update_traces(textposition="top center")
        fig_rec.update_layout(height=520, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=-0.2))
        st.plotly_chart(fig_rec, use_container_width=True)

    st.subheader("Tabla de Vigilancia Epidemiológica")
    st.dataframe(
        sc_ag[[
            "entity", "code", "subregion_lac", "latest_year", "latest_coverage",
            "latest_gap", "latest_yoy_delta", "latest_alert_level", "cov_2019", "delta_vs_2019", "recovery_status"
        ]].sort_values("latest_gap", ascending=False),
        use_container_width=True,
    )

# --- TAB 3: PROYECCIÓN A LARGO PLAZO (2026–2030) ---
with tab3:
    countries_avail = sorted(sc_ag["entity"].unique())
    sel_country = st.selectbox("Selecciona un país de América Latina", countries_avail)

    hist_c = long_ag[long_ag["entity"] == sel_country].sort_values("year")
    fc_c = forecasts[(forecasts["entity"] == sel_country) & (forecasts["antigen"] == selected_antigen)].sort_values("year")
    bt_c = backtest[(backtest["entity"] == sel_country) & (backtest["antigen"] == selected_antigen)]

    if fc_c.empty:
        st.warning("No hay suficientes observaciones históricas para emitir pronóstico en esta serie.")
    else:
        best_mod = fc_c["best_model"].iloc[0]
        rmse_val = fc_c["bt_rmse"].iloc[0]
        mae_val = fc_c["bt_mae"].iloc[0]
        proj_2030 = fc_c[fc_c["year"] == 2030]["point_forecast"].iloc[0]
        gap_2030 = fc_c[fc_c["year"] == 2030]["projected_gap"].iloc[0]

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Modelo seleccionado (R fable)", best_mod)
        m2.metric("RMSE Backtesting (2023–2025)", f"{rmse_val:.2f} p.p." if pd.notna(rmse_val) else "N/D")
        m3.metric("MAE Backtesting (2023–2025)", f"{mae_val:.2f} p.p." if pd.notna(mae_val) else "N/D")
        m4.metric("Proyección 2030 (brecha)", f"{proj_2030:.1f}% (gap {gap_2030:.1f} p.p.)")

        fig_fc = go.Figure()
        # Banda IC 95%
        fig_fc.add_trace(go.Scatter(
            x=pd.concat([fc_c["year"], fc_c["year"][::-1]]),
            y=pd.concat([fc_c["upper_95"], fc_c["lower_95"][::-1]]),
            fill="toself",
            fillcolor="rgba(31, 119, 180, 0.15)",
            line=dict(color="rgba(255,255,255,0)"),
            name="IC 95%",
        ))
        # Banda IC 80%
        fig_fc.add_trace(go.Scatter(
            x=pd.concat([fc_c["year"], fc_c["year"][::-1]]),
            y=pd.concat([fc_c["upper_80"], fc_c["lower_80"][::-1]]),
            fill="toself",
            fillcolor="rgba(31, 119, 180, 0.30)",
            line=dict(color="rgba(255,255,255,0)"),
            name="IC 80%",
        ))
        # Serie histórica
        fig_fc.add_trace(go.Scatter(
            x=hist_c["year"], y=hist_c["coverage"],
            mode="lines+markers", name="Histórico WUENIC", line=dict(color="#1f77b4", width=2.5),
        ))
        # Pronóstico puntual
        fig_fc.add_trace(go.Scatter(
            x=fc_c["year"], y=fc_c["point_forecast"],
            mode="lines+markers", name=f"Pronóstico ({best_mod})", line=dict(color="#ff7f0e", width=2.5, dash="dot"),
        ))
        fig_fc.add_hline(y=target_val, line_dash="dash", line_color="red", annotation_text=f"Meta IA2030 ({target_val:.0f}%)")
        fig_fc.update_layout(
            title=f"{sel_country} — {selected_antigen}: Serie Histórica y Proyección 2026–2030",
            xaxis_title="Año", yaxis_title="Cobertura (%)", yaxis_range=[0, 102], height=480,
        )
        st.plotly_chart(fig_fc, use_container_width=True)

        if not bt_c.empty:
            st.subheader("Comparativa de Modelos en Backtesting (2023–2025)")
            st.dataframe(bt_c.sort_values("RMSE"), use_container_width=True)
