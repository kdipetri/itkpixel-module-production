---
name: disabled-columns-prefix-fix
description: Bug fix — Disabled Columns FAILURE_PRIORITY prefix had wrong .GRADING. segment; modules were mislabelled Non-electrical
metadata: 
  node_type: memory
  type: project
  originSessionId: b00ea6c9-db07-4bec-bbfc-7e74e13b2b24
  modified: 2026-09-15T09:11:12.976Z
---

`FAILURE_PRIORITY` had the wrong prefix for the "Disabled Columns" category:

```python
# wrong (had extra .GRADING. segment):
("Disabled Columns", "E_SUMMARY.GRADING.MODULE_DISABLED_COLUMNS_NUMBER")
# correct:
("Disabled Columns", "E_SUMMARY.MODULE_DISABLED_COLUMNS_NUMBER")
```

The same key in `FAILURE_PRIORITY_FILTER` was corrected identically.

**Effect before fix:** Any module whose only `real_keys` were `E_SUMMARY.MODULE_DISABLED_COLUMNS_NUMBER`
fell through all FAILURE_PRIORITY prefix checks and landed in "Non-electrical". The filter (actual > 6144)
was never applied because the prefix never matched.

**Effect after fix (Sep 15 2026):** 32 France modules moved from Non-electrical → Disabled Columns.
Category plots and failure-type plot are now internally consistent for France.
The filter threshold (actual > 6144 = ≥ 3 connected-chip columns disabled) now applies correctly.

**Residual:** 7 France modules remain as "Non-electrical" in category plots but show as "Electrical only"
in the failure-type plot — same class of mismatch, different unknown E_SUMMARY subkey. Small enough to
investigate separately.

**Why the inconsistency existed:** `classify_failure_type` uses `ELEC_FAILURE_PREFIXES = ("E_SUMMARY.", "IV_MEASURE.")`
to identify electrical keys — any `E_SUMMARY.*` key is electrical. `classify_module_all` uses the narrower
FAILURE_PRIORITY prefix list. Any `E_SUMMARY.*` key absent from FAILURE_PRIORITY is called "Non-electrical"
by the category classifier but "Electrical" by the type classifier.

[[data-model]] [[classify-module-all-fix]]
