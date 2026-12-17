# Niger Delta Physical-Risk Underwriting Engine

  [Spatial CV ROC-AUC](https://www.google.com/search?q=https%3A%2F%2Fgithub.com%2FAnas-Umar%2Fniger-delta-underwriting-engine%2Fblob%2Fmain%2Fdocs%2Fniger_delta_exposed_infrastructure_index.html) 

Reproducible, open-data physical-risk screening and spatial validation pipeline for energy infrastructure across Bayelsa, Rivers, and Delta States, Nigeria (2018–2025).

Built on a **\$0 software and data budget** using commercially cleared public datasets, explicit provenance checksums, and spatially cross-validated statistical testing—designed for infrastructure lenders, energy reinsurers, and parametric insurers.

## Key Verified Results (v1.2 · December 16, 2026)

* **Scored Assets:** 599 physical OGIM v3.1 facilities (out of 1,288 regional features in the bounding box `4.8°E–7.6°E, 4.1°N–6.6°N`)
  * Risk bands: **29 High** (≥ 70), **179 Elevated** (50–69), **189 Moderate** (30–49), **202 Low** (< 30) · Mean score: **39.04 / 100**
* **Reference Incidents:** 6,618 cleaned NOSDRA Oil Spill Monitor records (filtered from 21,047 raw records, 2018–2025)
* **River Proximity Skew:** Reported spills occur at a median distance of **648.6 m** from mapped HydroRIVERS reaches versus **841.2 m** for physical infrastructure (**41.3%** vs. **31.7%** within 500 m)
* **Analysis B Spatial-Block Validation (25 km × 25 km grid, 89 blocks):**
  * 5-fold spatial-block CV **ROC-AUC = 0.8353** (323 assets with ≥ 1 incident within 1 km; 276 controls)
  * Log river distance (+1 SD): **OR = 0.5044** (95% CI: 0.3682–0.6543, statistically significant)
  * 5 km facility density (+1 SD): **OR = 2.2089** (95% CI: 1.6897–3.1874, statistically significant)
  * Strahler stream order (+1 SD): **OR = 0.9591** (95% CI: 0.7964–1.1796, not significant)
* **Live Thermal Screening (5-day NASA FIRMS VIIRS NOAA-20):**
  * **884** total detections → **478** masked as known OGIM flares (54.1%) → **406** non-flare anomalies → **2** physical assets flagged within 1 km

## Repository Structure

```text
niger-delta-underwriting-engine/
├── README.md
├── docs/
│   ├── niger_delta_risk_scoring_spec.md
│   └── niger_delta_exposed_infrastructure_index.html
├── scripts/
│   ├── ingest_and_validate_data.py    # v1.3: gzip NOSDRA fetch, QA, OGIM v3.1 clip
│   ├── score_asset_exposure.py        # v1.0: 0–100 deterministic score + HydroRIVERS
│   ├── ingest_firms_thermal.py        # v1.1: NASA FIRMS fetch + flare masking
│   └── analysis_b_logistic.py         # v1.0: 5-fold spatial-block logistic regression
├── data/                              # Gitignored raw/processed outputs & checksums
│   ├── raw/
│   └── processed/
└── requirements.txt
```

## Quick Start

```bash
pip install -r requirements.txt

# 1. Ingest & QA NOSDRA (2018-2025) + OGIM v3.1
python3 scripts/ingest_and_validate_data.py \
    --fetch-nosdra-api \
    --ogim data/raw/OGIM_v3.1.gpkg \
    --start-date 2018-01-01 \
    --end-date 2025-12-31 \
    --out-dir data/processed

# 2. Compute deterministic 0-100 exposure & stress scores
python3 scripts/score_asset_exposure.py \
    --ogim-gpkg data/processed/ogim_study_area.gpkg \
    --nosdra-gpkg data/processed/nosdra_cleaned.gpkg \
    --hydrorivers data/raw/HydroRIVERS_v10_af_shp/HydroRIVERS_v10_af.shp \
    --out-dir data/processed/scoring

# 3. Screen live 5-day NASA FIRMS thermal anomalies (requires free MAP_KEY)
python3 scripts/ingest_firms_thermal.py \
    --map-key YOUR_FREE_MAP_KEY \
    --days 5

# 4. Run Analysis B spatial-block cross-validation
python3 scripts/analysis_b_logistic.py \
    --scored-gpkg data/processed/scoring/scored_assets.gpkg \
    --out-dir data/processed/scoring
```

## Data & Commercial-Use License Register

| Dataset | Role | Commercial Use |
| :--- | :--- | :--- |
| **OGIM v3.1** (EDF / MethaneSAT) | Asset inventory & flare layer | Cleared — CC BY 4.0 |
| **HydroRIVERS v1.0** (HydroSHEDS) | River network & stream order | Cleared — Commercial OK (database only) |
| **NASA FIRMS** (VIIRS NOAA-20/21, MODIS) | Active thermal anomalies | Cleared — CC0 / Public Domain |
| **Copernicus Sentinel-1/2 & ERA5** | Future SAR/optical validation | Cleared — Copernicus Open Access |
| **ESA WorldCover & JRC GSW** | Land/water context | Cleared — CC BY 4.0 / Copernicus |
| **NOSDRA Oil Spill Monitor** | Incident reference validation | Pending written confirmation (`oilspillalerts@nosdra.gov.ng`) |
| **VIIRS Nightfire (EOG)** | *Excluded* | Blocked (CC BY-NC 4.0 / paid subscription) |

## Safety, Legal & Methodological Guardrails

* **No operator attribution in public outputs:** Never name operators or allege liability/causation without formal legal review.
* **No sensitive coordinates:** Do not publish coordinates of suspected illegal refining sites or anything that could endanger local communities.
* **Upstream registry QA:** Some onshore pipeline rights-of-way appear under OGIM's `Offshore_Platforms` layer; manual QA flags must accompany automated scores.
* **No unvalidated claims:** Do not market satellite spill-detection accuracy until human-audited precision and null-baseline criteria pass.
* **Known limitation:** NOSDRA records carry reporting-access bias; river-proximity odds reflect *reported* incidents and should not be treated as causal failure rates without ground verification.

## Author & Contact

**Anas Umar Aliyu**\
For commercial pre-deal Asset & Corridor Stress Dossiers, reach out on [LinkedIn](https://www.linkedin.com/in/anas-umar-aliyu/) or open an issue on [GitHub](https://github.com/Anas-Umar/niger-delta-underwriting-engine).
