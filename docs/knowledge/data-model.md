---
name: data-model
description: "Key data concepts — parquet schema, grade columns, pipeline stages, clusters, vendors"
metadata: 
  node_type: memory
  type: project
  originSessionId: 1169ff9b-c1be-490e-b0fe-6811a14b0a61
  modified: 2026-08-31T06:44:25.894Z
---

## Input: `data/graded.parquet`
Wide flat table. Key column namespaces:
- `MODULE.*` — identity, stage, location, cluster, serial number, flags, stages history, locations history
- `GRADING.MODULE.*` — module type (`module_type` contains "quad" or "triplet")
- `GRADING.GRADE.*` — pass/fail grade columns (1=pass, 0=fail, NaN=not applicable)
- `GRADING.FAILURE.*` — JSON blobs with failure details per grade
- `GRADING.MODULE/FINAL_COLD.E_SUMMARY.*` — FC test sub-results and data availability
- `BARE_MODULE_0.batch_number` — bare module batch name (vendor prefix: HPK / Advafab / IZM)
- `FE_CHIP_0.TARGET_IREF_TRIM_VERSION` — IREF trim version (v1 is the improved baseline)

## Grade columns (in `GRADING.GRADE.*`)
- `green` — strictest grade
- `marginal_trims` — electrical yellow, one of two OR'd into `main`
- `UpTo2CCPerModule_Stric_2PercBadPixel` — electrical yellow, the other half of `main`
- `main` — derived: `marginal_trims OR UpTo2CCPerModule_Stric_2PercBadPixel` (added by `load_quads()`)
- `yellow` — derived: `green OR any applicable yellow grade` (added by `load_quads()`); non-applicable columns are NaN so no per-row branching needed
- Various non-electrical yellow grades (wirebond, parylene, visual inspection, metrology) — system/type-specific; NaN for non-applicable module types

## Pipeline stages
`FC_STAGES` = {FINAL_COLD, FINAL_METROLOGY, COMPLETE, QC_STATUS, RECEPTION, TAB_CUTTING}  
`UG_STAGES` = {UNHAPPY, GRAVEYARD}  
Grading denominator = FC_STAGES ∪ UG_STAGES.  
`MODULE.currentStage_order >= 14` means the module passed through FINAL_WARM.

## Clusters
9 clusters in `SHORT` dict: CERN, CERN_JAPAN, France, Germany_BMBF, Germany_MPI, Italy, Japan, UK, USA.  
CERN_JAPAN is a virtual cluster: Japan modules shipped to CERN before completing QC (reclassified by `apply_cern_japan_cluster()`).

## Failure classification
`GRADING.FAILURE.*` is a JSON dict mapping test-key → `{reason, ...}`. Reason `"data_unavailable"` = missing data (not a real out-of-range failure). Priority order for exclusive classification: IV_MEASURE → Analog Readback → SLDO → Data Transmission → ADC Cal → VCal Cal → Injection Cap → LP Mode → Min Health Test → Tuning → Pixel Failure Analysis → Missing data only → Unclassified.  
`classify_failure_type()` distinguishes electrical vs. non-electrical failures.

Related memories: [[project-overview]], [[script-map]]
