---
name: hpk-cern-failure-analysis
description: "HPK-CERN batches #3/#4/#6 failure mode breakdown by site — USA (UCSC) electrical failures vs Italy, cause not established"
metadata:
  node_type: memory
  type: project
  originSessionId: e5d4d17e-9fc5-43c2-b796-cfc393be9cbd
  modified: 2026-09-30T12:47:17.834Z
---

## Summary (Sep 2026)
HPK-CERN #3: 62/107 (58%), #4: 41/80 (51%), #6: 39/58 (67%) globally.
USA is 33-42% vs Italy 82-95% on these batches.

## Site-level pattern (consistent across all 3 batches)

**UCSC**: All failures are `electrical` type with `INFO_CORE` flags and moderate DC counts (0–49k at FC). No IV_warm/cold. Present across all three batches; the cause (tuning or batch) is not yet established.

**LBNL**: Small samples (2 modules in #3). `forbidden` + `BAD_FECHIP` with elevated DCs, the same pattern as the LBNL same-day failures in [[usa-yield-batch-site-analysis]]; not confirmed with the site.

**ANL**: Small samples, mixed results. 67-78% where tested. No systematic failure mode.

**Italy**: Near-perfect (93-95%). Single failures are isolated electrical or IV.

**UK**: IV_warm/cold dominates failures across all 3 batches (4/11, 12/16, 5/11). NE/data failures also appear. This is a batch-wide sensor leakage issue affecting all sites that receive these modules — NOT UK-specific.

**DE-BMBF** (batch #4 only): 21% — mix of IV (6) and electrical (5), plus 3× SENSOR_CLEAVAGE. Physical damage on top of IV issues.

## Interpretation
- The UCSC vs Italy difference is not a grading-criterion or data-availability artifact (checked with the electrical-only grade). Whether it comes from testing/tuning or from the BMs each site received is not established: per [[feedback_cluster_report]], electrical yield is mostly a BM-batch effect, so compare with the batch expectation before attributing it to a site
- UK IV failures are sensor quality (batch-wide), not assembly
- Italy's near-perfect rate shows these batches can yield well

**Why:** root cause unknown (bump-bonding yield of the BMs received, tuning parameters, or grading thresholds).
**How to apply:** When evaluating HPK-CERN USA yield, separate the UCSC electrical failures from the LBNL same-day failures: they are different failure modes.
