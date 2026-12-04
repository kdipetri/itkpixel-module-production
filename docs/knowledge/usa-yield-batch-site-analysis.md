---
name: usa-yield-batch-site-analysis
description: "USA quad yield analysis by batch × site vs Italy/Other; methodology, key findings, correction factors"
metadata:
  node_type: memory
  type: project
  originSessionId: e5d4d17e-9fc5-43c2-b796-cfc393be9cbd
  modified: 2026-09-30T12:46:57.031Z
---

## Denominator definition
Use `FC_STAGES | UG_STAGES` from `src/itkprod/grading.py` (was itkprod/grading.py) — **not** a hand-written set. The official script determines "completed FC" by **stage membership**, not FC date presence. `src/itkprod/grading.py` (was itkprod/grading.py) FC_STAGES includes:
- MODULE/FINAL_COLD, MODULE/FINAL_METROLOGY, MODULE/COMPLETE
- MODULE/QC_STATUS, MODULE/RECEPTION, MODULE/TAB_CUTTING  ← often missed in ad-hoc scripts

Site attribution: FC site → FW site → assembly site (vectorized, no apply()).

## Totals (Sep 2026, all-time, L1+L2 quad)
- USA: 82/241 (34%)
- Italy: 105/144 (73%)
- Other: 357/799 (45%)

## Adjusted USA yield scenarios
- Excl LBNL: 73/204 (36%) — LBNL had 37 modules, barely moves overall
- Excl LBNL + thin-quad (L1_quad in FC_STAGES) forced pass: 85/204 (42%)
- ANL alone after thin-quad fix: 43/55 (78%) — ANL performs well on L2_quad

## Key per-batch findings
**Advafab-HPK #4**: 0% USA vs 72% Italy — all USA at LBNL (0/4) or ANL (1/2). LBNL failures on 2026-08-26 with very high disabled-column counts, on the same day (same pattern as #7).

**Advafab-HPK #7**: 12% USA, 33% Italy, 27% Other — low yield everywhere (batch-wide). At LBNL, on top of that, a group of 10 modules failed Aug 7-18 with very high disabled-column counts.

**Advafab-HPK #14**: 0/14 USA (0%) — all L1_quad thin quads at ANL. Known grading selection issue; FC-completing modules should be treated as pass pending fix.

**HPK-CERN #3/#4/#6**: USA 33-42% vs Italy 82-95%. Systematic gap. See [[hpk-cern-failure-analysis]].

## LBNL pattern
Same-day groups of failures with very high disabled-column counts at LBNL (forbidden + BAD_FECHIP flags, DCs 50k–400k), on Aug 7–18 (#7) and Aug 26 (#4). Consistent with a handling event; not confirmed with the site.

**Why:** failures clustered on a few dates with very high DC counts look different from batch-wide yield loss.
**How to apply:** When evaluating LBNL failures, check date clustering and DC magnitude before attributing them to the batch or to the site.
