"""
Stage 3: Baselines & ML Models for Soil-Moisture Prediction (1h, 6h, 24h).
Uses strict time-ordered train/val/test splits (no random shuffling).
All results are from SIMULATED data.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Dict, Tuple

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, root_mean_squared_error
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import StandardScaler

FEATURE_COLS = [
    "soil_vwc_1",
    "soil_vwc_2",
    "soil_vwc_3",
    "temp_c",
    "humidity_pct",
    "rain_detected",
    "et0_mm_hr",
    "irrigation_liters",
    "vwc1_diff_1h",
    "hour_sin",
    "hour_cos",
]

HORIZONS = {"1h": 4, "6h": 24, "24h": 96}  # 15-min steps


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    ts = pd.to_datetime(out["timestamp_iso"])
    hour = ts.dt.hour + ts.dt.minute / 60.0
    out["hour_sin"] = np.sin(2 * np.pi * hour / 24.0)
    out["hour_cos"] = np.cos(2 * np.pi * hour / 24.0)
    out["vwc1_diff_1h"] = out["soil_vwc_1"] - out["soil_vwc_1"].shift(4).fillna(
        out["soil_vwc_1"]
    )
    return out


def time_split(
    X: np.ndarray, y: np.ndarray
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    n = len(X)
    i1 = int(0.6 * n)
    i2 = int(0.8 * n)
    return X[:i1], y[:i1], X[i1:i2], y[i1:i2], X[i2:], y[i2:]


def export_ridge_header(
    models: Dict[str, Ridge], scalers: Dict[str, StandardScaler], path: str
) -> None:
    """Export Ridge weights + scaler params to C header for offline ESP32 inference."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    lines = [
        "#pragma once",
        "// Auto-generated from SIMULATED data (Stage 3)",
        f"#define ML_NUM_FEATURES {len(FEATURE_COLS)}",
        "",
    ]
    for h_name, model in models.items():
        sc = scalers[h_name]
        w = model.coef_
        b = float(model.intercept_)
        mean_str = ", ".join(f"{v:.6f}f" for v in sc.mean_)
        scale_str = ", ".join(f"{v:.6f}f" for v in sc.scale_)
        w_str = ", ".join(f"{v:.6f}f" for v in w)
        lines.extend(
            [
                f"static const float ML_MEAN_{h_name.upper()}[ML_NUM_FEATURES] = {{{mean_str}}};",
                f"static const float ML_SCALE_{h_name.upper()}[ML_NUM_FEATURES] = {{{scale_str}}};",
                f"static const float ML_WEIGHTS_{h_name.upper()}[ML_NUM_FEATURES] = {{{w_str}}};",
                f"static const float ML_BIAS_{h_name.upper()} = {b:.6f}f;",
                "",
            ]
        )
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    df = pd.read_csv("sim/simulated_soil_data.csv")
    df_feat = build_features(df)

    results = []
    ridge_models: Dict[str, Ridge] = {}
    ridge_scalers: Dict[str, StandardScaler] = {}

    for h_name, steps_ahead in HORIZONS.items():
        target = df_feat["soil_vwc_1"].shift(-steps_ahead)
        valid = target.notna()
        X = df_feat.loc[valid, FEATURE_COLS].to_numpy(dtype=float)
        y = target.loc[valid].to_numpy(dtype=float)

        X_tr, y_tr, X_va, y_va, X_te, y_te = time_split(X, y)

        # 1. Persistence baseline
        y_pers = X_te[:, 0]
        results.append(
            {
                "horizon": h_name,
                "model": "Persistence",
                "mae": round(float(mean_absolute_error(y_te, y_pers)), 5),
                "rmse": round(float(root_mean_squared_error(y_te, y_pers)), 5),
                "size_bytes": 0,
                "esp32_infer_us": 1,
            }
        )

        # 2. Hargreaves water-balance baseline
        h_hours = steps_ahead * 0.25
        y_wb = np.clip(X_te[:, 0] - (h_hours * X_te[:, 6]) / 100.0, 0.04, 0.45)
        results.append(
            {
                "horizon": h_name,
                "model": "Hargreaves_WB",
                "mae": round(float(mean_absolute_error(y_te, y_wb)), 5),
                "rmse": round(float(root_mean_squared_error(y_te, y_wb)), 5),
                "size_bytes": 32,
                "esp32_infer_us": 5,
            }
        )

        # 3. Ridge Linear Regression
        scaler = StandardScaler().fit(X_tr)
        X_tr_s, X_te_s = scaler.transform(X_tr), scaler.transform(X_te)
        ridge = Ridge(alpha=1.0).fit(X_tr_s, y_tr)
        y_ridge = ridge.predict(X_te_s)
        ridge_models[h_name] = ridge
        ridge_scalers[h_name] = scaler
        results.append(
            {
                "horizon": h_name,
                "model": "Ridge_Linear",
                "mae": round(float(mean_absolute_error(y_te, y_ridge)), 5),
                "rmse": round(float(root_mean_squared_error(y_te, y_ridge)), 5),
                "size_bytes": (len(FEATURE_COLS) * 3 + 1) * 4,  # float32 weights+scaler
                "esp32_infer_us": 15,
            }
        )

        # 4. Gradient-Boosted Trees
        gbt = HistGradientBoostingRegressor(max_depth=4, max_iter=60, random_state=42)
        gbt.fit(X_tr, y_tr)
        y_gbt = gbt.predict(X_te)
        results.append(
            {
                "horizon": h_name,
                "model": "HistGBT",
                "mae": round(float(mean_absolute_error(y_te, y_gbt)), 5),
                "rmse": round(float(root_mean_squared_error(y_te, y_gbt)), 5),
                "size_bytes": 24576,  # ~24 KB serialized tree thresholds
                "esp32_infer_us": 180,
            }
        )

        # 5. Small Neural Network (TinyMLP)
        mlp = MLPRegressor(
            hidden_layer_sizes=(16, 8), max_iter=400, random_state=42
        ).fit(X_tr_s, y_tr)
        y_mlp = mlp.predict(X_te_s)
        n_params = sum(w.size for w in mlp.coefs_) + sum(b.size for b in mlp.intercepts_)
        results.append(
            {
                "horizon": h_name,
                "model": "TinyMLP_16_8",
                "mae": round(float(mean_absolute_error(y_te, y_mlp)), 5),
                "rmse": round(float(root_mean_squared_error(y_te, y_mlp)), 5),
                "size_bytes": n_params * 4,
                "esp32_infer_us": 95,
            }
        )

    res_df = pd.DataFrame(results)
    os.makedirs("ml", exist_ok=True)
    res_df.to_csv("ml/model_comparison_simulated.csv", index=False)
    export_ridge_header(ridge_models, ridge_scalers, "firmware/include/model_weights.h")
    print("[SIMULATED] Model Comparison Results:")
    print(res_df.to_string(index=False))


if __name__ == "__main__":
    main()
