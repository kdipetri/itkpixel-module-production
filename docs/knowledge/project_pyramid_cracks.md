---
name: project_pyramid_cracks
description: What the parquet can and cannot say about FE-chip "pyramid cracks" (indent + 2-3 crack lines) and consecutive disabled core columns (Dec 2026)
metadata:
  type: project
---

Pyramid cracks = mechanical damage on the FE chip (indent with 2-3 lines), thought to correlate with several
consecutive disabled core columns (CC). Searched the export of ~7 Dec 2026 (2026-12-14).

Text: no comment says "pyramid". Free-text PDB component comments are not exported; the only text is
`MODULE.<STAGE>.VISUAL_INSPECTION.OBSERVATION` (mostly boilerplate, ~1/3 of modules at assembly) and a few QCHelper
JSON blobs (front/back_defects, comments). 22 module observations mention cracks / dents / tool marks on the FE
chip backside, almost all from LIV at assembly ("crack line on the back of the GA3 FE chip", inner corners) plus
OX (parylene), Milano ("deep dent on back of FE 2", 20UPGM25830197), Siegen ("tooling marks from the vacuum grabber").
Those modules have 0-1 disabled CC per chip, not runs of CCs. List: output/pyramid_cracks/fe_damage_comments.csv.

Electrical: the parquet only has CC *counts* per chip (`MODULE_DISABLED_COLUMNS_NUMBER_FE_n`,
`MIN_HEALTH_COLUMN_DISABLED_n`, `PIXEL_FAILURE_COLUMN_DISABLED_n`, in pixels = 3072 per CC; 153600 = whole chip),
`SLDO_CORE_COL_DISABLED_n`, `MIN_HEALTH_isCoreColumn` and `MODULE.coreColumn_*` classifications, never the CC
indices, so "consecutive" cannot be tested. `MODULE_HIGHEST_NUMBER_BAD_PIXELS_CLUSTER_FE_n` is empty for all
quads; BM-reception per-chip MHT CC counts are filled for only 4 chips. Test-run IDs are not exported either
(only `*_FE_LINK_n_cts`). CC indices live in the chip configs (YARR EnCoreCol registers) in localDB / PDB
attachments: fetching them needs the PDB (itkdb).
First pass, all 20UPGM2 quads (before the production filter below): 325 chips (281 quads) with >= 3 disabled CCs; 197 already at IW, 91 of 268 grew after IW; rate by
site 0.2% (OX) - 2.1% (MPP) of chips. List: output/pyramid_cracks/chips_ge3_disabled_cc.csv.

Where >= 3-CC chips come from (studies/pyramid_cracks/cc_per_chip.py; production quads as filter_components:
SN 20UPGM2[345], not IS_PREPRODUCTION_MODULE, flex design Production_OS/IS (the expanded export stores the label,
df_pixel_modules the code 4/5), no pre-production BM batch; 25,645 chips, 1.08% have >= 3):
- IZM-bonded batches #1-18: 2.6% of chips vs IZM #19+ 0.6%; #12, #15, #17, #18 each p < 0.005, high at several
  sites (batch effect). Advafab 0.6%, HPK 1.2%, Micron150 sensors 0.5%. Early HPK in-kind (#22-33, small batches)
  and HPK CERN #1-6 above average.
- Most early IZM modules (#1-#10, Sep 2024 - Feb 2025) are pre-production (flag + pre-production flex) and drop
  out; IZM #10 looked worst (6.8%) only with them included. The 98 quads with no BM batch are 20UPGM221/222/226
  (not production).
- Normalised month x cluster rates (cc_by_batch_month.py): cluster totals 0.7% (France, UK) - 1.8% (Germany_MPI);
  high cells Japan Nov 2024 - Apr 2025, Germany_BMBF May-Jun and Sep 2025, Germany_MPI Aug 2025 - Feb 2026.
- Chip position (E_SUMMARY index) flat. Most are already there at IW.
- Crack-comment modules: no chip with >= 2 CCs; >= 1 CC on 7/15 modules vs 110/342 other LIV (Fisher p = 0.19).
- Since 2026-12-14 the study counts disabled CCs at the warm test only (Final Warm, else Initial Warm; user
  request; CC_STAGES in cc_per_chip.py): 0.96% of chips have >= 3 (1.08% with FC included). Same picture: IZM
  #17 / #15 / #12 top (3.6-4.6%, p < 0.001), IZM 1.5% vs HPK 1.0% vs Advafab 0.5%; crack-comment chips still 0 with >= 2.

France / HPK-CERN (2026-12-14; France reported cracks on HPK-CERN modules):
- No France comment or visual grade records a crack on an HPK-CERN module (France comments: IZM "traces sur le
  chip" x4, all IZM #17 assembled at IJCLAB 2025-11-25; LPNHE grades FE chip condition 3 on 6/32 IZM modules, 0 on
  HPK-CERN). IRFU uploads no observations.
- HPK-CERN chips in France: >= 1 disabled CC 12.0% vs 9.4% elsewhere (p = 0.005); CERN cluster 14%.
- Known effect, NOT the pyramid cracks (user, 2026-12-14: HPK FE-corner damage in some batches gives 1 CC on chip 1):
  on HPK-CERN quads the single disabled CC sits on
  chip 1 (E_SUMMARY FE 1) at every cluster: chip 1 has >= 1 CC in 15-24% (batches #1-8), 24-52% (#9-14, worst #13),
  ~4% from #15 (assembled Oct 2026+); chips 2-4 2-10%. 427/446 already at IW, so it comes with the bare module.
  Other series flat by position (HPK in-kind weakly chip 1). A fixed-position crack from bare-module handling
  would fit; needs France's cracked SNs / which chip, and the CC indices, to confirm.
- IZM #15-18: all four chips elevated (not position-specific).
- Pyramid cracks = indent / crack on the FE backside, typically mid-chip (user). Excluding the chip-1 corner effect,
  France HPK-CERN is not elevated: chips with >= 2 CCs at any stage 2.15% vs 1.9% elsewhere (p = 0.3); CCs added
  after IW: LPNHE 0.9%, IJCLAB 0.5% vs 0.94% overall (IJCLAB mostly has no IW). Highest CC-added-after-IW sites:
  Bonn 2.4%, Siegen 2.2%, CERN 1.9%. Candidates: output/pyramid_cracks/france_hpk_cern_candidates.csv (e.g. LPNHE
  24821085 FE3 0 -> 5 CCs, 24820490 FE2 0 -> 5, 24810116 FE4 0 -> 2; three HPK-CERN #5 modules with 10-15 CCs on FE4).
- Bad-pixel growth IW -> FW is not usable as a crack signature: LPNHE HPK-CERN #5 / #7 modules go ~20 -> ~2000 bad
  pixels on all four chips at once (test / analysis change at their FW), and per-site test differences dominate.
- IJCLAB vs IRFU (Saclay): IRFU is only a test site; ~half of IJCLAB-assembled modules are tested there (50/50
  every quarter; test site = FW, else IW, else FC E_SUMMARY institution). Raw non-corner CC rate looks higher at IRFU
  (HPK-CERN 11.8% vs 3.0%), but that is a config artefact: 1 CC disabled on >= 3 chips of a module at once, then
  re-enabled at a later stage (3% of IRFU modules, 0.3% IJCLAB). Persistent >= 2 CC (same count at two stages) is
  equal: 14/1199 IRFU vs 14/1207 IJCLAB chips.
- Time cluster: IJCLAB-assembled HPK-CERN chips with persistent >= 2 or any >= 4 CCs: 12/380 in May-Jun 2026
  (Jun 11/272 = 4.0%) vs 0/308 in all other months (Fisher p = 0.0008), at both test sites; other series at IJCLAB
  in May-Jun 0/56. Mostly HPK-CERN #3 / #5 (+ #2, #7). Per batch France is not significantly above other clusters
  (#3 6/160 vs 5/316, p = 0.19; #5 8/252 vs 12/467), so batch vs June-assembly episode is not separable. LPNHE
  also has Apr and Jun hits (24810056 / 24810030, both #5 FE4 10-15 CCs, assembled 3 Jun 2026).
- Next step: France's list of modules with seen cracks (SN + chip) to calibrate the electrical signature.
