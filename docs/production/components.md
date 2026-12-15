# Components

## Bare modules
- Quad bare modules come from two hybridisation lines [data: `BARE_MODULE.batch_number`, export 2026-12-14]:
  - **HPK-HPK** (sensor and hybridisation by HPK): "CERN order" batches (#2–#19 so far) and "in-kind" batches (#44–#58, Japan).
  - **Advafab** with HPK, FBK100 (thin) or Micron150 sensors, numbered #4–#25, dated in the batch name.
  - **IZM** batches go only to Germany BMBF and MPP (`VENDOR_CLUSTERS` in `optimize_bm_distribution.py`). [repo]
- **Allocation** [user, 2026-12-15]: bare modules were distributed to keep every site occupied and to cover the total
  number of modules each cluster has to build. HPK in-kind batches are all for Japan; HPK CERN-order batches are
  shared across all clusters; IZM (a German vendor) goes mostly to BMBF and MPI. The current split is planned with
  `studies/capacity_planning/optimize_bm_distribution.py` and the production sheet.
- Quad bare modules by vendor line and cluster (production BMs as `filter_components`, cluster from location history
  or parent module, export 2026-12-14) [data]:

  | Cluster | Advafab | HPK CERN order | HPK in-kind | IZM |
  |---|---|---|---|---|
  | Japan | 0 | 493 | 2,398 | 0 |
  | France | 811 | 469 | 0 | 126 |
  | BMBF | 173 | 302 | 0 | 711 (+90 batch 29) |
  | UK | 431 | 457 | 0 | 130 |
  | USA | 600 | 266 | 0 | 100 |
  | Italy | 230 | 240 | 0 | 85 |
  | CERN | 323 | 128 | 0 | 71 |
  | MPI | 63 | 71 | 0 | 65 |
  | not yet assigned | 171 | 373 | 41 | 31 |

  Japan gets no Advafab or IZM. IZM batches up to #22 were shared among all clusters (France, UK, USA, Italy, CERN,
  MPI); from batch #23 on they all went to BMBF.
- Bare module types: 10,132 `QUAD_BARE_MODULE`, 1,793 `SINGLE_BARE_MODULE` (triplets), plus digital quads / singles. [data]
- Pre-production batches are excluded from all counts (`metadata/excluded_bm_batches.json`, including the HPK and
  Micron150 "last pre-production" batches and the thin FBK qualification batch). [repo]
- Known batch effects: Micron150 low noise ([project_micron150_low_noise.md](../knowledge/project_micron150_low_noise.md)),
  HPK-CERN chip-1 single core columns ([project_pyramid_cracks.md](../knowledge/project_pyramid_cracks.md)),
  BMBF all-zero reception metrology ([project_bmbf_zero_metrology.md](../knowledge/project_bmbf_zero_metrology.md)).

## Flexes
- OS quad flexes: BOM 22 / design 4; IS L1: BOM 21 / design 5. Vendors / families Norbit (N batches), GO, HR, Tecnomec. [repo: CLAUDE.md, `pcb_parquet.batch_key`]
- Supply: OS 11,900 ordered / 9,441 to assemble; IS 500 / 370. [repo: [project_os_flex_supply.md](../knowledge/project_os_flex_supply.md)]
- Flex QC sites: INFN_LECCE, SIEGEN, OKLAHOMA, PUC, UK (EDI + GL); QC outcome and yield ~76%. [repo: [project_flex_qc_outcomes.md](../knowledge/project_flex_qc_outcomes.md)]
- Triplet flex data are mostly not uploaded to the PDB. [user, Dec 2026]

## Gaps
- Sensor and FE chip supply chain: sensor vendors per batch type, FE wafer probing, who hybridises what.
- Why IZM changed from shared to BMBF-only after batch #22.
- Bare module reception tests at the clusters (what is measured, where).
- Flex QC procedure per site, and the reasons for the vendor / batch changes.
