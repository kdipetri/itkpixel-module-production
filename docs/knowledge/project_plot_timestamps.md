---
name: Plot timestamp decisions
description: How assembly and parylene timestamps are chosen in the cumulative/monthly plots
type: project
originSessionId: c9c29bf5-02b9-4182-97a3-c762b25b32ea
---
Assembly timestamp: `MODULE.cts` (creation timestamp) is used instead of `MODULE/ASSEMBLY` stage sign-off for both cumulative pipeline and monthly bar plots. Reason: Japan batches started skipping MODULE/ASSEMBLY sign-off from April 2026.

Parylene Unmasking fallback: when `MODULE/PARYLENE_UNMASKING` is absent, fall back to `MODULE/FINAL_WARM`. Reason: Japan parylene unmasking timestamps stopped appearing after April 2026; FINAL_WARM guarantees the module passed through parylene and gives a close date.

**How to apply:** If adding new stage timestamp lookups in `plot_throughput.py`, check Japan data coverage first. Fallbacks should target the next recorded downstream stage.
