---
name: classify-module-all-fix
description: Bug fix in classify_module_all — Non-electrical now counted independently from electrical labels in inclusive plot
metadata: 
  node_type: memory
  type: project
  originSessionId: 1169ff9b-c1be-490e-b0fe-6811a14b0a61
  modified: 2026-09-01T06:58:12.958Z
---

`classify_module_all` in `src/itkprod/grading.py` (was itkprod/grading.py) had an early-return bug: if any electrical label matched, it returned immediately and never appended "Non-electrical", making the inclusive Non-electrical bar identical to the exclusive one.

Fixed by computing `non_elec` keys (real keys not matching any FAILURE_PRIORITY prefix, after stripping value-filter-excluded keys) and appending "Non-electrical" to labels whenever `non_elec` is non-empty — regardless of whether electrical labels also exist.

**Why:** Inclusive means a module with SLDO + parylene failure should appear in both SLDO and Non-electrical. The old code only returned `["SLDO"]` for such a module.

**How to apply:** `classify_module` (exclusive) is unaffected. Only `classify_module_all` needed the fix. After fix: inclusive Non-electrical ≥ exclusive Non-electrical always. Example: Japan went from 66→78 in inclusive.

[[data-model]]
