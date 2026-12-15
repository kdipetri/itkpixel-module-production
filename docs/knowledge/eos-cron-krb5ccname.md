---
name: eos-cron-krb5ccname
description: Under cron, bash builtins on /eos fail unless KRB5CCNAME was in the process's starting environment; daily_update.sh re-execs itself
metadata:
  type: project
---

The AF `/eos` FUSE mount (eosxd) reads the Kerberos cache from `KRB5CCNAME` in `/proc/<pid>/environ`, the
environment a process *started* with. Cron does not set `KRB5CCNAME`, and `export KRB5CCNAME=...` inside a script
does not change bash's own `/proc` environ. So, under cron, bash builtins on /eos paths (`[[ -e ]]`, `[[ -f ]]`,
`[[ -d ]]`, `[[ -w ]]`) get "Permission denied", while external commands started after the export (ls, xrdcp,
python) work. Interactive shells are fine because `KRB5CCNAME` is set at login. Same on every login node.

This made the 2026-12-14/15 cron runs of `monitoring/daily_update.sh` fail at "check export" ("EOS not readable").
Reproduced and the fix verified with cron probes on login04, 2026-12-15.

**Why:** a bash-only test is easy to add to a cron script and works by hand, so the failure shows up only at night.
**How to apply:** cron scripts that touch /eos must have `KRB5CCNAME` in their starting environment.
`daily_update.sh` re-execs itself once when it is unset; child scripts (`web/publish.sh`) inherit it. Use the same
pattern in any new cron script, or set `KRB5CCNAME=FILE:/home/karri/krb5cc_14109` in the crontab itself.
