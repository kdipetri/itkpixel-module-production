# Production overview

## Scope
The ITk Pixel detector of the ATLAS upgrade uses hybrid pixel modules. In each module, one flex PCB is glued onto a
bare module (sensor + FE chips) and wire-bonded to it. Two families: **quads** (4 FE chips per bare module), for the
outer system (OS) and the thin L1 layer of the inner system, and **triplets** (3 single-chip bare modules), for L0 of
the inner system. [repo: CLAUDE.md]

Module types in the export (2026-12-14, all registered modules incl. pre-production) [data]:

| Type | Use | Registered |
|---|---|---|
| `OUTER_SYSTEM_QUAD_MODULE` | OS barrel (OB) and OS endcap (OEC) quads, 150 µm thick sensors | 8,477 |
| `L1_QUAD_MODULE` | IS L1 quads, 100 µm thin sensors (USA) | 434 |
| `TRIPLET_L0_RING0_MODULE` | IS L0 ring 0 | 175 |
| `TRIPLET_L0_RING0.5_MODULE` | IS L0 ring 0.5 | 92 |
| `TRIPLET_L0_STAVE_MODULE` | IS L0 stave | 90 |

## Clusters and sites
Module assembly and QC are organised in **clusters**: groups of institutes that share a stock of bare modules and
flexes and deliver tested modules. The cluster of a module is the cluster of its assembly institution
(`metadata/cluster_maps_MODULE.json`). [repo]

Production modules per cluster and assembly institution (`filter_components`: production serial numbers, BOM, not from
pre-production BM batches; export 2026-12-14; first / last = `MODULE.cts`) [data]:

| Cluster | Assembly site(s) | Modules | First | Last | Other sites in the cluster map |
|---|---|---|---|---|---|
| Japan | HR | 2,581 OS quads | 2024-10-01 | 2026-12-14 | KEK (occasional debugging) |
| CERN-Japan | HR (virtual cluster: Japan modules shipped to CERN before completion) | 95 | 2025-01-06 | 2025-12-10 | CERN |
| France | IJCLAB 853, LPNHE 430 | 1,283 OS quads | 2025-02-25 | 2026-12-11 | IRFU |
| Germany BMBF | BONN 923, SIEGEN 237 | 1,160 OS quads | 2025-04-10 | 2026-12-11 | GOETTINGEN; SIEGEN is also a flex QC site |
| UK | LIV 378, GL 280, OX 245 | 903 OS quads | 2025-04-09 | 2026-12-07 | EDI (flex QC with GL) |
| USA | ANL | 512 OS + 359 L1 quads | 2025-08-05 | 2026-12-11 | UCSC, LBNL (testing), OKLAHOMA (flex QC) |
| Italy | INFN_GENOA, INFN_MILANO | 497 OS quads, 75 R0.5 + 25 R0 triplets | 2025-05-30 | 2026-12-11 | INFN_BOLOGNA, INFN_TRENTO, INFN_UDINE (testing) |
| CERN | CERN | 483 OS quads | 2025-05-08 | 2026-12-08 | |
| Germany MPI | MPP | 188 OS quads | 2025-08-04 | 2026-12-11 | |
| Norway | UIO | 134 R0 triplets | 2025-10-14 | 2026-12-10 | UNIBERGEN (tests) |
| Spain | IFAE | 68 stave triplets | 2026-03-02 | 2026-12-13 | |

### Site roles
[user, 2026-12-15], with the supporting arrivals from `MODULE.locations` (production modules, export 2026-12-14;
only ~4,600 modules have location records, so counts are lower limits) [data]:
- **France:** assembly ~2/3 at IJCLAB and ~1/3 at LPNHE (data: 853 / 430). Testing is split ~1/3 each between
  IJCLAB, IRFU and LPNHE. IJCLAB-assembled modules go to IRFU, which does wire-bonding, Initial Warm and parylene
  masking, then ships them to APS for coating. After coating they return to IRFU or IJCLAB for the rest of the QC.
  LPNHE modules go LPNHE → APS → LPNHE. Loading at CPPM or LPSC. [user, 2026-12-15]
  - Common paths [data]: IJCLAB → IRFU → APS → IRFU (→ CPPM); IJCLAB → IRFU → APS → IJCLAB (→ LPSC);
    LPNHE → APS → LPNHE (→ LPSC). IRFU received 839 modules, most arriving at ASSEMBLY (816).
  - ~100 IJCLAB modules go IRFU → IJCLAB → APS. Possibly to combine modules into one parylene batch (not confirmed).
- **Germany BMBF:** Bonn and Siegen assemble. Bonn used to send all its modules to Göttingen for final QC and is now
  starting to do final QC itself. Coating so far almost all at APS; MPP is starting to coat some BMBF modules.
  [user, 2026-12-15] Data: 530 of the 629 coated BMBF modules arrived at APS (first arrivals 2025-08, then batches
  every ~2 months); 38 BMBF modules have gone to MPP (18 coated, 20 waiting); 99 coated without an APS / MPP arrival. Göttingen received 448 modules, arriving at PARYLENE_MASKING (291) or
  THERMAL_CYCLES (116).
- **USA:** ANL assembles all USA modules (OS and L1). UCSC and LBNL are test sites (175 / 125 modules); LBNL also
  debugs unusual modules. Parylene coating is done in house. Oklahoma is a flex QC site, not a module site (its
  13 module arrivals are exceptions).
- **Italy:** Genoa and Milano assemble. Milano does the parylene coating for the whole Italian cluster. Bologna,
  Trento and Udine are test sites (Bologna testing only), and Bologna does most of the unmasking. IS quads are loaded
  at SLAC (via CERN_TRANSIT). Bologna (and Udine, Lecce) also retest Japan modules that will be loaded on the endcaps
  in Italy. [user, 2026-12-15]
  - Typical Genoa-built path [data]: Genoa (assembly, wire-bonding, Initial Warm) → Milano (parylene masking and
    coating) → Bologna (unmasking, TC, Final Warm, Final Cold) → Udine / Lecce / back to Genoa, or Milano →
    CERN_TRANSIT → SLAC. 182 Genoa modules passed through Milano.
  - Parylene records [data]: Milano uploaded 345 of the 356 coating records of Italian modules (Bologna 9, Genoa 2),
    and none came from another institute. Unmasking records: Bologna 168, Milano 83 (Genoa-built: 101 / 10).
  - Test sites: Bologna 394, Trento 54, Udine 122 modules; Trento and Udine receive modules at THERMAL_CYCLES.
    Japan modules arrive at Bologna / Udine at COMPLETE (64 / 28).
- **Norway:** UiO assembles R0 triplets; Bergen tests them (123 modules).
- **Japan:** HR assembles and tests; parylene coating is done by a vendor (name unknown). KEK sometimes debugs
  Japan modules (14 modules). [user, 2026-12-15]
- **CERN:** assembles and tests; parylene coating at APS. [user, 2026-12-15] CERN modules have no location records,
  so the APS trips are not in the data.
- **Germany MPI:** MPP coats in house, and is starting to coat some BMBF modules. [user, 2026-12-15]
- **UK:** LIV, GL and OX nominally assemble 1/3 of the modules each (data: 378 / 280 / 245). LIV does the parylene
  coating for the whole UK, so OX and GL modules travel to LIV and back (data: 117 OX modules go LIV → OX). RAL and
  OX are loading sites, probably about half of the UK modules each (user's estimate). EDI is flex QC only (no module
  visits). [user, 2026-12-15]
  - Data: LIV → RAL 210, GL → RAL 109 modules; no LIV or GL module has an arrival at OX after Final Cold, so OX
    loading would so far be its own modules (no move recorded) or not yet started.
- **APS** is a parylene coating vendor used by France (988 modules), BMBF (530) and CERN, not by the USA. Almost all
  arrive at PARYLENE_MASKING (1,395).

Triplet monitoring groups triplets by flavour (R0 / R0.5 / Stave), not by cluster. [repo: project_triplet_support.md]

Service sites, which handle modules but don't decide their QC outcome (`metadata/service_sites.json`) [repo]:
parylene APS (a coating vendor used by France, BMBF and CERN), a Japan vendor (unnamed); KEK (Japan); loading BUW, CPPM, LPSC, UNIGE, RAL, SLAC (and CERN / INFN sites for Japan
modules); transit CERN_TRANSIT; flex QC OKLAHOMA, INFN_LECCE, SIEGEN, PUC (Chile), UK (EDI + GL).

## Targets
Per-cluster install / deliver (= install + spares) / build (= deliver / expected yield) targets come from the production
sheet (`metadata/module_targets.json`, read 2026-11-09, checked 2026-11-29). [doc: production sheet] Target dates used
by `studies/production/needed_rates`: build by 2027-07-31, test by 2027-09-30. [repo]

## Timeline
- 2024-10: first production module (Japan, HR). [data]
- 2025: the other clusters start, from France (2025-02) to Norway (2025-10). [data]
- 2026-03: Spain starts stave triplets. [data]
- 2026-04: Japan stops recording the `MODULE/ASSEMBLY` and `PARYLENE_UNMASKING` sign-offs. [repo: project_plot_timestamps.md]
- 2026-09: GL signs off only `PARYLENE_COATING`. [repo: project_gl_parylene_signoffs.md]
- 2026-10: CERN cell-isolation bulk move to Graveyard of Japan modules (later fixed). [repo: project_japan_cern_graveyard.md]

## Gaps
- France: does IRFU also wire-bond the IJCLAB modules? IRFU received ~all IJCLAB modules at ASSEMBLY (816), more than
  its ~1/3 testing share.
- Bonn → Göttingen final QC: when Bonn started its own final QC (derive from where Bonn modules get their FC).
- IS quads (IS loading at SLAC confirmed): the modules that went to SLAC are mostly `OUTER_SYSTEM_QUAD_MODULE` type (Italy 65, MPP 38, USA 107)
  and only 10 `L1_QUAD_MODULE`. Which IS layers use the 150 µm OS-type quads?
- UK: when OX loading starts, and the RAL / OX split.
- Official milestones: production start dates, the production readiness reviews, end dates.
- How the clusters and their targets were set (in-kind contributions, MoUs).
