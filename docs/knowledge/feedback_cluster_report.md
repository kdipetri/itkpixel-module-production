---
name: feedback-cluster-report
description: User decisions for the per-cluster lead report (studies/cluster_report) - time-to-completion definition, yield attribution, layout
metadata:
  type: feedback
---

Decisions the user made while building the cluster-lead report (Nov–Dec 2026):

- **Time to completion ends at the module's FIRST Final-Cold-or-later sign-off** (modules without one end at their first Unhappy/Graveyard). Later Final Colds are "recoveries", to be studied separately later. The user rejected E_SUMMARY-dated completion for this.
  **Why:** recoveries would inflate/blur the throughput time; they want a clean first-pass number.
  **How to apply:** any time-to-completion metric for the user uses first FC; keep yield counts (E_SUMMARY-dated) separate and label the difference.
- **Electrical yield changes are mostly BM-batch effects, not site handling.** Compare electrical yield at Final Cold with the batch expectation; treat removals (Unhappy/Graveyard/stuck) as the site/process effect. Don't blame a site for electrical yield unless the batch comparison supports it.
- Report flow: Number of Modules → Inventory → Time to Completion/speed-ups → Yield (few plots, all-cluster plot, unusual drivers vs other clusters) → Outcomes table + driver/Graveyard heatmaps → Backlog. Audience is cluster leads (30–60 min discussion), appendix for internal triage. Output is self-contained PDFs.
- Numbers on different pages must reconcile (user caught a CERN page-1 vs page-3 mismatch); show counts, not just rates.

Related: [[denominator-stuck-loaded]], [[stage-timestamps-are-signoffs]]

**Report layout feedback (user, 2026-12-08, UK report):**
- Points are statements, never questions.
- Number of Modules: *Recent rates* and *Needed rates* tables plus a projected-build line, with no discussion points.
- Inventory: no stock table; anticipated BM shipments from the production-plan sheet.
- One yield page: the last-vs-previous table (no time-to-completion rows) next to the yield-by-cluster plot. The drivers / Graveyard heatmap page was too much. Time to Completion comes after Yield.
- Highlight only the 2-3 yield points that matter. Advafab #7 / #8 are known bad batches: don't flag them, or a site dip they explain (OX, Dec 2026). For UK, Dec 2026, the points kept were the missing-data rise and the stuck rise.
