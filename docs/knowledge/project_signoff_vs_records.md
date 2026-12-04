---
name: project-signoff-vs-records
description: "Stage sign-offs (MODULE.stages) are often bulk-entered; per-step timing should come from test/process records, with sign-offs only as a checked fallback"
metadata:
  node_type: memory
  type: project
  originSessionId: 57a7f00d-bb67-429e-91dc-739ed1b6e31e
  modified: 2026-11-06T18:34:56.831Z
---

Found 2026-11-06 while building simulate_production.py. For per-step timing, use the test / process record dates (GLUE_MODULE_FLEX_ATTACH.date, WIREBONDING.date, E_SUMMARY scan times, DE_MASKING / PARYLENE dates, THERMAL_CYCLING start/end), not stage sign-offs. Consecutive downstream stages are often signed off together (0 days apart, e.g. USA TC→FW→FC).

Sign-offs agree with records within 2 days for electrical tests and thermal cycling (~75–95% at most clusters). Parylene masking/coating/unmasking sign-offs lag records by 1–5 weeks at Japan, Germany BMBF, CERN and USA. The UK is the exception (close agreement).

Record coverage gaps:
- France: no assembly (glue) records.
- Italy: glue and bonding under 50%; coating 12%.
- Masking and unmasking: about 1/3 missing at several clusters.
- Some sites bulk-enter process records too, e.g. GL bonding and unmasking: ~20–50 modules on ~1–4% of days.

Site capacities grew strongly during 2025–26, so one stationary calibration over 12 months under-predicts recent output.

**Why:** naive stage-to-stage durations or a single-window calibration give wrong waits and capacities.
**How to apply:**
- Prefer records.
- Fall back to sign-offs only per site/step where they agree (≥60% within 2 days), or where no records exist.
- Treat bulk-entered steps as unrecorded.
- Calibrate per quarter.
Output: output/capacity_planning/sim_signoff_crosscheck.csv.
