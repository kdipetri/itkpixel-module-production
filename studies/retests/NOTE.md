# What happens to quad modules after Unhappy

Data: export of 2026-12-13, production quads (yield rules of `itkprod.grading`).
Study: `retest_recovery.py`; tables in `output/retests/retest_recovery.md`; figures `output/retests/retest_recovery_*.png`.
Status: **validated** (3 investigation and validation rounds, see the end). Trial of the agent workflow in `docs/research_questions.md` (item C6).

## Method
- The export keeps only the latest test per stage, so failed attempts are not visible.
- Episodes are read from the stage history:
  - an *episode* is a MODULE/UNHAPPY sign-off;
  - its *origin* is the stage before it;
  - its *result* is the next stage: returned to the pipeline / Graveyard / still Unhappy.
- Module outcome = current state:
  - completed (Final Cold stages or loaded), split by the current loadable grade;
  - in the pipeline;
  - Unhappy;
  - Graveyard.

## Findings
1. **Frequency.** 10% of production quads (768 / 8018) have been in Unhappy at least once.
   - There are two different processes, about half each:
     - **at / after Final Cold** (374 modules): failed Final Cold, or later regrade / loading problems;
     - **before Final Cold** (394): modules pulled out mid-pipeline.
   - The share of first episodes that returned:
     - at / after Final Cold: 72%; 75% of those that completed are loadable;
     - before Final Cold: 57%, and only 51% loadable;
     - for comparison, never-Unhappy completed quads are 77% loadable.
2. **Recovered modules.** Modules sent to Unhappy at / after Final Cold recover as well as the rest: 75% vs 77% loadable, and no gap within clusters.
   - The loss is in modules pulled out before Final Cold.
   - Within clusters, ever-Unhappy completed quads are clearly worse overall (UK 70 vs 91%, Japan 63 vs 80%), and that gap comes from the before-Final-Cold modules.
3. **What happens after.** Same-stage retests and rework at an earlier stage end loadable equally often: 78% / 76% of completed at / after Final Cold, 63% / 44% before.
   - Modules that move on to a later stage do worse: 57% / 41%.
   - 8% of returns happen within a day. These are bookkeeping toggles, and those modules are healthy.
4. **Effect on the yield.**
   - Today's 298 open Unhappy episodes (64% from before Final Cold) should add **about +0.8 to +2 points** to the 60.2% loadable yield.
   - The range covers the return model, the loadable share used, and how the 76 open bulk-move episodes are treated.
   - The yield is therefore *not* materially pessimistic.
   - Returned modules leave the yield denominator until they complete again, so the yield can rise temporarily.
5. **Cluster practice differs.**
   - Share of quads ever Unhappy: 3–16%.
   - Non-bulk first episodes back within 90 d: from 13–16% (CERN, Germany BMBF) to 68–73% (UK, USA).
   - First episodes ≥ 270 d old that returned: 56% (France, BMBF) to 91–100% (UK, USA, MPI); France sends 41% of those to Graveyard.
   - Some of these groups are small (CERN n=15, BMBF and MPI n=16 among the old episodes).
6. **The grade follows the latest test.** Returns with a new test at the same electrical stage end 80% loadable vs 33% without.
   - This is **not causal**: a test is only recorded once the module is back at the stage, and failed retests leave no record.
7. **Software versions (open, backlog item C6b).** The failed attempt is not stored.
   - A time-matched control (same site, Final Warm and Final Cold within ±30 d) shows a changed YARR version in recovered Final Cold retests 16 times vs 5.0 expected; the analysis version shows no change.
   - This is suggestive only: version rollouts cluster by site and time.

## Data artefacts found (now in the agent checklist)
- **2026-06-18 bulk move:** 114 Japan quads (old HPK batches) moved to Unhappy in one day. 76 are still open. They dominate today's open episodes (median age 177 d) and bias any age cut near 180 d.
- **Bookkeeping toggles:** returns within a day (8%), and repeated INIT↔ASSEMBLY sign-offs within minutes.
- **Graveyard is reversible:** 152 quads left Graveyard, and 109 are back. The effect on these results is negligible.
- `comment` / `rework` fields of stage sign-offs are empty: the stage sequence is the only record of what was done.

## Validation history
- **Round 1:** headline numbers reproduced.
  - Refuted: "the yield is somewhat pessimistic" (the > 180 d cohort sat on the bulk move).
  - Raised: within-cluster gaps, two mixed populations, toggles, the right yield measure, Graveyard reversibility, software attribution.
- **Round 2:** revision confirmed in part.
  - Refuted: "retests drive recovery" (circular) and "cluster differences are censoring" (they are practice).
  - Refined: population-specific shares, and the bulk move no longer predicting itself.
- **Round 3:** nothing refuted.
  - Reworded: finding 2 (the gap is only before Final Cold) and the upper end of finding 4 (+2, not +1.4).
- Validator code and outputs: `/data/karri/itkpixel-agents/2026-12-13-retest-recovery/validator{,2,3}/`.

## Open
- C6b: software / configuration attribution of recoveries.
- Do recovered modules hold up at loading? Only 9 have reached a loading site so far; track as loading ramps up.
