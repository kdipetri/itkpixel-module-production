# Project knowledge index

Lasting knowledge about this project (data quirks, decisions, past analyses, user feedback), one fact per file,
moved here from Claude Code's per-machine memory on 2026-12-04 so it is version-controlled and shared between
machines. `CLAUDE.md` imports this index; open the linked file when a topic is relevant. Each file has YAML
frontmatter (`name`, `description`, `metadata.type` = user | feedback | project | reference). Facts reflect
the date they were written: check that named files, functions and columns still exist before relying on them.

- [Parquet file schemas](project_parquet_schemas.md) — Column structure, dtypes, and key value domains for df_pixel_baremodules_inventory and df_pixel_flex parquets
- [Flex inventory status](project_flex_inventory_debug.md) — France=114/UK=350 verified; Germany/Italy/USA/CERN unverified against reference
- [Plot timestamp decisions](project_plot_timestamps.md) — MODULE.cts for assembly; FINAL_WARM fallback for PARYLENE_UNMASKING (Japan gap from Apr 2026)
- [Triplet support](project_triplet_support.md) — Full triplet pipeline (plots, inventory, index.html Triplets page); 3 clusters R0/R0.5/Stave; BM÷3 in cumulative plot; assembled flex/BM counts as received; yield/time/backlog tabs via plot_triplet_monitoring (v1.0.0 tiers only; parylene sign-offs are pass-through, stripped); no flex tab (flex data not uploaded)
- [Electrical test timestamps](project_etest_timestamps.md) — E_SUMMARY/IV MEASUREMENT_DATE fields; YARR scans UTC vs config tests local time at Japan/USA/Germany/UK
- [Sign-offs vs records](project_signoff_vs_records.md) — stage sign-offs often bulk-entered (parylene lags weeks); time steps from test/process records; capacities grew 2025-26
- [Sim capacity feedback](feedback_sim_capacity.md) — credit peak (best 30 d) for supply-starved sites; final-QC capped at 1.2x peak30 (bulk sign-offs); load 110%; site facts override; plot conventions
- [Japan-CERN plan](project_japan_cern_graveyard.md) — Oct 2026 bulk GRAVEYARD (cell isolation, fixed); 600 new per CERN/Jp tab (40 Dec, 70/mo); CERN own production first (60/mo, done by Feb 2027)
- [US assembly pace](project_us_assembly_pace.md) — USA ~100/month thick from Jan 2027; thin batch 23 done before holidays; Oklahoma flex QC up to 100/month on demand
- [Flex supply](project_os_flex_supply.md) — OS 11,900 ordered / 9,441 to assemble; IS 500 / 370, N12b/N13/N13b bare not in DB; sheet 'Good' = assembled; flex plot style
- [Flex QC outcomes](project_flex_qc_outcomes.md) — Unhappy then cleared = Ready; flags are strings/sparse; yield 76%; the 3 visual tests are one check filed in different slots per site (merged in plots); Oklahoma slow, HV/LV-driven
- [GL parylene sign-offs](project_gl_parylene_signoffs.md) — since Sep 2026 GL signs off only PARYLENE_COATING (no masking/unmasking); reports show GL parylene = 0
- [Final Warm tests](project_final_warm_tests.md) — FW test order (IV → config tests → MHT → tuning → PFA), per-test durations; HR/OX/LIV already run a reduced FW (tuning + PFA); OVP/USP never run; FC20 > 10 cold-leak trigger replaces FW IV except HR
- [IW tune holds](project_iw_tune_holds.md) — IW tune at FW within ~±35 e at same and different sites; exceptions: IW tunes from YARR v1.5.2 (−117 e) and Bonn→Göttingen before Oct 2026 (−90 e)
- [Micron150 low noise](project_micron150_low_noise.md) — Advafab Micron150 BM batches #10/17/21/22 read ~42 e noise (others ~95–105 e) at all stages; fewer failed fits, higher yield; cause not established
- [IV anomaly study](project_iv_anomaly.md) — cold IV shape is noise (use magnitudes, site-relative); compliance stops = cleavage; score AUC 0.90 vs flags; knee class (~2% FW, mostly loadable) and IW-only class; classifier pending labels
- [Pyramid cracks](project_pyramid_cracks.md) — FE-chip crack comments (22, mostly LIV assembly; 0-1 CC per chip); parquet has CC counts only, no CC indices / cluster sizes / test-run IDs; consecutive CCs need configs from the PDB; HPK-CERN chip-1 single-CC excess (#1-14, gone from #15; known FE-corner damage); early IZM batches; IRFU single-CC config artefact; IJCLAB HPK-CERN multi-CC cluster in Jun 2026

## Yield / grading (merged from grading_scripts, 2026-11-29)
- [Data model](data-model.md) — Key data concepts: parquet input, grade columns, stages, clusters, vendors
- [classify_module_all fix](classify-module-all-fix.md) — Bug fix: Non-electrical now counted independently in inclusive plot
- [Parquet schema: module_system dropped](parquet-schema-module-system.md) — Sep 2026 parquet dropped module_system; add_module_category now derives it from cluster_code
- [Disabled Columns prefix fix](disabled-columns-prefix-fix.md) — Wrong .GRADING. segment in FAILURE_PRIORITY caused DC modules to be mislabelled Non-electrical
- [_intersect_yellow_blob fix](intersect-yellow-blob-fix.md) — Rewrote to handle UG missing-data (→ Missing data only) and FC below-threshold (→ excluded via classify_module returning None)
- [France Unhappy surge 2026](france-unhappy-surge-2026.md) — HPK #7/#8 and Advafab #12/#13 driving Jul–Sep 2026 surge; 37/51 pulled early (no FC); IV Measure dominant category
- [France Graveyard 2026](france-graveyard-2026.md) — Recent cohort (Jun–Sep 2026): SENSOR_CLEAVAGE 3× up, BAD_DURING_WB 5× up vs. older; wirebonding or parylene masking/coating/unmasking hypotheses
- [UK yield Sep 2026](uk-yield-sep2026.md) — 55.4% yellow, 32% UG rate; Aug–Sep dip from weak batches Advafab #4/#7 (built at OX), not a site effect; CSV of 36 recent unhappy modules saved
- [Triplet flavor analysis](triplet-flavor-analysis.md) — Norway/Italy/Spain encoding, disconnected pixels by sensor type (not cluster), SLDO_CORE_COL_DISABLED unreliable (use PFA instead)
- [Grading column schema v2](grading-column-schema-v2.md) — New non-electrical bitmap split: GRADING.GRADE.electrical.*/non_electrical.*, loadable categories, grading.py was stale then
- [mandatory:false data availability fix](mandatory-false-data-availability-fix.md) — secondary mandatory:false doesn't fix data_available; must change BASE criteria; France 72.2%→92.4%
- [USA yield batch×site analysis](usa-yield-batch-site-analysis.md) — USA 34% vs Italy 73%; LBNL same-day failures; thin-quad fix; adjusted yield scenarios
- [HPK-CERN failure analysis](hpk-cern-failure-analysis.md) — UCSC electrical failures on #3/#4/#6 (cause not established); UK IV leakage is batch-wide not site-specific
- [Ad-hoc yield script pattern](adhoc-yield-script-pattern.md) — Always import FC_STAGES/UG_STAGES from itkprod.grading; site attribution pattern; sanity check USA==241
- [Yield tiers (3-category)](yield-tiers-three-category.md) — green / loadable / loadable no non-el req. (since Nov 2026): columns, labels, colors, plot rules
- [Failure columns regeneration](failure-columns-regeneration.md) — check group GRADING.FAILURE.* columns after regen; failure analysis now based on loadable + upstream group blobs
- [Denominator: stuck/loaded rules](denominator-stuck-loaded.md) — loaded modules completed, NOTCONSIDEREDINYIELDS dropped, stuck (age>165d & idle>90d) counted as failed
- [Stage timestamps are sign-offs](stage-timestamps-are-signoffs.md) — time on stage X = previous sign-off -> X's sign-off (Final Cold = FW -> FC)
- [Grading branch (upstream v1)](grading-branch-upstream-v1.md) — module-grading on karri/loadable-5pct-badpix-cc: 5%/chip green w/o CC, ≤2 CC/chip; secondary-criteria gotchas; regrade + v1.0.0 baseline procedure
- [Japan/CERN tier analysis Oct 2026](japan-cern-tier-analysis-oct2026.md) — CERN no-green cause, Japan 18-Jun bulk move, AR trim failures, PCB visual grades
- [IV no-test codes](iv-no-test-codes.md) — export IV codes 0/2 = no test, graded as IV failure; only 48 of 816 'IV' modules really failed IV
- [Cluster report decisions](feedback_cluster_report.md) — time to completion = first Final Cold (later FCs = recoveries); electrical yield = BM batch, removals = site; report flow
- [Yield site attribution](yield-site-attribution.md) — site = first Final Cold site, never loading/parylene/transit (metadata/service_sites.json); RAL/APS/SLAC/INFN-for-Japan were retests
- [AF login node limits](af-login-node-limits.md) — 16 GB / 4 CPU per user on AF login nodes: grade sequentially (~30 min each); LCG_109 + venv; keytab for /eos
- [EOS export timing](project_eos_export_timing.md) — weekday partial exports done ~23:00, weekly full one (Sunday) ~06:00-08:00; cron skips incomplete exports
- [EOS under cron](eos-cron-krb5ccname.md) — cron: bash builtins on /eos fail unless KRB5CCNAME is in the starting environment; daily_update.sh re-execs itself (fixed 2026-12-15)
- [Unhappy recovery](unhappy-recovery.md) — 10% ever Unhappy; after-FC episodes recover like clean modules, pre-FC not; open Unhappy only ~+1-2 yield points; 2026-06-18 Japan bulk move
- [Claude on HTCondor](claude-on-htcondor.md) — tested OK on AF workers (home/data/cvmfs, login, internet, claude -p, python); Claude can't run condor_* itself, submit from cron
- [Agent pipeline](project_agent_pipeline.md) — nightly triage → 1 investigation (fresh validator, ≤3 rounds) → exploration every night; staging on /data, user promotes findings; unlinked agents.html status page, no email; trial found the BMBF all-zero metrology (known to the user)
- [BMBF zero metrology, HPK 54 hold](project_bmbf_zero_metrology.md) — BMBF all-zero BM reception metrology (574, grading to treat as missing; yield flat without them); Japan HPK 54 on hold at HR; Advafab 13 by site (CERN FECHIPS_Y<SENSOR_Y open)
- [Parylene record institution](parylene-record-institution.md) — PARYLENE_* records name the uploader, not the coater (France = APS, UK = LIV); use locations + docs/production site roles
- [Production docs](project_production_docs.md) — docs/production/ reference (started 2026-12-15): Q1–Q5 answered (site roles, flows, parylene, loading, BM allocation); next Q6 milestones, Q7 extra stages, Q8 Drive docs; slide-6 PDF pending
