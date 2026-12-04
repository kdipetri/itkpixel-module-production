---
name: uk-yield-sep2026
description: "UK cluster yield snapshot Sep 2026: overall rate, UG drivers, Aug–Sep dip from weak batches (Advafab #4/#7, built at OX), worst batches"
metadata: 
  node_type: memory
  type: project
  originSessionId: a65a8561-77cd-44b4-9b1d-b838dc332d0e
  modified: 2026-09-28T11:46:25.758Z
---

UK cluster (433 modules, data as of 2026-09-22):
- Yellow 55.4% (240/433), Green 38.6% (167/433)
- FC-only yellow 80.3% (237/295) — the 55% overall is dragged down by a 32% UG rate
- UG: 138 modules (82 Unhappy + 56 Graveyard); spread roughly evenly across sites (LIV 33%, GL 30%, OX 31%)

**Why:** High UG rate is the single biggest yield driver. Within FC, Disabled Columns (80 modules with dc>0) kills green but only 25 of those also fail yellow. Green–yellow gap (73 modules): 59 from UpTo2CC, 14 from marginal_trims.

**Recent trend (Aug–Sep 2026):** Yellow yield fell from ~85% (May–Jun) to 71% (Aug), recovering to 76% (Sep partial). The drop comes from **batch quality**: Advafab #4 (33% yellow) and Advafab #7 (25%), the two weakest UK batches overall, were built at Oxford (OX) in Aug–Sep. That is why OX shows 43% yellow in Aug and 46% in Sep while LIV and GL (other batches) stayed at 80–93%. It is not a site effect: Advafab #7 is low at every cluster (see [[usa-yield-batch-site-analysis]]).

**Worst batches:** HPK CERN #4 (25% yellow, 55% UG rate), Advafab #7 (43%), Advafab #4 (51%), IZM #20 (32%).

**Saved artefact:** `../grading_scripts/output/uk_unhappy_since_aug2026.csv` (old backup dir) — 36 unhappy modules since 2026-08-01, with serial numbers, batch, site, date, stage-moved-from, FC result, failure category. Sep 2026 surge includes 7 Disabled Columns cases (all from LIV HPK batches #9/#11/#12).

**How to apply:** When asked about UK yield health, use these numbers as baseline. The OX + Advafab #4/#7 thread is the most active investigation area.
