---
name: feedback-sim-capacity
description: Production simulation should credit sites with their demonstrated peak throughput (supply-starved sites look slow); scenario checks at 110% of cluster capacity
metadata:
  node_type: memory
  type: feedback
  originSessionId: 57a7f00d-bb67-429e-91dc-739ed1b6e31e
  modified: 2026-11-11T09:23:42.441Z
---

In simulate_production.py, the user said (2026-11-09) that the model underestimated Germany BMBF and Italy. Italy has shown at least 60 modules/month at key stages but hasn't been fed that many bare modules. The user also wants the fixed-supply scenario check run at 110% of a cluster's baseline maximum (LOAD_FRAC = 1.1), not 80%.

**Why:** the daily-queue calibration only sees capacity when work is waiting, so sites short of bare modules come out at their supply rate.

**How to apply:**
- For scenarios and projections, use per station max(better of the last two quarters, best 30-day throughput in the window). Keep calibrated values for the replay.
- Site-provided facts override calibration where records are thin. Example: the MPP coater for Germany BMBF does ~30–40 modules once a month, with a 3–4 day return.
- Bulk sign-offs inflate final-QC capacity: PPW/TC/FW/FC often came out 1.5–3× best-30-days, giving France a fake ~200/month Nov 2026 spike. The user asked (2026-11-10) to adjust for this. Now these stages are capped at FQC_CAP = 1.2 × peak30, and follow stations get a daily cap at the same level. The 1.2 headroom is my assumption, not confirmed by the user.
- CERN electrical tests are one 4-module batch per weekday (two with skip FINAL WARM), set via current_overrides.
- Scenario plots hide IV-only INITIAL WARM, IV-only FINAL WARM and FINAL COLD without PFA (PLOT_HIDE). Cumulative plots show "all modules completed" (passed + lost), a grey lost line and the required-to-build line.

Related: [[project-signoff-vs-records]].
