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
- Parylene: the Sep 2026 note said "no parylene", but by Dec 2026 triplets do carry PARYLENE_MASKING/COATING/UNMASKING and POST_PARYLENE sign-offs (Stave and R0.5 almost all, R0 a few) plus FINAL_WARM; the time-to-completion plots show them. The production plots still use the short pipeline Assembly → Initial Warm → Thermal Cycles → Final Cold.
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
Unasm. Flex = 0 for all triplet clusters in inventory. Not worth chasing: triplet flex data is mostly not uploaded to the PDB (there are few triplets), so no triplet flex monitoring is needed (user, 2026-12-12).

## Cumulative plot update (2026-12-01)
- Styled like the quad plot: legend count column, "Month" axis, title "All Clusters — Triplets", x from 2025-01.
- User rule: **an assembled flex/BM counts as received** (dated at parent `MODULE.cts` if no reception sign-off). ~80 flexes in triplets have no BOM version set (so `filter_triplet_flexes` drops them) and 28 have no reception stage; they are added back in moduleProductionPlots. Flex reception went 219 → 277 vs 275 assembled.

## Yield / time / backlog tabs (2026-12-12)
`monitoring/plot_triplet_monitoring.py` (in `make yield`) reuses the quad yield, yield-driver, backlog and time-to-completion
scripts on the graded triplets. The graded parquet's `MODULE.cluster_code` for triplets is the geographic cluster
(NORWAY / ITALY / SPAIN; Italy also builds 21 R0), so the script maps the flavour to the page's clusters. Dec 2026 numbers:
193 in the yield denominator.

Decisions (user, 2026-12-12):
- No "up to 5% bad pixels per chip" tier for triplets: only Loadable v1.0.0 and v1.0.0 with no non-electrical
  requirements (bitmap_electrical != 0 in the v1.0.0 grading). Dec 2026: R0 48% / 60%, R0.5 2% / 31%,
  Stave 76% / 76%, all 42% / 56%.
- The whole v1.0.0 → no-non-el gain (26 triplets) is a missing MASS_MEASUREMENT at ASSEMBLY (UIO 11 R0,
  INFN_GENOA 14 R0.5, INFN_MILANO 1): a data-upload issue, not a failed test. Electrical drivers: stuck 19,
  PFA 17, MHT 16 (12 of them R0.5), LP mode 7, Graveyard 7.
- Triplets get no parylene coating and no wirebond protection (user, 2026-12-12). Sites still sign off
  INITIAL_COLD, PARYLENE_MASKING/COATING/UNMASKING, WIREBOND_PROTECTION and POST_PARYLENE_COLD as pass-through
  steps: no test records, median 0 h after the previous sign-off. Dropped from the time plots.
  Uploaded test data per stage slot (Dec 2026): ASSEMBLY metrology/mass/visual; WIREBONDING pull test/visual;
  INITIAL_WARM E_SUMMARY+IV; QC_CROSSCHECK E_SUMMARY+IV (44); POST_PARYLENE_WARM E_SUMMARY+visual only from
  UNIBERGEN (R0, ~100) = their pre-TC warm test; THERMAL_CYCLES THERMAL_CYCLING record (137) + E_SUMMARY/IV from
  INFN_GENOA/BOLOGNA (R0.5 pre-TC warm test, ~52); FINAL_WARM / FINAL_COLD E_SUMMARY+IV; RECEPTION E_SUMMARY+IV.
- R0.5 min-health-test failures (12 of 16 MHT losses) are a Final Cold test artefact at INFN_TRENTO, not chip
  defects: the cold MHT threshold scan runs untuned (~2800 e) and 18% of R0.5 FC chips exceed 7680 failed fits
  (R0 2%, Stave 2.5%); the same chips have few failed fits at FW and in the tuned threshold scan of the same FC run
  (~800), with no correlation to disconnected pixels. Chip fail rate 22-50% for FC tests Mar-Aug 2026, 0-7% from
  Sep 2026, when the MHT scan duration went ~355 s -> ~400 s (analysis 2.10.1); cause of the change not confirmed.
- Sites build more than one flavour (Italy builds R0, Norway will build R0.5), so clusters stay flavour-based
  and the per-site grids on the page are generated from the data. Weekly plots dropped from the page.
- R0.5 time to completion (median ~109 d) is mostly Genoa → Trento shipping (~33 d median) plus thermal cycles
  at Trento.

