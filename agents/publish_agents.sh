#!/usr/bin/env bash
# Rebuild web/agents.html from the agents' output and publish it to the website if it changed.
# Not linked from index.html (noindex); the full site publish (web/publish.sh) doesn't touch it.
# Run from the login02 crontab (the agent jobs finish at different times during the night / morning):
#   0 * * * * $HOME/itkPixelModules/itkpixel-module-production/agents/publish_agents.sh
# Log: /data/karri/itkpixel-agents/publish_agents.log (only when something is published or fails).
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AGENTS=/data/karri/itkpixel-agents
REMOTE_DIR=/eos/user/k/kdipetri/www/moduleProduction
XRD_HOST=root://eosuser.cern.ch
KEYTAB="${KEYTAB:-$HOME/.keytab/kdipetri.keytab}"
PRINCIPAL="${PRINCIPAL:-kdipetri@CERN.CH}"
LOG=$AGENTS/publish_agents.log
HASHF=$AGENTS/.agents_page_hash

exec 9>"$AGENTS/.lock_publish_agents"; flock -n 9 || exit 0
set +eu
source /cvmfs/sft.cern.ch/lcg/views/LCG_109/x86_64-el9-gcc14-opt/setup.sh >/dev/null 2>&1
source "$HOME/venvs/itkprod-lcg109/bin/activate"
cd "$REPO" || exit 1
OUT=$REPO/web/agents.html
if ! PYTHONPATH=src python3 agents/make_agents_page.py --out "$OUT" >/dev/null 2>"$AGENTS/.publish_agents.err"; then
    { echo "$(date '+%F %T') build FAILED"; tail -5 "$AGENTS/.publish_agents.err"; } >>"$LOG"; exit 1
fi
# compare without the build times ('built YYYY-MM-DD HH:MM'), so an unchanged page isn't re-published every hour
h=$(sed -E 's/[Bb]uilt [0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}//g' "$OUT" | sha1sum | cut -d' ' -f1)
[[ -f "$HASHF" && "$(cat "$HASHF")" == "$h" && "${1:-}" != "--force" ]] && exit 0

export KRB5CCNAME="${KRB5CCNAME:-FILE:$HOME/krb5cc_$(id -u)}"
klist -s 2>/dev/null || { [[ -r "$KEYTAB" ]] && kinit -kt "$KEYTAB" "$PRINCIPAL"; }
if xrdcp -s -f "$OUT" "$XRD_HOST/$REMOTE_DIR/agents.html" 2>&1 | grep -v 'cert+key' >>"$LOG"; [[ ${PIPESTATUS[0]} -eq 0 ]]; then
    echo "$h" >"$HASHF"
    echo "$(date '+%F %T') published agents.html ($(( $(stat -c %s "$OUT") / 1024 )) KB)" >>"$LOG"
else
    echo "$(date '+%F %T') xrdcp FAILED" >>"$LOG"; exit 1
fi
