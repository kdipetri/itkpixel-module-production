# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

Scripts for tracking ITk Pixel Module production for the ATLAS detector (CERN). Two main deliverables:
1. PNG plots + HTML website (`moduleProductionPlots.py` + `publish.sh`)
2. HTML inventory table injected into `index.html` (`make_inventory.py`)

## Scripts

**`moduleProductionPlots.py`** — Generates all PNG plots into `plots/`:
```bash
python3 moduleProductionPlots.py
```

**`make_inventory.py`** — Generates component inventory tables (Unasm. Flex / Unasm. BM / per-stage module counts) and per-cluster location summary tables, injects into `index.html`. Also writes CSVs to `inventory/`:
```bash
python3 make_inventory.py
```

**`optimize_bm_distribution.py`** — Recommends how to split upcoming quad BM batches (default Advafab 24 + 25) between clusters. Downloads the production-plan sheet's *BM (quads) by batches* and *Cluster Capacity* tabs (cached in `metadata/sheet_cache/`, `--offline` to reuse). Combines them with parquet BM stock, pending arrivals, measured shipping lags (sheet date → BM arrival at the cluster), and assembly rates. A leximin MILP equalises how far each cluster falls behind its required pace (BMs still to build by Jul 2027). USA thin + thick share one line. Writes `plots/bm_distribution/` and `output/bm_distribution_summary.csv`:
```bash
python3 optimize_bm_distribution.py [--batches Advafab:24 Advafab:25] [--rate demonstrated|claimed] [--horizon 2027-01-31] [--pack 9]
# optimize the Nov batches together with the Dec batches (held at CERN until --held-until)
python3 optimize_bm_distribution.py --batches Advafab:24 Advafab:25 Advafab:26 Advafab:27 HPK:19 HPK:20 IZM:31 --horizon 2027-03-31
```
Sheet rows whose notes say "after the holidays" ship on `--held-until` (default 2027-01-12). `--shutdown` (default 2026-12-21:2027-01-03) stops all assembly over Christmas/New Year. Gel packs of 9 apply to Advafab only. IZM batches go to Germany BMBF or MPP only (`VENDOR_CLUSTERS`). `--future vendor:name:size:ship-date` adds batches not yet in the sheet.

**`optimize_flex_distribution.py`** — Flex analogue of the BM optimizer. Splits the TBC rows of the production sheet's *OS Flex by batches* tab across the flex QC sites (Chile, Lecce, Siegen, Oklahoma, UK). It models each QC site's queue, throughput (`--qc-rate claimed` from *Flex Distribution*, or demonstrated) and yield. Good flexes are routed to the site's clusters (`QC_ROUTES`) after the measured shipping lag, and assembled at the same pace as the BM optimizer. Targets come from the flex planning sheet (`FLEX_SHEET_ID`). It prints a cross-check of that sheet against the DB, plus flexes currently at each QC site. HR flexes ship in packets of 50. The new 1000/month flex order is not modelled:
```bash
python3 optimize_flex_distribution.py [--batches N12b N13b HR3] [--qc-rate claimed|demonstrated] [--horizon 2027-05-31]
```

**`plot_flex_status.py`** — `plots/flex_status_L2.png`, "OS Flexes (Technomec-Norbit + NCAB-GO)": cumulative populated / QC-ed total / QC-ed good (`PCB_READY_FOR_MODULE`) / received at module site / assembled (parent `MODULE.cts`) vs. time, with lines at 11,900 bare flexes ordered and 9,441 to assemble. No bare line: the N12b/N13/N13b bare PCBs (1,648) are not registered in the DB yet. Only BOM 22 / design 4 quad PCBs from NCAB or Tecnomec production batches (plus GO0); HR batches are left out. QC-ed total adds QC failures: the first UNHAPPY or PCB/GRAVEYARD after PCB_QC with no READY before it (bare-reception rejects are not counted). Populated date = date in the batch name, because `PCB_POPULATION` sign-offs are bulk-entered at QC reception. `Dummybatch_N4+N5_Chile` uses N5's date. A flex that reached a later step counts as having passed the earlier ones by then:
```bash
python3 plot_flex_status.py
```

**`publish.sh`** — Syncs `index.html`, `plots/`, and `inventory/` to `kdipetri@lxplus.cern.ch:/eos/user/k/kdipetri/www/moduleProduction`. Requires valid Kerberos ticket (`kinit kdipetri@CERN.CH`).

**`modules.py`** — Streamlit dashboard (separate pipeline). Requires `dashboard.apps.utils.*` from `module-qc-statistical-tools` repo on `PYTHONPATH`.

## Data Files

Parquets under `data/`:
- `data/df_pixel_modules.parquet` — assembled module data
- `data/df_pixel_baremodules.parquet` — bare module data (includes `BARE_MODULE.batch_number`)
- `data/df_pixel_flex.parquet` — flex PCB data

Config under `metadata/`:
- `cluster_maps_MODULE.json` — maps institution codes → cluster codes (e.g. `KEK` → `PIXEL_MODULE_JAPAN`)
- `cern_japan_config.json` — defines the `PIXEL_MODULE_CERN_JAPAN` virtual cluster
- `excluded_bms.json` — individual BM serial numbers excluded from unassembled BM count (stragglers, pre-production test registrations, broken units)
- `excluded_bm_batches.json` — full BM batches excluded from all counts (pre-production batches)

Parquet files carry a `timestamp` in schema metadata used as the "last update" date.

## Key data flow in `moduleProductionPlots.py`

1. `load_data()` — reads the three parquets with column pruning (`MODULE_COLS`, `BM_COLS`, `FLEX_COLS`)
2. `filter_components()` — filters to production modules (SN regex, BOM version, not pre-production); assigns `cluster_code` to modules via `MODULE.institution_code`, and to bare modules / flexes via `assign_clusters_from_locations()` (walks location history for BAREMODULERECEPTION/MODULE/INIT/MODULE/ASSEMBLY events)
3. `apply_cern_japan_cluster()` — reclassifies Japan modules shipped to CERN before `MODULE/COMPLETE` into the `PIXEL_MODULE_CERN_JAPAN` virtual cluster
4. Per-cluster loop generates all plots into `plots/`

## Key data flow in `make_inventory.py`

The inventory tallies component counts per cluster. Important logic:

- `_current_stage()` — determines a module's current stage by looking at the **chronologically last stage** in its history that matches `STAGE_RANK`. (Previously used max-rank which counted historical UNHAPPY/GRAVEYARD even if later resolved.)
- `MODULE/INIT` is merged into `MODULE/ASSEMBLY` via `STAGE_MERGE` — both count under the ASSEMBLY column.
- Unassembled BM counting: uses `BARE_MODULE.currentLocation_code` for cluster assignment, filters by `UNASM_BM_STAGES` and exclusion lists.
- Unassembled flex counting: two cases — base (COMPLETE/PCB_RECEPTION_MODULE_SITE) and PFM (PCB_READY_FOR_MODULE at assembly sites). France assembly sites are restricted to `{IRFU, LPNHE}` via `CLUSTER_FLEX_ASSEMBLY_SITES`.

## make_inventory.py — Component Inventory Logic

Produces a per-cluster tally of: Unasm. Flex | Unasm. BM | ASSEMBLY | INITIAL_WARM | PARYLENE | OBWP | THERMAL_CYCLES | FINAL_QC | COMPLETE | UNHAPPY | GRAVEYARD | Total.

### Unassembled BM counting

- `hasParent_MODULE.isna()` (no parent module)
- Last stage in history is in `UNASM_BM_STAGES = {'BAREMODULERECEPTION', 'BAREMODULEASSEMBLY', 'MODULE/INIT'}`
- Not in `excluded_bms.json` or in a batch from `excluded_bm_batches.json`
- Cluster assigned by **currentLocation_code** (not history), guarded by `CLUSTER_BM_ASSEMBLY_SITES` (currently `{}` = all sites allowed)

### Unassembled flex counting — `_flex_current_stage` rule

`_flex_current_stage(stages)` returns the **chronologically last stage that is not `UNHAPPY`**. This mirrors the reference DB's `currentStage_code` field:
- UNHAPPY flexes where the last non-UNHAPPY stage is `COMPLETE` → counted as COMPLETE ✓
- Flexes ending with `PCB_QC` (went back for re-QC), `MODULE/NOTCONSIDEREDINYIELDS`, `PCB_RECEPTION` → excluded ✓

**Currently implemented (Japan=280✓, France=114, UK=350):**
- `hasParent_MODULE.isna()` (strict no parent) OR parent past MODULE/WIREBONDING / in GRAVEYARD (UK edge case)
- `currentStage in {PCB_RECEPTION_MODULE_SITE, COMPLETE}` or `PCB_READY_FOR_MODULE` at assembly sites
- Not `PCB/GRAVEYARD` in stage history

**Reference target values and status (as of 2026-05-04):**
| Cluster | Unasm. Flex | Status |
|---|---|---|
| Japan | 280 | ✓ verified |
| France | 108 | ✓ verified (114 in current data — may reflect new arrivals) |
| UK | 353 | ✓ verified (350 in current data) |
| Others | not yet verified | — |

## CERN-JAPAN cluster (`metadata/cern_japan_config.json`)

A virtual cluster for Japan-assembled modules shipped to CERN before completing QC. Classification is per-module using `MODULE.locations`:
- **Include**: Japan module with any location entry at a CERN institution where `stage != MODULE/COMPLETE` (and not in `completion_stages`)
- **Exclude**: modules shipped to CERN only after reaching `MODULE/COMPLETE` or `MODULE/FINAL_COLD`

Config keys: `cluster_code`, `source_cluster`, `cern_cluster`, `completion_stages`.

**Data anomaly**: a handful of CERN-Japan modules show `MODULE/ASSEMBLY` as their last stage despite having a complete pipeline history through `MODULE/COMPLETE`. This is a DB entry issue (reassembly or spurious stage appended after COMPLETE); they appear in the ASSEMBLY column of the inventory.

## plot_throughput.py — Cumulative and Monthly plots

### Assembly timestamp
Both `create_monthly_production` and `_plot_cumulative_pipeline` use **`MODULE.cts`** (module creation timestamp) as the assembly date. This counts a module as assembled as soon as the assembly process starts, rather than waiting for the `MODULE/ASSEMBLY` sign-off (which Japan batches started skipping from April 2026).

### Parylene Unmasking fallback
`MODULE/PARYLENE_UNMASKING` timestamps stopped being recorded for Japan batches after April 2026. Both plots fall back to **`MODULE/FINAL_WARM`** when unmasking is absent — this gives a date close to unmasking while guaranteeing the module passed through parylene.

### Flex filtering in cumulative plot
Flexes entering `_plot_cumulative_pipeline` are filtered from `filter_components()` (QUAD_PCB, BOM version starts with '2', design version 4 or 5, parent module not from excluded batches), then additionally:
- Flexes whose **last stage** is `UNHAPPY` or `PCB/GRAVEYARD` are excluded.
- Timestamp used is the **earliest** of: `PCB_RECEPTION_MODULE_SITE`, `PCB_READY_FOR_MODULE`, `COMPLETE`, `MODULE/ASSEMBLY`.

## Plots generated

All plots go to `plots/`. Per-cluster plots use suffix `_PIXEL_MODULE_<CLUSTER>.png`.

| File pattern | Function | Notes |
|---|---|---|
| `monthly_modules[_CLUSTER].png` | `create_monthly_production` | Bar chart, stages as colors in `STAGE_COLORS` |
| `cumulative_pipeline[_CLUSTER].png` | `_plot_cumulative_pipeline` / `create_cumulative_all_clusters` | Line chart; BM/Flex dotted |
| `monthly_modules[_PIXEL_MODULE_USA]_{thin,thick}.png`, `cumulative_pipeline[_PIXEL_MODULE_USA]_{thin,thick}.png` | same functions, inputs from `split_quads_by_thickness()` | Thin = L1 quads (100 µm, `L1_QUAD_MODULE` / L1 sensor tile / PCB design v5, USA only); thick = outer-system quads |
| `graveyard_bad_flags_by_month.png` | `plot_flags.create_graveyard_flags_by_month` | GRAVEYARD quads: BAD flag category × assembly month (`MODULE.cts`); categories in `BAD_FLAG_CATEGORIES` match the dashboard's "BAD Flags for GRAVEYARD Modules" plot |
| `graveyard_bad_flags_cumulative[_fraction].png` | `plot_flags.create_graveyard_flags_cumulative` | Cumulative GRAVEYARD quads per flag category vs. `MODULE.cts`, black = total; `_fraction` divides by all quads created up to each date |
| `graveyard_bad_flags_{monthly,quarterly}[_fraction].png` | `plot_flags.create_graveyard_flags_monthly` (`freq='M'`/`'Q'`) | Legend counts = all GRAVEYARD modules with a flag in that group (incl. those stacked in "Multiple"); Stacked bars per assembly month, using the coarser `STACKED_GROUPS` (Assembly/Wirebonding, Coating/(Un)masking, Testing/TC/WB Protection/Other merged); each module in one segment (its single category, "Multiple categories", or "No BAD category flag") so stacks sum to the GRAVEYARD total; `_fraction` divides by quads assembled that month |
| `stage_duration_summary[_short]_CLUSTER.png` | `create_stage_duration_summary` | Median ± IQR error bars |
| `batch_duration_CLUSTER.png` | `create_batch_duration_plot` | Median ± IQR per batch; fraction-completed right axis |
| `duration_STAGEA_STAGEB.png` | `create_stage_duration_histograms` | Overlaid KDE/histogram per cluster |

Global style: `savefig.dpi=300`, `savefig.bbox=tight`, seaborn-v0_8-whitegrid.

## Website (`index.html`)

Static HTML/CSS/JS. Cluster picker at the top controls all panels. Main tabs: *Number of Modules*, *Inventory*, *Time to Completion*.

- **Inventory tab** has two sub-tabs: *Location Summary* (default) and *Batch Inventory*.
- `inv-summary` and `inv-batch` are siblings inside `panel-inventory` — `inv-summary` is visible by default (no `hidden` class); `inv-batch` starts hidden. `showInvTab()` toggles between them.
- Cluster buttons use `data-cluster` attributes for exact-match active state (avoids substring collision between `PIXEL_MODULE_CERN` and `PIXEL_MODULE_CERN_JAPAN`).

Inventory tables are injected between comment markers by `make_inventory.py`:
- `<!-- INV-TABLE-START/END -->` — all-clusters stage summary
- `<!-- LOC-TABLE-{CLUSTER}-START/END -->` — per-cluster location tables
- `<!-- BATCH-TABLE-{CLUSTER}-START/END -->` — per-cluster batch tables
- `<!-- ALL-BATCH-TABLE-START/END -->` — all-clusters batch table

## Domain concepts

- **Component hierarchy**: Flex PCB + Bare Module → assembled Module
- **Production types**: Quad (primary focus) vs. Triplet/Single
- **Stage pipeline**: `MODULE/INIT` → `MODULE/ASSEMBLY` → `MODULE/WIREBONDING` → `MODULE/INITIAL_WARM` → `MODULE/PARYLENE_MASKING` → `MODULE/PARYLENE_COATING` → `MODULE/PARYLENE_UNMASKING` → `MODULE/THERMAL_CYCLES` → `MODULE/FINAL_WARM` → `MODULE/FINAL_COLD`
- **Clusters**: Japan, CERN-Japan, France, Germany BMBF, Germany MPI, UK, USA, Italy, CERN
- **Institution codes in cluster_maps_MODULE.json**: Japan = `{HR, KEK}`, France = `{IJCLAB, IRFU, LPNHE}`, UK = `{EDI, GL, LIV, OX}`, CERN = `{CERN}`, etc.

## Active TODOs

1. **Verify remaining cluster flex counts** — request reference exports from user for Germany/Italy/USA/CERN
2. **Prune tmp files** (`tmp_france_unhappy_graveyard.txt`, `tmp_japan_parylene_ts.csv`) — investigation artifacts, can be deleted
