---
name: af-login-node-limits
description: UChicago AF login nodes cap each user at 16 GB RAM / 4 CPUs; grade sequentially there, grade-all in parallel gets OOM-killed; python env = LCG_109 + ~/venvs/itkprod-lcg109
metadata:
  type: reference
---

On login02.af.uchicago.edu (checked 2026-12-07), systemd caps `user-<uid>.slice` at **MemoryMax=16 GB
and CPUQuota=400%**, shared by all of the user's sessions and cron jobs.
- `make grade-all` (two gradings in parallel) first hit 16 GB and the v1.0.0 grading was SIGKILLed.
  The peak was grade.py's attach step: it read the whole 45k-column export (+7 GB) while the other
  grading was at ~6–8 GB.
- grade.py now writes the pruned copy and attaches in short-lived child processes, and the attach
  reads only the columns it needs. The pair then peaks at ~15 GB and takes ~33 min (vs ~63 min
  sequential). The output is identical cell for cell to the sequential run (checked on the
  2026-12-07 export).
- One grading takes ~31 min there (vs ~8 min on the laptop), single-core CPU-bound. `make website`
  takes ~29 min there (vs ~3 min).
- Even at ~15 GB the pair was OOM-killed again on 2026-12-12, so daily_update.sh now runs `make grade`
  then `make grade-v100` one after the other (~63 min). Do not use `grade-all` on the AF.
- Avoid loading the full graded parquet interactively while the daily job is grading.

Python environment on the AF:
- The system python3 has a broken pandas.
- Use `source /cvmfs/sft.cern.ch/lcg/views/LCG_109/x86_64-el9-gcc14-opt/setup.sh` and then
  `source ~/venvs/itkprod-lcg109/bin/activate`; daily_update.sh does this itself.
- Kerberos for /eos comes from the keytab `~/.keytab/kdipetri.keytab`. Remake it with ktutil after
  every CERN password change.
