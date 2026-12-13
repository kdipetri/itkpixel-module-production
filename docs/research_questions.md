# Research questions (agent backlog)

Paper sections (working order, see `docs/findings/README.md`):
1. **Production overview:** cluster setup and component flow, then module flow through assembly and QC. Items E5,
   C8, C1, C3.
2. Yield.
3. Failure modes.
4. Logistics.
5. QC procedure.
6. Software.
7. Components.

Starting list for the daily analysis agents and for the production paper. Each question gets a study in
`studies/<topic>/` and an entry in the findings ledger. Status: open / in progress / answered / dropped.

Ground rules for every study:
- Use the yield rules in `itkprod.grading` (population, stuck, loaded stages, site attribution).
- Check `docs/knowledge/` for known artefacts first: bulk sign-offs, Japan skipping sign-offs, IV codes 0/2, GL parylene, the Oct 2026 CERN cell-isolation bulk Graveyard.
- Read only the needed columns (16 GB per user on the AF).
- **Investigation cycle:**
  - Investigate, then validate with an independent agent that gets only the claims and the data.
  - If the validator refutes or qualifies anything, run another round: investigate its points, revise the claims, and validate again with a *fresh* validator, told which issues were raised before.
  - Repeat until a validator confirms everything, up to 3 rounds; then report what is still disputed.
  - Only claims confirmed at the end become findings.
- **Where things go:**
  - Agent working files (exploration scripts, intermediate tables, validator runs) go in `/data/karri/itkpixel-agents/<date>-<topic>/`, never in a temp or scratch directory.
  - Studies worth keeping go in `studies/<topic>/` with output in `output/<topic>/`.
  - `/data` is not backed up, so anything that must survive goes in git.
- **Operators are anonymised:** names and user IDs are mapped to stable IDs (`OP-017`, salted hash; the salt is in `~/.config/itkprod/operator_salt`, outside git, on the backed-up /home so IDs stay stable) as soon as they're loaded. No name, user ID or other identifying detail appears in code output, plots, notes or commits. Results are reported per site, with operators as anonymous IDs.

Data available in the export (beyond grades):
- Stage history with sign-off time and user.
- Per-test date, institution and operator.
- YARR / analysis / measurement versions per electrical test.
- Scan durations (`META_DATA_duration_*`, `scan_times`), `INSTRUMENT` fields, module / IV temperatures.
- Flex, bare module, sensor tile / wafer and FE wafer probing records.

## A. Where yield is lost
| # | Question | Status |
|---|---|---|
| A1 | Pixel loss by step: bad / disconnected pixels at IW → post-parylene → FW → FC; which steps add them, by site and BM vendor (partly: `plot_disconnected_pixels_iw_vs_fw`) | open |
| A2 | How much final pixel loss is already present at bare-module reception vs added by assembly / parylene / TC | open |
| A3 | Does FE wafer probing (ring oscillators, `FECHIP_TEST` failures) predict which chip fails in the module | open |
| A4 | Sensor wafer / tile / bare-module IV vs module IV failure: could upstream screening be tighter | open |
| A5 | Flex → module: do flex batch, QC site or borderline flex measurements predict module failure (HV / LV) | open |
| A6 | Chip position (0–3) dependence of failures | open |
| A7 | **Best predictors of final module performance:** which tests and features, at which stage, predict the final grade (and later the in-detector performance); a ranked list | open |

## B. Tests and procedures
| # | Question | Status |
|---|---|---|
| B1 | **Which tests could be dropped** with little impact on performance or safety: redundancy between stages (does test X ever fail when the earlier and later tests pass?), how often each test alone changes the grade, the time each costs (extends the Final Warm study) | open |
| B2 | **What tests and procedures were dropped or changed over time and why:** from when each test / stage stops appearing per site, plus knowledge notes and meeting records (e.g. reduced FW at HR / OX / LIV, GL parylene sign-offs, Japan skipping ASSEMBLY sign-off) | open |
| B3 | **Software / YARR / analysis version changes:** effect on measured values (tuning, noise, bad pixels), on grades and on test time (scan durations), per site; known case: YARR v1.5.2 IW tunes −117 e | open |
| B4 | Grading cut sensitivity: modules near each cut; how many flip with small changes (also a paper systematic) | open |
| B5 | Test-setup drift: electrical values and test temperature per site / `INSTRUMENT` over time (how Micron150 low noise was found) | open |
| B6 | Cross-site consistency for modules tested at two sites (IV, pixel counts) | open |

## C. Flows, operators and time
| # | Question | Status |
|---|---|---|
| C1 | **Flows per cluster:** reconstruct each module's actual path (stages, sites, test stands, operators, waiting times) from timestamps; find the faster / higher-yield flows within each cluster and whether clusters converge on them over time | open |
| C2 | **Operator effects (anonymised):** yield, rework rate, test duration and learning per operator within a site; trend with experience | open |
| C3 | Learning curves: site yield and cycle time vs cumulative modules built | open |
| C4 | Shipping damage: failures on the first test after arriving at a new site, per route | open |
| C5 | Waiting time between steps (WB → parylene, final test → loading) vs failures | open |
| C6 | Retests and Unhappy recovery: `studies/retests/NOTE.md` (validated, 3 rounds) | answered |
| C6b | How much of the recovery after a retest is due to a software (YARR / analysis) or configuration change rather than rework? The failed attempt is not stored in the export, so this needs a time-matched control (modules never Unhappy, tested at the same site and time) or re-analysing raw scans with old vs new software | open |
| C7 | Bottleneck stage per cluster per quarter (partly: capacity planning) | open |
| C8 | **Analysis note: flow per cluster / site.** Which test stands and (anonymised) operators do which steps, how work is shared, how this changed over time. Operators map to a site easily: 230 of 289 test operators use one institution only; median 100% of their records are at their main site | open |

## D. Batches and components
| # | Question | Status |
|---|---|---|
| D1 | **Batch profiles:** a summary card per BM batch, flex batch, sensor wafer batch and FE wafer: yield, failure-mode mix, typical values, anomalies vs other batches (e.g. Micron150 low noise, HPK IV leakage) | open |
| D2 | Mechanical measurements (glue, mass, flatness, metrology) vs later failures | open |
| D3 | Parylene thickness / coating site vs later failures | open |

## E. Summary numbers for the paper
| # | Question | Status |
|---|---|---|
| E1 | BMs and flexes consumed per loadable module, with losses per step | open |
| E2 | Projected final yield and end date with uncertainty (partly: `needed_rates`, `simulate_production`) | open |
| E3 | Loading-site losses: 33% of loaded quads have a loading-site Unhappy / Graveyard; split known cell-isolation bulk move vs real failures | open |
| E5 | **Overall component flow through production:** sensor wafers → tiles → bare modules, FE wafers → chips, flex batches → QC sites → module sites → modules → loading. Counts and losses at each step and the time spent at each (paper figure, e.g. a Sankey diagram) | open |
| E4 | Record anomalies: stages after COMPLETE, out-of-order timestamps, revived Graveyard modules (partly: `crosscheck_*`) | open |

## Daily checks (candidates for alerts)
- Site / batch yield drop.
- New failure mode on several modules.
- Test-setup drift (B5).
- A new YARR / analysis version appearing (B3).
- Unhappy backlog growing or ageing (C6).
- Loading-site failures (E3).
