#!/usr/bin/env bash
# Nightly exploration job (HTCondor, normal queue): one exploration session on the research backlog, then, if the
# session sent a piece to validation, up to 3 validation rounds inside the job (fresh validator -> short revision
# session that answers the verdict -> fresh validator ...) and a closing call that writes the piece's RESULT.md.
# Same pattern as the investigation in nightly_triage.sh. Submitted by agents/condor/submit_nightly.sh at the end of
# monitoring/daily_update.sh, in parallel with the triage job. Briefs: agents/briefs/{explore,validate}.md.
#
#   agents/condor/nightly_explore.sh [ITEM]     (what the HTCondor job runs; ITEM = an extra lane, see below)
#   DRY_RUN=1 agents/condor/nightly_explore.sh  (print the claude commands only)
# Lanes: without ITEM this is the main lane ($AGENTS/explore/, works through the backlog in the paper's order and
# skips the items of the extra lanes). With ITEM (from explore_lanes.txt) it is that item's lane:
# $AGENTS/explore-ITEM/, pinned to ITEM, with its own state.json, logs and lock, so lanes run in parallel.
# Absolute path: HTCondor copies only this script to the worker's scratch dir, not its neighbours
source /home/karri/itkPixelModules/itkpixel-module-production/agents/condor/common.sh || { echo "cannot load common.sh" >&2; exit 1; }
MAX_ROUNDS=3
DEADLINE_MIN=${DEADLINE_MIN:-300}       # no new validation round after 5 h; a round left over goes to the next night
PINNED=${1:-}
[[ -z "$PINNED" || "$PINNED" =~ ^[A-Z][0-9]+[a-z]?$ ]] || { log "bad lane item '$PINNED'"; exit 1; }
LANES=$(grep -vE '^\s*(#|$)' "$REPO/agents/condor/explore_lanes.txt" 2>/dev/null | awk '{print $1}' | xargs)
if [[ -n "$PINNED" ]]; then
    take_lock "explore-$PINNED"
    EXPLORE=$AGENTS/explore-$PINNED
    LANE_TEXT="PINNED_ITEM=$PINNED (this lane works only on this item; see 'Lanes' in the brief)."
else
    take_lock explore
    EXPLORE=$AGENTS/explore
    LANE_TEXT="OTHER_LANES=${LANES:-none} (items pinned to the extra lanes: skip them when picking the next item)."
fi
mkdir -p "$EXPLORE"
set_run_id "$EXPLORE/logs/"
LOGS=$EXPLORE/logs/$RUN_ID
mkdir -p "$LOGS"
log "nightly explore job on $(hostname -s), lane ${PINNED:-main}, run date $RUN_DATE, run id $RUN_ID, model $MODEL"

# ── 1. Exploration session ─────────────────────────────────────────────────────
run_claude explore 100m "$LOGS/explore.log" \
"Follow the brief in agents/briefs/explore.md exactly. Work autonomously; nobody will answer questions.
EXPLORE=$EXPLORE
$LANE_TEXT
The run date is $RUN_DATE."
log "explore exit $?"

# ── 2. Validation rounds, if requested ─────────────────────────────────────────
ITEM=$(python3 -c "import json,sys; s=json.load(open('$EXPLORE/state.json')); c=s.get('current'); print(s['items'][c]['dir'] if c else '')" 2>/dev/null)
[[ -n "$ITEM" ]] || { log "no current item in state.json; done"; exit 0; }
SESSION="$EXPLORE/$ITEM/SESSION.md"
PIECE=$(grep -oE 'validation-requested: *[A-Za-z0-9._-]+' "$SESSION" 2>/dev/null | tail -1 | sed 's/.*: *//')  # last = current status
if [[ -z "$PIECE" ]]; then
    log "no validation requested; done after $(elapsed_min) min"
    exit 0
fi
DIR="$EXPLORE/$ITEM/pieces/$PIECE"
# start at the newest round with claims and no verdict yet
R=$(for f in "$DIR"/round*/CLAIMS.md; do d=$(dirname "$f"); [[ -s "$d/VALIDATION.md" ]] || basename "$d"; done 2>/dev/null \
    | sed 's/round//' | sort -n | tail -1)
if [[ -z "$R" ]]; then
    log "validation requested for $PIECE but no round without a verdict; done"
    exit 0
fi
if (( R > MAX_ROUNDS )); then
    log "$PIECE: round $R is past the $MAX_ROUNDS-round limit; not validating"
    exit 0
fi
COMMON="Follow the brief in agents/briefs/explore.md exactly. Work autonomously; nobody will answer questions.
EXPLORE=$EXPLORE
$LANE_TEXT
The run date is $RUN_DATE."
verdict=""
while :; do
    if (( $(elapsed_min) >= DEADLINE_MIN )); then
        log "deadline reached before validating $PIECE round $R; the next session handles it"
        break
    fi
    # The validator judges the claims only: block the item's notes, plan, session log and work folders.
    run_claude "validator $PIECE r$R" 60m "$LOGS/validator_${PIECE}_r$R.log" \
"Follow the brief in agents/briefs/validate.md exactly. Work autonomously; nobody will answer questions.
ROUND=$R
DIR=$DIR
This piece comes from the exploration track: the investigator's notes are in the item folder, which you must not read." \
        "Read(/$EXPLORE/$ITEM/NOTES.md)" "Read(/$EXPLORE/$ITEM/PLAN.md)" "Read(/$EXPLORE/$ITEM/SESSION.md)" \
        "Read(/$EXPLORE/$ITEM/work/**)" "Read(/$EXPLORE/logs/**)" "Read(/$EXPLORE/state.json)"
    verdict=$(fm_field "$DIR/round$R/VALIDATION.md" verdict)
    log "validator $PIECE r$R verdict: ${verdict:-none}"
    [[ -n "$verdict" ]] || { log "no verdict written; the next session handles it"; break; }
    [[ "$verdict" == all-confirmed ]] && break
    (( R >= MAX_ROUNDS )) && break
    if (( $(elapsed_min) >= DEADLINE_MIN )); then
        log "deadline reached before revising $PIECE; the next session handles the verdict"
        break
    fi
    NEXT=$((R + 1))
    run_claude "revise $PIECE r$NEXT" 45m "$LOGS/revise_${PIECE}_r$NEXT.log" \
"$COMMON
MODE=revise
PIECE=$PIECE
ROUND=$NEXT"
    if [[ ! -s "$DIR/round$NEXT/CLAIMS.md" ]]; then
        log "revision wrote no round$NEXT/CLAIMS.md; stopping the rounds"
        break
    fi
    R=$NEXT
done

# ── 3. Closing call: RESULT.md once a validator confirmed everything or the last round is judged ─────────────
if [[ "$verdict" == all-confirmed ]] || { (( R >= MAX_ROUNDS )) && [[ -n "$verdict" ]]; }; then
    run_claude "close $PIECE" 30m "$LOGS/close_${PIECE}.log" \
"$COMMON
MODE=close
PIECE=$PIECE
ROUND=$R"
    log "$PIECE closed: status $(fm_field "$DIR/RESULT.md" status); done after $(elapsed_min) min"
else
    log "$PIECE not closed (round $R, verdict ${verdict:-none}); done after $(elapsed_min) min"
fi
