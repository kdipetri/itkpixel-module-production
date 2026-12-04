---
name: project-etest-timestamps
description: Electrical-test timestamps in df_pixel_modules (E_SUMMARY/IV MEASUREMENT_DATE) mix UTC and local time for some clusters
metadata:
  node_type: memory
  type: project
  originSessionId: 57a7f00d-bb67-429e-91dc-739ed1b6e31e
  modified: 2026-11-02T10:31:34.215Z
---

`MODULE.MODULE/<STAGE>.E_SUMMARY.<TEST>_MEASUREMENT_DATE_<1-4>` (per FE), `MODULE_<TEST>_FE_LINK_<n>_cts` (DB upload), `E_SUMMARY.stateTs`, and `IV_MEASURE.MEASUREMENT_DATE` exist for INITIAL_WARM / FINAL_WARM / FINAL_COLD (column stage names include the `MODULE/` prefix, e.g. `MODULE.MODULE/FINAL_COLD.E_SUMMARY.date`).

Timezone quirk (found 2026-11-02): the YARR scans (MIN_HEALTH_TEST, TUNING, PIXEL_FAILURE_ANALYSIS) look like true UTC, but IV + chip-config tests (ADC_CALIBRATION, ANALOG_READBACK, SLDO, VCAL, LP_MODE, DATA_TRANSMISSION, ...) are local time labelled +00:00 at Japan (+9h), USA (-5..-7h), Germany (+1..2h), UK (+0..1h). CERN/France/Italy look consistent. A naive max-min span across all tests is wrong (Japan ~9h).

**Why:** a mixed-clock span hugely overstates the test time.
**How to apply:** measure span within each clock group separately (IV+config tests vs. YARR scans) and add them. Doing that gives ~2 h median per warm/cold stage. Scratch scripts were etest_span2.py / etest_tz.py.
