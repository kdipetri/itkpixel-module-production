# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

Scripts for tracking ITk Pixel Module production for the ATLAS detector (CERN). One repository for:
1. **Monitoring** (`monitoring/`, run by `make website`): PNG plots, inventory tables and the static website in `web/`, published with `make publish`.
2. **Studies** (`studies/<topic>/`): detailed analyses run on demand; each writes to `output/<topic>/`.

The yield scripts came from the former `../grading_scripts/` directory (merged 2026-11-29; the old directory is kept as a backup until the user signs off).

## Layout and conventions

- `src/itkprod/` is the shared library, installed with `pip install -e .`. The Makefile also sets `PYTHONPATH=src`. Modules:
  - `paths`: `ROOT`, `DATA`, `METADATA`, `CACHE`, `PLOTS` (= `web/plots`), `INVENTORY`, `INDEX_HTML`, `GRADED_PARQUET`, `MODULE_GRADING`, and `study_output(__file__)`.
  - `io`: `load_json`, `parquet_to_df`.
  - `clusters`: institution→cluster maps, triplet maps, `assign_clusters_from_locations`, `cern_japan_module_mask` / `apply_cern_japan_cluster`, `load_module_targets(level)`.
  - `stages`: `PIPELINE_RANK`, stage timestamp helpers, `fmt_stage`.
  - `components` (was `data.py`): `load_data`, `filter_components`, `split_quads_by_thickness`, triplet filters.
  - `plotting`: `add_data_timestamp`, `shorten_batch_name`.
  - `grading` (was `grading_scripts/common.py`): graded-parquet loading (`load_quads` / `load_modules`), yield tiers, failure classification, plot styling.
- **Never hardcode relative paths.** Use `itkprod.paths`, so scripts run from any working directory.
  - Monitoring scripts write to `PLOTS`.
  - Studies set `OUTPUT = study_output(__file__)`.
- Scripts in the same folder may import each other, e.g. `make_inventory` → `moduleProductionPlots` and capacity_planning → `analyze_stage_durations`. Code shared across folders belongs in `itkprod`.
- Cluster targets: `metadata/module_targets.json` (from the production sheet, Nov 2026), via `load_module_targets("build")`. The old `cluster_targets.json` was dropped.
- `old_layout_outputs/` (gitignored) holds generated files from before the reorganization and can be deleted.

## Workflow (Makefile)

```bash
make data         # data-eos if /eos is mounted, else data-web
make data-eos     # monitoring/copy_parquets_eos.py: copy latest export from EOS (.../modules_reporting/parquets_archive/latest_preproc) -> data/*.parquet
make data-web     # monitoring/download_parquets.py -> data/*.parquet (CERN SSO cookies from Chrome)
make grade        # monitoring/grade.py -> data/graded.parquet, using ../module-grading working tree (~8 min)
make grade-v100   # monitoring/grade.py --ref v1.0.0 -> data/graded_v1.0.0.parquet (code + config from that tag)
make grade-all    # grade + grade-v100 in parallel (~8 min total on a laptop; ~15 GB peak, too close to the 16 GB AF limit: grade sequentially there); used by make all
make pcb-data     # optional: monitoring/preprocess_pcb.py -> cache/pcb_data.json (ITk PDB via itkdb), read by analysis_pcb --pdb-cache
make plots        # moduleProductionPlots, plot_triplet_cumulative, plot_flex_status, analysis_pcb, plot_flex_yield, plot_flex_time -> web/plots/
make inventory    # make_inventory -> web/index.html tables + web/inventory/*.csv
make yield        # analyze_quad_yield, plot_completed_module_breakdowns, plot_yield_evolution, plot_bad_flags,
                  # plot_problem_backlog, plot_time_to_completion, plot_quad_cluster_progress -> web/plots/;
                  # plot_triplet_monitoring -> web/plots/triplets/
make website      # plots + inventory + yield (~3 min)
# monitoring/daily_update.sh: cron job on login02 (daily 02:00 + Sunday 09:00 for the full export; crontabs are per login node, and /eos is not mounted on login03) = data-eos -> grade -> grade-v100 (sequential: the parallel pair hits the 16 GB AF limit) -> website -> publish -> agents/detectors.py (optional step: a failure is logged, not mailed)
#   only when latest_preproc changed and is complete (index.html; else skip quietly, e.g. the Sunday full export) (--force to rerun); kinit from ~/.keytab/kdipetri.keytab; logs/daily_<date>.log; failure mail to $MAILTO
make publish      # web/publish.sh: web/{index.html,plots,inventory} to EOS; on the AF xrdcp (Kerberos, no ssh/2FA) to a staging folder, then swapped in (~5 min; the /eos mount alone ~115 KB/s = ~22 min); else rsync via mount or ssh to lxplus
```

`grade.py` uses the same settings as `module-grading/run.py`: failure analysis on, `examples/analysis_columns.json`.
- By default `grade.py` grades a **column-pruned copy** of the export: only the columns of the test types / stages named in the criteria files, plus top-level fields, about 9.8k of 45k. It then attaches the output to the full export with pyarrow. This was verified identical to a full run on the Nov 29 export: 0 value differences in 7,992 rows × 44,881 columns. The only type differences are export-native types instead of pandas round-trip ones. It takes about 8 min instead of 12–70 min, with no swapping on 8 GB. `--full` grades the unpruned export.
- `../module-grading` is on the branch `karri/loadable-5pct-badpix-cc` (5% bad pixels/chip, no CC in green, ≤2 CC/chip, no OB backside flatness), pushed to the personal fork `ssh://git@gitlab.cern.ch:7999/kdipetri/module-grading.git` (remote `fork`; `origin` = the shared atlas-itk repo). On a new machine: `git clone -b karri/loadable-5pct-badpix-cc <fork> ../module-grading`.
- The v1.0.0 baseline is the grey "Loadable v1.0.0" line; it is optional (`grading.add_v100_loadable`).
- Regrade both parquets whenever a new export arrives.

## Monitoring scripts (`monitoring/`)

**`moduleProductionPlots.py`**: all production PNGs into `web/plots/` (quads per cluster, thin/thick, triplets in `web/plots/triplets/`).

**`make_inventory.py`**: component inventory tables (Unasm. Flex / Unasm. BM / per-stage module counts), per-cluster location, batch and recent-activity tables. Injects them into `web/index.html` and writes CSVs to `web/inventory/`.

**Flexes page** (all from `data/df_pixel_flex.parquet`, no PDB access). Site tabs: *All QC Sites* (Number of Flexes / Distribution (sub-tabs Delivery, QC Ready) / Yield / Time to Completion / Batch Status) and one tab per flex QC site (Number of Flexes / QC Outcome / Backlog). `web/index.html` holds the image grids by hand; only the Batch Status grid is injected.

**`pcb_parquet.py`**: shared flex data for all flex plots, plus the site labels and colours (`SITE_LABEL`, `SITE_COLOR`, `OUTCOME_COLOR`, `VENDOR_COLOR`).
- `build_pcb_data()` rebuilds what `preprocess_pcb.py` used to fetch from the PDB. It takes deliveries to the flex QC sites (INFN_LECCE, SIEGEN, OKLAHOMA, PUC, UK = EDI + GL) from the `PCB.locations` arrivals.
- `pcb_frame()` gives one row per PCB: site, type, batch / family / batch date, outcome, `*_ts` dates, failed tests, flags.
- Production PCBs = populated batch + design version 4/5. Each PCB counts once, at its last QC-site arrival. Arrivals after the flex's first `MODULE/*` stage are ignored, because the flex then travels inside its module.
- **Outcome** (`final_outcome`), in order:
  - Graveyard wins.
  - Otherwise, a READY / module-site / MODULE stage after the last UNHAPPY means the flex was cleared → Ready.
  - Otherwise Unhappy.
  - Ready is dated at its first progress stage.
  - Data facts (Dec 2026): 83 flexes were Ready after their last Unhappy; 510 went Ready → Unhappy, 419 of them while still at the QC site.
- Failed tests = `PCB.<STAGE>.<TEST>.passed` is False (`QC_TESTS`, in pipeline order).
  - Module-site metrology often fails on flexes that are then used anyway (695 failures, mostly on Ready flexes), so it is not a cause by itself.
  - `PCB.flags` are plain strings and sparse (mostly BROWN_MARKS_ON_TRACES).
- Assembled = the flex's first `MODULE/*` stage, else its parent module's `MODULE.cts` (`hasParent_MODULE` = module serial). This counts flexes later removed from their module.
- Batch keys come from `batch_key()`: `N10a`, `GO2`, `HR1`, `NA` (Norbit, no number), `N4+N5 Chile`, `Tecnomec 349`. `batch_family()` → Norbit / GO / HR / Tecnomec. The bare Tecnomec batches (in transit to Norbit) are left out of the yield, time and Batch Status plots.
- Checked against the 2026-10-06 PDB extraction (`pcb_parquet.py --cutoff 2026-10-06`): 8,775 of 8,776 PCBs on the same site, QC months identical. 45 PDB PCBs (mostly PUC) are missing because their parquet location history is incomplete; 5 re-QC'd flexes (removed from a module, sent back to Lecce) are dated at their first arrival.

**`plot_flex_status.py`**: the *Number of Flexes* tabs, in the style of the quad *Number of Modules* plots (`plot_throughput._legend_with_counts` / `_plot_targets`, colours C0–C5, 8×5 in).
- Outputs:
  - `web/plots/flex_status_{all,L2,L1}.png`: cumulative, weekly, one axis starting at 0 (a single-shipment batch shows as a step).
  - `flex_status_{all,L2,L1}_monthly.png`: grouped monthly histogram from Jan 2025.
  - Per QC site: `web/plots/pcb/flex_status_all_<SITE>[_monthly].png`.
- Steps: populated (date in the batch name, because `PCB_POPULATION` sign-offs are bulk-entered; `Dummybatch_N4+N5_Chile` uses N5's date) / delivered to QC site / QC-ed total / QC-ed good (`PCB_READY_FOR_MODULE`) / received at module site / assembled (parent `MODULE.cts`). A flex that reached a later step counts as having passed the earlier ones by then. Plotted steps (user, Dec 2026), with the same colours in both: cumulative = Delivered (purple C4) / QC-ed total / QC-ed good / received / assembled; monthly = the same without assembled. Populated is computed but not drawn.
- QC-ed total adds QC failures: the first UNHAPPY or PCB/GRAVEYARD after PCB_QC with no READY before it. Bare-reception rejects are not counted.
- L2 = OS: BOM 22 / design 4 quad PCBs from NCAB or Tecnomec production batches (plus GO0); HR left out. L1 = IS: design 5 / BOM 21.
- Targets (`TARGETS`): OS 11,900 ordered / 9,441 to assemble; IS 500 / 370; `all` = the sums. No bare line, because the N12b/N13/N13b bare PCBs (1,648) are not in the DB yet.

**`analysis_pcb.py`**: Delivery / QC Ready / Batch Status (All QC Sites), QC Outcome / Backlog (per site), into `web/plots/pcb/`. `--pdb-cache` reads the old `cache/pcb_data.json` from `preprocess_pcb.py`; it has no assembly dates.
- Months run continuously from 2025-01; the cumulative plots fold earlier months into the first one.
- 03 / 04 per site, with rows OS + IS / OS / IS (IS only where it exists, i.e. Oklahoma) / by vendor (Norbit incl. NA and Chile N4+N5, GO, HR; `*_vendor_<SITE>`).
  - Monthly = outcome bars + Delivered line.
  - Cumulative = Ready assembled (dark green) / Ready not assembled / Unhappy / Graveyard stack + backlog + Delivered.
  - Stale 03 / 04 files are deleted on each run.
- 05 Batch Status:
  - `05_batch_<key>_status.png`, with Ready split into assembled / not assembled. The label gives % decided, yield and the assembled count.
  - The script rewrites the grid in `web/index.html` between `<!-- PCB-BATCH-GRID-START/END -->`, newest population date first. Stale `05_batch_*` files are deleted on each run.

**`plot_flex_yield.py`**: *Yield* tab (sub-tabs: by Batch / by Site / Batch × Site / Breakdown by Cause), `web/plots/pcb/07_*`.
- Yield = Ready / decided; open flexes are left out.
- `07_yield_by_batch` / `07_yield_by_site` (one column per site plus an All QC sites column behind a dotted divider; site × batch detail is on the heatmap) follow the module yield-by-batch layout. The top panel has Ready / decided and Assembled / decided lines; markers are hollow below 20 decided or below 50% decided. The bottom panel shows the status of all delivered flexes: Ready assembled / Ready not assembled / Unhappy / Graveyard / Open, labelled with the % decided. Batches run oldest on the left; batch labels are black.
- `07_yield_batch_x_site`: QC sites on y, batches on x, RdYlGn from 0% to 100%. Empty bins and bins with < 10 decided flexes are left unfilled.
- `07_yield_by_site_quarter` is by *delivery* quarter and only plots cohorts that are ≥ 80% decided: failures are often signed off later than passes, so a decision-quarter view looked ~100% early and low recently.
- Cause: failed tests are mapped to groups (`CAUSE_LABEL`), and a flex is counted under the first of its groups in `CAUSES` order, else "No failed test recorded" (~12% of failures). `CAUSES` order (user, Dec 2026): dowel tolerance, layer thickness, metrology, HV / LV, visual, then the module-site tests. It is also the stacking and legend order.
  - QC: visual inspection = PCB_POPULATION / PCB_RECEPTION visual + PCB_QC tab cutting & gross defect inspection. These are one incoming check that the sites file in different slots: PUC under population, Lecce under reception, Siegen / UK under tab cutting.
  - QC: dowel tolerance = reception + QC dowel checks. QC also has layer thickness, metrology and HV / LV.
  - Module site: visual / metrology / mass stay separate.
  - Colours along `CAUSES`: the three mechanical tests one red → orange family, HV / LV purple, visual blue, the module-site tests one teal / green family.
  - Breakdown by Cause tab: `07_causes_by_site` (horizontal) | `07_causes_by_batch` (batches on x, oldest left) on one row. `07_causes_pareto` is still made but not shown.
- CSV `07_yield_table.csv`.

**`plot_flex_time.py`**: *Time to Completion* tab, `web/plots/pcb/08_*`:
- `08_time_qc_km`: Kaplan-Meier, delivery → QC decision, open flexes censored at the data date.
- `08_time_legs`: median QC / shipping (Ready → module site) / at module site (→ assembled) per site, for flexes delivered since 2026-01.
- `08_time_within`: % decided within 60 d, per delivery quarter.
- `08_time_open_age`: open QC backlog by age.

**Yield plots (graded parquet)**: `analyze_quad_yield.py` (`quad_cluster_yield`, `site_yield_*`, `failure_categories_*`), `plot_completed_module_breakdowns.py` (`cluster_completion*`, `site_ug_count_*`, `quad_cluster_ug_fraction`), `plot_yield_evolution.py` (`quad_yield_by_{batch,month,quarter}_*`, `quad_yield_cumulative_*`), `plot_bad_flags.py` (`bad_flags_*`), `plot_problem_backlog.py` (`problem_backlog_*`), `plot_time_to_completion.py` (`time_to_completion_{km,stages}`), `plot_quad_cluster_progress.py` (`quad_cluster_progress`, vs. `module_targets.json` build targets).

Website yield tabs (main tabs, each a section of `#panel-yield` shown by `#ctrl-tab-y*` radios): *Yield by Site* (cluster/site yield, UG fraction; `quad_cluster_progress.png` is still made by `make yield` but taken off the page for now), *Yield v. Time* (2x2: by quarter, by batch / by month, cumulative), *Yield Drivers* (3x2 from `monitoring/plot_yield_drivers.py`: `yield_drivers_pareto` | `_cuts`; `_by_month_count` | `_by_month` (category × month assembled, count | % of month); `_trend_count` | `_trend` (stacked by assembly quarter, count | %). Graveyard = one category; categories ordered and coloured by group via `CATEGORY_GROUPS` (sensor, powering & calibration, readout & tuning, pixel quality, non-electrical, not measured, removed/stalled). The inclusive/exclusive `failure_categories_*` from analyze_quad_yield are still made but not shown; `plot_bad_flags.py` moved to studies/yield), *Backlog* (all clusters: `problem_backlog_*.png`; per cluster: `problem_backlog_*_<CLUSTER>.png`, with the by-cluster plot replaced by a by-site version; bottom row = `problem_backlog_{stuck,uh_early}_by_month[_<CLUSTER>].png`, stage × month the module became stuck / was moved to Unhappy without a Final Cold sign-off, with an 'n=0' placeholder when empty, site = `MODULE.currentLocation_code`; CERN_JAPAN separate, while the all-cluster plots fold it into Japan). The *Time to Completion* tab is a 2x2 grid per view, from `monitoring/plot_time_to_completion.py`:
- `time_to_completion_km_by_quarter[_C]`: Kaplan-Meier curves by assembly quarter, last 6 quarters with ≥ 15 modules.
- `time_to_completion_stages` (all clusters, by cluster) / `time_to_completion_by_site_visited_C` (per cluster): where the time goes, for modules assembled since Jan 2026.
  - The per-site version splits each module's time at its `MODULE.locations` arrival dates.
  - *Shipping* = last sign-off at a site → arrival at the next.
  - A stay at a site without sign-offs (APS parylene) is charged to that site and the next signed-off stage.
  - `time_to_completion_by_route_C` (one bar per route, legs per site) is also made but not shown.
  - Parylene is split into masking / coating / unmasking / post-parylene tests (reds).
- `time_to_completion_within[_C]`: % completed within 120 / 180 d by assembly month, shown once the full window has elapsed.
- `time_to_completion_open_age[_C]`: open modules by current stage and age, stuck shown separately.
Per-cluster suffix = `SHORT` name; CERN_JAPAN is separate. `stage_duration_summary_short_*` / `batch_duration_*` are still generated but no longer on the quad page.

**`plot_triplet_monitoring.py`**: Triplets page *Yield* / *Time to Completion* / *Backlog* tabs (`web/plots/triplets/`).
- Runs the quad scripts (`plot_yield_evolution`, `plot_yield_drivers`, `plot_problem_backlog`, `plot_time_to_completion`, and the cluster/site yield builders of `analyze_quad_yield`) on `load_triplets()`, after swapping each module's `load_quads`, `SHORT`, `PLOTS`, `KIND` ("Triplets") and small-sample minimums. So the quad scripts must look these up at call time: no `PLOTS` / thresholds as default arguments.
- Triplet cluster = flavour (`GRADING.MODULE.module_type` → TRIPLET_RING0 / RING0P5 / STAVE), as on the rest of the page; file suffixes `_R0`, `_R0.5`, `_Stave`. `quad_*` outputs are renamed `triplet_*`.
- Yield tiers (user, Dec 2026): no 5%-per-chip relaxation for triplets. Both tiers come from `data/graded_v1.0.0.parquet`: *Loadable v1.0.0* and *Loadable v1.0.0 & No Non-el* (= `bitmap_electrical != 0`, the same definition as the branch's `electrical_loadable_nonel_no_requirements`). Yield drivers are made for each: `yield_drivers_*[_C]` and `yield_drivers_*_nonel[_C]`, shown side by side.
- Triplets get no parylene and no wirebond protection. The `INITIAL_COLD`, `PARYLENE_MASKING/COATING/UNMASKING`, `WIREBOND_PROTECTION` and `POST_PARYLENE_COLD` sign-offs are pass-through: no test data, minutes after the previous sign-off. They are stripped from `MODULE.stages` before the time / backlog plots. `POST_PARYLENE_WARM` is kept only where an E_SUMMARY is uploaded there (Bergen's R0 pre-TC warm test, ~100 triplets) and shown as "Warm test before TC". Genoa files its R0.5 pre-TC warm test under `THERMAL_CYCLES`.
- Number of Modules tab: per-site monthly | cumulative rows per flavour (no weekly plot), injected by `moduleProductionPlots.write_triplet_site_grids()` between `<!-- TRIPLET-SITE-GRID-<cluster>-START/END -->` from the site plots made that run, so a site that starts a new flavour (Italy on R0 now, Norway on R0.5 later) appears automatically. Triplet flex data is mostly not uploaded to the PDB, so there is no triplet flex tab (user, Dec 2026).

**`publish.sh`** (in `web/`): syncs `web/index.html`, `web/plots/`, `web/inventory/` to `kdipetri@lxplus.cern.ch:/eos/user/k/kdipetri/www/moduleProduction`. Needs a Kerberos ticket (`kinit kdipetri@CERN.CH`).

## Analysis agents (`agents/`)

- `agents/detectors.py`: nightly change detectors, plain Python with no AI calls, run at the end of `daily_update.sh`.
  - 11 metric families: yield, stuck, failure mix, Unhappy / Graveyard inflow (bulk days kept apart), Unhappy backlog, throughput, time to completion, electrical drift per test site, new YARR / analysis versions, loading-site failures, flex QC, data checks.
  - Each compares a recent window with its own history; Benjamini-Hochberg over all tests; flags none / watch / strong need n, an effect size and q.
  - Output: `/data/karri/itkpixel-agents/detectors/<data-date>.{json,md}` (`ITKPROD_DETECTOR_DIR`), with changes vs the previous run. `--as-of DATE` back-tests; `--wait` / `--force` handle a running grading.
  - Known states are hard-coded: artefact days in `KNOWN_BULK` / `FLEX_KNOWN_BULK`, modules on hold in `KNOWN_HOLDS` (Japan HPK 54), and the BMBF all-zero bare-module metrology (`ZERO_BM_COLS`: failing only on it = left out of the yield / failure-mix trends until the grading treats it as missing). Remove entries when they stop applying. Build notes and threshold assessment: `/data/karri/itkpixel-agents/detectors/BUILD_NOTES.md`. Brief: `agents/briefs/detectors.md`. Tests: `agents/test_detectors.py`.
- `docs/production/`: descriptive reference documentation per paper section (site roles, flows, parylene, loading, components), facts tagged by source; status on the agents page.
- `agents/checklist.md` (artefacts every investigation must check), `docs/findings/` (findings ledger), `docs/research_questions.md` (backlog), `agents/condor/` (HTCondor test job).
- Nightly agent jobs (`agents/condor/`), submitted by `daily_update.sh` after the detectors (`submit_nightly.sh`; `NIGHTLY_AGENTS=0` switches them off):
  - `nightly_triage.sh` (normal queue): triage (`agents/briefs/triage.md`) → at most one investigation (`investigate.md`), up to 3 rounds each checked by a fresh validator (`validate.md`, blocked from the investigator's notes / work) → final round (`RESULT.md`, alert level). No new round after 6.5 h.
  - `nightly_explore.sh [ITEM]` (normal queue): one exploration session (`explore.md`) → if it sends a piece to validation, up to 3 rounds inside the job (fresh validator → revision call `MODE=revise` → validator …; no new round after 5 h) → closing call `MODE=close` writes the piece's `RESULT.md` (user, 2026-12-15). One job per lane, in parallel: the main lane (`/data/karri/itkpixel-agents/explore/`) works through the backlog in the paper's order and skips the pinned items; each line of `agents/condor/explore_lanes.txt` (C8, C1, C3, A7 since 2026-12-15) is an extra lane pinned to that item (`explore-<ITEM>/`, own state, logs and lock; it stops when the item is done). `submit_nightly.sh explore` submits all lanes, `explore-C8` one, `explore-main` the main one.
  - Each role is a separate `claude -p` (Opus) with a timeout; repo edits, git changes, make, crontab, condor and mail are blocked. Bash writes with relative paths are not (the cwd is the repo), so the briefs require absolute paths and `run_claude` logs new untracked repo files as a WARNING. `DRY_RUN=1` prints the commands. Logs: `/home/karri/condor_logs/agents/` (job) and `/data/karri/itkpixel-agents/{triage,explore,explore-<ITEM>}/logs/`, `<investigation>/logs/` (agents).
  - Status page: `agents/make_agents_page.py` → `web/agents.html` (one page per section, switched with the tiles kept at the top: agent jobs (each step of the newest daily update from `logs/daily_*.log` with the last OK run of each, the triage job and one row per explore lane, the agents-page publish), detectors, triage, investigations, exploration (one block per lane: job status, session, pieces), findings (per paper section, backlog, proposals), documentation (`docs/production/` files and paper drafts as readable articles with a side navigation), weekly digest), published by `agents/publish_agents.sh` (login02 cron, hourly, only when it changed) straight to the site root with xrdcp. Deliberately **not linked** from `index.html` and `noindex`; gitignored (agent output stays off GitHub). The full publish doesn't touch it. No email (user, 2026-12-14).
  - All agent output stays on `/data/karri/itkpixel-agents/`; the user promotes candidates to `docs/findings/`.

## Studies (`studies/`)

| Folder | Scripts |
|---|---|
| `yield/` | `plot_retests`, `plot_graveyard_monthly_heatmap`, `plot_masking_flag_timeline`, `crosscheck_yield_projections`, `compare_loadable_versions` |
| `stage_comparison/` | `compare_fw_fc`, `fw_pass_fc_fail_table`, `compare_warm_cold_stages` (reads criteria from `../module-grading`), `plot_disconnected_pixels_iw_vs_fw` |
| `triplets/` | triplet yield-by-batch, yield killers, bad-pixel composition, core-column, DC-vs-disconnected |
| `crosschecks/` | `crosscheck_missing_tests`, `crosscheck_quad_stages` |
| `production/` | `needed_rates [--days 60]` (per-cluster needed monthly rate to build by 31 Jul 2027, test by 30 Sep 2027 and reach the deliver target in loadable-no-non-el. modules, vs the recent rate), `count_shipped_to_loading`, `list_not_used_bms`, `plot_final_cold_cumulative`, `plot_izm_v2_iv_reception` |
| `cluster_report/` | `cluster_report --cluster <SHORT or all> [--days 60]`: per-cluster markdown report for the cluster leads, last N days vs the previous N. Sections (`SECTIONS`): Number of Modules (recent / needed rates, projected build) → Inventory (stock, anticipated BM shipments) → Yield (last vs previous table incl. failure categories, all-cluster yield plot; one page) → Time to Completion and Backlog (time to completion by month assembled + open problem modules; one page); each page except the first opens with automatic discussion points (statements, not questions). Electrical yield at Final Cold is compared with the BM-batch expectation (batch effect); removals are a site effect. Time to completion (time-per-site plot for the last N days, median row, time points) ends at a module's *first* Final-Cold-or-later sign-off (or first move to Unhappy/Graveyard without one); later Final Colds are recoveries, to be studied separately. Plots from `web/plots` (run `make website` first). Triage appendix + CSV at the end. `md_to_pdf <md> / --all` → self-contained HTML + A4-landscape PDF via headless Chrome (no extra packages). Skill `/cluster-report` writes the summary |
| `final_warm/` | `final_warm_case [--cache] [--pdf]`: the case for dropping Final Warm (keep a short warm IV only without a post-parylene IV). `fw_data.py` = base selection S0 (graded production quads, `load_quads()[1]`) + raw-export loaders; each section adds only its own cuts (listed in the note's selection table; same YARR / analysis versions wherever stages are compared). Writes `output/final_warm/final_warm_case.md` (+ PDF) and one figure / CSV per argument. Loading-site warm records are all pre-production, so section 7 uses all export quads with a loading record. `fw_iv_modules`: IV sweeps (all stages), per-stage IV results, grading table and FW-vs-FC leakage / breakdown plots for S0 quads that fail the FW IV or have FW leakage > 0.1 µA/cm² → `output/final_warm/iv_modules/`. `fw_iv_procedure`: scores FC-only IV procedures (FC raw / FC at 20 °C / FC relative to the last earlier warm IV, from leakage recomputed from the sweeps) against the FW IV → `output/final_warm/iv_procedure/` |
| `iv/` | IV anomaly study, OS quads (`iv_data`: every sweep → `output/iv/iv_{points,sweeps,modules}.parquet`, warm at 20 °C, per area, 10–200 V grid, features + data-quality flags; `iv_anomaly`: site-relative / global tail scores, PCA shape, stop, growth, cold; validated against the sensor flags → `module_scores.csv`, `anomaly_summary.md`, curve grids). Step 3 (classifier) pending: needs labels |
| `pyramid_cracks/` | `cc_per_chip`: disabled core columns per FE chip (counts only: the export has no CC indices) for modules with FE crack / dent comments vs the rest, and where chips with ≥ 3 disabled CCs come from (BM batch, vendor, site, chip position); `cc_by_batch_month`: chips with ≥ 2 / 3 / 4 disabled CCs per BM batch (grouped by series, count + %) and month of assembly × cluster heatmaps (% of chips assembled); `cc_by_chip_position`: chip 1 vs chips 2-4 per batch (HPK-CERN chip-1 single-CC excess). CC counts from the warm test (FW, else IW), production quads as `filter_components` → `output/pyramid_cracks/` |
| `retests/` | `retest_recovery`: what happens to quads after Unhappy (episodes from the stage history, outcome by origin / return type / cluster, chance an open episode still returns, expected yield effect); validated findings in `studies/retests/NOTE.md` |
| `capacity_planning/` | `analyze_{stage,etest}_durations`, `analyze_stage_rates`, `analyze_process_capacity`, `analyze_flex_qc`, `simulate_production` + `make_sim_report`, `optimize_bm_distribution`, `optimize_flex_distribution` |

Yield-analysis rules (all in `grading.load_modules`, inherited by every `load_quads` user):
- Denominator = modules at FC stages or UNHAPPY/GRAVEYARD, plus **stuck** modules counted as failed. Stuck = not completed, first INIT > 165 d ago, last stage change > 90 d ago.
- `MODULE/NOTCONSIDEREDINYIELDS` is dropped.
- Modules from pre-production BM batches in `metadata/excluded_bm_batches.json` are dropped. The production plots use the same list, which includes the HPK and Micron150 "last pre-production" batches and the thin FBK qualification batch.
- Cumulative yield ("month of sign-off", `plot_yield_evolution.prepare_denom`): date = Final Cold E_SUMMARY date for completed modules (backups: latest `MODULE/FINAL_COLD` sign-off, then latest `MODULE/COMPLETE`; ~5 modules stay undated), the latest move into Unhappy/Graveyard (incl. `LLS/…`) for those, and for stuck modules the date they became stuck, max(INIT + 165 d, last stage change + 90 d).
- Loaded stages (`OB_LOADED_MODULE_CELL/*`, `LLS/*`) are normalized to `MODULE/LOADED` (completed).
- Tiers: green ⊂ loadable ⊂ loadable with no non-electrical requirements.
- Per-site yield (`analyze_quad_yield._resolve_site`): the site of the module's first Final Cold (the export's E_SUMMARY is the latest, often a retest at the loading site), else where it was at its first Unhappy/Graveyard (1-day grace for late arrival registration). Never a site from `metadata/service_sites.json` (parylene / loading / transit, plus per-cluster entries such as the INFN sites and CERN for Japan).
- Scripts that read the parquet directly (`monitoring/plot_quad_cluster_progress`, `crosscheck_*`, `compare_warm_cold_stages`) do not get the stuck flag.

**`optimize_bm_distribution.py`**: recommends how to split upcoming quad BM batches (default Advafab 24 + 25) between clusters.
- Inputs:
  - The production-plan sheet's *BM (quads) by batches* and *Cluster Capacity* tabs, cached in `metadata/sheet_cache/` (`--offline` reuses the cache).
  - Parquet BM stock and pending arrivals.
    - HPK / IZM BMs still at `CERN_TRANSIT` count as CERN stock, up to the batch's CERN allocation.
    - The rest of the batch's transit pool is dated transit arrival + the measured CERN_TRANSIT → site leg.
  - Measured shipping lags (sheet date → BM arrival at the cluster).
  - Assembly rates.
- A leximin MILP equalises how far each cluster falls behind its required pace (BMs still to build by Jul 2027).
- USA thin + thick share one line.
- Writes `output/capacity_planning/bm_distribution/` and `output/capacity_planning/bm_distribution_summary.csv`.
```bash
python3 studies/capacity_planning/optimize_bm_distribution.py [--batches Advafab:24 Advafab:25] [--rate demonstrated|claimed] [--horizon 2027-01-31] [--pack 9]
# optimize the Nov batches together with the Dec batches (held at CERN until --held-until)
python3 studies/capacity_planning/optimize_bm_distribution.py --batches Advafab:24 Advafab:25 Advafab:26 Advafab:27 HPK:19 HPK:20 IZM:31 --horizon 2027-03-31
```
Options and constraints:
- Sheet rows whose notes say "after the holidays" ship on `--held-until` (default 2027-01-12).
- `--shutdown` (default 2026-12-21:2027-01-03) stops all assembly over Christmas/New Year.
- Gel packs of 9 apply to Advafab only. HPK batches go in whole boxes: sizes parsed from the sheet note ("5 boxes (box 1 39, …)" / "6 boxes (30, 36, …)"), or `--boxes HPK:18=39,28,32,34,22`.
- `--at-cern HPK:18[:date]` dates a batch that is already at CERN (but not yet in the DB) from its CERN arrival + the measured CERN_TRANSIT → site leg, instead of sheet date + lag.
- IZM batches go to Germany BMBF or MPP only (`VENDOR_CLUSTERS`).
- `--future vendor:name:size:ship-date` adds batches not yet in the sheet.

**`optimize_flex_distribution.py`**: flex analogue of the BM optimizer. Splits the TBC rows of the *OS Flex by batches* tab across the flex QC sites (Chile, Lecce, Siegen, Oklahoma, UK).
- Models each QC site's queue, throughput (`--qc-rate claimed` from *Flex Distribution*, or demonstrated) and yield.
- Good flexes are routed to the site's clusters (`QC_ROUTES`) after the measured shipping lag, then assembled at the same pace as in the BM optimizer.
- Targets come from the flex planning sheet (`FLEX_SHEET_ID`).
- Prints a cross-check of that sheet against the DB, plus the flexes currently at each QC site.
- HR flexes ship in packets of 50. The new 1000/month flex order is not modelled.
```bash
python3 studies/capacity_planning/optimize_flex_distribution.py [--batches N12b N13b HR3] [--qc-rate claimed|demonstrated] [--horizon 2027-05-31]
```

## Data Files

Parquets under `data/`:
- `data/df_pixel_modules.parquet` — assembled module data
- `data/df_pixel_baremodules.parquet` — bare module data (includes `BARE_MODULE.batch_number`)
- `data/df_pixel_flex.parquet` — flex PCB data
- `data/df_pixel_modules_expanded_with_qc.parquet` — module + QC test data, input to grading
- `data/graded.parquet`, `data/graded_v1.0.0.parquet` — module-grading output (`make grade`, `make grade-v100`); yield plots stamp the file mtime as the data date

Config under `metadata/`:
- `cluster_maps_MODULE.json` — maps institution codes → cluster codes (e.g. `KEK` → `PIXEL_MODULE_JAPAN`)
- `cern_japan_config.json` — defines the `PIXEL_MODULE_CERN_JAPAN` virtual cluster
- `excluded_bms.json` — individual BM serial numbers excluded from unassembled BM count (stragglers, pre-production test registrations, broken units)
- `excluded_bm_batches.json` — full BM batches excluded from all counts (pre-production batches)
- `module_targets.json` — per-cluster install / deliver / build targets (production sheet)
- `bm_delivery_plan*.csv`, `cern_japan_batches.json`, `cluster_maps_TRIPLET.json` — capacity-planning and triplet config

Parquet files carry a `timestamp` in schema metadata used as the "last update" date.

## Key data flow in `monitoring/moduleProductionPlots.py`

1. `itkprod.components.load_data()` — reads the three parquets with column pruning (`MODULE_COLS`, `BM_COLS`, `FLEX_COLS`)
2. `filter_components()` — filters to production modules (SN regex, BOM version, not pre-production); assigns `cluster_code` to modules via `MODULE.institution_code`, and to bare modules / flexes via `assign_clusters_from_locations()` (walks location history for BAREMODULERECEPTION/MODULE/INIT/MODULE/ASSEMBLY events); a bare module that is already in a module then takes its **parent module's cluster**. Bare-module reception date (`stages.get_bm_reception_ts`) = the earlier of the BAREMODULERECEPTION sign-off and the arrival at the home cluster (Japan bulk-entered its reception sign-offs on 2026-11-15). The cumulative plot also caps it at the parent module's `MODULE.cts` (`BARE_MODULE.parent_cts`). Flexes are treated the same way: an assembled flex takes its parent module's cluster (via `PCB.hasParent_MODULE`), and its reception date is capped at the parent's `MODULE.cts` (`PCB.parent_cts`). Without that, shipped modules' bare modules fell back to their current location (e.g. RAL), which `cluster_maps_MODULE.json` only lists under the catch-all `PIXEL_MODULE_CLUSTER` / `PIXEL_MODULE_IS_TRIPLETS` entries
3. `apply_cern_japan_cluster()` — reclassifies Japan modules shipped to CERN before `MODULE/COMPLETE` into the `PIXEL_MODULE_CERN_JAPAN` virtual cluster
4. Per-cluster loop generates all plots into `web/plots/`

## Key data flow in `make_inventory.py`

The inventory tallies component counts per cluster. Important logic:

- `_current_stage()` — determines a module's current stage by looking at the **chronologically last stage** in its history that matches `STAGE_RANK`. (Previously used max-rank which counted historical UNHAPPY/GRAVEYARD even if later resolved.)
- `MODULE/INIT` is merged into `MODULE/ASSEMBLY` via `STAGE_MERGE` — both count under the ASSEMBLY column.
- Unassembled BM counting: uses `BARE_MODULE.currentLocation_code` for cluster assignment, filters by `UNASM_BM_STAGES` and exclusion lists.
- Unassembled flex counting: two cases — base (COMPLETE/PCB_RECEPTION_MODULE_SITE) and PFM (PCB_READY_FOR_MODULE at assembly sites). France assembly sites are restricted to `{IRFU, LPNHE}` via `CLUSTER_FLEX_ASSEMBLY_SITES`.

## make_inventory.py — Component Inventory Logic

Produces a per-cluster tally of: Unasm. Flex | Unasm. BM | ASSEMBLY | INITIAL_WARM | PARYLENE | OBWP | THERMAL_CYCLES | FINAL_QC | COMPLETE | UNHAPPY | GRAVEYARD | Total.

### Unassembled BM counting

- `hasParent_MODULE.isna()` (no parent module)
- Last stage in history is in `UNASM_BM_STAGES = {'BAREMODULERECEPTION', 'BAREMODULEASSEMBLY', 'MODULE/INIT'}`
- Not in `excluded_bms.json` or in a batch from `excluded_bm_batches.json`
- Cluster assigned by **currentLocation_code** (not history), guarded by `CLUSTER_BM_ASSEMBLY_SITES` (currently `{}` = all sites allowed)

### Unassembled flex counting — `_flex_current_stage` rule

`_flex_current_stage(stages)` returns the **chronologically last stage that is not `UNHAPPY`**. This mirrors the reference DB's `currentStage_code` field:
- UNHAPPY flexes where the last non-UNHAPPY stage is `COMPLETE` → counted as COMPLETE ✓
- Flexes ending with `PCB_QC` (went back for re-QC), `MODULE/NOTCONSIDEREDINYIELDS`, `PCB_RECEPTION` → excluded ✓

**Currently implemented (Japan=280✓, France=114, UK=350):**
- `hasParent_MODULE.isna()` (strict no parent) OR parent past MODULE/WIREBONDING / in GRAVEYARD (UK edge case)
- `currentStage in {PCB_RECEPTION_MODULE_SITE, COMPLETE}` or `PCB_READY_FOR_MODULE` at assembly sites
- Not `PCB/GRAVEYARD` in stage history

**Reference target values and status (as of 2026-05-04):**
| Cluster | Unasm. Flex | Status |
|---|---|---|
| Japan | 280 | ✓ verified |
| France | 108 | ✓ verified (114 in current data — may reflect new arrivals) |
| UK | 353 | ✓ verified (350 in current data) |
| Others | not yet verified | — |

## CERN-JAPAN cluster (`metadata/cern_japan_config.json`)

Implemented once in `itkprod.clusters.cern_japan_module_mask` (used by both the production plots and `itkprod.grading`).

A virtual cluster for Japan-assembled modules shipped to CERN before completing QC. Classification is per-module using `MODULE.locations`:
- **Include**: Japan module with any location entry at a CERN institution where `stage != MODULE/COMPLETE` (and not in `completion_stages`)
- **Exclude**: modules shipped to CERN only after reaching `MODULE/COMPLETE` or `MODULE/FINAL_COLD`

Config keys: `cluster_code`, `source_cluster`, `cern_cluster`, `completion_stages`.

**Data anomaly**: a handful of CERN-Japan modules show `MODULE/ASSEMBLY` as their last stage despite having a complete pipeline history through `MODULE/COMPLETE`. This is a DB entry issue (reassembly or spurious stage appended after COMPLETE); they appear in the ASSEMBLY column of the inventory.

## monitoring/plot_throughput.py — Cumulative and Monthly plots

### Assembly timestamp
Both `create_monthly_production` and `_plot_cumulative_pipeline` use **`MODULE.cts`** (module creation timestamp) as the assembly date. This counts a module as assembled as soon as the assembly process starts, rather than waiting for the `MODULE/ASSEMBLY` sign-off (which Japan batches started skipping from April 2026).

### Parylene Unmasking fallback
`MODULE/PARYLENE_UNMASKING` timestamps stopped being recorded for Japan batches after April 2026. Both plots fall back to **`MODULE/FINAL_WARM`** when unmasking is absent — this gives a date close to unmasking while guaranteeing the module passed through parylene.

### Flex filtering in cumulative plot
Flexes entering `_plot_cumulative_pipeline` are filtered from `filter_components()` (QUAD_PCB, BOM version starts with '2', design version 4 or 5, parent module not from excluded batches), then additionally:
- Flexes whose **last stage** is `UNHAPPY` or `PCB/GRAVEYARD` are excluded.
- Timestamp used is the **earliest** of: `PCB_RECEPTION_MODULE_SITE`, `PCB_READY_FOR_MODULE`, `COMPLETE`, `MODULE/ASSEMBLY`.

## Plots generated

All plots go to `web/plots/`. Per-cluster plots use suffix `_PIXEL_MODULE_<CLUSTER>.png`.

| File pattern | Function | Notes |
|---|---|---|
| `monthly_modules[_CLUSTER].png` | `create_monthly_production` | Bar chart, stages as colors in `STAGE_COLORS` |
| `cumulative_pipeline[_CLUSTER].png` | `_plot_cumulative_pipeline` / `create_cumulative_all_clusters` | Line chart; BM/Flex dotted; dotted target lines to build / deliver / install from `metadata/module_targets.json` (`itkprod.clusters.target_lines`: cluster, `_totals` quads/thick/thin/triplets, or USA parts) on every quad and triplet cumulative plot; solid black = Loadable v1.0.0 (`itkprod.grading.loadable_dates` from `data/graded_v1.0.0.parquet`, dated by Final Cold → FC sign-off → COMPLETE; omitted if that parquet is missing); triplet versions (`web/plots/triplets/cumulative_pipeline[_TRIPLET_*].png`, `_plot_cumulative_triplet_pipeline`) use the same style: count column in the legend, BM ÷ 3, BM/flex reception capped at the parent's `MODULE.cts`, and any BM/flex in a plotted triplet counts as received (dated at the module's creation if it has no reception sign-off; flexes in triplets are added even when `filter_triplet_flexes` drops them for an unset BOM version), x-axis from `TRIPLET_XMIN` = 2025-01, Thermal Cycles instead of Parylene, no Loadable line) |
| `monthly_modules[_PIXEL_MODULE_USA]_{thin,thick}.png`, `cumulative_pipeline[_PIXEL_MODULE_USA]_{thin,thick}.png` | same functions, inputs from `split_quads_by_thickness()` | Thin = L1 quads (100 µm, `L1_QUAD_MODULE` / L1 sensor tile / PCB design v5, USA only); thick = outer-system quads |
| `graveyard_bad_flags_by_month.png` | `plot_flags.create_graveyard_flags_by_month` | GRAVEYARD quads: BAD flag category × assembly month (`MODULE.cts`); categories in `BAD_FLAG_CATEGORIES` match the dashboard's "BAD Flags for GRAVEYARD Modules" plot |
| `graveyard_bad_flags_cumulative[_fraction].png` | `plot_flags.create_graveyard_flags_cumulative` | Cumulative GRAVEYARD quads per flag category vs. `MODULE.cts`, black = total; `_fraction` divides by all quads created up to each date |
| `graveyard_bad_flags_{monthly,quarterly}[_fraction].png` | `plot_flags.create_graveyard_flags_monthly` (`freq='M'`/`'Q'`) | Legend counts = all GRAVEYARD modules with a flag in that group (incl. those stacked in "Multiple"); Stacked bars per assembly month, using the coarser `STACKED_GROUPS` (Assembly/Wirebonding, Coating/(Un)masking, Testing/TC/WB Protection/Other merged); each module in one segment (its single category, "Multiple categories", or "No BAD category flag") so stacks sum to the GRAVEYARD total; `_fraction` divides by quads assembled that month |
| `graveyard_bad_flags_{quarterly,monthly,cumulative}_fraction_CLUSTER.png`, `graveyard_bad_flags_by_graveyard_month[_CLUSTER].png` | `plot_flags.create_graveyard_flags_{monthly,cumulative}`, `create_graveyard_flags_by_month(when='graveyard')` | *Graveyard Modules* tab (3x2, left counts | right fraction: flag category vs. month moved to GRAVEYARD (`by_graveyard_month[_fraction]`, fraction = % of the modules completed that month (yield denominator incl. Unhappy and stuck, dated as in the cumulative yield)) / stacked by month assembled (`monthly[_fraction]`) / by quarter assembled (`quarterly[_fraction]`, fraction = % of modules assembled); `cumulative_fraction` still made but not shown = latest `*/GRAVEYARD` sign-off, with a 'No BAD category flag' row). Colours fixed from the all-cluster data (`ref=quad_df`) |
| `stage_duration_summary[_short]_CLUSTER.png` | `create_stage_duration_summary` | Median ± IQR error bars |
| `batch_duration_CLUSTER.png` | `create_batch_duration_plot` | Median ± IQR per batch; fraction-completed right axis |
| `duration_STAGEA_STAGEB.png` | `create_stage_duration_histograms` | Overlaid KDE/histogram per cluster |

Global style: `savefig.dpi=300`, `savefig.bbox=tight`, seaborn-v0_8-whitegrid.

## Website (`web/index.html`)

Static HTML/CSS/JS. Cluster picker at the top controls all panels. Main tabs: *Number of Modules*, *Inventory*, *Time to Completion*.

- **Inventory tab** has two sub-tabs: *Location Summary* (default) and *Batch Inventory*.
- `inv-summary` and `inv-batch` are siblings inside `panel-inventory` — `inv-summary` is visible by default (no `hidden` class); `inv-batch` starts hidden. `showInvTab()` toggles between them.
- Cluster buttons use `data-cluster` attributes for exact-match active state (avoids substring collision between `PIXEL_MODULE_CERN` and `PIXEL_MODULE_CERN_JAPAN`).

Inventory tables are injected between comment markers by `make_inventory.py`:
- `<!-- INV-TABLE-START/END -->` — all-clusters stage summary
- `<!-- LOC-TABLE-{CLUSTER}-START/END -->` — per-cluster location tables
- `<!-- BATCH-TABLE-{CLUSTER}-START/END -->` — per-cluster batch tables
- `<!-- ALL-BATCH-TABLE-START/END -->` — all-clusters batch table

## Domain concepts

- **Component hierarchy**: Flex PCB + Bare Module → assembled Module
- **Production types**: Quad (primary focus) vs. Triplet/Single
- **Stage pipeline**: `MODULE/INIT` → `MODULE/ASSEMBLY` → `MODULE/WIREBONDING` → `MODULE/INITIAL_WARM` → `MODULE/PARYLENE_MASKING` → `MODULE/PARYLENE_COATING` → `MODULE/PARYLENE_UNMASKING` → `MODULE/THERMAL_CYCLES` → `MODULE/FINAL_WARM` → `MODULE/FINAL_COLD`
- **Clusters**: Japan, CERN-Japan, France, Germany BMBF, Germany MPI, UK, USA, Italy, CERN
- **Institution codes in cluster_maps_MODULE.json**: Japan = `{HR, KEK}`, France = `{IJCLAB, IRFU, LPNHE}`, UK = `{EDI, GL, LIV, OX}`, CERN = `{CERN}`, etc.

## Project knowledge (`docs/knowledge/`)

Lasting knowledge that is not obvious from the code lives in `docs/knowledge/`, one fact per file, indexed below.
- When you learn something worth keeping (a data quirk, a decision, a user preference, an analysis conclusion), write or update a file there and add a line to `docs/knowledge/MEMORY.md`. Commit it with the related change.
- Do **not** save project knowledge to Claude Code's per-machine auto-memory (`~/.claude/projects/...`): it is not shared with the ATLAS cluster checkout or other machines.
- Update an existing file rather than adding a duplicate; delete facts that turn out to be wrong.

@docs/knowledge/MEMORY.md

## Active TODOs

1. **Verify remaining cluster flex counts** — request reference exports from user for Germany/Italy/USA/CERN
2. **Delete `../grading_scripts/`** once the user is happy with the merge
