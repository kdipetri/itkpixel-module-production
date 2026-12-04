---
name: denominator-stuck-loaded
description: "Yield denominator rules since 2026-11-11 — loaded modules count as completed, NOTCONSIDEREDINYIELDS dropped, \"stuck\" (old & idle) counted as failed"
metadata:
  node_type: memory
  type: project
  originSessionId: bd32c49c-de06-475a-8592-ac4e36533023
  modified: 2026-11-11T18:20:09.558Z
---

All in `grading.load_modules` (so every script using load_quads/load_triplets inherits it):
- `normalize_stage_codes`: `OB_LOADED_MODULE_CELL/*` and `LLS/*` stages -> `MODULE/LOADED` (in FC_STAGES); their UNHAPPY/GRAVEYARD -> MODULE/UNHAPPY / MODULE/GRAVEYARD; `MODULE/DETECTOR_FINAL` in FC_STAGES; raw code kept in `MODULE.currentStage_code_raw`.
- `MODULE/NOTCONSIDEREDINYIELDS` rows dropped entirely (not in numerator, denominator, or all-module counts) — user's explicit choice.
- **Stuck** (user chose "old and idle"): not completed AND first MODULE/INIT > 165 days ago AND last stage change > 90 days ago (ref date = latest stage change in the export). `_is_stuck` column; stuck modules are IN the denominator and treated as failed (tier columns zeroed). Shown as a purple "Stuck" segment in fraction-completed bars (assembly month/quarter/batch plots) and as a summary row in failure-category plots; user said NOT in the cluster progress plot (`plot_quad_cluster_progress.py` reads the parquet itself and doesn't use the flag).
- Scripts that read the parquet directly (plot_quad_cluster_progress, crosscheck_*, compare_warm_cold_stages) do NOT get the stuck flag; plot_quad_cluster_progress does call normalize_stage_codes.

Reworked modules (sent back after FC, or revived from Unhappy/Graveyard; ~30 of the 2025-assembled ones on 2026-11-11) are neither completed nor stuck while in rework — user decided to leave them OUT of the denominator (no "rework" category, no carrying over the previous outcome).

Related: [[grading-branch-upstream-v1]], [[yield-tiers-three-category]], [[adhoc-yield-script-pattern]]

**Since 2026-11-29:** `grading.load_modules` also drops modules from pre-production BM batches listed in `metadata/excluded_bm_batches.json`, the same list the production plots use. The user asked that "Adv pre Micron150" (USA, 9 modules) not be considered. This also removed the 32 France modules of the HPK pre-production batch from yield; denominator 5,452 → 5,414. Cumulative yield dates: stuck = date it became stuck, max(INIT+165 d, last change+90 d); Unhappy/Graveyard = latest move into that state.
