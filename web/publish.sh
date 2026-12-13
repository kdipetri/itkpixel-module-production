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

# Fastest: XRootD (needs xrdcp, e.g. from the LCG view, plus a CERN Kerberos ticket) to a staging folder,
# then swap it in with renames on the /eos mount. The site switches over almost at once, and stale plots go away
# like rsync --delete. On the AF this takes ~2.5 min instead of ~22 min through the /eos mount, which only
# manages ~115 KB/s (2026-12-13). No ssh, so no lxplus 2FA.
XRD_HOST="root://eosuser.cern.ch"
if command -v xrdcp >/dev/null && klist -s 2>/dev/null && [[ -d "$REMOTE_DIR" && -w "$REMOTE_DIR" ]]; then
    stage="${REMOTE_DIR}/.staging_$(date +%Y%m%d_%H%M%S)"
    echo "Copying to ${stage} with xrdcp ..."
    for d in plots inventory; do
        # xrdcp -r creates <dest>/<dirname>, so copy into the staging folder itself (-> ${stage}/${d}/...)
        xrdcp -r -s --parallel 8 "${SCRIPT_DIR}/${d}" "${XRD_HOST}/${stage}/" 2>&1 | grep -v 'cert+key' || true
    done
    xrdcp -s -f "${SCRIPT_DIR}/index.html" "${XRD_HOST}/${stage}/index.html" 2>&1 | grep -v 'cert+key' || true
    for d in plots inventory; do
        if [[ -d "${stage}/${d}/${d}" ]]; then
            echo "unexpected layout ${stage}/${d}/${d}; live site left unchanged" >&2; exit 1
        fi
        n_src=$(find "${SCRIPT_DIR}/${d}" -type f | wc -l)
        n_dst=$(find "${stage}/${d}" -type f 2>/dev/null | wc -l)
        if [[ "$n_src" -ne "$n_dst" || ! -f "${stage}/index.html" ]]; then
            echo "xrdcp copy incomplete (${d}: ${n_dst} of ${n_src} files); live site left unchanged, staging kept at ${stage}" >&2
            exit 1
        fi
    done
    old="${REMOTE_DIR}/.old_$(date +%Y%m%d_%H%M%S)"
    mkdir -p "$old"
    for d in plots inventory; do
        [[ -e "${REMOTE_DIR}/${d}" ]] && mv "${REMOTE_DIR}/${d}" "${old}/${d}"
        mv "${stage}/${d}" "${REMOTE_DIR}/${d}"
    done
    [[ -e "${REMOTE_DIR}/index.html" ]] && mv "${REMOTE_DIR}/index.html" "${old}/index.html"
    mv "${stage}/index.html" "${REMOTE_DIR}/index.html"
    rm -rf "$old" "$stage"
    echo "Done (xrdcp). Site available at https://cern.ch/${REMOTE_USER}/moduleProduction"
    exit 0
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
