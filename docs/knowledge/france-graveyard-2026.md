---
name: france-graveyard-2026
description: France Graveyard module analysis — recent cohort (Jun–Sep 2026) failure patterns
metadata: 
  node_type: memory
  type: project
  originSessionId: b00ea6c9-db07-4bec-bbfc-7e74e13b2b24
  modified: 2026-09-16T12:35:47.882Z
---

## Finding (Sep 2026)

60 France Graveyard modules total; 17 in Jun–Sep 2026 cohort.

**Recent vs. older flag shift**:
| Flag | Recent (17) | Older (43) |
|---|---|---|
| SENSOR_CLEAVAGE | 5 (29%) | 4 (9%) — **3× up** |
| BAD_DURING_WB | 4 (24%) | 2 (5%) — **5× up** |
| BAD_DURING_ASSEMBLY | 6 (35%) | 18 (42%) — stable |
| BAD_DURING_COATING | 2 (12%) | 11 (26%) — down |

**Merged reason groups for recent 17**:
1. **Sensor cleavage** (5): 24810230, 24840473, 24810219, 24830119, 24830171
2. **Assembly/wirebonding chain** (4): 25211391, 24221312, 24820993, 24830664
3. **Assembly failure only** (3): 24821602, 24242983, 24821294
4. **FE chip failure** (3): 24820531 (all-chips LP-mode comm), 24820248 (chips disabled), 24820730 (masking + chip disabled)
5. **Parylene only** (1): 24810336
6. **No flag** (1): 24810370

**Hypotheses** (not confirmed with the site):
1. Wirebonding: the SENSOR_CLEAVAGE + BAD_DURING_WB increase could point to wirebonding/handling in 2026 — cleavage is often caused by excess wirebonding force.
2. Parylene masking / coating / unmasking: the mechanical steps around parylene (applying and removing the mask, handling during coating) could also cause cleavage or damage that is only flagged later. Note that BAD_DURING_COATING itself fell in this cohort (26% → 12%), so this would show up as cleavage rather than as a coating flag; compare the cleavage modules' last stage before Graveyard with their parylene dates.

**Bare module batches (recent)**: HPK #5 (4), IZM #17 (2), HPK #2 (2), HPK #3 (2), Advafab #12 (1), #1 (1), #6 (1), HPK #7 (1).

**MODULE.flags**: ndarray — iterate directly; `or []` guard throws numpy ambiguity error.

**How to apply**: New Graveyard spike → check SENSOR_CLEAVAGE + BAD_DURING_WB rates first, and whether the flagged modules failed right after wirebonding or after parylene masking/coating/unmasking.

**Update (user, 2026-12-14):** the 2026-10-15 bulk day (24 France quads to Graveyard on one day) was sensor cleavage
in one batch of parylene-coated modules: a known one-off. It is in `KNOWN_BULK` (`agents/detectors.py`) and
`agents/checklist.md`, so it isn't read as a failure-rate trend.
