---
name: iw-tune-holds
description: The IW tune measured at FW (minimum health) holds within ~±35 e at the same or a different site; exceptions are IW tunes from YARR v1.5.2 and Bonn→Göttingen before Oct 2026 (both ~−100 e)
metadata:
  type: project
---

Final Warm minimum health runs on the Initial Warm tune (before the FW retune), so FW min health − IW tuning measures
how the IW tune holds (studies/final_warm, section 6; `06_tune_by_site_yarr.csv/png`). Cuts: no Post-Parylene tuning,
FW min health spread < 150 e (trimmed config), thick quads only. Dec 2026 export:

- Same site, YARR v1.5.3+ (4,089 chips): Δ threshold −2.6 e (10–90%: −33 to +19 e), Δ spread +1.7 e.
- Different sites, same cuts (188 chips; mainly INFN_MILANO/GENOA → INFN_UDINE, HR → CERN): −1.7 e (−34 to +12 e).
  Exact YARR match makes no visible difference within v1.5.3+.
- **IW tunes made with YARR v1.5.2** read about −117 e (−262 to −89 e) with any later version, even at the same
  site (HR → HR, 403 chips). This is a version effect. Hypothesis, not checked against YARR: a tuning or
  calibration change in v1.5.3.
- **BONN → GOETTINGEN** (297 chips, no YARR version recorded at IW or FW): about −90 e through 2026Q3, +8 e since
  Oct 2026. Likely a FW setup or procedure change at Göttingen; not established.

**Why:** this supports dropping the FW retune and using the IW tune downstream. The two exceptions are the cases
where a test on the IW tune would read low.
**How to apply:** exclude or flag IW v1.5.2 tunes and missing YARR versions when comparing tunes across stages.
Do not require the exact YARR version, because it only removes statistics.

**What FW minimum health runs on** (per chip; `06_fw_mht_mode_by_site.csv`):
- 62% run on an earlier tune: spread ~40 e.
- 28% run on the default config with no tune: ~2250 e and ~300 e spread, reading +17 e from the same chip's IW
  minimum health. This mode is growing (54% of FW chips in 2026Q4): IJCLAB all along; Göttingen, LBNL, IRFU, MPP and
  UCSC since 2026Q3/Q4.
- 10% run on default trims at ~1700 e: Bologna, OX and Udine. Those modules read ~2250 e at IW, so this is a site
  procedure. Mechanism not established.

**Which earlier tune is loaded cannot be told from the values.** IW, Post-Parylene and FW tunes all land at
1500 ± 3 e. The test order (minimum health runs before the FW retune) is the evidence that the tune predates this
FW; it may come from a previous FW attempt.

**Grading impact** (main sample, 2,825 chips): 99.0% inside the tuning threshold cut and 99.5% inside the spread
cut, both on the old tune. 13 minimum-health verdict flips across the 3 cuts (grading uses the `_INDEPENDENT`
failed-fit and high-ENC fields).
