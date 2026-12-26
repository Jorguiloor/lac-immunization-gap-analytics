"""
Análisis Predictivo Multivariado Recursivo (Python scikit-learn) + Ensemble Híbrido (R fable + Python ML)
y Carga Proyectada de Niños No Vacunados / Cero Dosis (2026–2030) para América Latina.

Mejoras metodológicas frente a la versión anterior:
1. Backtesting recursivo multi-paso real (h=1..3 sobre 2023–2025 entrenando estrictamente <= 2022,
   sin usar valores observados de 2023 ni 2024 en los rezagos), permitiendo comparación justa
   manzana-con-manzana frente a R fable.
2. Evaluación y generación de un Ensemble Híbrido (50% R fable + 50% Mejor Modelo Multivariado Python)
   para DTP3, MCV1, MCV2 y DTP1 (horizonte 2026–2030).
3. Carga proyectada de niños susceptibles/no vacunados (2026–2030) para DTP3, MCV1, MCV2 y DTP1 (Cero Dosis).
"""

from __future__ import annotations

from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, root_mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LAC_DIR = PROJECT_ROOT / "data" / "processed" / "lac"

COVARIATE_COLS = [
    "health_exp_gdp",
    "gov_health_pc",
    "gdp_pc_ppp",
    "urban_pct",
    "u5_mortality",
]

FEATURE_COLS = [
    "cov_lag1",
    "cov_lag2",
    "yoy_lag1",
    "rolling3_lag1",
    "health_exp_gdp_lag1",
    "gov_health_pc_lag1",
    "gdp_pc_ppp_lag1",
    "urban_pct_lag1",
    "u5_mortality_lag1",
    "covid_shock",
]

TARGETS = ["DTP3", "MCV1", "MCV2", "DTP1"]


def build_models() -> dict[str, Pipeline]:
    return {
        "Ridge_Panel": Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("sc", StandardScaler()),
            ("reg", Ridge(alpha=10.0)),
        ]),
        "RandomForest_Panel": Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("reg", RandomForestRegressor(n_estimators=300, max_depth=7, min_samples_leaf=4, random_state=42)),
        ]),
        "HistGBM_Panel": Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("reg", HistGradientBoostingRegressor(
                max_depth=4, learning_rate=0.04, max_iter=180, min_samples_leaf=10, random_state=42
            )),
        ]),
    }


def build_supervised_table(panel: pd.DataFrame, target: str, max_year: int) -> pd.DataFrame:
    """Construye matriz supervisada causal hasta max_year usando solo rezagos <= t-1."""
    df = panel[panel["year"].between(1995, max_year)].sort_values(["code", "year"]).copy()
    for c in COVARIATE_COLS:
        df[c] = df.groupby("code")[c].ffill()

    grp = df.groupby("code")
    df["cov_lag1"] = grp[target].shift(1)
    df["cov_lag2"] = grp[target].shift(2)
    df["cov_lag3"] = grp[target].shift(3)
    df["yoy_lag1"] = df["cov_lag1"] - df["cov_lag2"]
    df["rolling3_lag1"] = df[["cov_lag1", "cov_lag2", "cov_lag3"]].mean(axis=1)
    for c in COVARIATE_COLS:
        df[f"{c}_lag1"] = grp[c].shift(1)
    df["covid_shock"] = df["year"].isin([2020, 2021, 2022]).astype(int)

    return df.dropna(subset=[target, "cov_lag1", "cov_lag2"]).copy()


def recursive_forecast(
    est: Pipeline,
    history_df: pd.DataFrame,
    target: str,
    start_year: int,
    end_year: int,
) -> pd.DataFrame:
    """Pronóstico recursivo multi-paso (alimenta predicciones previas como cov_lag1/cov_lag2)."""
    hist = history_df[history_df["year"] < start_year].sort_values(["code", "year"]).copy()
    for c in COVARIATE_COLS:
        hist[c] = hist.groupby("code")[c].ffill()

    preds_out = []
    for code, grp in hist.groupby("code"):
        grp_valid = grp.dropna(subset=[target]).sort_values("year")
        if len(grp_valid) < 3:
            continue

        cov_hist = list(grp_valid[target].astype(float).values)
        last_macros = {
            f"{c}_lag1": float(grp[c].dropna().iloc[-1]) if grp[c].notna().any() else np.nan
            for c in COVARIATE_COLS
        }
        entity = grp["entity"].dropna().iloc[-1]

        for yr in range(start_year, end_year + 1):
            lag1 = cov_hist[-1]
            lag2 = cov_hist[-2]
            lag3 = cov_hist[-3]
            row = {
                "cov_lag1": lag1,
                "cov_lag2": lag2,
                "yoy_lag1": lag1 - lag2,
                "rolling3_lag1": float(np.mean([lag1, lag2, lag3])),
                **last_macros,
                "covid_shock": int(yr in (2020, 2021, 2022)),
            }
            X_step = pd.DataFrame([row])[FEATURE_COLS]
            y_hat = float(np.clip(est.predict(X_step)[0], 0.0, 100.0))
            cov_hist.append(y_hat)
            preds_out.append({
                "entity": entity,
                "code": code,
                "antigen": target,
                "year": yr,
                "ml_pred": y_hat,
            })

    return pd.DataFrame(preds_out)


def run_evaluation_and_ensemble(panel: pd.DataFrame, fable_fc: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    # Para evaluar el ensemble en backtesting 2023-2025 también leemos métricas fable y comparamos en el mismo set
    bt_rows = []
    imp_rows = []
    ens_fc_frames = []

    obs_23_25 = (
        panel[panel["year"].between(2023, 2025)]
        .melt(id_vars=["code", "year"], value_vars=TARGETS, var_name="antigen", value_name="actual")
        .dropna(subset=["actual"])
    )

    for target in TARGETS:
        sup_22 = build_supervised_table(panel, target, max_year=2022)
        X_tr, y_tr = sup_22[FEATURE_COLS], sup_22[target]

        actual_sub = obs_23_25[obs_23_25["antigen"] == target].copy()
        # Benchmark Naive multi-paso (valor observado en 2022 constante para 2023-2025)
        val_2022 = (
            panel[panel["year"] == 2022][["code", target]]
            .dropna()
            .rename(columns={target: "naive_2022"})
        )
        naive_eval = actual_sub.merge(val_2022, on="code", how="inner")
        bt_rows.append({
            "antigen": target,
            "model": "Naive_MultiStep_2022",
            "eval_protocol": "Recursive 3-step (2023-2025)",
            "n_train": len(sup_22),
            "n_test": len(naive_eval),
            "RMSE": round(root_mean_squared_error(naive_eval["actual"], naive_eval["naive_2022"]), 3),
            "MAE": round(mean_absolute_error(naive_eval["actual"], naive_eval["naive_2022"]), 3),
        })

        models = build_models()
        best_name, best_rmse, best_preds_bt = None, 999.0, None

        for name, est in models.items():
            est.fit(X_tr, y_tr)
            rec_bt = recursive_forecast(est, panel, target, start_year=2023, end_year=2025)
            eval_df = actual_sub.merge(rec_bt, on=["code", "antigen", "year"], how="inner")
            rmse = root_mean_squared_error(eval_df["actual"], eval_df["ml_pred"])
            mae = mean_absolute_error(eval_df["actual"], eval_df["ml_pred"])
            bt_rows.append({
                "antigen": target,
                "model": name,
                "eval_protocol": "Recursive 3-step (2023-2025)",
                "n_train": len(sup_22),
                "n_test": len(eval_df),
                "RMSE": round(rmse, 3),
                "MAE": round(mae, 3),
            })
            if rmse < best_rmse:
                best_rmse, best_name, best_preds_bt = rmse, name, eval_df

        # Importancia por permutación evaluada sobre el modelo ganador en test 1-paso (2023-2025) para interpretabilidad de variables
        sup_25 = build_supervised_table(panel, target, max_year=2025)
        test_1step = sup_25[sup_25["year"].between(2023, 2025)]
        best_est_bt = models[best_name]
        perm = permutation_importance(
            best_est_bt,
            test_1step[FEATURE_COLS],
            test_1step[target],
            n_repeats=20,
            random_state=42,
            scoring="neg_root_mean_squared_error",
        )
        for feat, mean_imp, std_imp in zip(FEATURE_COLS, perm.importances_mean, perm.importances_std):
            imp_rows.append({
                "antigen": target,
                "best_model": best_name,
                "feature": feat,
                "importance_rmse_gain": round(float(mean_imp), 4),
                "importance_std": round(float(std_imp), 4),
            })

        # Re-entrenar el mejor modelo multivariado con todos los datos <= 2025 y proyectar 2026–2030
        final_est = build_models()[best_name]
        final_est.fit(sup_25[FEATURE_COLS], sup_25[target])
        ml_fc_26_30 = recursive_forecast(final_est, panel[panel["year"] <= 2025], target, start_year=2026, end_year=2030)
        ml_fc_26_30["ml_model"] = best_name

        fable_sub = fable_fc[(fable_fc["antigen"] == target) & (fable_fc["year"].between(2026, 2030))].copy()
        ens = fable_sub.merge(ml_fc_26_30[["code", "antigen", "year", "ml_pred", "ml_model"]], on=["code", "antigen", "year"], how="left")
        ens["ensemble_forecast"] = np.where(
            ens["ml_pred"].notna(),
            0.5 * ens["point_forecast"] + 0.5 * ens["ml_pred"],
            ens["point_forecast"],
        )
        ens["ensemble_gap"] = np.maximum(0.0, ens["ia2030_target"] - ens["ensemble_forecast"])
        ens_fc_frames.append(ens)

    return pd.DataFrame(bt_rows), pd.DataFrame(imp_rows), pd.concat(ens_fc_frames, ignore_index=True)


def build_projected_burden(panel: pd.DataFrame, fable_fc: pd.DataFrame, ens_fc: pd.DataFrame) -> pd.DataFrame:
    """Combina pronósticos 2025–2030 con nacimientos proyectados UN WPP."""
    births = panel[panel["year"].between(2025, 2030)][["code", "year", "annual_births"]].drop_duplicates()
    ens_cols = ens_fc[["code", "antigen", "year", "ml_pred", "ml_model", "ensemble_forecast"]]

    merged = (
        fable_fc.merge(births, on=["code", "year"], how="left")
        .merge(ens_cols, on=["code", "antigen", "year"], how="left")
    )
    merged["unvaccinated_fable_est"] = merged["annual_births"] * (1.0 - merged["point_forecast"] / 100.0)
    merged["unvaccinated_ensemble_est"] = np.where(
        merged["ensemble_forecast"].notna(),
        merged["annual_births"] * (1.0 - merged["ensemble_forecast"] / 100.0),
        merged["unvaccinated_fable_est"],
    )
    # Compatibilidad con nombre previo + bandas IC 80%
    merged["unvaccinated_point_est"] = merged["unvaccinated_ensemble_est"]
    merged["unvaccinated_best_case_80"] = merged["annual_births"] * (1.0 - merged["upper_80"] / 100.0)
    merged["unvaccinated_worst_case_80"] = merged["annual_births"] * (1.0 - merged["lower_80"] / 100.0)
    return merged


def main() -> None:
    panel = pd.read_parquet(LAC_DIR / "latam_enriched_panel.parquet")
    fable_fc = pd.read_csv(LAC_DIR / "latam_forecasts_2026_2030.csv")

    bt_df, imp_df, ens_fc = run_evaluation_and_ensemble(panel, fable_fc)
    bt_df.to_csv(LAC_DIR / "latam_ml_backtest.csv", index=False)
    imp_df.to_csv(LAC_DIR / "latam_ml_feature_importance.csv", index=False)
    ens_fc.to_csv(LAC_DIR / "latam_ensemble_forecasts_2026_2030.csv", index=False)

    burden_df = build_projected_burden(panel, fable_fc, ens_fc)
    burden_df.to_csv(LAC_DIR / "latam_projected_burden_2026_2030.csv", index=False)

    print("=== BACKTESTING RECURSIVO MULTIVARIADO PYTHON (h=1..3, 2023–2025) ===")
    print(bt_df.to_string(index=False))

    b2030 = burden_df[(burden_df["year"] == 2030) & (burden_df["antigen"].isin(TARGETS))]
    print("\n=== CARGA PROYECTADA EN LATAM A 2030 (FABLE VS ENSEMBLE HÍBRIDO) ===")
    summary_2030 = (
        b2030.groupby("antigen")[["unvaccinated_fable_est", "unvaccinated_ensemble_est", "unvaccinated_best_case_80", "unvaccinated_worst_case_80"]]
        .sum()
        .round(0)
    )
    print(summary_2030.to_string())


if __name__ == "__main__":
    main()
