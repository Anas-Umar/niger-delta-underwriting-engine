# Physical-Risk Underwriting Engine: Niger Delta Corridor Spec (v1.0)

**Target Corridor:** Bayelsa, Rivers, and Delta States, Nigeria  
**Target Buyers:** Energy Reinsurers, Development Finance Institutions (AfDB, IFC), Infrastructure/Project-Finance Lenders, Parametric Insurers  
**Initial Commercial Offer:** 48-Hour Asset & Corridor Stress Dossier (Fixed-Fee Pre-Deal Screening)  
**Budget Constraint:** $0 (100% open-source tooling and commercially cleared public data)

---

## 1. Strategic Shift: From Research Map to Underwriting Spec

NOWRI v0.1 measured descriptive distance between oil/gas infrastructure and mapped rivers. To sell to capital allocators and insurers, every asset must receive an **auditable, reproducible risk dossier** containing:
1. **Verified Physical Exposure** (hydrology, land cover, proximity to sensitive receptors).
2. **Observed Thermal & Spill Signals** (only where satellite observability and null-baseline criteria pass).
3. **Provenance & Confidence Card** (license clearance, satellite revisit caveats, and explicit observability limits).

---

## 2. Verified Data & License Register (Commercial-Use Cleared)

| Dataset | Role in Engine | Source / Access | Commercial-Use Status | Operational Notes |
| :--- | :--- | :--- | :--- | :--- |
| **OGIM v3.1** | Asset inventory & flare layer | Zenodo (GeoPackage) | **Cleared (CC BY 4.0)** | Supersedes v3.0; 7.6M global records with source-reliability scoring. |
| **Copernicus Sentinel-1 GRD** | SAR oil-slick & flood screening | Copernicus Data Space Ecosystem (CDSE) | **Cleared (Free, Full & Open)** | Attribution: `Copernicus Sentinel data [Year]`. Note Sentinel-1B gap (Dec 2021–Dec 2024). |
| **Copernicus Sentinel-2 L2A** | Optical verification & burn/land context | CDSE | **Cleared (Free, Full & Open)** | Cloud-limited in Niger Delta; used for human audit chips & context. |
| **ERA5 Reanalysis** | Wind-speed screening for SAR | Copernicus Climate Data Store (CDS) | **Cleared (Copernicus License)** | Attribution required. |
| **NASA FIRMS (VIIRS, MODIS)** | Active thermal & flare anomalies | NASA Earthdata / FIRMS API | **Cleared (CC0 / Public Domain)** | Terra MODIS & Suomi-NPP ceased late 2026; use 2018–2025 archive + NOAA-20/21 & Aqua. |
| **ESA WorldCover (10 m)** | Land/mangrove/water classification | ESA / Planetary Computer | **Cleared (CC BY 4.0)** | Attribution required. |
| **JRC Global Surface Water** | Water permanence & seasonality (30 m) | Copernicus / JRC | **Cleared (Copernicus Open Access)** | Attribution required. |
| **HydroRIVERS v1.0** | River network & stream order | HydroSHEDS | **Cleared (Commercial OK)** | Database allows commercial use; website materials do not. |
| **OpenStreetMap** | Settlements, roads, critical receptors | Geofabrik / Overpass | **Cleared (ODbL)** | Attribution required; produced reports do not trigger Share-Alike. |
| **NOSDRA Oil Spill Monitor** | Reference incident ground-truth | `oilspillmonitor.ng` (CSV/JSON) | **Pending Verification** | Email `oilspillalerts@nosdra.gov.ng` to confirm commercial redistribution terms. |
| **VIIRS Nightfire (VNF)** | *Excluded* | EOG / Mines | **BLOCKED (CC BY-NC 4.0 / Paid)** | Dropped from stack; replaced by NASA FIRMS + OGIM flare layers. |

---

## 3. Frozen Validation & Matching Parameters

* **Study Period:** `2018-01-01` to `2025-12-31` (`2018–2020` development/tuning; `2021–2025` locked test set).
* **SAR Wind-Speed Gate (Sentinel-1 VV):**
  * **Primary:** `3.0–10.0 m/s` (ERA5 10m wind at acquisition time).
  * **Sensitivity Run:** `2.0–12.0 m/s`.
* **Spatiotemporal Matching:**
  * **Spatial tolerance:** `1.0 km` primary (`0.5 km` and `2.0 km` sensitivity).
  * **SAR time window:** `0 to +3 days` post-incident (`-1 to +7 days` sensitivity).
  * **Thermal time window:** `±1 day` (`±3 days` sensitivity).
  * **Tie-breaking:** 1-to-1 nearest match wins.

---

## 4. Underwriting Asset Stress Score (Transparent Baseline)

Each OGIM asset receives a deterministic, decomposable **0–100 Exposure & Stress Score** (no black-box ML until baseline passes null tests):

1. **Hydrological & Receptor Exposure (0–35 pts):** Distance to nearest HydroRIVERS reach (weighted by stream order), JRC permanent/seasonal water overlap, and proximity to OSM settlements/mangroves.
2. **Infrastructure & Density Context (0–25 pts):** Asset class (pipeline, flow station, wellhead, refinery) and local facility density within a 5 km radius (controls for reporting/density bias).
3. **Thermal & Flare Anomaly Persistence (0–20 pts):** Count of non-persistent NASA FIRMS hotspots within 1 km (excluding known OGIM flare locations) over the trailing 12–24 months.
4. **Historical Incident & Observability Flag (0–20 pts):** Cleaned NOSDRA incident count within 1 km (clustered by site) + explicit **Observability Rate** (`observable_windows / total_windows`) so underwriters know whether a "0" means *clean* or *unobserved due to cloud/wind/revisit gaps*.

---

## 5. Kill Criteria & Commercial Guardrails

* **Kill Criteria (Satellite Detection):** If SAR conditional recall is indistinguishable from the date/location-shifted null baseline or observability is `< 40%` for detectable-size (`>10 bbl`) spills, **do not** market satellite spill detection. Sell the engine strictly on **Asset Exposure, Hydrological Risk, Thermal Persistence, and Verified Incident History**.
* **Safety & Legal Guardrails:**
  * Never publish coordinates of suspected illegal refining sites or endanger local communities.
  * Never name operators in public indices or allege liability/causation without legal review.
  * Every published number must trace to a committed script and human sign-off.
