---
name: france-unhappy-surge-2026
description: Root-cause investigation of France Unhappy module surge (Jul–Sep 2026)
metadata: 
  node_type: memory
  type: project
  originSessionId: b00ea6c9-db07-4bec-bbfc-7e74e13b2b24
  modified: 2026-09-16T12:35:36.028Z
---

## Finding (Sep 2026)

France Unhappy count jumped sharply: 9 in Jun 2026 → 13 in Aug → 23 in Sep (64 total by 2026-09-16).

**Primary driver**: HPK #7 (9 modules) and HPK #8 (7 modules) — early-batch bare modules from poor-yield lots assembled in Jun–Jul 2026. Both batches dominated the "pulled early (no Final Cold)" cohort.

- 37/51 recent Unhappy modules were pulled early (no Final Cold)
- 14/37 pulled early had last stage = ASSEMBLY; most of the rest stopped at WIREBONDING or INITIAL_WARM
- HPK #7/#8 overwhelmingly stopped at ASSEMBLY (no Initial Warm)
- Advafab #12 (Apr 26) and #13 (May 26) also contributed 9 modules, mostly pulled at WIREBONDING

**Failure category**: 37/51 classified as **IV Measure** (IV_MEASURE.passed_QC*); 7 Non-electrical; 4 with no category (nan).

**MODULE.flags note**: flags column is an ndarray — use `for f in row["MODULE.flags"]` directly; the `or []` guard raises numpy ambiguity error and silently swallows flags.

**Why**: France is assembling new modules from poor-yield early batches (HPK #7/#8 known to have high defect rates) with many failing before reaching thermal cycling.

**How to apply**: When France Unhappy count looks anomalously high, check HPK #7/#8 and Advafab #12/#13 batch fractions first. The pull-early rate (no FC) is the key distinguishing metric vs. older cohorts where >75% reached Final Cold.
