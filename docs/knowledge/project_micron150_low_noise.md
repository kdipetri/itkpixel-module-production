---
name: micron150-low-noise
description: Advafab Micron150 BM batches (#10, #17, #21, #22) read ~42 e noise vs ~95–105 e for all other batches, at every stage and config; not a failure signature, yield is higher
metadata:
  type: project
---

Every quad module with noise data from the Advafab "Micron150" bare-module batches (#10 Mar 26, #17 Jul 26,
#21 Sep 26, #22 Oct 26) reads ~42–45 e pixel noise. Other Advafab, HPK and IZM batches read ~92–105 e. This holds for
minimum health (default trims) and tuned noise, at IW, FW and FC, on all four chips (Dec 2026 export).

Other differences, Micron150 vs other Advafab, at FC:
- Default-trim threshold: ~2040 e vs ~2380 e.
- Far fewer failed fits (27 vs 215 per chip), high-ENC pixels and tuning-bad pixels (5 vs 37).
- Disconnected pixels: about the same as other Advafab (median ~70; ~45% of chips > 100). HPK is 0.
- Bad analog > 1000 pixels: on slightly more chips (13.6% vs 6.9%).
- Loadable yield: 79% vs 64% (129 modules, early cohort).

The cause is not established. A hypothesis to check with sensor experts: lower pixel input capacitance from the
sensor type. Do not mistake these modules for a measurement problem when they show up as low-noise outliers (for
example in studies/final_warm section 6, 06_untuned_iw_vs_fw_2d.png). Isolated low-noise modules in other batches
(1–3 per batch) are a separate matter and have not been looked at.
