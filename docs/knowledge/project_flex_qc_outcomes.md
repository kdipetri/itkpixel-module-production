---
name: project-flex-qc-outcomes
description: Flex QC outcome rule (Unhappy then cleared = Ready), failure-cause data quirks, first yield/time findings (Dec 2026)
metadata:
  type: project
---

Written 2026-12-07 from the 2026-12-07 flex parquet (`monitoring/pcb_parquet.py`, `plot_flex_yield.py`, `plot_flex_time.py`).

**Outcome rule** (`pcb_parquet.final_outcome`), agreed with the user:
- Graveyard wins.
- Otherwise, a READY / PCB_RECEPTION_MODULE_SITE / COMPLETE / MODULE stage after the last UNHAPPY means the flex was cleared → Ready.
- Otherwise Unhappy.

The old precedence (graveyard > unhappy > ready) counted cleared flexes as Unhappy.
- Only 83 flexes are Ready after their last Unhappy.
- 510 went Ready → Unhappy, 419 of them while still at the QC site (re-inspection), and these stay Unhappy.
- An earlier claim of "593 Unhappy later ready" was wrong.

**Cause data quirks:**
- `PCB.flags` are plain strings (not dicts) and sparse: mostly BROWN_MARKS_ON_TRACES (~170), some QA_DUMMY / BAD_*.
- Module-site metrology fails on 695 flexes, mostly ones used anyway, so it is not a rejection cause by itself.
- 12% of failed flexes have no failed test recorded.

**Findings (decided flexes, Tecnomec bare batches excluded):**
- Overall QC yield is 76% of 8,681 decided.
- Failure causes. A flex with several failed tests counts under the first group in the order mechanical (dowel / layer thickness / metrology) → HV/LV → visual → module site (user, 2026-12-08):

  | Cause | Share of failures |
  |---|---|
  | Visual (population + reception + tab cutting) | 78% |
  | None recorded | 12% |
  | HV/LV | 5% |
  | Dowel tolerance | 4% |

- **The three visual tests are one check filed in different slots.** Each QC site records its incoming visual / gross-defect inspection in its own slot:
  - PUC: PCB_POPULATION.VISUAL_INSPECTION, for 75% of its flexes, about 24 d after delivery.
  - Lecce: PCB_RECEPTION.VISUAL_INSPECTION, about 48 d after delivery.
  - Siegen / UK: PCB_QC.QUICK_TAB_CUTTING_INSPECTION ("Tab cutting and gross defect inspection").

  The plots merge them (user, 2026-12-08). Bare-PCB reception tests (layer thickness, dowel, metrology) are recorded about 150 d before QC-site delivery and almost never fail.
- By site, with the visual tests merged: failure rates are Lecce 33%, PUC 31%, Siegen 24%, UK 18%, Oklahoma 10%. Visual dominates everywhere except Oklahoma, where HV/LV rejects are about as common as visual ones (Oklahoma records 132 of all 211 HV/LV failures). PUC records most of the post-population dowel failures (104 of 137).
- Worst batches: N2 49%, N10a 65%, N1 68%. Best: GO0 97%, NA 92%, HR2 91%.
- By QC site: Oklahoma 90%, UK 82%, Siegen 76%, PUC 69%, Lecce 67%.
- Delivery → decision medians: UK 38 d, Siegen 45, PUC 45, Lecce 53, Oklahoma 165. Oklahoma holds 313 open flexes, all older than 180 d.

Related: [[project-os-flex-supply]].
