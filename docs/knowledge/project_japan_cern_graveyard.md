---
name: project-japan-cern-graveyard
description: "Old Japan-CERN modules (~166) bulk-GRAVEYARDed Oct 2026 (cell isolation, fixed); 600 new shipped per CERN/Jp tab (40 Dec 2026, then 70/mo); CERN finishes own production first (60/month, done by Feb 2027)"
metadata:
  node_type: memory
  type: project
  originSessionId: 57a7f00d-bb67-429e-91dc-739ed1b6e31e
  modified: 2026-12-07T00:00:00.000Z
---

User confirmed (2026-11-10): all earlier Japan-CERN modules were set to GRAVEYARD on 6-7 Oct 2026 for a cell isolation issue, which has since been fixed.
- About 166 HPK in-kind modules, batches ~33-40, at HR and CERN. Their last stage before that was Nov 2025.

New plan (user, 2026-11-10): Japan sends CERN 600 new modules, spread out per the CERN/Jp tab of the production-plan sheet (gid=1797852441): 40 shipped in Dec 2026, then 70/month (through Aug 2027).
- It's fine that they complete late. They count under the loading activity, but the user wants them tracked.
- CERN prioritises finishing its own production before working on Japan-CERN modules.

**Why:** the Oct 2026 spike of "lost" modules is this bulk write-off, not a failure rate. Shipping is deliberately paced, not limited by capacity.

**How to apply:**
- In simulate_production.py, the `japan_cern` divert uses `schedule` (monthly quotas spread over each month's days), with total 600. The old modules don't count against it.
- Once Japan meets its own deliver target, HR modules are reserved for CERN and held until the schedule allows. CERN priority has no end date.
- Don't treat the Oct 2026 failures as a recurring yield loss.
- User (2026-11-17): CERN aims to assemble its own ~600 modules at 64/month, finishing well before Jul 2027, because from then it has to test the 600 Japan-assembled modules. Updated (user, 2026-12-07): CERN wants to assemble 60/month and complete its own production by February 2027. optimize_bm_distribution.py still has PACE_PM = {CERN: 64} (a version with 60 plus PRIORITY = [CERN], CERN's shortfall minimised first, was written on the AF checkout but not merged with upstream on 2026-12-12).

Related: [[feedback-sim-capacity]].
