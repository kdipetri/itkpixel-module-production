---
name: yield-tiers-three-category
description: "Yield plots/tables use 3 nested tiers (Green, Loadable, Loadable no non-el req.) from the upstream-based grading branch; labels, colors, where defined"
metadata:
  node_type: memory
  type: project
  originSessionId: ff1d5611-23c6-4f95-befc-9be8936411e9
  modified: 2026-11-12T10:26:59.012Z
---

Since 2026-11-11 (switch to module-grading branch `karri/loadable-5pct-badpix-cc`, see [[grading-branch-upstream-v1]]) the three nested tiers are:

| Tier | Column `GRADING.GRADE.*` | Legend label | Color |
|---|---|---|---|
| Green | `green` | Green | green |
| Loadable | `loadable` (bool) | "Loadable" | yellow (`#fdd835` bars) |
| No non-el | `electrical_loadable_nonel_no_requirements` (bool) | "Loadable, no non-el req." | `#ffa500` |

Nested: green ⊂ loadable ⊂ no-non-el option. The old tiers `loosen_5pct_badpix_cc_nonel_all_relaxations` / `_nonel_no_requirements` no longer exist (old parquet: `data/graded.parquet.bak_20261111_local`).

**v1.0.0 baseline (since 2026-11-12):** `data/graded_v1.0.0.parquet` = pure upstream v1.0.0 grading of the same export (1.2% bad pixels, ≤2 CC/module, OB flatness). `grading.add_v100_loadable()` adds `GRADING.GRADE.loadable_v100` (stuck → False); plotted grey as "Loadable v1.0.0" first in the yield-vs-time/batch plots and the cluster/site bar plots. Must be regraded alongside graded.parquet when a new export arrives (worktree of origin/main, see [[grading-branch-upstream-v1]]). `compare_loadable_versions.py` does the head-to-head.

**Cluster/site bar plots:** horizontal x labels "name\n(n=denominator)", separate "All clusters"/"All sites" bin after a dotted line, legend outside right; plots show only the loadable tiers (no green). Quarterly plots also use "2025 Q1\n(n=…)" labels.

**Where:** `grading.CATEGORY_PLOT_STYLE` (category = column suffix), `grading.TIER_COLS`, `analyze_quad_yield.GRADE_DEFS` / `PRINT_CATS`.

**Plot style rules the user asked for:**
- Yield points are drawn ON TOP of the bars (ax zorder above twin ax2); legend order stays yield entries first, then bars.
- Legend sits below the x-axis (fig.legend "outside lower center", 3 cols) in `draw_yield_plot_axes`; bar-chart legends go top-center.
- Bad flags plot splits Unhappy into Complete / Incomplete (has FC E_SUMMARY date = complete), matching `FC_UG_COLORS` keys (`unhappy_complete`, `unhappy_incomplete` — there is no `unhappy` key).

Related: [[failure-columns-regeneration]], [[grading-column-schema-v2]]
