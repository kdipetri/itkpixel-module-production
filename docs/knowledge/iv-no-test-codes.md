---
name: iv-no-test-codes
description: Export IV pass codes 1=pass, 15=fail, 0 (FW)/2 (FC)=no IV test; module-grading counts no-test as an IV failure
metadata:
  type: project
---

In the export, `MODULE.MODULE/{FINAL_WARM,FINAL_COLD}.IV_MEASURE.passed_QC2p10p5` (and the BREAKDOWN_VOLTAGE_ / LEAK_PER_AREA_ variants) are codes:
- 1 = passed, 15 = failed.
- No IV test at that stage = **0 at Final Warm** (BREAKDOWN/LEAK sub-codes: 2) and **2 at Final Cold**. These counts match the rows with no `IV_MEASURE.passed`.

module-grading's criterion `passed_QC*` (sel [1,1]) therefore marks a missing IV test as an **out_of_range IV failure**, not missing data.

On the 2026-11-29 export, 816 non-loadable quads were classified "IV Measure". Only 48 had a real IV fail; the rest were Graveyard/Unhappy-incomplete modules that left the flow before FW/FC.

**How to apply:**
- `monitoring/plot_yield_drivers.py` (`_fix_iv`) treats codes 0/2 as missing data. They're dropped for Unhappy/Graveyard modules and become data_unavailable otherwise.
- The old exclusive/inclusive `failure_categories_*` plots (analyze_quad_yield) still overcount IV.
- Worth raising upstream (reports export / module-grading). Related: [[failure-columns-regeneration]], [[yield-tiers-three-category]].
