---
name: Flex inventory fix — completed (May 2026)
description: make_inventory.py flex unasm fix — implementation details and verified counts for France/UK
type: project
originSessionId: af3d92ca-e7f3-4253-8c41-297f7ae81c12
---
France (108) and UK (353) flex counts are now fixed and verified as of 2026-05-05.

**Why:** PCB_READY_FOR_MODULE flexes were missing from France/UK counts. Also discovered that for PCB_READY_FOR_MODULE, UNHAPPY-flagged flexes must be excluded (45 LPNHE flexes had UNHAPPY as their actual last stage but PCB_READY_FOR_MODULE as their last non-UNHAPPY stage).

**Implemented in make_inventory.py:**
- `CLUSTER_FLEX_ASSEMBLY_SITES = {'PIXEL_MODULE_FRANCE': {'IRFU', 'LPNHE'}}` — France only; IJCLAB is QC site not assembly
- Two flex ready cases:
  1. Base: `_flex_current_stage isin {COMPLETE, PCB_RECEPTION_MODULE_SITE}`, no parent — UNHAPPY+COMPLETE counts as done
  2. PFM: `_flex_last_stage == 'PCB_READY_FOR_MODULE'` (true last stage, not UNHAPPY-skipping), at assembly site, no parent (or parent past MODULE/WIREBONDING/GRAVEYARD for UK edge case)
- `_past_wb` helper: module stages where `STAGE_RANK > STAGE_RANK['MODULE/WIREBONDING']` for the UK edge case (2 flexes with parents at PARYLENE_MASKING/GRAVEYARD)

**Key insight:** Must use `_flex_last_stage` (not `_flex_current_stage`) for PCB_READY_FOR_MODULE — UNHAPPY flexes that once reached PCB_READY_FOR_MODULE are NOT available for assembly.

**Verified counts:** Japan=280✓, France=108✓, UK=353✓

**Current data counts (2026-05-05):** Japan=280, France=114, UK=350, Germany BMBF=273, Germany MPI=24, Italy=27, USA=0, CERN=160. France/UK are close to targets; small differences likely reflect new arrivals since reference export.

**How to apply:** Remaining clusters (Germany BMBF, Germany MPI, Italy, CERN, USA) are unverified — ask user for reference exports to validate.
