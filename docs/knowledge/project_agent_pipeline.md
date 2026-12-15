---
name: project-agent-pipeline
description: Nightly analysis-agent pipeline decisions (user, 2026-12-14): staging on /data, triage + 1 investigation and an exploration job in parallel, unlinked agents.html status page (no email); triage trial results
metadata:
  type: project
---

Two nightly HTCondor jobs, both submitted by the login02 cron after the daily update + `agents/detectors.py`, in
parallel:
- **triage job** (normal queue): triage (`agents/briefs/triage.md`) → at most one investigation (`investigate.md`, a
  fresh `validate.md` validator per round, up to 3 rounds) → final `RESULT.md`;
- **explore job** (normal queue since 2026-12-15): one exploration session on the backlog (`explore.md`) → if a
  piece was sent to validation, up to 3 validation rounds inside the same job (validator → revision call → validator,
  as in the investigation; user, 2026-12-15, replacing one round per night) → closing call writes `RESULT.md`.
  No new round after 5 h; worst case ~7 h, which still ends before the next 02:00 update.
Separate jobs (user, 2026-12-14) so exploration doesn't wait behind a long investigation and failures stay apart.
Both must finish before the next 02:00 daily update rewrites `data/*.parquet`.

Decisions (user, 2026-12-14):
- Agents write only to `/data/karri/itkpixel-agents/` (triage state, candidates, investigations, explore). Only the
  user promotes a candidate into `docs/findings/` (F ids) or updates `docs/research_questions.md`.
- Triage + 1 investigation per night; the backlog belongs to the exploration track, which runs every night
  (option 3), paper order: E5, C8, C1, C3 first.
- No email (user, 2026-12-14): everything, incl. the Monday weekly digest and `intervene` results, goes on
  `agents.html` at the site root (`cern.ch/kdipetri/moduleProduction/agents.html`), not linked from index.html,
  noindex, gitignored. The site is public but unlisted; the user accepts that for the agents page. Rebuilt and
  published by `agents/publish_agents.sh` from the login02 cron when it changed. Also show findings / documentation
  status (user).
- Every role is a separate `claude -p` process; the wrapper runs the rounds and blocks the validator from the
  investigator's notes and work folders.

Triage trial (2026-12-14, on the 2026-12-13 detector output): 12 min, 6.5 min of quick looks, grouped all 28 flags
into 9 signals, picked BMBF FECHIPS_X. Its quick look found 574 BMBF quads with all-zero Bonn reception metrology
(Jan–Sep 2026) failing the FECHIPS_X cut; the user already knew (grading to be adjusted), see [[project_bmbf_zero_metrology]].

**How to apply:** an investigation can take ~5 h, so the triage job needs the normal queue; the explore job fits the short one.
`--disallowedTools "Write(path)"` is not enforced by Claude Code; use `Edit(//abs/path/**)`, which covers all
file-writing tools.

**Parallel exploration lanes (user, 2026-12-15):** besides the main lane (E5 first, then the paper's working order), C8, C1, C3 and A7 each got their own pinned lane (`agents/condor/explore_lanes.txt`), one short-queue job per lane per night, to get more exploration done. A pinned lane stops when its item is done; the user reassigns it by editing the lanes file.
