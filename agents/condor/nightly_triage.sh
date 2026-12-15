#!/usr/bin/env bash
# Nightly triage job (HTCondor, normal queue): triage -> at most one investigation (up to 3 rounds, each checked
# by a fresh validator) -> final round. Submitted by agents/condor/submit_nightly.sh at the end of
# monitoring/daily_update.sh. Briefs: agents/briefs/{triage,investigate,validate}.md.
#
#   agents/condor/nightly_triage.sh            (what the HTCondor job runs)
#   DRY_RUN=1 agents/condor/nightly_triage.sh  (print the claude commands only)
# Absolute path: HTCondor copies only this script to the worker's scratch dir, not its neighbours
source /home/karri/itkPixelModules/itkpixel-module-production/agents/condor/common.sh || { echo "cannot load common.sh" >&2; exit 1; }
take_lock triage

MAX_ROUNDS=3
DEADLINE_MIN=${DEADLINE_MIN:-390}       # no new investigation round after 6.5 h; the final round always runs
set_run_id "$AGENTS/triage/logs/" "$AGENTS/"
LOGS=$AGENTS/triage/logs/$RUN_ID
mkdir -p "$LOGS"
log "nightly triage job on $(hostname -s), run date $RUN_DATE, run id $RUN_ID, model $MODEL"

# ── 1. Triage ──────────────────────────────────────────────────────────────────
run_claude triage 60m "$LOGS/triage.log" \
"Follow the brief in agents/briefs/triage.md exactly. Work autonomously until it is done; nobody will answer questions.
The run date is $RUN_DATE. Name tonight's investigation folder /data/karri/itkpixel-agents/$RUN_ID-<slug>/ (run id $RUN_ID).
You are running inside the nightly HTCondor job: the daily update and the detectors have
finished, so don't check for a running grading. Write the weekly digest only if $RUN_DATE is a Monday."
log "triage exit $?"

# Tonight's pick = the investigation folder triage created for this run date.
TASK=$(ls -1d "$AGENTS/$RUN_ID"-[!0-9]*/TASK.md 2>/dev/null | head -1)
if [[ -z "$TASK" ]]; then
    log "no investigation picked tonight; done after $(elapsed_min) min"
    exit 0
fi
DIR=$(dirname "$TASK")
if [[ -s "$DIR/RESULT.md" ]]; then
    log "$DIR already has a RESULT.md (job rerun?); not investigating again"
    exit 0
fi
log "investigation: $DIR"

# ── 2. Rounds: investigator, then a fresh validator ────────────────────────────
for (( r = 1; r <= MAX_ROUNDS; r++ )); do
    if (( $(elapsed_min) >= DEADLINE_MIN )); then
        log "deadline reached before round $r; going to the final round"
        break
    fi
    run_claude "investigator r$r" 75m "$DIR/logs/investigator_r$r.log" \
"Follow the brief in agents/briefs/investigate.md exactly. Work autonomously; nobody will answer questions.
ROUND=$r
DIR=$DIR"
    if [[ ! -s "$DIR/round$r/CLAIMS.md" ]]; then
        log "round $r: no CLAIMS.md written; stopping the rounds"
        break
    fi
    # The validator judges the claims only: block the investigator's task, notes and work folders.
    run_claude "validator r$r" 60m "$DIR/logs/validator_r$r.log" \
"Follow the brief in agents/briefs/validate.md exactly. Work autonomously; nobody will answer questions.
ROUND=$r
DIR=$DIR" \
        "Read(/$DIR/NOTES.md)" "Read(/$DIR/TASK.md)" "Read(/$DIR/round*/work/**)" "Read(/$DIR/logs/**)" \
        "Read(/$AGENTS/triage/**)"
    verdict=$(fm_field "$DIR/round$r/VALIDATION.md" verdict)
    log "round $r verdict: ${verdict:-none}"
    [[ "$verdict" == all-confirmed ]] && break
done

# ── 3. Final round: RESULT.md, alert level, proposed study ───────────────────
run_claude "investigator final" 40m "$DIR/logs/investigator_final.log" \
"Follow the brief in agents/briefs/investigate.md exactly. Work autonomously; nobody will answer questions.
ROUND=final
DIR=$DIR"
log "result: status $(fm_field "$DIR/RESULT.md" status), alert $(fm_field "$DIR/RESULT.md" alert); done after $(elapsed_min) min"
