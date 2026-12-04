---
name: stage-timestamps-are-signoffs
description: MODULE.stages dateTime marks the sign-off of that stage; time spent on a stage = previous sign-off -> its own sign-off
metadata:
  node_type: memory
  type: feedback
  originSessionId: bd32c49c-de06-475a-8592-ac4e36533023
  modified: 2026-11-12T13:17:32.972Z
---

Each entry in `MODULE.stages` (code + dateTime) is the **sign-off** of that stage, not the start. So the time attributable to stage X is the interval from the previous entry's dateTime to X's dateTime (e.g. Final Cold time = Final Warm sign-off -> Final Cold sign-off).

**Why:** I first charged each interval to the stage at its *start*, which left Final Cold with no time and mis-labelled everything by one stage (it made "Initial Warm" look like CERN's bottleneck at 69%; correctly it is Parylene at 73%). The user corrected this.

**How to apply:** Any per-stage duration / bottleneck analysis (e.g. `plot_time_to_completion.py` "where the time goes") must charge `(t_prev, t_X]` to X. Note "assembly date" = first MODULE/INIT entry is still used as the clock start.

Related: [[denominator-stuck-loaded]]
