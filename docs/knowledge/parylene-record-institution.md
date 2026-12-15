---
name: parylene-record-institution
description: PARYLENE_* test records' institution_code is the uploading institute, not where the coating was done (France/APS, UK/LIV)
metadata:
  type: project
---

The `MODULE.MODULE/PARYLENE_{MASKING,COATING,UNMASKING}.*.institution_code` columns name the institute that uploaded
the record, not where the work was done (export 2026-12-14):
- France coats at the vendor APS, but the coating records come from IJCLAB 327 / IRFU 318 / LPNHE 327 (APS 22).
- LIV coats for the whole UK, but GL-built modules' coating records come from GL (179) and OX-built from OX (141).
- Italy is consistent with the user's statement that Milano coats everything: Milano uploaded 345 of 356 records,
  including Genoa-built modules.

**Why:** coating sites (APS, LIV for the UK) don't upload; the home site enters the record when the module returns.
**How to apply:** to find where a module was coated, use `MODULE.locations` arrivals (arrival at APS / LIV / Milano
at PARYLENE_MASKING) and the site roles in `docs/production/overview.md`, not the record institution.
Related: [[project_gl_parylene_signoffs]].
