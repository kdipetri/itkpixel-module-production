#!/usr/bin/env bash
# Shared setup for the nightly agent jobs (sourced by nightly_triage.sh and nightly_explore.sh).
# Each agent role is a separate headless `claude -p` process; see agents/briefs/*.md.
#
#   DRY_RUN=1   print the claude commands instead of running them (tests the job logic)

export HOME=/home/karri
REPO=$HOME/itkPixelModules/itkpixel-module-production
AGENTS=/data/karri/itkpixel-agents
LCG_VIEW=/cvmfs/sft.cern.ch/lcg/views/LCG_109/x86_64-el9-gcc14-opt/setup.sh
VENV=$HOME/venvs/itkprod-lcg109
MODEL="${AGENT_MODEL:-opus}"
export TZ=America/Chicago                     # AF workers run on UTC; dates must match the login nodes (logs, weekday)
RUN_DATE="${RUN_DATE:-$(date +%F)}"         # calendar date, fixed at job start: prompts, weekday, weekly digest
JOB_START=$SECONDS

# set_run_id <path-prefix>...: RUN_ID names this job's folders (logs, investigation). It is RUN_DATE, or
# RUN_DATE-2, -3, ... if an earlier job of the same kind already used that date (a daytime rerun after the
# nightly job; on 2026-12-15 also last night's jobs, dated in UTC before TZ was set). Without this a rerun
# overwrote the earlier logs and triage found the earlier investigation's RESULT.md and didn't investigate.
# Each argument is a prefix: <prefix>$RUN_ID itself or <prefix>$RUN_ID-<slug> existing means the ID is taken.
set_run_id() {
    local n=1 p taken
    RUN_ID=$RUN_DATE
    while :; do
        taken=0
        for p in "$@"; do
            compgen -G "$p$RUN_ID" >/dev/null || compgen -G "$p$RUN_ID-[!0-9]*" >/dev/null && taken=1
        done
        (( taken )) || break
        RUN_ID="$RUN_DATE-$(( ++n ))"
    done
}

set +eu
# shellcheck disable=SC1090
source "$LCG_VIEW" >/dev/null 2>&1
# shellcheck disable=SC1091
source "$VENV/bin/activate"
export PATH="$HOME/.local/bin:$PATH" PYTHONPATH=src
cd "$REPO" || exit 1

log() { echo "[$(date '+%F %T')] $*"; }
elapsed_min() { echo $(( (SECONDS - JOB_START) / 60 )); }

# run_claude <name> <timeout> <logfile> <prompt> [extra --disallowedTools rules...]
# Repo writes, git changes, make, crontab, condor and mail are always blocked.
run_claude() {
    local name="$1" tmo="$2" logf="$3" prompt="$4"; shift 4
    local deny=(
        "Edit(/$REPO/**)"
        "Bash(git commit:*)" "Bash(git push:*)" "Bash(git checkout:*)" "Bash(git reset:*)" "Bash(git stash:*)"
        "Bash(git add:*)" "Bash(git rm:*)" "Bash(git mv:*)" "Bash(git restore:*)" "Bash(git clean:*)"
        "Bash(make:*)" "Bash(crontab:*)" "Bash(condor_submit:*)" "Bash(condor_rm:*)" "Bash(sendmail:*)" "Bash(mail:*)"
        "$@"
    )
    mkdir -p "$(dirname "$logf")"
    log "start $name (timeout $tmo, log $logf)"
    if [[ "${DRY_RUN:-0}" == 1 ]]; then
        printf '  DRY_RUN claude -p %q --model %s\n' "${prompt:0:160}..." "$MODEL"
        printf '    deny: %s\n' "${deny[@]:17}"
        return 0
    fi
    local t0=$SECONDS rc before stray
    # Bash writes with relative paths land in the repo (the cwd); the deny rules only cover Edit/Write.
    before=$(git -C "$REPO" ls-files --others --exclude-standard | sort)
    timeout "$tmo" claude -p "$prompt" --model "$MODEL" --permission-mode acceptEdits \
        --allowedTools "Read" "Write" "Edit" "Glob" "Grep" "Bash" \
        --disallowedTools "${deny[@]}" --output-format text >"$logf" 2>&1
    rc=$?
    log "end $name: exit $rc after $(( (SECONDS - t0) / 60 )) min"
    stray=$(comm -13 <(echo "$before") <(git -C "$REPO" ls-files --others --exclude-standard | sort))
    [[ -n "$stray" ]] && log "WARNING $name: new untracked files in the repo (not removed): $(echo $stray)"
    return $rc
}

# Read a YAML frontmatter field from a markdown file: fm_field <file> <key>
fm_field() {
    awk -v k="$2" 'NR==1 && $0!="---"{exit} NR>1 && $0=="---"{exit} NR>1 { if (index($0, k":")==1) { sub(k":[ ]*", ""); print; exit } }' "$1" 2>/dev/null
}

# One job of each kind at a time: a slow night must not overlap the next one.
take_lock() {
    exec 8>"$AGENTS/.lock_$1"
    if ! flock -n 8; then
        log "another $1 job is still running; exiting"
        exit 0
    fi
}
