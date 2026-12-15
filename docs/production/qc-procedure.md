# QC procedure

## Stage sequence
Nominal quad pipeline [repo: CLAUDE.md]: `MODULE/INIT` → `ASSEMBLY` → `WIREBONDING` → `INITIAL_WARM` →
`PARYLENE_MASKING` → `PARYLENE_COATING` → `PARYLENE_UNMASKING` → `THERMAL_CYCLES` → `FINAL_WARM` → `FINAL_COLD` → `COMPLETE`.

Other stage codes signed off on production modules (sign-offs, export 2026-12-14) [data]: `WIREBOND_PROTECTION` 3,473,
`INITIAL_COLD` 3,270, `POST_PARYLENE_WARM` 3,762, `POST_PARYLENE_COLD` 2,141, `FINAL_METROLOGY` 4,599, `QC_STATUS` 2,522,
`LONG_TERM_STABILITY_TEST` 2,044, `QC_CROSSCHECK` 883, `RECEPTION` 838, `TAB_CUTTING` 446, `DETECTOR_FINAL` 34; plus
`UNHAPPY` / `GRAVEYARD` / `NOTCONSIDEREDINYIELDS`, and loading-site stages `OB_LOADED_MODULE_CELL/*` and `LLS/*`.

Triplets skip parylene and wire-bond protection; those sign-offs are pass-through. [repo: [project_triplet_support.md](../knowledge/project_triplet_support.md)]

Stage dates are sign-offs, often bulk-entered; use test records for timing.
[repo: [stage-timestamps-are-signoffs.md](../knowledge/stage-timestamps-are-signoffs.md), [project_signoff_vs_records.md](../knowledge/project_signoff_vs_records.md)]

## Tests
- Final Warm test order and durations; reduced FW at HR / OX / LIV. [repo: [project_final_warm_tests.md](../knowledge/project_final_warm_tests.md)]
- IV codes 0 / 2 mean no test. [repo: [iv-no-test-codes.md](../knowledge/iv-no-test-codes.md)]

## Grading and yield tiers
- Grading code: `module-grading`, branch `karri/loadable-5pct-badpix-cc`; baseline v1.0.0. [repo: [grading-branch-upstream-v1.md](../knowledge/grading-branch-upstream-v1.md)]
- Tiers green ⊂ loadable ⊂ loadable with no non-electrical requirements. [repo: [yield-tiers-three-category.md](../knowledge/yield-tiers-three-category.md)]
- Yield denominator, stuck modules, loaded stages. [repo: [denominator-stuck-loaded.md](../knowledge/denominator-stuck-loaded.md)]

## Gaps
- Official QC specification (document and version) and what each stage must contain.
- What the less common stages mean and who uses them: `FINAL_METROLOGY`, `QC_STATUS`, `QC_CROSSCHECK`, `RECEPTION`,
  `TAB_CUTTING`, `LONG_TERM_STABILITY_TEST`, `DETECTOR_FINAL`, `INITIAL_COLD`, `POST_PARYLENE_*`.
- Unhappy / Graveyard decision rules: who decides, and when a module is retested.
- Procedure changes over time and the reasons (backlog item B2).
