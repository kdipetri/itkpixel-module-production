#!/usr/bin/env bash
# HTCondor feasibility test for the analysis agents: can a worker node run Claude Code headless?
# Prints one PASS/FAIL line per check; the full output is in the job's .out / .err files.
export HOME=/home/karri
export PATH="$HOME/.local/bin:/usr/bin:/bin"
REPO=$HOME/itkPixelModules/itkpixel-module-production
ok()   { echo "PASS  $1"; }
bad()  { echo "FAIL  $1"; }
check() { local name="$1"; shift; if "$@" >/tmp/chk.$$ 2>&1; then ok "$name"; else bad "$name"; fi; sed 's/^/      /' /tmp/chk.$$ | head -5; }

echo "host $(hostname -f)  date $(date '+%F %T %Z')  user $(id -un)"
check "home mounted"            test -r "$REPO/CLAUDE.md"
check "data mounted"            ls -d /data/karri/itkpixel-agents
check "cvmfs mounted"           test -r /cvmfs/sft.cern.ch/lcg/views/LCG_109/x86_64-el9-gcc14-opt/setup.sh
check "claude binary"           claude --version
check "claude login visible"    bash -c "claude auth status | grep -E '\"loggedIn\"|subscriptionType'"
check "internet: anthropic api" bash -c "curl -sS -m 20 -o /dev/null -w 'http %{http_code}\n' https://api.anthropic.com/"
check "internet: claude.ai"     bash -c "curl -sS -m 20 -o /dev/null -w 'http %{http_code}\n' https://claude.ai/"
check "claude -p call"          bash -c "cd $REPO && timeout 180 claude -p 'Reply with exactly the text OK-FROM-CONDOR and nothing else.' --model haiku --max-turns 1 | tee /dev/stderr | grep -q OK-FROM-CONDOR"
check "python env + parquet"    bash -c "set +eu; source /cvmfs/sft.cern.ch/lcg/views/LCG_109/x86_64-el9-gcc14-opt/setup.sh >/dev/null 2>&1; source $HOME/venvs/itkprod-lcg109/bin/activate; cd $REPO && PYTHONPATH=src python3 -c 'import pandas as pd, itkprod.grading as g; print(len(pd.read_parquet(g.PARQUET, columns=[\"MODULE.serialNumber\"])), \"rows\")'"
echo "memory: $(free -g | awk '/Mem:/{print $2" GB total on node, "$7" GB available"}'); cgroup limit: $(cat /sys/fs/cgroup/memory.max 2>/dev/null || echo n/a)"
echo "cpus visible: $(nproc)"
rm -f /tmp/chk.$$
