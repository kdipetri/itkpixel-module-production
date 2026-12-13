---
name: unhappy-recovery
description: Quads after Unhappy (Dec 2026) - 10% ever Unhappy; after-FC episodes recover as well as clean modules, pre-FC ones do not; open Unhappy adds only ~+1-2 yield points; 2026-06-18 Japan bulk move; cluster practice differs
metadata:
  type: project
---

Validated over 3 investigation and validation rounds; details in `studies/retests/NOTE.md`. Data 2026-12-13.
- 10% of production quads were ever Unhappy. Half are first moved at / after Final Cold (they recover like clean modules, 75 vs 77% loadable). The other half are moved before Final Cold (51% loadable).
- Today's open Unhappy will add only ~+0.8 to +2 points to the loadable yield. Don't treat the yield as pessimistic because of Unhappy.
- **2026-06-18:** Japan moved 114 old-HPK quads to Unhappy in one day. This dominates the open Unhappy backlog (age ~177 d), so avoid age cuts near 180 d.
- Returns within a day are bookkeeping toggles. Stage-sign-off `comment` / `rework` fields are empty.
- "Retested → loadable" is circular: tests only exist once the module is back at the stage.
- Sites use Unhappy very differently (3–16% of quads; UK / USA return fast, CERN / BMBF slowly, France often to Graveyard). Never-Unhappy is therefore not a clean control across clusters.

**Why:** first-pass conclusions here were wrong twice and were caught by independent validators.
**How to apply:** use these facts and artefacts as a checklist in any Unhappy, yield or retest analysis.
