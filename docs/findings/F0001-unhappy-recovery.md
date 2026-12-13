---
id: F0001
title: What happens to quads after Unhappy
status: confirmed
opened: 2026-12-13
updated: 2026-12-13
source: backlog:C6
backlog: C6
paper: yield
alert: watch
rounds: 3
study: studies/retests/retest_recovery.py
data: 2026-12-13
---

Full note: `studies/retests/NOTE.md`.

## Claims (status after round 3)
1. 10% of production quads (768 / 8018) were ever Unhappy, half first at / after Final Cold and half before.
   **Confirmed.**
2. Quads sent to Unhappy at / after Final Cold recover like clean ones (75 vs 77% loadable). The loss is in
   quads pulled out before Final Cold (51%). **Confirmed with caveat:** never-Unhappy isn't a clean control across
   clusters.
3. Same-stage retests and earlier-stage rework end loadable equally often; moving on to a later stage does worse.
   **Confirmed.**
4. Today's 298 open Unhappy episodes add about +0.8 to +2 points to the 60.2% loadable yield.
   **Confirmed with caveat:** range set by the return model and the loadable share.
5. Cluster practice differs: 3–16% of quads ever Unhappy, speed of return and Graveyard share.
   **Confirmed with caveat:** small n at CERN, BMBF and MPI.
6. "Retested → loadable" is not causal. **Confirmed.**
7. Software attribution of recoveries: suggestive YARR signal only. **Open** (C6b).

## Artefacts checked
Bulk move 2026-06-18, toggles, Graveyard reversibility, censoring (competing-risk return model), two populations,
cluster mix and controls, circular retest selection, version rollouts by site and time.

## Validation history
- **R1:** refuted "yield somewhat pessimistic" (bulk move at the age cut); raised 6 issues.
- **R2:** refuted "retests drive recovery" (circular) and "cluster differences are censoring".
- **R3:** nothing refuted; reworded claims 2 and 4.

## Watch
- Re-check claim 4 monthly as the open episodes resolve, especially the 76 bulk-move ones.
- Do recovered modules hold up at loading? Only 9 have reached loading so far.

## Working files
`/data/karri/itkpixel-agents/2026-12-13-retest-recovery/`
