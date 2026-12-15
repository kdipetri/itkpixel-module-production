# QC procedure

## Stage sequence
Nominal quad pipeline [repo: CLAUDE.md]: `MODULE/INIT` → `ASSEMBLY` → `WIREBONDING` → `INITIAL_WARM` →
`PARYLENE_MASKING` → `PARYLENE_COATING` → `PARYLENE_UNMASKING` → `THERMAL_CYCLES` → `FINAL_WARM` → `FINAL_COLD` → `COMPLETE`.

Other stage codes signed off on production modules (sign-offs, export 2026-12-14) [data]: `WIREBOND_PROTECTION` 3,473,
`INITIAL_COLD` 3,270, `POST_PARYLENE_WARM` 3,762, `POST_PARYLENE_COLD` 2,141, `FINAL_METROLOGY` 4,599, `QC_STATUS` 2,522,
`LONG_TERM_STABILITY_TEST` 2,044, `QC_CROSSCHECK` 883, `RECEPTION` 838, `TAB_CUTTING` 446, `DETECTOR_FINAL` 34; plus
`UNHAPPY` / `GRAVEYARD` / `NOTCONSIDEREDINYIELDS`, and loading-site stages `OB_LOADED_MODULE_CELL/*` and `LLS/*`.

What the less common stages are (stage position = most common previous → next sign-off, all registered modules,
export 2026-12-14 [data]; meaning [user, 2026-12-15] unless tagged otherwise):

| Stage (PDB name) | Modules | Position [data] | Meaning |
|---|---|---|---|
| `QC_CROSSCHECK` ("QC cross-check (module swapping)") | 1,009 | after `INITIAL_WARM` | Modules swapped between sites before production to validate the testing. Since then it is used only now and then, when particular modules or test stands are in question. First sign-off Jul 2024 [data]. |
| `LONG_TERM_STABILITY_TEST` | 2,430 | `THERMAL_CYCLES` → it → `FINAL_WARM` | The test was dropped (Yield Task Force, May 2025 [doc: QA-0011 v3.7]); sites click through the stage. Treat it as pass-through. |
| `FINAL_METROLOGY` ("Final flatness measurement") | 3,997 | `FINAL_COLD` → it → `QC_STATUS` / `COMPLETE` | Required for OB modules only, at the end of full QC (Yield Task Force) [user; doc: QA-0011 v3.7]. |
| `QC_STATUS` ("Ranking of the module") | 2,500 | `FINAL_METROLOGY` → it → `COMPLETE` | Not required. Mostly France, UK, USA [data]. |
| `RECEPTION` ("Module reception") | 1,138 | `COMPLETE` → it → `TAB_CUTTING` | Reception of the finished module at the loading site [data: position]. |
| `TAB_CUTTING` ("Module PCB tab cutting") | 654 | `RECEPTION` → it → loading-site stages | Cutting of the flex tabs at the loading site; "represents the final state" of the module stages [doc: QA-0011 v3.7]. |
| `DETECTOR_FINAL` ("Module Final") | 16 | next to `TAB_CUTTING`, France (15), since 2026-10 [data] | Not known. The user guesses it marks a fully loaded module. |

Triplets skip parylene and wire-bond protection; those sign-offs are pass-through. [repo: [project_triplet_support.md](../knowledge/project_triplet_support.md)]

Stage dates are sign-offs, often bulk-entered; use test records for timing.
[repo: [stage-timestamps-are-signoffs.md](../knowledge/stage-timestamps-are-signoffs.md), [project_signoff_vs_records.md](../knowledge/project_signoff_vs_records.md)]

## QC specification (AT2-IP-QA-0011)
Title: "Production Flow and QA/QC of Modules".

Source: Drive 'ITK Module Production / YieldTaskForceConclusions': `AT2-IP-QA-0011_v3p6.docx` (its content is
**Rev 3.5, 14 Jun 2024**) and `AT2-IP-QA-0011_v3p7_draft.docx` (**Rev 3.7 draft, 20 May 2025**). [doc] Rev 3.7 was approved in EDMS
[user, 2026-12-15].

Revision history (from the v3.7 draft): V0 Nov 2021 (first draft for FDR) → V1 May 2022 → V2 Sep 2022 (metrology) →
V3 Jun 2023 (electrical QC tests and stages) → V3.3 / V3.4 Jan 2024 (optical inspection, metrology, flow diagrams) →
V3.5 Jun 2024 (major update of PDB test results, flow diagrams) → V3.6 (date not given: smaller non-electrical
updates, PCB tables moved to the PCB document, Munich diagram, metrology field code, thermal cycling test added /
updated, stability test updated, `QC_CROSSCHECK` added) → V3.7 May 2025 (Module Yield Task Force recommendations). [doc]

Rev 3.5 (Jun 2024) stage list: PCB reception, BM reception, `ASSEMBLY`, `WIREBONDING`, `INITIAL_WARM`,
`QC_CROSSCHECK`, `INITIAL_COLD`, parylene masking / coating / unmasking, `POST_PARYLENE_WARM` / `_COLD`,
`WIREBOND_PROTECTION` (OB only), `THERMAL_CYCLES`, `LONG_TERM_STABILITY_TEST`, `FINAL_WARM`, `FINAL_COLD`, shipment
to loading, `UNUSABLE`. The full electrical test set (IV, ADC calibration, analog readback, SLDO VI, VCal
calibration, low-power mode, over-voltage / under-shunt protection, e-fuse, data transmission, injection capacitance,
minimal health test, tuning, pixel failure analysis) was foreseen at Initial Warm / Cold, Post-Parylene Warm / Cold,
Final Warm / Cold. Site variations named there: France wire-bonds at two of three sites; Italy coats in-house at one
site but thermal-cycles at one site and tests at others; UK coats in-house at one site; Japan's flow is done in
industry. [doc: Rev 3.5]

**Module Yield Task Force (concluded May 2025) → Rev 3.7 changes**, "to be adopted as soon as possible" [doc: v3.7 draft]:
- Fewer required non-electrical measurements (mandatory fields marked in red).
- Every module must go through `INITIAL_WARM`, `FINAL_WARM` and `FINAL_COLD`. **`INITIAL_COLD` and
  `LONG_TERM_STABILITY_TEST` no longer required** ("the many hours of testing during final electrical QC are
  sufficient to reveal infant mortality"). Fewer electrical tests between the mechanical stages.
- `WIREBOND_PROTECTION` moves to after `PARYLENE_UNMASKING`, before `POST_PARYLENE_WARM`.
- Thermal cycling: site qualification 10 cycles [−45, +40] °C + 1 cycle [−55, +60] °C; production **1 cycle
  [−45, +40] °C** until the advanced production review. Its purpose: flex lamination and SMD soldering defects,
  not bump bonds.
- No low-power-mode test at Final Cold; source scan only at Final Cold; over-voltage and under-shunt protection
  tests removed from the procedure.
- `FINAL_METROLOGY` (final flatness) **only for OB modules**, at the end of full QC before shipping to loading,
  until the OB loading sites can judge whether it is needed.
- Wire-bond pull tests kept; only the number of reworked bonds is a required PDB field.
- Visual inspection: ≥ 4 images per module on EOS linked to the PDB (BM reception front / back, after wire-bonding,
  before shipping to loading). Flex QC sites: detailed visual on 10% of flexes, gross-defect visual on 100%; PCB
  metrology only at flex QC sites, sampled on 10%.
- Stage list after `FINAL_COLD`: `FINAL_METROLOGY` (OB only) → `QC_STATUS` ("ranking of the module") → `COMPLETE` →
  `RECEPTION` (at the loading site) → `TAB_CUTTING` ("represents the final state"). Off-path stages: `UNHAPPY`
  (fails QC) and `NOTCONSIDEREDINYIELDS` (QA modules etc.).
- Several items were to be revisited at the **advanced production review (10% of modules)**: dropping thermal cycling
  or sampling it, sampling pull tests, dropping the resistance / thickness measurements. That review was never held
  [user, 2026-12-15], so the interim rules stayed in place.

The sheet 'Module QC Stages and Tests' (shortcut in the Drive folder) has flow variants as tabs: default complete
flow, flow without Initial Warm, flow with reduced testing at Final Warm, testing for site qualification. [doc]

## Tests
- Final Warm test order and durations; reduced FW at HR / OX / LIV. [repo: [project_final_warm_tests.md](../knowledge/project_final_warm_tests.md)]
- IV codes 0 / 2 mean no test. [repo: [iv-no-test-codes.md](../knowledge/iv-no-test-codes.md)]

## Grading and yield tiers
- Grading code: `module-grading`, branch `karri/loadable-5pct-badpix-cc`; baseline v1.0.0. [repo: [grading-branch-upstream-v1.md](../knowledge/grading-branch-upstream-v1.md)]
- Tiers green ⊂ loadable ⊂ loadable with no non-electrical requirements. [repo: [yield-tiers-three-category.md](../knowledge/yield-tiers-three-category.md)]
- Yield denominator, stuck modules, loaded stages. [repo: [denominator-stuck-loaded.md](../knowledge/denominator-stuck-loaded.md)]

## Gaps
- Any revision after 3.7 (e.g. covering the reduced Final Warm at HR / OX / LIV)? Check the approved 3.7 text in EDMS
  against the draft read here.
- `DETECTOR_FINAL`: what it means (loaded module?); check against the loading-site stages of the same modules.
- `FINAL_METROLOGY` required for OB: check how many completed OB modules are missing it (needs the OB / OEC split).
- `INITIAL_COLD`, `POST_PARYLENE_*`: when and where they are real tests (triplets: pass-through except Bergen's R0
  pre-TC warm test).
- Unhappy / Graveyard decision rules: who decides, and when a module is retested.
- Procedure changes over time and the reasons (backlog item B2).
