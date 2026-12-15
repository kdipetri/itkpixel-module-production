#!/usr/bin/env bash
# Submit the two nightly agent jobs (triage + investigation, exploration). Called at the end of
# monitoring/daily_update.sh after the detectors; can also be run by hand. Not by Claude: condor_* is blocked there.
#   agents/condor/submit_nightly.sh [triage|explore]   (default: both)
set -uo pipefail
D="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p /home/karri/condor_logs/agents
rc=0
for kind in ${1:-triage explore}; do
    if ! condor_submit "$D/nightly_$kind.sub"; then
        echo "condor_submit failed for $kind" >&2; rc=1
    fi
done
exit $rc
