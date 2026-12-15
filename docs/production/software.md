# Software and data

- Production database (ITk PDB) export: daily partial and weekly full parquet exports on EOS
  (`modules_reporting/parquets_archive/latest_preproc`). [repo: [project_eos_export_timing.md](../knowledge/project_eos_export_timing.md)]
- Electrical tests run with YARR; timestamps UTC vs local differ by test type. [repo: [project_etest_timestamps.md](../knowledge/project_etest_timestamps.md)]
- Known version effects: YARR v1.5.2 IW tunes −117 e. [repo: [project_iw_tune_holds.md](../knowledge/project_iw_tune_holds.md)]
- Grading: `module-grading` (see qc-procedure.md). Export schema notes: [project_parquet_schemas.md](../knowledge/project_parquet_schemas.md), [grading-column-schema-v2.md](../knowledge/grading-column-schema-v2.md).
- Test records name the uploading institute: e.g. parylene records are uploaded by the home site, not the coater
  (APS, LIV). [data; repo: [parylene-record-institution.md](../knowledge/parylene-record-institution.md)]

## Gaps
- Analysis software chain (module-qc-tools / analysis versions, who maintains them), and the upload path into the PDB.
- Release history and which releases were mandated when (backlog item B3).
