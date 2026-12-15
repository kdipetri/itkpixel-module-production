#!/usr/bin/env bash
# Daily pipeline: EOS parquet export -> grading -> website -> publish.
#
#   monitoring/daily_update.sh            run if a new export is on EOS, else exit quietly
#   monitoring/daily_update.sh --force    run even if this export was already processed
#   monitoring/daily_update.sh --no-publish   build everything but do not sync to EOS
#
# Meant for cron on the UChicago AF login node (/eos mounted, CERN Kerberos via keytab):
#   MAILTO=you@example.org
#   0 2 * * * $HOME/itkPixelModules/itkpixel-module-production/monitoring/daily_update.sh   (login02)
#   0 9 * * 0 $HOME/itkPixelModules/itkpixel-module-production/monitoring/daily_update.sh   (login02)
# The Sunday 09:00 run picks up the weekly full export, which finishes ~07:00 Sunday (too late for 02:00).
#
# Settings (environment variables, all optional):
#   MAILTO      address for failure mails (unset = no mail, log only)
#   KEYTAB      keytab for kinit          (default ~/.keytab/kdipetri.keytab)
#   PRINCIPAL   Kerberos principal        (default kdipetri@CERN.CH)
#   LCG_VIEW    LCG view setup script, VENV  python venv on top of it
#
# Logs: logs/daily_<date>.log (kept 30 days). State: logs/.last_export = last processed export.

# The whole script is one { ... } block: bash parses it fully before running, so editing this file
# while a run is in progress cannot break that run (it did on 2026-12-13).
{
# The /eos FUSE mount (eosxd) takes the Kerberos cache from KRB5CCNAME in /proc/<pid>/environ, i.e. the
# environment a process *started* with. Under cron KRB5CCNAME is unset, and a later `export` does not
# change bash's own /proc environ, so bash builtins ([[ -e ]], [[ -f ]], [[ -d ]]) on /eos paths got
# "Permission denied" while external commands (ls, python) worked (cron runs failed 2026-12-14/15;
# reproduced in a cron probe on 2026-12-15). Re-exec once so KRB5CCNAME is in the starting environment.
if [[ -z "${KRB5CCNAME:-}" ]]; then
    export KRB5CCNAME="FILE:$HOME/krb5cc_$(id -u)"
    exec "$(readlink -f "${BASH_SOURCE[0]}")" "$@"
fi
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LCG_VIEW="${LCG_VIEW:-/cvmfs/sft.cern.ch/lcg/views/LCG_109/x86_64-el9-gcc14-opt/setup.sh}"
VENV="${VENV:-$HOME/venvs/itkprod-lcg109}"
KEYTAB="${KEYTAB:-$HOME/.keytab/kdipetri.keytab}"
PRINCIPAL="${PRINCIPAL:-kdipetri@CERN.CH}"
MAILTO="${MAILTO:-}"
EOS_EXPORT=/eos/atlas/atlascerngroupdisk/det-itk/general/pixels/modules_reporting/parquets_archive/latest_preproc
SITE_URL=https://cern.ch/kdipetri/moduleProduction

FORCE=0; PUBLISH=1
for arg in "$@"; do
    case "$arg" in
        --force) FORCE=1 ;;
        --no-publish) PUBLISH=0 ;;
        -h|--help) sed -n '2,21p' "$0"; exit 0 ;;
        *) echo "unknown option: $arg" >&2; exit 2 ;;
    esac
done

LOGDIR="$REPO/logs"
mkdir -p "$LOGDIR"
LOG="$LOGDIR/daily_$(date +%F).log"
STATE="$LOGDIR/.last_export"

# One run at a time (a slow grading must not overlap the next day's cron).
exec 9>"$LOGDIR/.lock"
if ! flock -n 9; then
    echo "$(date '+%F %T') another daily_update.sh is running; exiting" >>"$LOG"
    exit 0
fi

exec >>"$LOG" 2>&1
STEP="setup"

notify_failure() {
    local rc=$?
    [[ $rc -eq 0 ]] && return
    echo "$(date '+%F %T') FAILED in step '$STEP' (exit $rc)"
    if [[ -n "$MAILTO" ]] && command -v sendmail >/dev/null; then
        {
            echo "To: $MAILTO"
            echo "Subject: [itkpixel] daily update FAILED at '$STEP' ($(hostname -s), $(date +%F))"
            echo
            echo "Log: $LOG"
            echo "Re-run by hand: $REPO/monitoring/daily_update.sh --force"
            echo
            echo "---- last 60 log lines ----"
            tail -n 60 "$LOG"
        } | sendmail -t
    fi
}
trap notify_failure EXIT
set -eo pipefail

echo "================ $(date '+%F %T') daily update on $(hostname -s) ================"

# ── Kerberos (needed for /eos reads and writes) ────────────────────────────────
STEP="kerberos"
if [[ -r "$KEYTAB" ]]; then
    kinit -kt "$KEYTAB" "$PRINCIPAL"
elif ! klist -s; then
    echo "No keytab at $KEYTAB and no valid ticket in $KRB5CCNAME"
    exit 1
else
    echo "No keytab at $KEYTAB; using the existing ticket (it will expire)"
fi
klist | sed -n '1,2p'

# ── New export? ────────────────────────────────────────────────────────────────
STEP="check export"
# External ls: shows the real error in the log; retried for a transient EOS / automount hiccup.
for try in 1 2 3; do
    if ls_err="$(ls -d "$EOS_EXPORT/" 2>&1 >/dev/null)"; then break; fi
    echo "EOS check $try/3 failed: $ls_err"
    [[ $try -lt 3 ]] && sleep 120
done
if [[ -n "$ls_err" ]]; then
    echo "EOS not readable: $EOS_EXPORT"
    echo "  KRB5CCNAME=$KRB5CCNAME  cache: $(ls -l "${KRB5CCNAME#FILE:}" 2>&1)"
    echo "  mounts: $(mount | grep -E ' /eos(/atlas)? ' | tr '\n' ';')"
    exit 1
fi
EXPORT="$(readlink -f "$EOS_EXPORT")"
# The export directory is created ~21:30 the evening before; index.html is written last, when it is
# complete. Weekday (partial) exports finish ~23:00, the weekly full one (Saturday night) ~06:00-08:00,
# and a few exports never finish. Skip quietly; the next run picks up the next complete export.
if [[ ! -f "$EXPORT/index.html" ]]; then
    echo "Export not complete yet (no index.html in $EXPORT); skipping this run."
    trap - EXIT
    exit 0
fi
echo "Latest export: $EXPORT"
if [[ $FORCE -eq 0 && -f "$STATE" && "$(cat "$STATE")" == "$EXPORT" ]]; then
    echo "Already processed; nothing to do (use --force to rebuild)."
    trap - EXIT
    exit 0
fi

# ── Python environment ─────────────────────────────────────────────────────────
STEP="environment"
set +eu   # the LCG setup script is not clean under -e / -u
# shellcheck disable=SC1090
source "$LCG_VIEW"
# shellcheck disable=SC1091
source "$VENV/bin/activate"
set -e
export PYTHON=python3

cd "$REPO"
run() {   # run <step name> <command...>
    STEP="$1"; shift
    echo; echo "---- $(date '+%T') $STEP: $* ----"
    local t0=$SECONDS
    "$@"
    echo "---- $STEP done in $(( (SECONDS - t0) / 60 )) min $(( (SECONDS - t0) % 60 )) s ----"
}

# Copy from the resolved directory, not the symlink, so a new export appearing mid-run can't mix in.
run "data"      make data-eos EOS_DIR="$EXPORT"
# Gradings one after the other (~31 min each). AF login nodes cap each user at 16 GB (user-<uid>.slice);
# the two in parallel peak at ~15 GB and were OOM-killed (2026-12-12), one alone stays well below.
run "grade"      make grade
run "grade-v100" make grade-v100
run "website"   make website
if [[ $PUBLISH -eq 1 ]]; then
    run "publish" make publish
fi

echo "$EXPORT" >"$STATE"

# Nightly change detectors (agents/detectors.py, ~4 min, < 2 GB) on the new export, after the site is out.
# Optional: a failure here is logged but does not fail the daily update or send a failure mail.
STEP="detectors"
echo; echo "---- $(date '+%T') detectors ----"
AGENT_JOBS="explore"
if PYTHONPATH=src python3 agents/detectors.py --quiet; then
    echo "---- detectors done: /data/$USER/itkpixel-agents/detectors/ ----"
    AGENT_JOBS="triage explore"
else
    echo "---- detectors FAILED (exit $?); website and publish are unaffected; no triage job tonight ----"
fi

# Nightly agent jobs on HTCondor (agents/condor/): triage + investigation, and exploration. Optional like the
# detectors; set NIGHTLY_AGENTS=0 in the crontab to switch them off.
if [[ "${NIGHTLY_AGENTS:-1}" == 1 ]]; then
    STEP="agent jobs"
    echo; echo "---- $(date '+%T') submitting agent jobs: $AGENT_JOBS ----"
    agents/condor/submit_nightly.sh "$AGENT_JOBS" || echo "---- agent job submission FAILED; site unaffected ----"
fi

find "$LOGDIR" -name 'daily_*.log' -mtime +30 -delete
echo; echo "$(date '+%F %T') OK$([[ $PUBLISH -eq 1 ]] && echo " - published to $SITE_URL")"
exit 0
}
