---
name: failure-columns-regeneration
description: "graded.parquet can lack GRADING.FAILURE.* columns, silently breaking failure-category plots; how to regenerate and what the failure analysis now measures"
metadata:
  node_type: memory
  type: feedback
  originSessionId: ff1d5611-23c6-4f95-befc-9be8936411e9
  modified: 2026-11-11T17:41:13.194Z
---

`data/graded.parquet` is produced by `make grade` (`monitoring/grade.py`, same settings as `../module-grading/run.py`: input `data/df_pixel_modules_expanded_with_qc.parquet`, `include_failure_analysis=True`, ~20 min). A parquet from an earlier export had NO `GRADING.FAILURE.*` columns, and `analyze_quad_yield.py` still exited 0 — every failure landed in "Non-electrical" and all electrical categories were 0.

**Why:** a rerun once looked clean (exit code 0) while every failure had been mislabelled, and it overwrote good outputs. Check the failure plots after every regrade.

**How to apply:** After any rerun on a new parquet, check the group columns `GRADING.FAILURE.electrical` and `GRADING.FAILURE.non_electrical` exist (plus per-path `GRADING.FAILURE.<group>.<category>`) and eyeball `output/failure_categories_inclusive_all_clusters.png` (electrical categories must be non-zero; exclusive category counts should sum to the number of non-loadable modules). Back up graded.parquet before regenerating.

**Failure analysis basis (analyze_quad_yield.py, since 2026-11-11):** "fails" = not `GRADING.GRADE.loadable`; blob = upstream group failure blobs (`GRADING.FAILURE.electrical` + `.non_electrical`, nested `{target, out_of_range, missing, target_extra}` or `{"_status": ...}`) flattened by `_flatten_group_blob` into the old `"<stage>.<test>.<param>": {reason, ...}` format. `FAILURE_PRIORITY_FILTER` is now empty (group blobs already judge blockers against the module's target path).

Related: [[yield-tiers-three-category]], [[grading-column-schema-v2]]
