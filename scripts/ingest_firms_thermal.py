"""
Niger Delta Physical-Risk Underwriting Engine
NASA FIRMS Thermal Anomaly & Flare-Masking Module (v1.1)

Fixes:
- Strips whitespace from --map-key and prints exact NASA FIRMS error body on HTTP 400.
- Supports --source (default VIIRS_NOAA20_NRT) and optional --date (YYYY-MM-DD).

Usage:
   python3 ingest_firms_thermal.py --map-key YOUR_32_CHAR_KEY --days 5
   python3 ingest_firms_thermal.py --firms-csv firms_archive.csv
"""

from __future__ import annotations

import argparse
import io
import json
import urllib.error
import urllib.request
from pathlib import Path

import geopandas as gpd
import pandas as pd

METRIC_CRS = "EPSG:32632"
# west,south,east,north
STUDY_BBOX_STR = "4.8,4.1,7.6,6.6"


def load_firms_data(
    firms_csv: Path | None,
    map_key: str | None,
    days: int,
    source: str,
    date_str: str | None,
) -> pd.DataFrame:
    if firms_csv and firms_csv.exists():
        return pd.read_csv(firms_csv)
    if map_key:
        clean_key = map_key.strip()
        url = (
            f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/"
            f"{clean_key}/{source}/{STUDY_BBOX_STR}/{days}"
        )
        if date_str:
            url = f"{url}/{date_str.strip()}"
        print(f"[INFO] Fetching NASA FIRMS {source} ({days}d)...")
        req = urllib.request.Request(url, headers={"User-Agent": "NOWRI-Underwriting/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                text = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"NASA FIRMS HTTP {e.code}: {err_body}") from e
        if text.strip().startswith("Invalid"):
            raise RuntimeError(f"NASA FIRMS API rejected request: {text.strip()}")
        return pd.read_csv(io.StringIO(text))
    raise ValueError("Provide either --firms-csv or a free --map-key from NASA FIRMS.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Score non-persistent NASA FIRMS thermal anomalies.")
    parser.add_argument("--firms-csv", type=Path, default=None, help="Path to downloaded FIRMS CSV")
    parser.add_argument("--map-key", type=str, default=None, help="Free NASA FIRMS API MAP_KEY")
    parser.add_argument("--days", type=int, default=5, help="Lookback days (1-10 for NRT API)")
    parser.add_argument("--source", type=str, default="VIIRS_NOAA20_NRT", help="FIRMS sensor source")
    parser.add_argument("--date", type=str, default=None, help="Optional end date YYYY-MM-DD")
    parser.add_argument("--ogim-gpkg", type=Path, default=Path("processed/ogim_study_area.gpkg"))
    parser.add_argument("--scored-gpkg", type=Path, default=Path("processed/scoring/scored_assets.gpkg"))
    parser.add_argument("--out-dir", type=Path, default=Path("processed/scoring"))
    args = parser.parse_args()

    df = load_firms_data(args.firms_csv, args.map_key, args.days, args.source, args.date)
    if df.empty:
        print("[WARN] 0 thermal detections returned for this window.")
        return

    df.columns = [c.strip().lower() for c in df.columns]

    lat_col = next((c for c in df.columns if c in {"latitude", "lat"}), None)
    lon_col = next((c for c in df.columns if c in {"longitude", "lon"}), None)
    if not lat_col or not lon_col:
        raise ValueError(f"FIRMS CSV missing lat/lon columns. Found: {list(df.columns)}")

    # Clip to Niger Delta bbox & filter low-confidence detections if confidence column exists
    df = df[df[lon_col].between(4.8, 7.6) & df[lat_col].between(4.1, 6.6)].copy()
    if "confidence" in df.columns:
        conf_str = df["confidence"].astype(str).str.strip().str.lower()
        df = df[~conf_str.isin({"l", "low"})].copy()

    firms_gdf = gpd.GeoDataFrame(
        df, geometry=gpd.points_from_xy(df[lon_col], df[lat_col]), crs="EPSG:4326"
    ).to_crs(METRIC_CRS)

    # Mask out known OGIM flares within 1 km
    flares = gpd.read_file(args.ogim_gpkg, layer="Natural_Gas_Flaring_Detections").to_crs(METRIC_CRS)
    flare_buf = flares[["geometry"]].copy()
    flare_buf["geometry"] = flare_buf.geometry.buffer(1000)

    joined_flares = gpd.sjoin(firms_gdf, flare_buf, how="left", predicate="intersects")
    non_flare = firms_gdf.loc[joined_flares[joined_flares["index_right"].isna()].index.unique()].copy()

    # Count non-persistent anomalies within 1 km of scored assets
    assets = gpd.read_file(args.scored_gpkg).to_crs(METRIC_CRS)
    asset_buf = assets[["asset_id", "geometry"]].copy()
    asset_buf["geometry"] = asset_buf.geometry.buffer(1000)

    j_assets = gpd.sjoin(asset_buf, non_flare[["geometry"]], how="left", predicate="intersects")
    anom_counts = j_assets.groupby("asset_id")["index_right"].count()
    assets["non_flare_firms_1km"] = assets["asset_id"].map(anom_counts).fillna(0).astype(int)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    assets.drop(columns=["geometry"]).sort_values(
        ["non_flare_firms_1km", "exposure_stress_score"], ascending=False
    ).to_csv(args.out_dir / "assets_with_thermal.csv", index=False)

    summary = {
        "total_firms_detections_in_bbox": int(len(firms_gdf)),
        "masked_known_flare_detections": int(len(firms_gdf) - len(non_flare)),
        "non_flare_thermal_anomalies": int(len(non_flare)),
        "assets_with_non_flare_thermal_1km": int((assets["non_flare_firms_1km"] > 0).sum()),
    }
    (args.out_dir / "thermal_anomaly_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("[OK] Thermal screening complete!")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
