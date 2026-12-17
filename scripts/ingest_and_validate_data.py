"""
Niger Delta Physical-Risk Underwriting Engine
Data Ingestion, Provenance & QA Pipeline (v1.3)

Fixes & Improvements:
- Handles NOSDRA API state fields that use numeric/short codes instead of
  full state names (prevents wiping out all 6,643 valid bbox records).
- Decompresses gzip-encoded NOSDRA API responses automatically.
- Clips ALL layers from OGIM v3.1 GeoPackage when --ogim-layer is omitted.

Usage (Colab / Local):
    python3 ingest_and_validate_data.py \
        --nosdra raw/nosdra_api_export.json \
        --ogim OGIM_v3.1.gpkg \
        --start-date 2018-01-01 \
        --end-date 2025-12-31 \
        --out-dir processed
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import geopandas as gpd
import pandas as pd

TARGET_STATES = {"bayelsa", "rivers", "delta"}
NOSDRA_API_URL = "https://oilspillmonitor.ng/api/spill-data.php?dataset=nosdra&format=json"

# Approximate bounding box for Bayelsa, Rivers, and Delta States (EPSG:4326)
STUDY_BBOX = {
    "min_lon": 4.8,
    "max_lon": 7.6,
    "min_lat": 4.1,
    "max_lat": 6.6,
}


@dataclass(frozen=True)
class DatasetLicenseEntry:
    name: str
    license_name: str
    commercial_use_allowed: bool
    status: str
    attribution: str


LICENSE_REGISTER: List[DatasetLicenseEntry] = [
    DatasetLicenseEntry(
        name="OGIM v3.1",
        license_name="CC BY 4.0",
        commercial_use_allowed=True,
        status="CLEARED",
        attribution="Environmental Defense Fund (EDF) / MethaneSAT, OGIM v3.1",
    ),
    DatasetLicenseEntry(
        name="Copernicus Sentinel-1 GRD & Sentinel-2 L2A",
        license_name="EU Copernicus Sentinel Data Legal Notice",
        commercial_use_allowed=True,
        status="CLEARED",
        attribution="Copernicus Sentinel data [Year]",
    ),
    DatasetLicenseEntry(
        name="ERA5 Reanalysis",
        license_name="Copernicus License",
        commercial_use_allowed=True,
        status="CLEARED",
        attribution="Contains modified Copernicus Climate Change Service information [Year]",
    ),
    DatasetLicenseEntry(
        name="NASA FIRMS (VIIRS, MODIS)",
        license_name="CC0 / NASA Open Data",
        commercial_use_allowed=True,
        status="CLEARED",
        attribution="NASA FIRMS / Earthdata",
    ),
    DatasetLicenseEntry(
        name="ESA WorldCover",
        license_name="CC BY 4.0",
        commercial_use_allowed=True,
        status="CLEARED",
        attribution="© ESA WorldCover project [Year]",
    ),
    DatasetLicenseEntry(
        name="JRC Global Surface Water",
        license_name="Copernicus Open Access Policy",
        commercial_use_allowed=True,
        status="CLEARED",
        attribution="EC JRC / Google",
    ),
    DatasetLicenseEntry(
        name="HydroRIVERS v1.0",
        license_name="HydroSHEDS Data License",
        commercial_use_allowed=True,
        status="CLEARED",
        attribution="Lehner & Grill (2013), HydroSHEDS",
    ),
    DatasetLicenseEntry(
        name="NOSDRA Oil Spill Monitor",
        license_name="Unverified Public Portal",
        commercial_use_allowed=False,
        status="TO_VERIFY",
        attribution="NOSDRA Nigeria (oilspillmonitor.ng)",
    ),
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def maybe_decompress_gzip(raw_bytes: bytes) -> bytes:
    if raw_bytes[:2] == b"\x1f\x8b":
        return gzip.decompress(raw_bytes)
    return raw_bytes


def fetch_nosdra_json(dest_path: Path) -> Path:
    """Perform a single polite GET request to the public NOSDRA JSON endpoint."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(
        NOSDRA_API_URL,
        headers={
            "User-Agent": "NOWRI-Validation-Research/1.0 (polite-single-fetch)",
            "Accept-Encoding": "gzip, identity",
        },
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        raw_bytes = resp.read()
        if resp.headers.get("Content-Encoding", "").lower() == "gzip" or raw_bytes[:2] == b"\x1f\x8b":
            raw_bytes = gzip.decompress(raw_bytes)
    dest_path.write_bytes(raw_bytes)
    return dest_path


def load_nosdra_table(path: Path) -> pd.DataFrame:
    raw_bytes = maybe_decompress_gzip(path.read_bytes())
    if path.suffix.lower() == ".json":
        text = raw_bytes.decode("utf-8", errors="replace")
        raw = json.loads(text)
        if isinstance(raw, dict):
            for key in ("data", "incidents", "records", "results"):
                if key in raw and isinstance(raw[key], list):
                    return pd.DataFrame(raw[key])
            return pd.DataFrame([raw])
        return pd.DataFrame(raw)
    return pd.read_csv(pd.io.common.BytesIO(raw_bytes))


def assign_size_class(barrels: Optional[float]) -> str:
    if pd.isna(barrels):
        return "unknown"
    val = float(barrels)
    if val < 1.0:
        return "<1_bbl"
    if val < 10.0:
        return "1_to_10_bbl"
    if val <= 100.0:
        return "10_to_100_bbl"
    return ">100_bbl"


def clean_nosdra_records(
    data_path: Path,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> tuple[gpd.GeoDataFrame, Dict]:
    """Load, date-filter, clean, deduplicate, and QA NOSDRA Oil Spill Monitor exports."""
    df = load_nosdra_table(data_path)
    raw_count = len(df)

    # Normalize column names for resilient mapping
    df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]

    # Exclude invalid records if status column is present
    status_col = next((c for c in df.columns if c == "status"), None)
    dropped_invalid = 0
    if status_col:
        before_status = len(df)
        df = df[df[status_col].astype(str).str.strip().str.lower() != "invalid"].copy()
        dropped_invalid = before_status - len(df)

    # Date filtering (prefer incident_date, fallback to report_date)
    inc_date_col = next((c for c in df.columns if "incident_date" in c or "incidentdate" in c), None)
    rep_date_col = next((c for c in df.columns if "report_date" in c or "reportdate" in c), None)
    date_col = inc_date_col or rep_date_col
    dropped_outside_dates = 0
    if date_col and (start_date or end_date):
        before_date = len(df)
        parsed_dates = pd.to_datetime(df[date_col], errors="coerce", utc=True).dt.tz_localize(None)
        if rep_date_col and inc_date_col:
            rep_parsed = pd.to_datetime(df[rep_date_col], errors="coerce", utc=True).dt.tz_localize(None)
            parsed_dates = parsed_dates.fillna(rep_parsed)
        mask = pd.Series(True, index=df.index)
        if start_date:
            mask &= parsed_dates >= pd.Timestamp(start_date)
        if end_date:
            mask &= parsed_dates <= pd.Timestamp(end_date)
        df = df[mask].copy()
        dropped_outside_dates = before_date - len(df)

    lat_col = next((c for c in df.columns if "lat" in c), None)
    lon_col = next((c for c in df.columns if "lon" in c), None)
    if not lat_col or not lon_col:
        raise ValueError(f"NOSDRA file must contain latitude and longitude columns. Found: {list(df.columns)}")

    # Coerce coordinates and drop unusable rows
    df[lat_col] = pd.to_numeric(df[lat_col], errors="coerce")
    df[lon_col] = pd.to_numeric(df[lon_col], errors="coerce")
    valid_coords = df.dropna(subset=[lat_col, lon_col]).copy()
    dropped_missing_coords = len(df) - len(valid_coords)

    # Filter to study area bounding box
    in_bbox = valid_coords[
        (valid_coords[lon_col].between(STUDY_BBOX["min_lon"], STUDY_BBOX["max_lon"]))
        & (valid_coords[lat_col].between(STUDY_BBOX["min_lat"], STUDY_BBOX["max_lat"]))
    ].copy()
    dropped_outside_bbox = len(valid_coords) - len(in_bbox)

    # Optional state filter ONLY if text state names actually appear in the column
    state_col = next((c for c in in_bbox.columns if "state" in c), None)
    state_text_filter_applied = False
    if state_col:
        state_norm = in_bbox[state_col].astype(str).str.lower()
        state_mask = state_norm.apply(lambda s: any(st in s for st in TARGET_STATES))
        if state_mask.any():
            in_bbox = in_bbox[state_mask].copy()
            state_text_filter_applied = True

    # Flag low-precision or repeated coordinates
    in_bbox["coord_pair"] = (
        in_bbox[lat_col].round(5).astype(str) + "," + in_bbox[lon_col].round(5).astype(str)
    )
    coord_counts = in_bbox["coord_pair"].value_counts()
    in_bbox["flag_repeated_coord"] = in_bbox["coord_pair"].map(coord_counts) > 1

    # Deduplicate exact incident numbers if present
    inc_col = next(
        (c for c in in_bbox.columns if "incident_number" in c or "incidentnumber" in c or c == "id"),
        None,
    )
    before_dedup = len(in_bbox)
    if inc_col:
        in_bbox = in_bbox.drop_duplicates(subset=[inc_col]).copy()
    dropped_duplicates = before_dedup - len(in_bbox)

    # Size class bucketing
    qty_col = next(
        (c for c in in_bbox.columns if "estimated_quantity" in c or "estimatedquantity" in c or "quantity" in c),
        None,
    )
    if qty_col:
        in_bbox[qty_col] = pd.to_numeric(in_bbox[qty_col], errors="coerce")
        in_bbox["size_class"] = in_bbox[qty_col].apply(assign_size_class)
    else:
        in_bbox["size_class"] = "unknown"

    gdf = gpd.GeoDataFrame(
        in_bbox,
        geometry=gpd.points_from_xy(in_bbox[lon_col], in_bbox[lat_col]),
        crs="EPSG:4326",
    )

    qa_summary = {
        "source_file": str(data_path),
        "source_sha256": sha256_file(data_path),
        "date_filter": {"start_date": start_date, "end_date": end_date},
        "state_text_filter_applied": state_text_filter_applied,
        "raw_records": raw_count,
        "dropped_invalid_status": dropped_invalid,
        "dropped_outside_dates": dropped_outside_dates,
        "dropped_missing_coords": dropped_missing_coords,
        "dropped_outside_bbox": dropped_outside_bbox,
        "dropped_duplicates": dropped_duplicates,
        "cleaned_records": len(gdf),
        "flagged_repeated_coords": int(gdf["flag_repeated_coord"].sum()),
        "size_class_counts": gdf["size_class"].value_counts().to_dict(),
    }
    return gdf, qa_summary


def list_gpkg_layers(gpkg_path: Path) -> List[str]:
    try:
        import pyogrio
        return [str(row[0]) for row in pyogrio.list_layers(gpkg_path)]
    except Exception:
        import fiona
        return list(fiona.listlayers(gpkg_path))


def load_and_save_ogim_study_area(
    gpkg_path: Path, out_gpkg: Path, target_layer: Optional[str] = None
) -> Dict[str, int]:
    """Load all (or specified) OGIM GeoPackage layers, clip to study bbox, and save."""
    bbox = (
        STUDY_BBOX["min_lon"],
        STUDY_BBOX["min_lat"],
        STUDY_BBOX["max_lon"],
        STUDY_BBOX["max_lat"],
    )
    layers = [target_layer] if target_layer else list_gpkg_layers(gpkg_path)
    layer_counts: Dict[str, int] = {}

    if out_gpkg.exists():
        out_gpkg.unlink()

    for lyr in layers:
        gdf = gpd.read_file(gpkg_path, layer=lyr, bbox=bbox)
        if len(gdf) == 0:
            continue
        if gdf.crs is None:
            gdf = gdf.set_crs("EPSG:4326")
        elif gdf.crs.to_epsg() != 4326:
            gdf = gdf.to_crs("EPSG:4326")
        gdf.to_file(out_gpkg, layer=lyr, driver="GPKG")
        layer_counts[lyr] = len(gdf)
        print(f"  - OGIM layer '{lyr}': {len(gdf)} features")

    return layer_counts


def write_data_card(
    out_dir: Path, nosdra_qa: Optional[Dict], ogim_counts: Optional[Dict[str, int]]
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    card = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "study_area": "Bayelsa, Rivers, and Delta States, Nigeria",
        "study_bbox_epsg4326": STUDY_BBOX,
        "license_register": [asdict(entry) for entry in LICENSE_REGISTER],
        "nosdra_qa": nosdra_qa,
        "ogim_layers_in_bbox": ogim_counts,
        "ogim_total_features_in_bbox": sum(ogim_counts.values()) if ogim_counts else 0,
    }
    card_path = out_dir / "data_card.json"
    card_path.write_text(json.dumps(card, indent=2), encoding="utf-8")
    return card_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest and QA Niger Delta underwriting datasets.")
    parser.add_argument("--nosdra", type=Path, help="Path to NOSDRA CSV or JSON export")
    parser.add_argument(
        "--fetch-nosdra-api",
        action="store_true",
        help="Politely fetch NOSDRA JSON directly from the public API endpoint",
    )
    parser.add_argument("--start-date", type=str, default="2018-01-01", help="Filter start date (YYYY-MM-DD)")
    parser.add_argument("--end-date", type=str, default="2025-12-31", help="Filter end date (YYYY-MM-DD)")
    parser.add_argument("--ogim", type=Path, help="Path to OGIM v3.1 GeoPackage (.gpkg)")
    parser.add_argument("--ogim-layer", type=str, default=None, help="Optional single OGIM layer name")
    parser.add_argument("--out-dir", type=Path, default=Path("./data/processed"))
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    nosdra_qa = None
    ogim_counts = None

    nosdra_path = args.nosdra
    if args.fetch_nosdra_api and not nosdra_path:
        raw_api_path = args.out_dir.parent / "raw" / "nosdra_api_export.json"
        print(f"[INFO] Fetching NOSDRA JSON from {NOSDRA_API_URL} ...")
        nosdra_path = fetch_nosdra_json(raw_api_path)
        print(f"[OK] Saved raw API snapshot to {nosdra_path}")

    if nosdra_path and nosdra_path.exists():
        nosdra_gdf, nosdra_qa = clean_nosdra_records(
            nosdra_path, start_date=args.start_date, end_date=args.end_date
        )
        nosdra_gdf.to_file(args.out_dir / "nosdra_cleaned.gpkg", driver="GPKG")
        print(f"[OK] NOSDRA cleaned: {nosdra_qa['cleaned_records']} / {nosdra_qa['raw_records']} records")

    if args.ogim and args.ogim.exists():
        print(f"[INFO] Clipping OGIM layers from {args.ogim} ...")
        ogim_counts = load_and_save_ogim_study_area(
            args.ogim, args.out_dir / "ogim_study_area.gpkg", target_layer=args.ogim_layer
        )
        print(f"[OK] OGIM total features in study bbox: {sum(ogim_counts.values())}")

    card_path = write_data_card(args.out_dir, nosdra_qa, ogim_counts)
    print(f"[OK] Wrote provenance & license data card to {card_path}")


if __name__ == "__main__":
    main()
