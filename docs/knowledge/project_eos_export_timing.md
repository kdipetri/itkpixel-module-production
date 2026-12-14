---
name: eos-export-timing
description: When the EOS parquet exports (latest_preproc) are complete - weekday partial ~23:00, weekly full export Saturday night finishes ~06:00-08:00 Sunday
metadata:
  type: project
---

The exports in `.../modules_reporting/parquets_archive/<date>/collected` (`latest_preproc` symlink) are
created ~21:30 the evening before `<date>` (Chicago time); `index.html` is written last, when the export is
complete. From the Oct-Dec 2026 history:
- Weekday exports are partial updates and finish ~22:30-23:30.
- The weekly full export (dated Sunday: 11-01, 11-08, ..., 12-13) finishes ~06:00-08:00 Sunday morning.
- A few exports never get an `index.html` (e.g. 2026-11-05, 12-01, 12-02, 12-10).

**Why:** the 02:00 cron on 2026-12-13 hit the unfinished Sunday export and failed.
**How to apply:** `monitoring/daily_update.sh` skips (exit 0, no mail) when `index.html` is missing, and the
Sunday full export is processed by a second cron entry `0 9 * * 0`. Both entries are on **login02**
(crontabs are per login node). `/eos` is not mounted on login03: the 02:00 runs there on 2026-12-13 and
2026-12-14 failed with "EOS not readable", so the daily job moved to login02 on 2026-12-14. `logs/.last_export` on the shared home stops reruns.
