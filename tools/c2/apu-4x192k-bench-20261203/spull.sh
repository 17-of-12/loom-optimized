#!/bin/sh
# spull.sh — reach strix-play from this box the way that actually works here, extracted from what
# this window had to redo three times.
#
#   ./spull.sh 'hostname; date -u +%FT%TZ'               # run a command on the box
#   ./spull.sh -p apu-4x192k-20261203/requests.jsonl data/   # copy that file into ./data
#   ./spull.sh -p a.jsonl b.txt out/                     # several files (last argument = dest)
#
# Why a script exists at all:
#   * `ssh strix-play` does not resolve from this box (there is no `strix-play` entry in
#     /etc/hosts or ~/.ssh/config here — the alias lives on open-terminal) and 192.168.6.117 is
#     unreachable ("No route to host", verified 2026-12-03). The working address is
#     192.168.6.143, the one documented in tools/c2/apu-concurrency-20261203/REPORT.md.
#   * `ssh` there needs the shared control master ($HOME/.ssh/cm-strix-play), otherwise every
#     command pays a fresh handshake (the host rate-limits new sessions).
#   * `scp`, in contrast, *fails* with that ControlPath ("hostname contains invalid characters")
#     and must be run without it. Two commands, two different flag sets — exactly the thing that
#     gets re-derived every session without a file to point at.
#
# Override HOST / USER_ / CM from the environment to aim it at another box.
set -eu

HOST="${HOST:-192.168.6.143}"
USER_="${USER_:-austinsr}"
CM="${CM:-$HOME/.ssh/cm-strix-play}"

usage() {
    echo "usage: $0 'remote command on $HOST'" >&2
    echo "       $0 -p REMOTE_REL_PATH [...] LOCAL_DIR   (remote paths relative to \$HOME; last argument is the local dir)" >&2
    exit 2
}

if [ "${1:-}" = "-p" ]; then
    shift
    [ $# -ge 2 ] || usage
    files=""
    dest=""
    for arg in "$@"; do
        [ -n "$dest" ] && files="$files $dest"
        dest="$arg"
    done
    [ -n "$files" ] || usage
    [ -d "$dest" ] || mkdir -p "$dest"
    for f in $files; do
        # scp gets no ControlPath: it rejects the master socket path as a hostname
        scp -q -o BatchMode=yes -o ConnectTimeout=20 "$USER_@$HOST:$f" "$dest/" \
            || { echo "spull: scp failed for $f" >&2; exit 1; }
        echo "pulled $f -> $dest/"
    done
    exit 0
fi

[ $# -ge 1 ] || usage
exec ssh -o BatchMode=yes -o ConnectTimeout=20 -o ControlPath="$CM" "$USER_@$HOST" "$@"
