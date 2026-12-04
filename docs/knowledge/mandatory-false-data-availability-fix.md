---
name: mandatory-false-data-availability-fix
description: "Why mandatory:false in secondary criteria files doesn't fix missing-data failures, and how to fix it in the evaluator"
metadata:
  node_type: memory
  type: feedback
  originSessionId: e5d4d17e-9fc5-43c2-b796-cfc393be9cbd
  modified: 2026-09-28T17:36:05.934Z
---

`mandatory: false` in secondary override files (like `yellow_mechanical_OBCF.json`) does NOT suppress missing-data failures for the `loading_mechanical_L2_OB` bitmap.

**Why:** `add_data_availability_columns` in `run_grading.py:332` is called with the **union of master criteria** (`nonel_green_criteria.json` + electrical master), not the merged criteria. The `data_available=0/1` columns are set based on the BASE criteria. If SENSOR_Y is mandatory in the base, `data_available=0` for missing data. The evaluator then fails the module at line 515 (`if data_available == 0: return False`) before it ever checks the secondary's `mandatory: false`.

**The correct fix:** `_all_criteria_non_mandatory` helper + early-return in `_evaluate_one_test` in `evaluator.py`. When `data_available==0`, if ALL applicable criteria in the MERGED criteria_cache are non-mandatory (`skip=True or mandatory=False`), return True (pass) instead of False. This keeps the data_available gate for tests with at least one mandatory field, while letting fully-optional tests pass with missing data.

**Critical gotcha:** `skip: true` criteria have `mandatory=True` by default. The non-mandatory check must use `any(not c.skip and c.mandatory for c in applicable)`, NOT `_any_mandatory()`. Using `_any_mandatory()` alone causes `skip:true` criteria (e.g. FECHIPS_Y) to incorrectly block the all-optional test.

**Validated results (Sep 2026):**
- France FC `loading_mechanical_L2_OB`: 400/554 (72.2%) -> 511/554 (92.2%) correct
- France FC `green_nonelectrical`: 18.8% -- unchanged/strict (correct)
- Green fails with data_unavailable: 122 -- green still correctly fails missing-data modules
- Loadable remaining `_data_available` failures: 14 (legitimate -- UNHAPPY/GRAVEYARD with missing mandatory data)

**Do NOT fix by changing the base criteria** (`nonel_green_criteria.json`). That approach makes green pass for missing-data modules (28.3% green with contamination vs 18.8% correct).
