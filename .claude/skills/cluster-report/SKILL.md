---
name: cluster-report
description: Per-cluster quad module production report for the cluster leads - last 60 days vs the previous 60 (throughput, yield, failure drivers, WIP, stock) plus a triage appendix. Use when asked for a cluster report, how a cluster has been doing recently, or to prepare a discussion with a cluster lead.
argument-hint: "<cluster: UK | Japan | CERN_JAPAN | France | Germany_BMBF | Germany_MPI | Italy | USA | CERN | all> [--days N]"
---

# Cluster report

Produces `output/cluster_report/<CLUSTER>_<date>.md` (+ `_flow.png`, `_modules.csv`) for the
cluster leads: a basis for a 30-60 min discussion, and afterwards for internal triage
(appendix module lists, CSV).

Structure (`SECTIONS` in the script): one page each, in this order. Each page except Number of Modules
opens with automatic **For discussion** points. Points are factual statements, not questions (user, Dec 2026).
1. **Number of Modules:** *Recent rates* table (previous / last 60 d, change in monthly rate), *Needed rates*
   table (remaining, needed rate per month), a projected-build line, monthly and cumulative plots. No points.
2. **Inventory:** stock points (no stock table), anticipated bare-module shipments (allocated BMs not yet at the cluster, from the
   production-plan sheet + parquets via `optimize_bm_distribution`; sheet batches not allocated yet), location summary.
3. **Yield, last vs previous 60 d:** one table (modules / yield / failure categories as % of outcomes with the
   change; categories > 1% in either window, at most 10; no time-to-completion rows) on the left, the all-cluster
   yield plot on the right; one page (user, Dec 2026: the separate drivers page with heatmaps was too much).
   Automatic points cover the window change (electrical at Final Cold vs BM-batch expectation, removals),
   unusual categories, missing data, Graveyard, and at most 2 site and 2 batch flags. Keep only the 2-3 that
   matter after checking: e.g. drop batch flags for known weak batches (Advafab #7 / #8) that explain a site's dip.
4. **Time to Completion and Backlog** (one page): points = median and 90% time to complete, previous → last
   60 d (first Final Cold), modules that became stuck (with the sites of the main stage), modules in Unhappy
   > 60 d. Plots: time to completion by month assembled (`time_by_month`: median bar split by stage, 90%
   whisker, quantiles over all modules of the month) and open problem modules at month end. The other completion
   / backlog points are only in `_points.md`.

After the body come the definitions and the triage appendix:
- A: moved to Unhappy/Graveyard;
- B: reached Final Cold but not loadable;
- C: stuck, all time.

The failure categories are in the Yield page table (no appendix D).

All points are also collected in `<CLUSTER>_<date>_points.md`. How yield is attributed: electrical
yield is a property of the BM batch; removals (Unhappy / Graveyard / stuck) are a handling / process
(site) effect; modules failing only on missing data are left out of electrical yields.

## Steps

1. **Freshness check.** Compare the mtimes of `data/graded.parquet` and
   `data/df_pixel_modules_expanded_with_qc.parquet`. If the export is newer, tell the user that
   a regrade is needed (`make grade`, ~8 min) and ask before running it. If
   `web/inventory/module_stage_tally.csv` is older than the export, run `make inventory` (fast).
   The report embeds website plots from `web/plots/` (copied to `<CLUSTER>_<date>_plots/`). If they
   are older than `data/graded.parquet`, the report adds a note: run `make website` (~3 min) first.
2. **Run** (from the repo root, ~1 min, loads the graded parquet once for all clusters):
   ```bash
   PYTHONPATH=src python3 studies/cluster_report/cluster_report.py --cluster $ARGUMENTS
   ```
3. **Read the report, `_points.md` and the CSV.** Check that each automatic point is real and not an
   artefact. Drill into the CSV / graded parquet where needed. Known artefacts:
   - Bulk sign-offs (parylene, Japan reception, bulk Graveyard moves such as CERN-Japan cell
     isolation in Oct 2026): a jump in one week is a data-entry event, not a production change.
   - "Missing data only" = not measured / not uploaded, not a failed test. Raise it as a data
     upload question, not a quality problem.
   - IV export codes 0/2 = no IV test, not an IV failure.
   - Stuck modules count as failures. Ask whether they are really stalled or just not signed off.
   - Small n (< ~20 outcomes in a window): a yield change is not significant. Say so.
   - CERN_JAPAN's build target (600) is for the *new* CERN/Jp production; its assembled count
     includes the old Japan-shipped modules.
   - Sites are assembly institutions (`MODULE.institution_code`), except in the Recent Activity
     sign-off table, which uses the site of each sign-off.
4. **Edit the points in the .md** (under each page's "For discussion"):
   - drop artefacts;
   - sharpen wording, e.g. name the batch behind a site's electrical shortfall from the CSV;
   - add at most one point per page when the data clearly show something the rules missed.

   Tone: factual and collaborative; these go to the cluster lead. Write statements, not questions. Mark hypotheses as such.
   Don't attribute an electrical yield change to a site unless the batch comparison supports it.
   Re-running `cluster_report.py` overwrites these edits, so edit after the last run.
5. **PDF** (the PDF is what goes to the cluster lead):
   ```bash
   PYTHONPATH=src python3 studies/cluster_report/md_to_pdf.py output/cluster_report/<CLUSTER>_<date>.md   # or --all
   ```
   This writes a self-contained `.html` (images inlined) and an A4-landscape `.pdf` (headless Chrome).
   It needs no extra packages. Images on consecutive markdown lines are placed side by side.
   Render a page or two (`fitz`, i.e. PyMuPDF, is installed) and look at the layout before sending.
6. **Reply** with the PDF paths, which points you changed or dropped (and why), and anything in
   the triage appendix that needs action before the meeting.

For `all`, do this per cluster. In the reply, add a short cross-cluster comparison
(pace vs needed, yield, stock weeks).
