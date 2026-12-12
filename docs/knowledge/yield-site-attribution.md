---
name: yield-site-attribution
description: Per-site yield credits the site of a module's first Final Cold, never a loading/parylene/transit site; why RAL/APS/SLAC/INFN showed up before
metadata:
  type: project
---

Per-site yield (`site_yield_*`, `site_ug_count_*`; `analyze_quad_yield._resolve_site`), changed 2026-12-07:

- The export keeps only the **latest** FINAL_COLD E_SUMMARY. Loading sites retest completed modules,
  so the old rule (E_SUMMARY institution) credited them. That's why the UK plot showed RAL with 20
  modules: 17 were done at LIV and 3 at GL, then retested at RAL in Oct 2026. Japan showed INFN
  Bologna/Udine/Lecce with 34 modules. The user confirmed that Japan modules went to Italy for
  loading and were retested there after software improvements; their Final Cold was completed in
  Japan first. An Italy module showed under SLAC.
- New rule: if the module arrived at the E_SUMMARY site only after its first FINAL_COLD sign-off,
  credit where it was at that first sign-off.
- Never credit a site in `metadata/service_sites.json` (`all` + per-cluster keys, e.g. the INFN sites
  and CERN are service sites for Japan but QC sites for Italy / CERN-Japan); walk back to the last
  other site before it, else the assembly site.
- 1-day grace on location look-ups: sites register arrivals after bulk sign-offs. France's APS entry
  was a module that LPNHE graveyarded 7 min before registering its return from APS.
- On the Dec 4 data: 79 of 5,034 FC/UG quads changed site.
- 20UPGM24830315 (GL) is an oddity: set COMPLETE at GL with no Final Cold, and its only Final Cold
  was done at RAL. It is credited to GL through the service-site rule.
