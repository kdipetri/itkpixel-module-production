---
name: adhoc-yield-script-pattern
description: "Canonical pattern for ad-hoc yield analysis scripts — correct denominator, site attribution, batch parsing"
metadata:
  node_type: memory
  type: feedback
  originSessionId: e5d4d17e-9fc5-43c2-b796-cfc393be9cbd
  modified: 2026-09-30T12:47:32.325Z
---

Always import FC_STAGES and UG_STAGES from itkprod/grading.py — never hand-write them.

```python
from common import FC_STAGES, UG_STAGES

FC_SITE  = "MODULE.MODULE/FINAL_COLD.E_SUMMARY.institution_code"
FW_SITE  = "MODULE.MODULE/FINAL_WARM.E_SUMMARY.institution_code"
ASM_SITE = "MODULE.MODULE/ASSEMBLY.MASS_MEASUREMENT.institution_code"

# Denominator: same as official yield script
completed = quads[
    quads["MODULE.currentStage_code"].isin(FC_STAGES | UG_STAGES)
].copy()

# Site attribution (vectorized — do NOT use apply())
fc_s  = quads[FC_SITE].astype(str).replace({"nan":"","None":""})
fw_s  = quads[FW_SITE].astype(str).replace({"nan":"","None":""})
asm_s = quads[ASM_SITE].astype(str).replace({"nan":"","None":""})
quads["_site"] = fc_s.where(fc_s!="", fw_s.where(fw_s!="", asm_s))

# Electrical pass
GE = "GRADING.GRADE.electrical.green_electrical"
LDT = "GRADING.GRADE.loadable"
quads["e_pass"] = ((quads[GE]==1) | quads[LDT])
```

**Why:** Hand-written FC_STAGES consistently missed QC_STATUS and RECEPTION (post-FC stages without FC dates), causing undercounts. USA was 179 instead of 241 until fixed. Using FC date presence as a proxy also misses 10 RECEPTION modules with no FC date.

**How to apply:** Start every ad-hoc yield script with this pattern. Verify USA count == 241 (Sep 2026) as a sanity check.

See also [[usa-yield-batch-site-analysis]] for full batch × site table.
