"""
Niger Delta Physical-Risk Underwriting Engine
Spatial Exposure & Asset Stress Scoring Pipeline (v1.0)

Computes deterministic, auditable underwriting risk scores (0-100) for every
physical OGIM v3.1 asset in Bayelsa, Rivers, and Delta States using:
1. HydroRIVERS v1.0 proximity & Strahler stream order (0-35 pts)
2. Asset class & 5 km infrastructure density (0-25 pts)
3. OGIM flaring proximity within 2 km (0-20 pts)
4. Cleaned 2018-2025 NOSDRA incident history within 1 km / 2 km (0-20 pts)

Also computes Analysis B baseline stats: river proximity of NOSDRA spill
locations vs. underlying OGIM infrastructure.

Usage (Colab / Local):
    python3 score_asset_exposure.py \
        --ogim-gpkg processed/ogim_study_area.gpkg \
        --nosdra-gpkg processed/nosdra_cleaned.gpkg \
        --hydrorivers HydroRIVERS_v10_af.shp \
        --out-dir processed/scoring
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, List

import geopandas as gpd
import numpy as np
import pandas as pd

# UTM Zone 32N (meters) for Niger Delta
METRIC_CRS = "EPSG:32632"

STUDY_BBOX_4326 = (4.8, 4.1, 7.6, 6.6)

# Physical asset layers to score (excludes basin/field polygons and flare points)
ASSET_LAYERS: Dict[str, int] = {
    "Crude_Oil_Refineries": 15,
    "Petroleum_Terminals": 13,
    "Oil_and_Natural_Gas_Pipelines": 12,
    "Gathering_and_Processing": 12,
    "Stations_Other": 10,
    "LNG_Facilities": 10,
    "Offshore_Platforms": 9,
    "Oil_and_Natural_Gas_Wells": 8,
}


def load_physical_assets(ogim_gpkg: Path) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Load physical OGIM asset layers and the flaring layer in METRIC_CRS."""
    import pyogrio

    available = {str(row[0]) for row in pyogrio.list_layers(ogim_gpkg)}
    frames: List[gpd.GeoDataFrame] = []

    for lyr, base_weight in ASSET_LAYERS.items():
        if lyr not in available:
            continue
        gdf = gpd.read_file(ogim_gpkg, layer=lyr).to_crs(METRIC_CRS)
        if len(gdf) == 0:
            continue
        name_col = next(
            (c for c in gdf.columns if c.lower() in {"facility_name", "fac_name", "name", "field_name"}),
            None,
        )
        op_col = next((c for c in gdf.columns if c.lower() in {"operator", "company"}), None)
        out = gpd.GeoDataFrame(
            {
                "asset_id": [f"{lyr}_{i}" for i in range(len(gdf))],
                "asset_layer": lyr,
                "asset_name": gdf[name_col].astype(str) if name_col else lyr,
                "operator": gdf[op_col].astype(str) if op_col else "Unknown",
                "base_class_weight": base_weight,
                "geometry": gdf.geometry,
            },
            crs=METRIC_CRS,
        )
        frames.append(out)

    if not frames:
        raise ValueError("No physical asset layers found in ogim_study_area.gpkg.")

    assets = pd.concat(frames, ignore_index=True)
    assets_gdf = gpd.GeoDataFrame(assets, geometry="geometry", crs=METRIC_CRS)

    # Representative point for distance/buffer operations (handles LineStrings cleanly)
    assets_gdf["rep_geom"] = assets_gdf.geometry.representative_point()

    flares_gdf = gpd.GeoDataFrame(columns=["geometry"], geometry="geometry", crs=METRIC_CRS)
    if "Natural_Gas_Flaring_Detections" in available:
        flares_gdf = gpd.read_file(ogim_gpkg, layer="Natural_Gas_Flaring_Detections").to_crs(METRIC_CRS)

    return assets_gdf, flares_gdf


def compute_hydro_score(dist_m: float, stream_order: float) -> float:
    """0-35 pts: closer to higher-order river = higher hydrological exposure."""
    if pd.isna(dist_m):
        return 0.0
    if dist_m <= 250:
        prox_pts = 25.0
    elif dist_m <= 500:
        prox_pts = 20.0
    elif dist_m <= 1000:
        prox_pts = 15.0
    elif dist_m <= 2500:
        prox_pts = 8.0
    elif dist_m <= 5000:
        prox_pts = 3.0
    else:
        prox_pts = 0.0

    # Stream order bonus (0-10 pts, Strahler order typically 1..8)
    ord_val = 1.0 if pd.isna(stream_order) else float(stream_order)
    order_pts = min(10.0, max(0.0, (ord_val - 1.0) * 2.0))
    return round(min(35.0, prox_pts + order_pts), 2)


def assign_risk_band(score: float) -> str:
    if score >= 70:
        return "High"
    if score >= 50:
        return "Elevated"
    if score >= 30:
        return "Moderate"
    return "Low"


def score_assets(
    ogim_gpkg: Path,
    nosdra_gpkg: Path,
    hydrorivers_path: Path,
    out_dir: Path,
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    print("[INFO] Loading OGIM physical assets & flares...")
    assets, flares = load_physical_assets(ogim_gpkg)
    asset_pts = gpd.GeoDataFrame(
        assets.drop(columns=["geometry"]).rename(columns={"rep_geom": "geometry"}),
        geometry="geometry",
        crs=METRIC_CRS,
    )

    print("[INFO] Loading NOSDRA cleaned incidents...")
    nosdra = gpd.read_file(nosdra_gpkg).to_crs(METRIC_CRS)

    print("[INFO] Loading & clipping HydroRIVERS...")
    rivers = gpd.read_file(hydrorivers_path, bbox=STUDY_BBOX_4326).to_crs(METRIC_CRS)
    ord_col = next((c for c in rivers.columns if c.upper() == "ORD_STRA"), None)

    # 1. Nearest river distance for each asset
    river_cols = ["geometry"] + ([ord_col] if ord_col else [])
    nearest_river = gpd.sjoin_nearest(
        asset_pts[["asset_id", "geometry"]],
        rivers[river_cols],
        how="left",
        distance_col="dist_to_river_m",
    ).drop_duplicates(subset=["asset_id"])

    asset_pts = asset_pts.merge(
        nearest_river[["asset_id", "dist_to_river_m"] + ([ord_col] if ord_col else [])],
        on="asset_id",
        how="left",
    )
    if ord_col:
        asset_pts = asset_pts.rename(columns={ord_col: "nearest_stream_order"})
    else:
        asset_pts["nearest_stream_order"] = np.nan

    asset_pts["hydro_exposure_pts"] = [
        compute_hydro_score(d, o)
        for d, o in zip(asset_pts["dist_to_river_m"], asset_pts["nearest_stream_order"])
    ]

    # 2. 5 km infrastructure density + class weight (0-25 pts)
    buf_5km = asset_pts[["asset_id", "geometry"]].copy()
    buf_5km["geometry"] = buf_5km.geometry.buffer(5000)
    joined_5km = gpd.sjoin(buf_5km, asset_pts[["asset_id", "geometry"]], how="left", predicate="intersects")
    density_counts = joined_5km.groupby("asset_id_left")["asset_id_right"].nunique() - 1
    asset_pts["nearby_assets_5km"] = asset_pts["asset_id"].map(density_counts).fillna(0).astype(int)
    asset_pts["infra_density_pts"] = (
        asset_pts["base_class_weight"] + np.minimum(10.0, asset_pts["nearby_assets_5km"] * 0.4)
    ).clip(upper=25.0).round(2)

    # 3. OGIM flare proximity within 2 km (0-20 pts)
    if len(flares) > 0:
        buf_2km = asset_pts[["asset_id", "geometry"]].copy()
        buf_2km["geometry"] = buf_2km.geometry.buffer(2000)
        joined_flares = gpd.sjoin(buf_2km, flares[["geometry"]], how="left", predicate="intersects")
        flare_counts = joined_flares.groupby("asset_id")["index_right"].count()
        asset_pts["flares_within_2km"] = asset_pts["asset_id"].map(flare_counts).fillna(0).astype(int)
    else:
        asset_pts["flares_within_2km"] = 0
    asset_pts["flare_proximity_pts"] = np.minimum(20.0, asset_pts["flares_within_2km"] * 5.0).round(2)

    # 4. NOSDRA 2018-2025 incident counts within 1 km and 2 km (0-20 pts)
    buf_1km = asset_pts[["asset_id", "geometry"]].copy()
    buf_1km["geometry"] = buf_1km.geometry.buffer(1000)
    j1 = gpd.sjoin(buf_1km, nosdra[["geometry"]], how="left", predicate="intersects")
    c1 = j1.groupby("asset_id")["index_right"].count()

    buf_2km_inc = asset_pts[["asset_id", "geometry"]].copy()
    buf_2km_inc["geometry"] = buf_2km_inc.geometry.buffer(2000)
    j2 = gpd.sjoin(buf_2km_inc, nosdra[["geometry"]], how="left", predicate="intersects")
    c2 = j2.groupby("asset_id")["index_right"].count()

    asset_pts["nosdra_incidents_1km"] = asset_pts["asset_id"].map(c1).fillna(0).astype(int)
    asset_pts["nosdra_incidents_2km"] = asset_pts["asset_id"].map(c2).fillna(0).astype(int)
    asset_pts["incident_history_pts"] = np.minimum(
        20.0, asset_pts["nosdra_incidents_1km"] * 4.0 + (asset_pts["nosdra_incidents_2km"] - asset_pts["nosdra_incidents_1km"]) * 1.5
    ).round(2)

    # Composite Exposure & Stress Score (0-100)
    asset_pts["exposure_stress_score"] = (
        asset_pts["hydro_exposure_pts"]
        + asset_pts["infra_density_pts"]
        + asset_pts["flare_proximity_pts"]
        + asset_pts["incident_history_pts"]
    ).clip(upper=100.0).round(2)
    asset_pts["risk_band"] = asset_pts["exposure_stress_score"].apply(assign_risk_band)

    # Export scored table (CSV + GeoPackage)
    scored_df = asset_pts.drop(columns=["geometry"]).sort_values(
        "exposure_stress_score", ascending=False
    )
    scored_df.to_csv(out_dir / "scored_assets.csv", index=False)
    scored_df.head(25).to_csv(out_dir / "top_25_exposed_assets.csv", index=False)
    asset_pts.to_file(out_dir / "scored_assets.gpkg", driver="GPKG")

    # Analysis B sanity check: NOSDRA river proximity vs OGIM asset river proximity
    nosdra_river = gpd.sjoin_nearest(
        nosdra[["geometry"]], rivers[["geometry"]], how="left", distance_col="dist_to_river_m"
    )
    summary = {
        "total_scored_assets": int(len(scored_df)),
        "risk_band_counts": scored_df["risk_band"].value_counts().to_dict(),
        "mean_exposure_score": round(float(scored_df["exposure_stress_score"].mean()), 2),
        "analysis_b_river_proximity": {
            "ogim_assets_median_river_dist_m": round(float(asset_pts["dist_to_river_m"].median()), 1),
            "ogim_assets_pct_within_500m": round(float((asset_pts["dist_to_river_m"] <= 500).mean() * 100), 1),
            "nosdra_spills_median_river_dist_m": round(float(nosdra_river["dist_to_river_m"].median()), 1),
            "nosdra_spills_pct_within_500m": round(float((nosdra_river["dist_to_river_m"] <= 500).mean() * 100), 1),
        },
        "top_5_asset_layers_by_mean_score": (
            scored_df.groupby("asset_layer")["exposure_stress_score"].mean().round(2).sort_values(ascending=False).to_dict()
        ),
    }
    (out_dir / "portfolio_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("[OK] Scoring complete!")
    print(json.dumps(summary, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Score Niger Delta OGIM assets against HydroRIVERS and NOSDRA.")
    parser.add_argument("--ogim-gpkg", type=Path, default=Path("processed/ogim_study_area.gpkg"))
    parser.add_argument("--nosdra-gpkg", type=Path, default=Path("processed/nosdra_cleaned.gpkg"))
    parser.add_argument("--hydrorivers", type=Path, required=True, help="Path to HydroRIVERS_v10_af.shp")
    parser.add_argument("--out-dir", type=Path, default=Path("processed/scoring"))
    args = parser.parse_args()
    score_assets(args.ogim_gpkg, args.nosdra_gpkg, args.hydrorivers, args.out_dir)


if __name__ == "__main__":
    main()
