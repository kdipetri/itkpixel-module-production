---
name: project-us-assembly-pace
description: "USA quad assembly averages ~80/month (120 in Oct 2026); thin batch 23 finished before the 2026 holidays, so thin no longer competes with thick from Jan 2027"
metadata:
  node_type: memory
  type: project
  originSessionId: af1ecf46-6efe-4471-8582-3c1a0a6d2503
  modified: 2026-11-17T12:06:39.508Z
---

The user said (2026-11-17) that the USA averages about 80 modules/month. It has shown it can build more than 100/month (120 in Oct 2026). The USA will certainly finish thin (L1) batch 23 (100 BMs) before the end-of-year holidays.

**Why:** monthly data shows the USA alternating thin and thick months, which looks like a lower thick rate. Don't model thin as blocking thick after the holidays.

**How to apply:** optimize_bm_distribution.py uses PACE_PM USA = 80 and PACE_FROM USA = 2027-01-04, and SHARED_THIN is empty. The USA's thick BMs must arrive by early January, and USA lag is the longest at a median ~42 days for Advafab. Related: [[feedback-sim-capacity]], [[project-japan-cern-graveyard]].

Flexes (user, 2026-11-17): Oklahoma qualifies US flexes as fast as ANL needs and can easily do 100/month. The low recent QC throughput is demand-driven, not a capacity limit. optimize_flex_distribution.py sets QC_RATE_PM = {Oklahoma: 100}.
