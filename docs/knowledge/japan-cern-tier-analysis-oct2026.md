---
name: japan-cern-tier-analysis-oct2026
description: "Oct 2026 findings for CERN and Japan under the 3 yield tiers — why CERN has ~no green, Japan missing-data and 18-Jun bulk move, Analog Readback trim failures, PCB visual grades"
metadata:
  node_type: memory
  type: project
  originSessionId: ff1d5611-23c6-4f95-befc-9be8936411e9
  modified: 2026-10-08T11:52:32.080Z
---

Snapshot from the 2026-10-06 parquet (quad denominator 3794; green 28.3%, Yellow non-el 45.8%, No non-el 57.6%). Numbers will drift with new data.

**CERN (127 quads):** green 1, relaxed tier 49 (38.6%), no-non-el 74. Almost no green because non-el *green* grade passes only 3/127: parylene visual inspection (92 fail) and bare-module metrology FECHIPS_X (73). Relaxed-tier killers: IV (~25, incl. all 23 graveyard), 16 missing-only (all missing FINAL_METROLOGY.FLATNESS), disabled columns, pixel failure analysis, FECHIPS_X. The 25 that fail relaxed but pass no-non-el: 16 flatness-missing, 9 real (FECHIPS_X 7).

**Japan:**
- Fail relaxed but pass no-non-el (all-time 448 quads across clusters; Japan 2026-signoff 239): mostly *missing* non-el data (WP_ENVELOPE + MASS_MEASUREMENT ~167 together, FLATNESS 48); real fails are WP connectivity GA1/GA4, assembly metrology. Upper bound if all missing passed: 45%→69%.
- Failing no-non-el (455/1470, 31%): 433 have real electrical failures (SLDO, Analog Readback, Min Health, IV, PFA).
- **86 Japan modules were moved to Unhappy/Graveyard on 2026-06-18** (bulk clean-up of old HPK batches #44/#47/#48/#50/#51); makes June 2026 look like 56% failing. Excluding it, since-Apr-2026 fail rate (25.3%) ≈ before (25.9%). Mix shifted from SLDO (60%→12% of fails) to Analog Readback/IV.
- Analog Readback since Apr 2026: 79 modules, dominated by AR_VDDD_TRIM / AR_VDDA_TRIM above range [2,13] (trim code >13), then AR_IREF low; HPK #29 (10/14) drives Sept spike, HPK #51 15.
- "Completed" = month of sign-off (FC date, else Unhappy/Graveyard transition date via `plot_yield_evolution._ug_transition_date`).

**PCB visual inspection grades** (`PCB_0.<PCB_POPULATION|PCB_RECEPTION|PCB_RECEPTION_MODULE_SITE>.VISUAL_INSPECTION.*_GRADE`, not loaded by `load_quads`; read parquet directly and join on `MODULE.serialNumber`): no Japan module has overall grade 3; 7 have a grade-3 sub-grade (mostly WIREBOND_PADS_CONTAMINATION), 3 of them pass yellow and green. 7 have overall grade 5, 3 pass yellow. Grading criteria don't appear to read these.

Related: [[yield-tiers-three-category]], [[france-unhappy-surge-2026]], [[hpk-cern-failure-analysis]]
