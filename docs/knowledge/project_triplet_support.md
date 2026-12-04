---
name: project-triplet-support
description: "Triplet module pipeline added — clusters, plots, inventory, and index.html Triplets page"
metadata: 
  node_type: memory
  type: project
  originSessionId: 687f6eb0-71ff-41bd-9433-e9f10f93f9f5
  modified: 2026-09-16T12:36:28.400Z
---

Full triplet support added alongside the existing quad pipeline (2026-09-16).

## Three clusters (flavor = geography, 1:1 mapping)
- `TRIPLET_RING0`   → R0 modules (`TRIPLET_L0_RING0_MODULE`)   at UIO, UNIBERGEN, SLAC
- `TRIPLET_RING0P5` → R0.5 modules (`TRIPLET_L0_RING0.5_MODULE`) at INFN_GENOA, INFN_MILANO, INFN_BOLOGNA, INFN_TRENTO
- `TRIPLET_STAVE`   → L0 Stave modules (`TRIPLET_L0_STAVE_MODULE`) at IFAE

Cluster assignment: **modules** assigned by `MODULE.type_code` (flavor authoritative), **BMs** by `currentLocation_code`, **flexes** by PCB `type_code`.

## Data types
- BMs: `SINGLE_BARE_MODULE`, SN regex `20UPGB1[23]`
- Flexes: `TRIPLET_L0_R0_PCB`, `TRIPLET_L0_R0.5_PCB`, `TRIPLET_L0_STAVE_PCB` (BOM version starts '20', design version '5')
- Cluster map: `metadata/cluster_maps_TRIPLET.json`

## Pipeline differences vs quads
- **No parylene** — pipeline is Assembly → Initial Warm → Thermal Cycles → Final Cold
- Stage colors match quads: blue/orange/green/red (Thermal Cycles takes green = C2)
- Cumulative plot: BM reception divided by 3 (three singles per triplet), labeled "Bare Module Reception (÷3)"
- No parylene FINAL_WARM Japan fallback needed

## New/changed files
- `metadata/cluster_maps_TRIPLET.json` — new
- `utils.py` — `_triplet_institution_lookup`, `map_institution_to_triplet`, `TRIPLET_TYPE_TO_CLUSTER`, `TRIPLET_FLEX_TYPE_TO_CLUSTER`; `assign_clusters_from_locations` now accepts optional `lookup` param
- `data.py` — `filter_triplet_bms()`, `filter_triplet_flexes()`; `load_data()` returns raw DFs (callers hold `bm_df_raw`, `flex_df_raw` for triplet filtering)
- `plot_throughput.py` — `TRIPLET_STAGE_COLORS`, `TRIPLET_STAGES`, `_TRIPLET_SITE_STAGES`; triplet plot functions; `create_monthly_by_site`/`create_cumulative_by_site` accept `site_stages` param
- `moduleProductionPlots.py` — `TRIPLET_CLUSTERS`, triplet loop in `main()`, outputs to `web/plots/triplets/`; `triplet_modules_last_month`, `triplet_modules_last_month_by_site`
- `make_inventory.py` — `make_triplet_stage_tally`, `make_triplet_location_tallies`; inject markers prefixed `TRIP-`
- `index.html` — Triplets page (third top-level page alongside Modules/Flexes); cluster buttons All/R0/R0.5/Stave; tabs: Number of Modules, Inventory, Time to Completion, Recent Activity

## Known limitation
Unasm. Flex = 0 for all triplet clusters in inventory (triplet flexes appear to all have parents or unrecognised pre-assembly stages — worth investigating with reference export when available).

## Cumulative plot update (2026-12-01)
- Styled like the quad plot: legend count column, "Month" axis, title "All Clusters — Triplets", x from 2025-01.
- User rule: **an assembled flex/BM counts as received** (dated at parent `MODULE.cts` if no reception sign-off). ~80 flexes in triplets have no BOM version set (so `filter_triplet_flexes` drops them) and 28 have no reception stage; they are added back in moduleProductionPlots. Flex reception went 219 → 277 vs 275 assembled.
