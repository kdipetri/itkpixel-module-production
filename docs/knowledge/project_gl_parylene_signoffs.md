---
name: project-gl-parylene-signoffs
description: Since Sep 2026 GL (UK) modules get only PARYLENE_COATING sign-offs, no masking/unmasking; stage-count tables show GL parylene = 0
metadata:
  type: project
---

Found 2026-12-08 while making the UK cluster report (export of 2026-12-07).

GL-assembled modules stopped getting `MODULE/PARYLENE_MASKING` / `MODULE/PARYLENE_UNMASKING` sign-offs after September 2026. They still get `MODULE/PARYLENE_COATING` (96 in Oct, 35 in Nov, 4 in early Dec) and `POST_PARYLENE_WARM`.
- The cluster report's stage table counts GL Parylene as 40 → 0 (previous → last 60 d), and its automatic point says "no Parylene sign-offs at GL". This is a recording change, not a stop in production.
- Raised with the UK lead in the 2026-12-06 report: sign off masking / unmasking again, or confirm that coating-only is the new procedure.

Related: [[project-signoff-vs-records]], [[project-plot-timestamps]].
