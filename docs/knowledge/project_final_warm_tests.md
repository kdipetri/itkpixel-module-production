---
name: project-final-warm-tests
description: Which tests run at Final Warm, in what order, and which sites (HR, LIV, OX) already run a reduced Final Warm (Dec 2026)
metadata:
  type: project
---

Written 2026-12-09 from the FINAL_WARM E_SUMMARY / IV_MEASURE records of the expanded export (FW E_SUMMARY dated after 2026-06-01, 3,113 modules).

**Order at most sites:** IV → ADC calibration → analog readback → SLDO → VCAL calibration → injection capacitance → LP mode → data transmission, then the YARR scans: minimum health → tuning → pixel failure analysis. These are medians of the per-module rank of `<TEST>_MEASUREMENT_DATE_1`.
- Göttingen and MPP appear to run the YARR scans right after IV. This may be a clock artefact: the config tests carry local time labelled +00:00, while the YARR scans carry UTC.
- UNIBERGEN runs the scans first.

**Per-test measurement time:** median `MEASUREMENT_DURATION`, probably in seconds.

| Test | Median duration |
|---|---|
| ADC calibration | 100 |
| Analog readback | 250 |
| SLDO | 715 |
| VCAL calibration | 202 |
| LP mode | 113 |
| Data transmission | 13 |
| Minimum health | 438 |
| Tuning | 741 |
| Pixel failure analysis | 517 |

**Not run:** overvoltage and undershunt protection have a `-1` link at every site and every stage, so they are never run.

**Sites that already run a reduced Final Warm.** A `MODULE_<TEST>` link of `-1` means the test was skipped.
- HR (Japan): IV + tuning + pixel failure analysis only. The config tests and minimum health are present for about 1% of modules.
- OX: IV + minimum health + tuning + pixel failure analysis. The config tests are present for 8% of modules.
- LIV: mostly IV + tuning + pixel failure analysis. The config tests are present for 12% of modules, minimum health for 19%.
- All other sites run the full set.

Related: [[project-etest-timestamps]], [[stage-timestamps-are-signoffs]].

**Reusing a tune: the evidence in the data** (2026-12-09)
- At Initial Warm and Final Cold, minimum health runs on the default config (untuned threshold ~2250 e / ~2370 e).
- At module-site Final Warm, minimum health runs *before* the retune, on the Initial Warm tune (threshold ~1500 e). So it measures how well an old tune holds.
  - Sample: same site, same YARR version, no Post-Parylene tuning in between; 3,050 chips.
  - Threshold mean −4.5 e (10–90%: −36 to +21); spread 36 → 38 e; noise unchanged.
  - The retune brings the spread back to 36 e.
- Loading-programme stages run minimum health and pixel failure analysis on the module-site Final Warm tune, with no retune.
  - `OB_LOADED_MODULE_CELL/FINAL_WARM` (+ FINAL_COLD, usually the same day) is run by the cell-loading site (CERN, LPSC, CPPM, UNIGE, BUW) right after loading, a median 170 d after the module-site Final Warm.
  - `OB_LOADED_MODULE_CELL/RECEPTION` is *later* despite its name: run by the next site (e.g. LAPP, Bonn), a median 100 d after the loading-site Final Warm, after the cell thermal-performance test. About 87 modules have both.
  - Threshold +2.6 e (loading Final Warm) / +7 e (Reception); spread 37 → 44 e at both.
  - The pixel-failure comparison with module-site Final Warm is confounded: most loaded modules had Final Warm on YARR v1.5.2, which inflates the failing / badly tuned pixel counts.
- Japan (HR) reduced Final Warm still retunes from default (untuned TDAC spread 0). It reuses the Initial Warm calibration constants, not the tune.

**Loading sites do not retune** (checked 2026-12-09):
- Loading-site FINAL_WARM / FINAL_COLD / RECEPTION records have no tuning link and no tuning values.
- Minimum health already reads ~1500 e, and pixel failure analysis starts a median 9 min after minimum health, which leaves no time for a tuning.
- The 20 HR records under OB_LOADED_MODULE_CELL stages are module-site tests with a full tuning; exclude them.

**Same YARR version, loading vs module site** (normalise git-describe hashes to 7 characters):
- Warm, 91 chips / 24 modules: threshold +1.3 e, spread +2.4 e, noise 0. On v1.5.5, pixel failure analysis +1.5 failing pixels.
- Cold, 89 chips: threshold +41 e and spread +11 e. Depends on where the tune was made: CERN-made tunes +51 e, Göttingen −2 e. Both record the −15 °C set point, so the real temperature probably differs.
- Outliers:
  - CERN-built modules on v1.5.2-62 had ~1–3k badly tuned pixels per chip at module-site Final Warm, which vanish at loading. A bad module-site run, which inflates "loading finds fewer failing pixels".
  - A few transfers gain hundreds to thousands of badly tuned pixels: 20UPGM22110130 and 20UPGM23211011 (Göttingen → BUW), 20UPGM22110131 (→ LPSC), 20UPGM22110332 (IJCLAB → CPPM).

**Pinned follow-ups (user, 2026-12-09).** Only use modules tested with the same YARR / analysis versions at every stage compared.
1. For the 230 quads that pass Final Warm and fail Final Cold (`output/stage_comparison/fc_pass_fw_fail_modules.csv` / `compare_fw_fc.py`), confirm that none of their failures were visible at Final Warm (i.e. Final Cold alone is sufficient).
2. Confirm the 44 that fail only at Final Warm are setup problems: did the same chip work at Initial Warm and Final Cold?
3. Check the HR reduced-FW tail: 5.8% of chips change by > 100 failing pixels (vs 1.7% for full FW). Is it real damage, and is it also seen at Final Cold?
4. Look at the transfers that lose their tune (badly tuned pixels appear at the loading site). Propose a retune trigger based on the minimum health threshold spread / badly tuned pixels.

**IV per module** (quads assembled in 2026 with a Final Cold IV, 2,968):
- The parquet holds one IV record per stage, so retests within a stage are not counted.
- 3 IVs per module for 47%, 4 for 34%, 5 or more for 19%.
- Initial Warm, Final Warm and Final Cold everywhere. All Final Cold IVs are cold (−15 to −23 °C).
- A post-parylene warm IV before Final Warm, at ≥ 30% of modules, is run by 11 of 16 sites (see the 2026-12-09 answer).

**Final Warm IV as a unique failure** (2026-12-09; `IV_MEASURE.passed_QC2p10p5`, 1 = pass, 15 = fail, 0 / 2 = no test; from the raw export, because `graded.parquet` lacks some pre-production / loaded modules)
- Of 4,893 quads with a real IV at both Final Warm and Final Cold, the Final Warm IV fails 69. 46 of those also fail at Final Cold.
- **23 fail at Final Warm only, and 15 of them are pre-production.** That is 11 serials with no BM batch (20UPGM2211xxxx / 2221xxxx, built 2023–24) and 4 with `IS_PREPRODUCTION_MODULE` (IZM #2 / #3 / #4 / #8). All 10 loaded modules in this group are pre-production.
- The **8 production** modules are none loaded. 5 already failed an earlier warm IV. 3 fail for the first time at Final Warm: 20UPGM24211840 (Unhappy), 20UPGM24211241, and 20UPGM24810853 (Advafab #7).
- **16 fail the Final Warm IV with no Final Cold IV.** 14 are production. 10 are HR: HPK #48 / #50, built Jan–Mar 2026, breakdown 30–65 V at Final Warm after passing Initial Warm, now Unhappy / Graveyard. 3 are IZM at Göttingen / MPP.
  - About 11–12 production modules were rejected with Final Warm IV as the first failure. Here the Final Warm IV is a real gate, mainly at HR, which runs no post-parylene warm IV.
- 7 quads pass Final Warm and fail the Final Cold IV.

**Final Warm vs Final Cold, electrical, same versions** (2026-12-09, pinned follow-ups 1–2)
- Population: 4,412 yield quads (not stuck) with both stages. 3,497 have the same versions at Final Warm and Final Cold: pixel failure analysis + tuning YARR version, summary analysis version, and pixel failure analysis version.
- Pass / fail on the loosest electrical path, missing data ignored, IV codes 0 / 2 = no test:
  - both pass 3,083; both fail 245; Final Cold only 145; Final Warm only 24.
- Both fail: 98% share a failing test family, and 84% have their Final Warm families inside the Final Cold set.
- The 24 Final-Warm-only failures are all graded non-loadable. Re-checked against Initial Warm values from the raw export:
  - **9 already fail at Initial Warm**, with the same value at Final Warm, and pass at cold (warm / cold systematic or warm leakage):
    - SLDO_ISHUNTD chip 1 at 4 INFN_GENOA modules (0.10–0.12 vs cut 0.125);
    - SLDO_ISHUNTA = 0 on chip 4 of CERN 20UPGM24830801;
    - warm IV ×3;
    - HR 20UPGM23623249, chip 1 failing pixels 8161 / 9833 / 5883 (Initial Warm / Final Warm / Final Cold).
  - **2 are real failures where Final Cold "passes" only because the chip's data is missing at Final Cold:**
    - 20UPGM23612031: chip 4 dead (153,600 bad pixels) at Initial and Final Warm.
    - 20UPGM23610073: chip 2 ADC offset 48–49 at Initial and Final Warm.
  - **~10 are new at Final Warm and normal at both Initial Warm and Final Cold** (one-off test or setup problems):
    - a chip unpowered or unread: 20UPGM24221261 VDDA 0.74, 20UPGM24810996 chip 4 all zero;
    - GL ADC linearity 50;
    - CERN LP_IIND 0.22 on all chips;
    - VDDD 1.33 / 1.17;
    - AR_IREF 3.5e-6 vs 3.6e-6 (marginal; an earlier note said "AR_IREF = 0", which was a rounding error);
    - HR 20UPGM23610213 pixel failures;
    - 2 at IJCLAB with no Initial Warm record.
  - **2 new warm IV failures** at Final Warm.
  - **1 borderline chip:** ANL 20UPGM24821566 chip 1 failing pixels 6185 / 9258 / 6238 vs cut 7680.
- ~~Grading gap~~ **Not a gap** (checked in module-grading, 2026-12-09): criteria are `mandatory: true` by default and a NaN per-chip value fails. All 70 modules with a chip missing at Final Cold are non-loadable, with `data_unavailable`. They only looked like passes because my comparison ignored missing data.
- The grading evaluates no Initial Warm cuts, so its failure blob can't say whether a module also failed at Initial Warm.

**Summary of the case** (2026-12-09): `output/final_warm/case_for_dropping_final_warm.md`.
- Proposal (user): drop all Final Warm tests. Keep a shortened warm IV only where no warm IV was run after parylene.
- Open concerns C1–C10 are listed there: loading reference, missing Final Cold chips, damage from thermal cycling after the Post-Parylene IV, shortened-IV validation, grading's warm–cold diff, and others.
- Now repeatable: `studies/final_warm/final_warm_case.py` writes `output/final_warm/final_warm_case.md` (+ PDF). The older hand-written `case_for_dropping_final_warm.md` is superseded.

**C4, damage from thermal cycling after a Post-Parylene warm IV** (2026-12-09):
- Sample: 1,861 yield quads with a Post-Parylene Warm or Unmasking IV dated before thermal cycling and before Final Warm.
- Of the 1,833 passing that IV, 2 (0.1%) fail the Final Warm IV:
  - 20UPGM23211468: Graveyard, no Final Cold.
  - 20UPGM24810853: passes the cold IV.
- Warm leakage ratio Final Warm / before cycling: median 1.0; > 5× for 15 modules, mostly ~0 → < 0.5 µA/cm².

**C6, grading and Final Warm** (2026-12-09, module-grading `karri/loadable-5pct-badpix-cc`):
- The WARM_COLD_DIFF / MAX_WARM_COLD derived columns are not used by any criterion.
- Every Final Warm E_SUMMARY criterion falls back to Initial Warm (`ALTERNATIVE_STAGE`). LP mode is graded at Final Warm only.
- IV has no fallback, and a missing Final Warm IV counts as an IV failure (code 0).
- Core columns, same versions (3,497 modules): Final Warm = Final Cold count in 89%, more at Final Cold 8%, more at Final Warm 2%.
  - CC only at Final Warm: 37 (blocks green). Only at Final Cold: 207.
  - > 8 CC per module only at Final Warm: 7. > 2 CC on a chip only at Final Warm: 9.
- Initial Warm vs Final Cold, same versions at all three stages (640 modules): CC only at Initial Warm 7, vs only at Final Warm 9 on the same subset.

**Selection facts found while building the study** (2026-12-09):
- The ~270 export quads missing from `graded.parquet` have `MODULE.isProduction_all` False (229 flagged `IS_PREPRODUCTION_MODULE`). module-grading drops them on purpose, so the graded set is the production definition (base S0).
- Every loading-site *warm* record (OB_LOADED_MODULE_CELL FINAL_WARM / RECEPTION) is on a pre-production module. The 87 production modules tested at a loading site so far (BUW, CPPM, Nov 2026) have only a cold record: SLDO + data transmission + pixel failure analysis, no tuning, no minimum health.
- LP mode is graded at FW only, so it appears as "FW only" by construction. 18 same-version modules fail it, 3 of which pass every FC cut; only 6 of 15 also fail the FW LP cuts at IW.

- A warm and a cold tune are saved separately (user, 2026-12-10). Warm tests (FW minimum health, warm loading)
  run on the last saved warm tune; cold tests run on the cold tune. Loading sites never retune. Their warm minimum
  health reads +3 to +9 e from the module-site FW tune and their cold minimum health +24 e from the FC tune, 200–340
  days later (pre-production).

**FC as the PFA reference (Dec 2026, final_warm_case.py section 3b, 14,049 same-version chips):** FC fails 161 of
176 chips that fail the PFA at FW, plus 47 more. FC reads +41 failing pixels per chip above FW (10–90% +14 to +152;
mostly electrically failed / tuning-bad pixels; disconnected pixels agree). `PIXEL_FAILURE_COLUMN_DISABLED` is in
pixels (3,072 = one core column); about 3% of chips have different core columns disabled at FW and FC, which gives the ~3,000-pixel
band. The 15 FW-only chips are bad FW tunes or lost chips (HR), core columns disabled at FW only, or disconnected
over-counts, not damage that FC misses.

**IV without Final Warm (fw_iv_procedure.py, export 2026-12-08).** Exported LEAK_PER_AREA / LEAK_CURRENT are rounded to 0.001, which is
useless for cold IVs (typical FC quad ~0.0001–0.002 µA/cm²): recompute leakage at Vop from the sweeps (matches mqat to ~3%).
On 4,610 quads with real FW and FC IVs (27 FW IV failures): the FC IV as now catches 19; adding "FC leakage scaled to 20 °C > 10 µA/cm²"
(≈ raw 0.2–0.4 at −15 to −22 °C) catches 26 and flags 18 FW-pass modules (5 loadable), ~1% of modules — best used as a trigger for a warm IV
retest, not a fail. The one miss (20UPGM24810853, LPNHE) has a noise-floor FC sweep (the FC source scan 16 h later shows the sensor was biased, so the IV readout itself is suspect). Cuts relative to the earlier
warm IV are worse (normal FC20/baseline spread 0.35–7×). FW breakdowns are not always seen at FC (7 of 24), but those still have high cold
leakage. Residual risk: HR quads (no post-parylene warm IV) that break down at 30–65 V at FW and have no FC IV to compare.

**Cold-leakage cut in the what-if regrade (whatif_regrade.py, 2026-12-11).** Scenarios A and B now include FC raw leakage ≤ 0.2 µA/cm²,
applied in the input data (FC passed_QC2p10p5 → 15), because module-grading's IV criterion is one pass-code cut for FW and FC together.
83 export modules flip; in the selected sample it costs 5 loadable modules (2 already lost to an earlier post-parylene IV failure), so
A goes from net +18 to +15 loadable, B from −22 to −25. The previous outputs (without the cut) differ only by those modules.

**Regrade-style scenarios (2026-12-11, user).** For consistency with a regrade of already-tested modules: A grades no warm IV at all
(every FW column nulled incl. the IV; IV criterion at FC only, + the 0.2 cold cut); B grades IW in place of FW, so its warm IV is the IW IV
(IW IV no-test records nulled), + the cold cut. The earlier "keep FW IV where no post-parylene warm IV" fallback is dropped. Selected sample
(3,696): A net +20 loadable (28 gained, 5 lost to the cold cut, 3 to LP mode at IW); 5 of the gains failed only the FW IV, 4 of them with
no FW IV test (code 0) and 20UPGM24810853. B net −22 (32 IW electrical losses as before, 5 cold cut, 1 IW IV: 20UPGM24210272, which failed
IV at IW and PPW, passed FW and FC (FC raw 0.07), and failed again at BUW reception). Control: 2 HR modules with no FW record
(20UPGM23623050, 23622182) gain in both, because the missing FW IV is no longer graded — expected.

**Core columns FW vs FC by YARR version (2026-12-11).** User: YARR v1.6.5 fixes the core-column ("Crdp") problem (`CC_YARR_MIN`
in final_warm_case.py). Same-version chips: CC at FW only is flat (0.53% before v1.6.5 vs 0.49% after), but CC at FC with none at FW
drops from 2.95% to 0.68% per chip (per module 8.9% → 2.4%). Most of the old excess is v1.6.2 (12.8% of chips) and v1.6.3 (6.0%),
at many sites (CERN, HR, LIV, IRFU, Göttingen); the other pre-v1.6.5 versions are 1.4% per chip / 4.5% per module, still about 2× v1.6.5+
(p ≈ 0.02 per module). v1.6.6's 8 FC-only chips are mostly Siegen (6), small numbers.
