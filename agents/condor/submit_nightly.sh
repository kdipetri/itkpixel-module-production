#!/usr/bin/env bash
# Submit the nightly agent jobs: triage + investigation, and exploration (the main lane plus one job per extra lane
# in explore_lanes.txt). Called at the end of monitoring/daily_update.sh after the detectors; can also be run by
# hand. Not by Claude: condor_* is blocked there.
#   agents/condor/submit_nightly.sh [triage] [explore] [explore-<item>...]
#     explore          = the main lane + all lanes in explore_lanes.txt
#     explore-main     = the main lane only;  explore-C8 = the C8 lane only
#   (default: triage explore)
set -uo pipefail
D="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p /home/karri/condor_logs/agents
lanes=$(grep -vE '^\s*(#|$)' "$D/explore_lanes.txt" 2>/dev/null | awk '{print $1}')
rc=0
submit() {   # submit <sub file> [lane]
    local extra=()
    [[ -n "${2:-}" ]] && extra=(-a "lane = $2" -a "tag = explore-$2")
    if ! condor_submit "${extra[@]}" "$1"; then
        echo "condor_submit failed for $(basename "$1" .sub)${2:+ lane $2}" >&2; rc=1
    fi
}
for kind in ${*:-triage explore}; do
    case $kind in
        triage)       submit "$D/nightly_triage.sub" ;;
        explore)      submit "$D/nightly_explore.sub"
                      for l in $lanes; do submit "$D/nightly_explore.sub" "$l"; done ;;
        explore-main) submit "$D/nightly_explore.sub" ;;
        explore-*)    submit "$D/nightly_explore.sub" "${kind#explore-}" ;;
        *)            echo "unknown job kind: $kind" >&2; rc=1 ;;
    esac
done
exit $rc
