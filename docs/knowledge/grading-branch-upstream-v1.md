---
name: grading-branch-upstream-v1
description: "module-grading now runs on local branch karri/loadable-5pct-badpix-cc (upstream v1.0.0 + user's 5%-per-chip rules); old local setup saved on local/grading-2026-11-11"
metadata:
  node_type: memory
  type: project
  originSessionId: bd32c49c-de06-475a-8592-ac4e36533023
  modified: 2026-11-11T17:41:19.467Z
---

Since 2026-11-11 `../module-grading` is on branch `karri/loadable-5pct-badpix-cc` (commit f9a87c0, based on origin/main v1.0.0, not pushed). User-requested changes on top of upstream:
- green_electrical: up to 5% bad pixels per chip (PIXEL_FAILURE_FAILING_PIXELS <= 7680, which includes CC and disconnected pixels), disconnected <= 7680/chip, module bad-pixel cap 5% x n_chips, but 0 disabled core columns — user explicitly does NOT want green to include CC.
- modules_with_cc: up to 2 CC per chip (n_chips x 6144 px), still bounded by 5%/chip total.
- New categories_rules option `electrical_loadable_nonel_no_requirements` (loadable: false).
- L1 ADC_ANAGND30_MEAN: upstream window [0.012, 0.030] (user chose upstream over their old [0.016, 0.033]).

Previous local setup (relaxed-tier criteria files, run.py) saved on branch `local/grading-2026-11-11`.

**Gotchas found:** a secondary criteria file that adds a parameter the master lacks makes the master grade NaN ("unevaluated") — only override existing params. Upstream rejects overlapping sel ranges between secondaries in the same group (use skip). Editable install points at the main checkout, so other trees need `sys.path.insert(0, "src")` and a `_version.py` (grade.py handles this). pytest needs `-p no:anyio` (broken plugin); 116 tests pass.

Related: [[yield-tiers-three-category]], [[failure-columns-regeneration]]

## Regrade procedure (since the 2026-11-29 merge into customModuleScripts)
- `make grade` (~20 min): grades the `../module-grading` working tree, with the same settings as its `run.py`. Writes `data/graded.parquet`, replacing it only once grading succeeds.
- `make grade-v100`: grades with code + config extracted from tag `v1.0.0`, writing `data/graded_v1.0.0.parquet`. The tag's code is identical to origin/main 54a7244, which the old procedure used. `grade.py` writes the stub `_version.py`, so no scratchpad worktree is needed any more.
- Back up the old parquets first if you want to compare (`data/graded.parquet.bak_YYYYMMDD`). Older backups are in `../grading_scripts/output/`.
- Then `make yield` (or `make website`). A segfault (exit 139) when a pyarrow script exits is harmless.
- Nov 17 result: denominator 5,210; green 34.2%, v1.0.0 51.8%, Loadable Up to 5% 58.7%, Up to 5% & No Non-el 65.5%.
- Nov 26 export (first `make grade`, 2026-11-29): denominator 5,417; green 34.9%, loadable 60.0%, no non-el 66.2%.
- Nov 29 export (2026-11-29): denominator 5,452; green 34.8%, loadable 59.9%. Since then grade.py grades a column-pruned input (~8 min, ~1 GB, verified identical to a full run); `make grade-all` runs both gradings in parallel. Profiling: 71% of module-grading CPU is per-cell `df.loc[idx, col]` reads in evaluator.py / criteria_failure_analyzer.py; replacing them was offered (est. 2x) but not done.
