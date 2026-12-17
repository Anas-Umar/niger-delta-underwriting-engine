"""
Niger Delta Physical-Risk Underwriting Engine
Analysis B: Spatial-Block Cross-Validated Logistic Regression (v1.0)

Tests NOWRI Validation Protocol Section 10:
"After accounting for how much infrastructure exists, are reported incidents
more likely near mapped rivers?"

- Cases: OGIM physical assets with >= 1 cleaned NOSDRA incident within 1 km.
- Controls: OGIM physical assets with 0 NOSDRA incidents within 1 km.
- Covariates: log1p(dist_to_river_m), nearest_stream_order, nearby_assets_5km,
  and asset_layer fixed effects.
- Validation: 5-fold Spatial Block Cross-Validation (25 km x 25 km UTM grid).

Usage (Colab / Local):
    python3 analysis_b_logistic.py \
        --scored-gpkg processed/scoring/scored_assets.gpkg \
        --out-dir processed/scoring
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupKFold
from sklearn.preprocessing import StandardScaler

BLOCK_SIZE_M = 25_000.0  # 25 km spatial blocks in EPSG:32632


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Analysis B spatial-block logistic regression.")
    parser.add_argument("--scored-gpkg", type=Path, default=Path("processed/scoring/scored_assets.gpkg"))
    parser.add_argument("--out-dir", type=Path, default=Path("processed/scoring"))
    args = parser.parse_args()

    gdf = gpd.read_file(args.scored_gpkg)
    if gdf.crs is None or gdf.crs.to_epsg() != 32632:
        gdf = gdf.to_crs("EPSG:32632")

    # Binary outcome: >=1 incident within 1 km
    gdf["has_incident_1km"] = (gdf["nosdra_incidents_1km"] > 0).astype(int)

    # 25 km spatial block IDs
    bx = (gdf.geometry.x // BLOCK_SIZE_M).astype(int)
    by = (gdf.geometry.y // BLOCK_SIZE_M).astype(int)
    gdf["spatial_block"] = bx.astype(str) + "_" + by.astype(str)

    # Feature matrix
    df = pd.DataFrame({
        "log_river_dist": np.log1p(gdf["dist_to_river_m"].fillna(gdf["dist_to_river_m"].median())),
        "stream_order": gdf["nearest_stream_order"].fillna(1.0),
        "nearby_assets_5km": gdf["nearby_assets_5km"].fillna(0.0),
    })
    layer_dummies = pd.get_dummies(gdf["asset_layer"], prefix="layer", drop_first=True, dtype=float)
    X = pd.concat([df, layer_dummies], axis=1)
    y = gdf["has_incident_1km"].values
    groups = gdf["spatial_block"].values

    # 5-fold Spatial Block Cross-Validation
    n_blocks = len(np.unique(groups))
    n_splits = min(5, n_blocks)
    gkf = GroupKFold(n_splits=n_splits)

    oof_preds = np.zeros(len(y))
    fold_aucs = []
    for train_idx, test_idx in gkf.split(X, y, groups):
        scaler = StandardScaler()
        X_tr = scaler.fit_transform(X.iloc[train_idx])
        X_te = scaler.transform(X.iloc[test_idx])
        clf = LogisticRegression(max_iter=1000, C=1.0)
        clf.fit(X_tr, y[train_idx])
        preds = clf.predict_proba(X_te)[:, 1]
        oof_preds[test_idx] = preds
        if len(np.unique(y[test_idx])) > 1:
            fold_aucs.append(float(roc_auc_score(y[test_idx], preds)))

    overall_cv_auc = float(roc_auc_score(y, oof_preds)) if len(np.unique(y)) > 1 else None

    # Full-sample standardized fit + bootstrap 95% CIs for odds ratios
    scaler_full = StandardScaler()
    X_full = scaler_full.fit_transform(X)
    clf_full = LogisticRegression(max_iter=1000, C=1.0)
    clf_full.fit(X_full, y)

    rng = np.random.default_rng(42)
    boot_coefs = []
    for _ in range(300):
        idx = rng.integers(0, len(y), size=len(y))
        if len(np.unique(y[idx])) < 2:
            continue
        m = LogisticRegression(max_iter=1000, C=1.0).fit(X_full[idx], y[idx])
        boot_coefs.append(m.coef_[0])
    boot_arr = np.array(boot_coefs)

    coef_summary = {}
    for i, col in enumerate(X.columns):
        beta = float(clf_full.coef_[0][i])
        lo, hi = np.percentile(boot_arr[:, i], [2.5, 97.5])
        coef_summary[col] = {
            "std_log_odds": round(beta, 4),
            "odds_ratio_per_1sd": round(float(np.exp(beta)), 4),
            "or_ci95_low": round(float(np.exp(lo)), 4),
            "or_ci95_high": round(float(np.exp(hi)), 4),
            "significant_95": bool((lo > 0 and hi > 0) or (lo < 0 and hi < 0)),
        }

    river_sig = coef_summary["log_river_dist"]["significant_95"]
    river_or = coef_summary["log_river_dist"]["odds_ratio_per_1sd"]
    verdict = (
        f"River distance remains statistically significant after controls (OR={river_or} per +1 SD log-dist)."
        if river_sig
        else f"River distance is NOT statistically significant after controlling for facility density & class (OR={river_or}). Retire naive river-distance risk tiers."
    )

    results = {
        "n_assets": int(len(y)),
        "n_cases_with_incident_1km": int(y.sum()),
        "n_controls": int(len(y) - y.sum()),
        "n_spatial_blocks_25km": int(n_blocks),
        "spatial_cv_roc_auc": round(overall_cv_auc, 4) if overall_cv_auc else None,
        "fold_aucs": [round(a, 4) for a in fold_aucs],
        "standardized_odds_ratios": coef_summary,
        "verdict": verdict,
    }

    args.out_dir.mkdir(parents=True, exist_ok=True)
    out_path = args.out_dir / "analysis_b_results.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print("[OK] Analysis B complete!")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
