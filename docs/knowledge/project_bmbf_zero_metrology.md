---
name: project-bmbf-zero-metrology
description: Known states (user, 2026-12-14) - BMBF all-zero bare-module reception metrology (grading to treat as missing); Japan HPK 54 quads on hold at HR; Advafab 13 by site
metadata:
  type: project
---

- **BMBF zero metrology.** 574 BMBF production quads have bare-module reception metrology (Bonn, receptions Jan–Sep
  2026) with FECHIPS_X = FECHIPS_Y = SENSOR_X = 0; no other cluster has a zero, and the zeros stop in Oct 2026. The
  grading fails them on `QUAD_BARE_MODULE_METROLOGY.FECHIPS_X`: 169 of BMBF's recent non-electrical failures (60 d to
  2026-12-12). Without them BMBF's loadable yield is flat (48% vs 49%, 60 d vs previous 180 d) instead of 21% vs
  38%. The user knew the data are missing; the grading will be adjusted to allow these modules. Found by the triage
  trial, 2026-12-14.
- **Japan HPK 54 on hold.** 33 HPK 54 quads (assembled Jun 2026) have sat at HR at INITIAL_WARM / PARYLENE_MASKING
  since June: deliberately on hold (user, 2026-12-14, "pretty sure"). They become stuck by the yield rules in
  late 2026.
- **Advafab 13** (May 2026 batch, assembled Jun–Aug 2026, 183 outcomes by 2026-12-13): ~90% loadable at UK, ~73%
  Italy; France 36–64% (pull-early pattern, [[france-unhappy-surge-2026]]); BMBF failures are the zero metrology;
  CERN 39% in the last 30 d with 7 of 12 failures on `QUAD_BARE_MODULE_METROLOGY.FECHIPS_Y<SENSOR_Y` (not
  investigated).

**How to apply:** `agents/detectors.py` leaves zero-metrology-only failures out of the yield / failure-mix trends
(`ZERO_BM_COLS`, checklist slug `zero-metrology`), keeps a per-cluster count of zero records as a data check, and
leaves HPK 54 out of the stuck trend (`KNOWN_HOLDS`). Remove both once the grading change lands and the hold ends.
