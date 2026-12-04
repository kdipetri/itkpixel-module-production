---
name: Parquet file schemas
description: Column structure, dtypes, and key value domains for the primary analysis parquet files
type: project
originSessionId: af3d92ca-e7f3-4253-8c41-297f7ae81c12
---

## Primary analysis files (use these)
- `data/df_pixel_modules.parquet` — 4378 rows × 34,950 cols (ts: 2026-04-29)
- `data/df_pixel_baremodules.parquet` — 6006 rows × 46,569 cols (ts: 2026-04-29)
- `data/df_pixel_flex.parquet` — 16,010 rows × 1,356 cols (ts: 2026-04-29)

Key differences from old `_inventory` files:
- `BARE_MODULE.stages` now exists (code/dateTime format, same as MODULE.stages). 5289/6006 rows have BAREMODULERECEPTION. Use `get_earliest_stage_timestamp` directly on it.
- No pre-computed `isProduction_all`, `cluster_code`, `BOM` — must derive.
- Module production filter: `MODULE.serialNumber.str.contains('20UPG[MX]')` — 4166/4378 are production.
- Cluster for modules: map `MODULE.institution_code` via `map_institution_to_group`.
- Cluster for bare modules/flexes: map `currentLocation_code` via `map_institution_to_group`.

---

## Old inventory files (superseded)

## df_pixel_baremodules_inventory.parquet
**Shape**: 5811 rows × 22 columns

Core identity/status columns (all fully populated):
- `BARE_MODULE.serialNumber` — unique ID
- `BARE_MODULE.type_code` — `QUAD_BARE_MODULE` | `SINGLE_BARE_MODULE`
- `BARE_MODULE.VENDOR` — numeric string code (`0`=Advacam, `1`=Leonardo, `2`=IZM, `3`=HPK in-kind, `4`=HPK CERN, `5`=RAL, `6`=Glasgow, `9`=ITk institute)
- `BARE_MODULE.FECHIP_VERSION` — `2`=ITkpixV1.1 | `3`=ITkpixV2
- `BARE_MODULE.currentStage_code` — string stage name
- `BARE_MODULE.currentStage_order` — int, range 0–45
- `BARE_MODULE.currentLocation_code` / `institution_code` — site codes (e.g. CERN, KEK)
- `BARE_MODULE.cts` — creation timestamp (string)
- `BARE_MODULE.hasParent_MODULE` — serial number of parent module if assembled (4620/5811 non-null)
- `BARE_MODULE.batch_number` — string (5028/5811 non-null)
- `BARE_MODULE.flags` / `BARE_MODULE.locations` — object

Child component columns:
- `FE_CHIP_0..3.flags` — FE_CHIP_0 nearly fully populated; _1/_2/_3 ~5092/5811 (singles have 1 chip, quads have 4)
- `FE_CHIP_0.type_name` — `ITkpix_V1.1` | `ITkpix_V2`
- `SENSOR_TILE_0.flags`, `.type_code`, `.type_name`, `.MAIN_VENDOR` — all fully populated
  - type_code values: `OUTER_PIXEL_QUAD_SENSOR_TILE`, `L1_INNER_PIXEL_QUAD_SENSOR_TILE`, `L0_INNER_PIXEL_3D_SENSOR_TILE_50`, `L0_INNER_PIXEL_3D_SENSOR_TILE_25`
  - MAIN_VENDOR: numeric string (same vendor code scheme as BARE_MODULE.VENDOR)

Key stage distribution (top stages):
BAREMODULERECEPTION(906), MODULE/FINAL_COLD(654), MODULE/FINAL_METROLOGY(567), BAREMODULEASSEMBLY(539), MODULE/PARYLENE_MASKING(393), MODULE/INITIAL_WARM(364), MODULE/COMPLETE(298), MODULE/UNHAPPY(232)
Also includes OB_LOADED_MODULE_CELL/* stages (outer barrel) and LLS/* stages.

Production filter: serial number matches `20UPGB[124]3`

---

## df_pixel_flex.parquet
**Shape**: 16010 rows × 1356 columns

Core identity columns (all fully populated unless noted):
- `PCB.serialNumber`, `PCB.id`, `PCB.code`
- `PCB.type_code` — `QUAD_PCB` | `TRIPLET_L0_R0.5_PCB` | `TRIPLET_L0_R0_PCB` | `TRIPLET_L0_STAVE_PCB`
- `PCB.currentStage_code` — e.g. `PCB_RECEPTION`, `PCB_RECEPTION_MODULE_SITE`, `PCB_POPULATION`, `COMPLETE`, `MODULE/ASSEMBLY`, `MODULE/INITIAL_WARM`, etc.
- `PCB.currentStage_order` — int
- `PCB.currentLocation_code` / `institution_code` — site codes
- `PCB.cts` — creation timestamp
- `PCB.hasParent_MODULE` — serial of parent module if assembled
- `PCB.PCB_MANUFACTURER` — e.g. `EPEC`, `Yamashita Material`, `Tecnomec`, `NCAB`
- `PCB.PCB_DESIGN_VERSION` — `1`–`5` (production = `4` or `5`)
- `PCB.PCB_BOM_VERSION` — string like `10`, `11`, `12`, `20`, `22` (production = starts with `2`)
- `PCB.bare_batch_number` — bare PCB batch name string
- `PCB.populated_batch_number` — populated PCB batch name string
- `PCB.flags`, `PCB.stages`, `PCB.locations` — object columns
- `PCB.assembled`, `PCB.dummy`, `PCB.completed`, `PCB.trashed` — bool

Status/provenance columns (many sparse): `PCB.state`, `PCB.inTransit`, `PCB.reworked`, `PCB.qaPassed`, `PCB.currentGrade`, `PCB.scripts`

Production filter: `PCB_BOM_VERSION` starts with `'2'` AND `PCB_DESIGN_VERSION` in `['4', '5']`

QC test columns follow pattern `PCB.<STAGE>.<TEST_TYPE>.<metric>`:

| Stage | Tests |
|---|---|
| PCB_RECEPTION | DOWEL_TOLERANCE_CHECK, LAYER_THICKNESS, METROLOGY, VIA_RESISTANCE, VISUAL_INSPECTION |
| PCB_POPULATION | COMPONENT_POSITION_CHECK, VISUAL_INSPECTION |
| PCB_QC | DOWEL_TOLERANCE_CHECK, HV_LV_TEST, QUICK_TAB_CUTTING_INSPECTION |
| PCB_RECEPTION_MODULE_SITE | MASS, METROLOGY, TRIPLET_PCB_RING_METROLOGY, VISUAL_INSPECTION |
| QA_PRE_THERMAL_CYCLE | HV_LV_TEST, LAYER_THICKNESS, METROLOGY, NTC_VERIFICATION, SIGNAL_TRANSMISSION, SLDO_RESISTORS, VIA_RESISTANCE, WIREBOND_PULL_TEST |
| QA_POST_THERMAL_CYCLE | HV_LV_TEST, NTC_VERIFICATION, VIA_RESISTANCE, WIREBOND_PULL_TEST |
| QA_PRE_RADIATION_CYCLE | HV_LV_TEST, METROLOGY, NTC_VERIFICATION, SLDO_RESISTORS, VIA_RESISTANCE, WIREBOND_PULL_TEST |
| QA_POST_RADIATION_CYCLE | VIA_RESISTANCE |
| QA_POST_RADIATION_POST_THERMAL_CYCLE | VIA_RESISTANCE |

Each test block has ~29–44 columns including: `id`, `state`, `date`, `runNumber`, `passed`, `problems`, `OPERATOR`, `INSTRUMENT`, `ANALYSIS_VERSION`, `cts`, `institution_*`, `user_*`, `sys_*`, plus test-specific numeric result columns.
