# Artefact checklist for analysis agents

Every investigator and validator works through this list before stating a claim. For each item, either show it
doesn't affect the claim or handle it. Sources: `docs/knowledge/` (open the linked file for details) and validated
studies. Add new artefacts here when a validation finds one (the investigation cycle in `docs/research_questions.md`).

## Population and yield rules
- [ ] **Use `itkprod.grading.load_quads()` / `load_triplets()`**, not the raw parquet. It applies the excluded
  pre-production BM batches, CERN_JAPAN, loaded stages → MODULE/LOADED, NOTCONSIDEREDINYIELDS dropped and the stuck
  flag. Scripts that read the parquet directly get none of this. [[denominator-stuck-loaded]], [[adhoc-yield-script-pattern]]
- [ ] **Stuck modules count as failed** in the yield (first INIT > 165 d ago and idle > 90 d); they have all tier
  passes cleared.
- [ ] **Modules in rework leave the denominator** until they complete again (sent back after Final Cold, revived from
  Unhappy / Graveyard), so the yield can rise temporarily.
- [ ] **Site attribution** = site of the first Final Cold, never a service site (`metadata/service_sites.json`:
  parylene, loading, transit, INFN sites and CERN for Japan). The export's E_SUMMARY is the *latest* one, often a
  retest at a loading site. [[yield-site-attribution]]
- [ ] **Tiers:** green ⊂ loadable ⊂ loadable with no non-electrical requirements. Say which one. [[yield-tiers-three-category]]
- [ ] **Never-affected modules are not a clean control across clusters.** Sites use Unhappy at 3–16% of quads.
  Compare within cluster and say which control you used. [[unhappy-recovery]]

## The export stores only the latest test per stage
- [ ] Failed attempts and earlier results are not stored, so any "before vs after retest" comparison is
  indirect.
- [ ] **A test at a stage exists only once the module is back at that stage.** "Modules with a new test end up
  better" is circular; failed retests leave no record. [[unhappy-recovery]]
- [ ] **IV codes 0 / 2 mean no test** at FW / FC, but module-grading counts them as an IV failure. [[iv-no-test-codes]]

## Time stamps
- [ ] **Stage entries are sign-offs, not starts.** The time for stage X is previous sign-off → X's sign-off.
  [[stage-timestamps-are-signoffs]]
- [ ] **Sign-offs are often bulk-entered.** Parylene sign-offs lag their records by 1–5 weeks at Japan, Germany BMBF,
  CERN and USA. Use process / test record dates for timing. [[project_signoff_vs_records]]
- [ ] **Assembly date = `MODULE.cts`**: Japan skips the MODULE/ASSEMBLY sign-off since Apr 2026. Japan
  PARYLENE_UNMASKING is missing since Apr 2026 (fall back to FINAL_WARM). [[project_plot_timestamps]]
- [ ] **GL stopped signing off parylene masking / unmasking after Sep 2026** (coating only). This is a recording change,
  not a stop. [[project_gl_parylene_signoffs]]
- [ ] **Mixed clocks in electrical tests:** YARR scans are UTC, while IV and chip-config tests are local time at some
  sites. Don't take spans across the two groups. [[project_etest_timestamps]]
- [ ] **Location arrivals are registered late**: allow a 1-day grace when matching sign-offs to locations.
- [ ] **Sort `MODULE.stages` by `dateTime`** before using its order.

## Bulk moves and bookkeeping (check for spikes on single days)
- [ ] **2026-06-18: Japan moved 114 quads to Unhappy** (clean-up of old HPK batches #44 / #47 / #48 / #50 / #51). It
  dominates the open Unhappy backlog (age ~177 d on 2026-12-13); avoid age cuts near it. [[unhappy-recovery]],
  [[japan-cern-tier-analysis-oct2026]]
- [ ] **2026-10-06/07: ~166–170 Japan-CERN modules set to Graveyard** for a cell isolation issue that has been fixed.
  This is a write-off, not a failure rate. [[project_japan_cern_graveyard]]
- [ ] **2026-10-15: France moved 24 quads to Graveyard**: sensor cleavage in one batch of parylene-coated modules
  (user, 2026-12-14). A one-off write-off, not a failure rate. [[france-graveyard-2026]]
- [ ] **BMBF all-zero bare-module reception metrology** (574 quads, Bonn, receptions Jan–Sep 2026; FECHIPS_X =
  FECHIPS_Y = SENSOR_X = 0): known missing non-electrical data, not bad modules. The grading fails them on
  `QUAD_BARE_MODULE_METROLOGY.FECHIPS_X`; it will be changed to treat them as missing (user, 2026-12-14). Leave
  them out or show results with and without them. [[project_bmbf_zero_metrology]]
- [ ] **Japan HPK 54 quads are deliberately on hold at HR** (33 quads at INITIAL_WARM / PARYLENE_MASKING since Jun
  2026; user, 2026-12-14): they turn stuck by the yield rules but are not a loss. [[project_bmbf_zero_metrology]]
- [ ] **Check every analysis for single days with ≥ 15 transitions** by one cluster, and show the result with and
  without them.
- [ ] **Returns within a day are bookkeeping toggles** (8% of Unhappy returns; also INIT↔ASSEMBLY re-sign-offs within
  minutes).
- [ ] **Graveyard is reversible** (152 quads left it, 109 are back). Use the current state, not the first Graveyard.
- [ ] **Stage-sign-off `comment` / `rework` fields are empty**: the stage sequence is the only record of what was
  done.
- [ ] **A few quads' last history entry differs from `currentStage_code`** (28 on 2026-12-13): say which one you
  use.

## Censoring and cohorts
- [ ] **Recent cohorts are incomplete.** Use survival / competing-risk estimates or require enough follow-up; never
  compare raw "fraction resolved" between old and new cohorts.
- [ ] **Decision timing is biased**: failures are often signed off later than passes, so recent yields look high.
  Use delivery / assembly cohorts that are mostly decided. [[project_flex_qc_outcomes]]
- [ ] **Small groups:** report n and leave out or flag groups with n < 20 (site, batch, operator).

## Batches, sites and software
- [ ] **Batch effects vs site effects:** electrical yield follows the BM batch; removals follow the site. Check both
  before blaming one. [[feedback_cluster_report]], [[uk-yield-sep2026]]
- [ ] **Micron150 batches (#10 / #17 / #21 / #22) read ~42 e noise** (others ~100 e) at all stages. This is real, not a
  measurement problem. [[project_micron150_low_noise]]
- [ ] **YARR v1.5.2 IW tunes read ~−117 e** with later versions; BONN→GÖTTINGEN tunes −90 e before Oct 2026. FW
  minimum health increasingly runs on default configs. [[project_iw_tune_holds]]
- [ ] **Version rollouts cluster by site and time:** a software-version "effect" needs a time-matched same-site
  control.
- [ ] **Export schema changes** (e.g. the Sep 2026 export dropped `module_system` and non-electrical grade columns): check
  that the columns exist and are filled for the whole period. [[parquet-schema-module-system]]

## Practical
- [ ] **Read only the columns you need** (`pd.read_parquet(columns=...)`). On a login node the 16 GB limit is shared
  with the daily grading.
- [ ] **Operators only through `itkprod.operators`** (anonymous IDs). Never print, plot or commit names or user IDs.
- [ ] **Working files go to `/data/karri/itkpixel-agents/<date>-<topic>/`**; studies worth keeping go to
  `studies/<topic>/`.
