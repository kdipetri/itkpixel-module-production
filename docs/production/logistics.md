# Logistics

## Known routes and service sites
- Service sites and their roles: `metadata/service_sites.json` (parylene vendor APS, debugging KEK, loading BUW / CPPM / LPSC / UNIGE /
  RAL / SLAC, transit CERN_TRANSIT). [repo]
- HPK / IZM bare modules pass through CERN_TRANSIT on their way to the clusters. [repo: `optimize_bm_distribution.py`]
- CERN-Japan: Japan modules shipped to CERN before completion; the CERN/Jp plan (600 modules). [repo: [project_japan_cern_graveyard.md](../knowledge/project_japan_cern_graveyard.md)]
- BM and flex allocation between clusters is planned in the production sheet (*BM (quads) by batches*, *Cluster
  Capacity*, *OS Flex by batches*). [doc]
- Assembly pace and plans: [project_us_assembly_pace.md](../knowledge/project_us_assembly_pace.md), [feedback_sim_capacity.md](../knowledge/feedback_sim_capacity.md).

- Parylene coating [user, 2026-12-15; data, export 2026-12-14]:

  | Cluster | Coated by |
  |---|---|
  | France, CERN | vendor APS (France 988 module arrivals; CERN has no location records) |
  | Germany BMBF | APS so far (530 arrivals); MPP starting to coat some (38 sent) |
  | Germany MPI | in house |
  | UK | LIV, for all UK sites |
  | Italy | Milano, for the whole cluster; Bologna does most unmasking |
  | USA | in house |
  | Japan | a vendor (name unknown) |
  | Triplets | not coated |

## Loading
Nominal plan: slide 6 of "OB module proposals" (Oct 2023,
https://indico.cern.ch/event/1329663/contributions/5597124/attachments/2728630/4743129/OB_ModuleProposals_Oct2023_DAF_VR5.pdf).
The plan may have differed for pre-production, and OB production cell loading has not really started yet (Dec 2026).
[user, 2026-12-15; doc]

| Detector part | Loading sites | Modules from |
|---|---|---|
| OB (cell loading) | LPSC, CPPM, BUW, CERN, UNIGE | France → LPSC / CPPM; BMBF → BUW; Japan OB → CERN. Japan will also build some modules directly onto cells from the start |
| OEC (half-rings) | RAL, OX, INFN (Genoa, Lecce) | UK → RAL / OX; Japan OEC (and Italy) → Italy |
| IS | SLAC | Italy (IS quads, R0.5 triplets), MPI, USA, Norway, Spain |

First moves after Final Cold / COMPLETE to a site outside the assembly cluster, ignoring CERN_TRANSIT (export
2026-12-14) [data]:
- France → LPSC 225 (from 2025-10), CPPM 194 (from 2025-12); 79 modules with OB_LOADED_MODULE_CELL stages.
- BMBF → BUW 132 (from 2025-12); 119 with OB_LOADED stages. Japan → CERN 329 (from 2026-01; 61 OB_LOADED);
  Japan → INFN_GENOA 104 and INFN_LECCE 104 (from 2026-11). UK → RAL 367 (from 2025-09).
- SLAC: USA 72 OS-type + 10 L1 quads (from 2026-05), MPI 38 (from 2025-12), Italy 33 quads + 11 triplets, Norway 17,
  Spain 22 triplets. Loading at SLAC shows as `LLS/*` stages.
- UNIGE has received no modules yet. CERN's own modules have no location records.
- Not loading: ADVACAM (5 French modules, Oct 2026) is not a loading site; the 6 French modules at LBNL went there for
  debugging. [user]

## Gaps
- Slide 6 nominal loading plan: add the per-site numbers.
- What ADVACAM did with the 5 French modules.
- Name of the Japan parylene vendor; where the USA coats (ANL?).
- Shipping practice: boxes, carriers, customs, typical batch sizes.
