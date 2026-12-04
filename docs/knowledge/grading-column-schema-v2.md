---
name: grading-column-schema-v2
description: New module-grading column schema after non-electrical criteria were added; bitmap namespacing and loadable categories
metadata:
  node_type: memory
  type: project
  originSessionId: e5d4d17e-9fc5-43c2-b796-cfc393be9cbd
  modified: 2026-09-28T12:11:21.486Z
---

## Summary

The module-grading package (`../module-grading`) was substantially updated to include non-electrical criteria. The output parquet column schema has changed significantly.

**Why:** Non-electrical QC (metrology, wirebonding, parylene, visual inspection, wirebond-protection envelope) is now graded alongside electrical QC, with a separate bitmap per domain.

**How to apply:** `src/itkprod/grading.py` (then `grading_scripts/common.py`) still uses the OLD flat column names from before this change and is substantially out of date — any script that reads grade/failure columns needs updating.

---

## New column naming conventions (`GRADING.*`)

### Grade columns — now namespaced by bitmap group

| New column | Description |
|---|---|
| `GRADING.GRADE.electrical.<category>` | 1.0 = pass, 0.0 = fail (electrical bitmap group) |
| `GRADING.GRADE.non_electrical.<category>` | 1.0 / 0.0 / NaN (non-applicable for this module type/system) |
| `GRADING.GRADE.bitmap_electrical` | Integer bitmap, electrical group (bit 0x1 = green, 0x2 = modules_with_cc, 0x4 = marginal_trims) |
| `GRADING.GRADE.bitmap_non_electrical` | Integer bitmap, non-electrical group (bit 0x1 = green, 0x2 = wirebond, 0x10 = misalignment_EC, 0x20 = visual_insp_parylene_L2_EC, 0x100 = loading_mechanical_OB) |
| `GRADING.GRADE.bitmap` | Combined legacy bitmap (kept for backward compat) |

### Loadable categories (from `categories_rules.json`) — **boolean** columns

| Column | Meaning |
|---|---|
| `GRADING.GRADE.green` | True = passes electrical 0x1 AND non-electrical 0x1 |
| `GRADING.GRADE.modules_with_cc_non_electrical_green` | electrical 0x2 AND non-electrical 0x1 |
| `GRADING.GRADE.marginal_trims_non_electrical_green` | electrical 0x4 AND non-electrical 0x1 |
| `GRADING.GRADE.electrical_green_misalignement_L2_EC` | electrical 0x1 AND non-electrical 0x10 |
| `GRADING.GRADE.electrical_green_visual_inspection_parylene_L2_EC` | electrical 0x1 AND non-electrical 0x20 |
| `GRADING.GRADE.electrical_green_loading_mechanical_L2_OB` | electrical 0x1 AND non-electrical 0x100 |
| `GRADING.GRADE.electrical_green_wirebond_pull_test` | electrical 0x1 AND non-electrical 0x2 (NOT loadable=True in rules) |
| `GRADING.GRADE.loadable` | True if any `loadable=true` category matches |

Note: these are Python booleans (True/False), unlike raw grade columns which are floats (0.0/1.0/NaN).

### Failure analysis columns — also namespaced

`GRADING.FAILURE.electrical.<category>` and `GRADING.FAILURE.non_electrical.<category>`

e.g. `GRADING.FAILURE.electrical.green_electrical`, `GRADING.FAILURE.non_electrical.green_nonelectrical`

### New metadata columns

- `GRADING.MODULE.forbidden` — bool; True if module was force-failed by FORBIDDEN_STAGES/FLAGS
- `GRADING.MODULE.forbidden_reason` — string reason for forbidden status

---

## Grading categories (from `grading_rules.json`)

**Electrical bitmap:**
- `green_electrical` (master, bit 0x1)
- `modules_with_cc` (formerly `UpTo2CCPerModule_Stric_2PercBadPixel`, bit 0x2)
- `marginal_trims` (bit 0x4)

**Non-electrical bitmap:**
- `green_nonelectrical` (master, bit 0x1)
- `wirebond_pull_test` (bit 0x2)
- `misalignment_L2_EC` (bit 0x10, L2 EC system only)
- `visual_inspection_parylene_L2_EC` (bit 0x20, L2 EC system only)
- `loading_mechanical_L2_OB` (bit 0x100, L2 OB/OB-CF system only)

---

## What's stale in `src/itkprod/grading.py` (was itkprod/grading.py)

- `GRADE_CATEGORIES` / `GRADE_COLS` — reference old flat names like `GRADING.GRADE.green`, `GRADING.GRADE.yellow` (yellow no longer exists as a raw grade column)
- `YELLOW_GRADE_COLS` — contains many non-existent column names (e.g. `GRADING.GRADE.FE_dimension_L2_OB`, `GRADING.GRADE.UpTo2CCPerModule_Stric_2PercBadPixel`)
- `_add_main_grade_col` — references `GRADING.GRADE.UpTo2CCPerModule_Stric_2PercBadPixel` (renamed to `modules_with_cc`)
- `_add_yellow_col` — references many non-existent yellow grade columns
- `classify_failure_type` docstring says it operates on `GRADING.FAILURE.green` — this column no longer exists (split into electrical/non-electrical namespaces)

## Yellow grade concept in new schema

There is no single `GRADING.GRADE.yellow` column. Yellow = loadable but not green. Use:
- `GRADING.GRADE.loadable` AND NOT `GRADING.GRADE.green` for "yellow" 
- Or check individual loadable category columns


## Update Oct 2026
- Tier columns `loosen_5pct_badpix_cc_nonel_all_relaxations` / `_no_requirements` (bitmaps el 0x10 + nonel 0x80 / 0x40) now drive the yield plots: [[yield-tiers-three-category]].
- Failure blobs per category exist as `GRADING.FAILURE.electrical.<cat>` / `GRADING.FAILURE.non_electrical.<cat>` (12 columns) but only if the parquet was graded with include_failure_analysis: [[failure-columns-regeneration]].
- `src/itkprod/grading.py` (was itkprod/grading.py) yield-plot constants are updated; `GRADE_COLS`/`YELLOW_GRADE_COL` (loadable-based) remain only for triplet analysis.
