#!/usr/bin/env bash
set -euo pipefail

REMOTE_USER="kdipetri"
REMOTE_HOST="lxplus.cern.ch"
REMOTE_DIR="/eos/user/k/kdipetri/www/moduleProduction"
REMOTE="${REMOTE_USER}@${REMOTE_HOST}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"   # = web/

# --delete would wipe the live plots if the site has not been built on this checkout
if [[ -z "$(ls -A "${SCRIPT_DIR}/plots" 2>/dev/null)" ]]; then
    echo "web/plots/ is empty: run 'make website' before publishing." >&2
    exit 1
fi

# On a machine with /eos/user mounted (lxplus, UChicago AF): copy directly, no ssh needed.
if [[ -d "$REMOTE_DIR" && -w "$REMOTE_DIR" ]]; then
    echo "Copying to ${REMOTE_DIR} (local EOS mount) ..."
    mkdir -p "${REMOTE_DIR}/plots" "${REMOTE_DIR}/inventory"
    rsync -rt --info=stats1 "${SCRIPT_DIR}/index.html" "${REMOTE_DIR}/"
    rsync -rt --info=stats1 --delete "${SCRIPT_DIR}/plots/" "${REMOTE_DIR}/plots/"
    rsync -rt --info=stats1 --delete "${SCRIPT_DIR}/inventory/" "${REMOTE_DIR}/inventory/"
    echo "Done. Site available at https://cern.ch/${REMOTE_USER}/moduleProduction"
    exit 0
fi

# shared socket — all operations reuse a single authenticated connection
SOCKET="/tmp/ssh-mux-${REMOTE_USER}-lxplus"

cleanup() {
    ssh -O exit -S "$SOCKET" "$REMOTE" 2>/dev/null || true
}
trap cleanup EXIT

echo "Connecting to ${REMOTE} ..."
ssh -fNM -S "$SOCKET" -o ControlPersist=120 -o ServerAliveInterval=15 "$REMOTE"

# web/ is the site: index.html + plots/ + inventory/ (built by `make website`)
ssh -S "$SOCKET" "$REMOTE" "mkdir -p ${REMOTE_DIR}/plots ${REMOTE_DIR}/inventory"

rsync -az --progress -e "ssh -S $SOCKET" \
    "${SCRIPT_DIR}/index.html" \
    "${REMOTE}:${REMOTE_DIR}/"

rsync -az --progress --delete -e "ssh -S $SOCKET" \
    "${SCRIPT_DIR}/plots/" \
    "${REMOTE}:${REMOTE_DIR}/plots/"

rsync -az --progress --delete -e "ssh -S $SOCKET" \
    "${SCRIPT_DIR}/inventory/" \
    "${REMOTE}:${REMOTE_DIR}/inventory/"

echo "Done. Site available at https://cern.ch/${REMOTE_USER}/moduleProduction"
