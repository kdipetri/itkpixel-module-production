---
name: triplet-flavor-analysis
description: "L0 triplet flavor encoding, disconnected-pixel differences by sensor type (not cluster), bad pixel decomposition, SLDO_CORE_COL_DISABLED unreliability"
metadata: 
  node_type: memory
  type: project
  originSessionId: a65a8561-77cd-44b4-9b1d-b838dc332d0e
  modified: 2026-09-28T11:46:42.550Z
---

## Flavor encoding
Flavor is in serial number characters `sn[6:8]` (0-indexed):
- `04` → Norway (site: UIO)
- `54` → Italy (sites: INFN_GENOA, INFN_MILANO)
- `S4` → Spain (site: IFAE)

Current counts (2026-09-22 parquet): Norway 56, Italy 29, Spain 36. All are `L0_triplet` in `GRADING.MODULE.module_type`. All bare modules are IZM (one bump-bonding vendor).

Sensors differ by flavor (checked 2026-12-04): Spain uses 25×100 µm 3D sensors (`L0_INNER_PIXEL_3D_SENSOR_TILE_25`, all FBK); Norway and Italy use 50×50 µm 3D sensors (`..._TILE_50`, mostly SINTEF, some FBK).

## Bad pixel decomposition (exact identity)
`MODULE_BAD_PIXEL_NUMBER` = `MODULE_ELECTRICALLY_BAD_PIXEL_NUMBER` + `PIXEL_FAILURE_DISCONNECTED_PIXELS` (sum across chips 1–3)

`MODULE_ELECTRICALLY_BAD_PIXEL_NUMBER` includes `MODULE_DISABLED_COLUMNS_NUMBER`.

Residual is always exactly 0 — a hard accounting identity.

## Per-flavor composition at Final Cold (median, 2026-09-22)

| Flavor | Bad total | Electrical excl. DC | Disconnected | Disabled cols (modules) |
|--------|-----------|---------------------|--------------|-------------------------|
| Norway (N=51 FC) | 3,483 | 1,319 (33%) | 1,423 (64%) | 2/51 (3% px) |
| Italy  (N=29 FC) | 6,356 | 966  (18%) | 3,286 (62%) | 9/29 (20% px) |
| Spain  (N=32 FC) | 2,966 | 2,807 (92%) | 19    (5%) | 1/32 (3% px) |

**Disconnected pixels differ strongly by sensor type, not by cluster**: median 19 for the 25×100 µm (FBK) modules built in Spain vs 1,423 (Norway) and 3,286 (Italy) for the 50×50 µm ones. All are IZM bump-bonded, so the difference follows the sensor type/pitch (and sensor vendor), not the assembly site. Spain's bad pixels are almost entirely electrical failures on-chip.

Among the 50×50 µm flavors, Italy has more disconnected pixels and more modules with disabled core columns (9/29 = 31%) than Norway; whether that is the sensor mix or the BM batches was not checked.

## Core column metric
Use `PIXEL_FAILURE_COLUMN_DISABLED_1 + _2 + _3` divided by 3072 (8 cols × 384 rows per chip).

**Do NOT use `SLDO_CORE_COL_DISABLED`** — it can be wildly wrong. One Norway module had SLDO value of 50 but PFA showed 0; other modules show SLDO/PFA discrepancies of ±1. The PFA column-disabled metric is the ground truth.

## Plot scripts added
- `plot_triplet_core_columns_hist.py` → `output/triplets/triplet_core_columns_hist.png`
- `plot_triplet_dc_vs_disconnected.py` → `output/triplets/triplet_dc_vs_disconnected.png`
- `plot_triplet_bad_pixel_composition.py` → `output/triplets/triplet_bad_pixel_composition.png`
