---
name: claude-on-htcondor
description: Claude Code runs headless on UChicago AF HTCondor workers (tested 2026-12-13): /home, /data, cvmfs, login, internet, claude -p, python env all OK; Claude itself cannot run condor_* (submit from cron or by the user)
metadata:
  type: reference
---

Test job `agents/condor/test_claude.{sh,sub}`, cluster 4570105 on c047, 2026-12-13. Short queue, `+ALLOW_MWT2=False`.
- On the worker:
  - `/home`, `/data/karri` and `/cvmfs` are mounted.
  - `~/.local/bin/claude` runs, and the stored claude.ai Enterprise login in `~/.claude` works.
  - Outbound HTTPS to Anthropic works; a `claude -p --model haiku` call answered.
  - The LCG_109 + venv python reads `data/graded.parquet`.
- The job started within seconds and took 20 s. The node had 125 GB of RAM and no cgroup memory limit was visible, so agent jobs can request more than the 16 GB login-node limit.
- Claude on the AF cannot run shell `condor_*` (managed policy), and the auto-mode classifier blocks starting `claude -p` from inside a session. Submission has to come from the user's cron or shell (`~/ctest` = submit / `~/ctest result`).

**How to apply:**
- Run the nightly agent job on HTCondor, submitted by the login-node cron after the daily build.
- Keep MWT2 overflow off: those workers were not tested for /home and /data.
