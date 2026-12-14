# Brief: build the nightly change detectors (week 1, piece 4)

You are building `agents/detectors.py` for the ITk pixel module production repo
(/home/karri/itkPixelModules/itkpixel-module-production). Read `CLAUDE.md`, `docs/knowledge/MEMORY.md`,
`agents/checklist.md`, `docs/findings/README.md` and `docs/research_questions.md` first.

## Purpose
A plain-Python script, with no AI calls, that runs every night after the website is published. It computes a fixed set
of production metrics, compares each with its own recent history, and writes a list of flagged changes with
effect size and significance. A triage agent later reads the flags, together with the findings ledger, to decide
what to investigate. Flags must be few and meaningful: false alarms cost more than a missed small change.

## Output
- `/data/karri/itkpixel-agents/detectors/<data-date>.json`: one record per metric and group with `metric`,
  `group` (e.g. cluster / site / batch), `window`, `value`, `baseline`, `n`, `effect`, `p` or `z`, `flag`
  (none / watch / strong), a short `note`, and `checklist` (artefact items that apply, e.g. bulk day).
- `/data/karri/itkpixel-agents/detectors/<data-date>.md`: a short human summary, flagged items first.
- Also report what changed since the previous detector run (read the previous JSON if it exists).
- Data date = the export date (`itkprod.grading.data_date_str()`).

## Metrics (start with these; quality over quantity)
1. **Loadable yield** per cluster and per BM batch: completed in the last 30 / 60 d vs the previous 180 d, using the
   cumulative-yield dating of `monitoring/plot_yield_evolution.prepare_denom`. Use the yield rules of
   `itkprod.grading` (`load_quads`).
2. **Failure-category mix** of newly failed modules (`monitoring/plot_yield_drivers.py` categories), recent vs
   baseline.
3. **Unhappy and Graveyard inflow** per cluster per week, with **bulk days** (≥ 15 moves by one cluster in a day) flagged
   separately and kept out of the trend.
4. **Unhappy backlog:** size and age distribution per cluster; growth over 3+ weeks. Reuse the episode logic in
   `studies/retests/retest_recovery.py`.
5. **Throughput:** modules assembled (`MODULE.cts`) and Final-Cold-completed per cluster per week vs the previous 8
   weeks.
6. **Time to completion:** median days from assembly to first Final Cold for recent completions vs baseline, per
   cluster.
7. **Electrical test drift per site:** a few robust per-chip quantities from the FC and FW E_SUMMARY (e.g. tuned
   threshold mean, noise, number of bad pixels): last 30 d vs previous 90 d per test site, within thick / thin.
   Known real effect: Micron150 batches read ~42 e noise, so compare within BM vendor or exclude those batches.
8. **New YARR / analysis versions** appearing in E_SUMMARY since the last run (per site).
9. **Loading-site failures:** loaded-stage UNHAPPY / GRAVEYARD per week (the Oct 2026 cell-isolation bulk write-off
   is a known artefact).
10. **Flex QC outcomes** per QC site, recent vs baseline (`monitoring/pcb_parquet.pcb_frame`).
11. **Data checks:** row and column counts vs the previous run; required columns missing or newly empty.

## Statistics
- Binomial / Poisson tests or robust z-scores against the baseline.
- Require a minimum n (e.g. 20) and an effect size threshold as well as significance.
- Use `strong` sparingly: a clear, sizeable change with enough n. Use `watch` for borderline cases.
- Correct for the number of tests (e.g. Benjamini-Hochberg across all metrics) before assigning flags.

## Constraints
- Read only the columns you need (`pd.read_parquet(columns=...)`). Peak memory must stay under 4 GB, because the
  login node limit is 16 GB per user shared with everything. Check the memory use, e.g. with
  `/usr/bin/env time -v` if available, or `resource.getrusage`.
- Runtime under 10 minutes.
- Use `itkprod.paths` and `itkprod.grading`, and don't hardcode relative paths. Operators only via
  `itkprod.operators` (not needed for these metrics).
- Create only `agents/detectors.py`, plus tests or helpers under `agents/` if useful. **Don't edit** `monitoring/`,
  `src/`, `web/`, `Makefile`, `CLAUDE.md` or the daily scripts.
- **Don't run** `make` targets, `git commit` / `push`, crontab, or anything that publishes.
- **Don't run** while `monitoring/daily_update.sh` or a grading is running (check `pgrep -f grade.py` /
  `daily_update`); wait instead.
- Working files go to `/data/karri/itkpixel-agents/detectors/`.

## Finish
1. Run the script on the current data (export 2026-12-13) and check that the flags make sense against known facts.
   For example, the 2026-06-18 Japan bulk move must show as a bulk day, not a trend; the Micron150 noise must not
   flag as drift.
2. Write `/data/karri/itkpixel-agents/detectors/BUILD_NOTES.md`: what you built, each metric's definition, the
   test run's flags with your assessment of each (real / artefact / threshold too loose), runtime and peak
   memory, and open issues.
3. Leave the code uncommitted for review.
