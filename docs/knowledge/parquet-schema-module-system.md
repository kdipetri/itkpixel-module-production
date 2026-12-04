---
name: parquet-schema-module-system
description: GRADING.MODULE.module_system was dropped from the parquet; add_module_category now falls back to cluster-code mapping
metadata: 
  node_type: memory
  type: project
  originSessionId: b00ea6c9-db07-4bec-bbfc-7e74e13b2b24
  modified: 2026-09-10T13:46:44.285Z
---

The Sep 10 2026 parquet export dropped `GRADING.MODULE.module_system` (and all non-electrical `GRADING.GRADE.*` columns — only green, marginal_trims, UpTo2CCPerModule_Stric_2PercBadPixel, bitmap remain).

**Impact:**
- `add_module_category()` in `src/itkprod/grading.py` (was itkprod/grading.py) crashed with `KeyError: 'GRADING.MODULE.module_system'`, blocking sections 9–11 of `analyze_quad_yield.py` and the cluster/site yield plots.
- Non-electrical grade columns absent → `yellow` grade == `main` (electrical only). This is handled gracefully by `_add_yellow_col` (skips missing columns) and `_intersect_yellow_blob` (`row.get()` returns None for absent columns → skips silently).

**Fix applied (Sep 10 2026):** `add_module_category` checks for the column and falls back to `MODULE.cluster_code` via `_CLUSTER_TO_MODULE_SYSTEM`:
- FRANCE, GERMANY_BMBF, CERN → OB
- JAPAN, ITALY, CERN_JAPAN → EC (OE)
- UK, USA, GERMANY_MPI → IS

OB-CF cannot be distinguished from OB without module_system; combined as "OB" (the combine_ob_cf=True default).

**Why:** `_IS_MISASSIGNED_AS_OB_CLUSTERS` already encoded the OB cluster list; the EC/IS mapping follows known ITk pixel production site assignments.

[[data-model]] [[script-map]]
