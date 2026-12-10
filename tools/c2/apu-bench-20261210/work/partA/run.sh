#!/bin/bash
# run.sh LABEL PKG DECK MEMORY_BYTES PROGRAM [PROG_SHA] [CAP_S] — run one cell from Legion.
#
# PROGRAM is the program to serve, either a path inside this worktree (scp'd up to
# /home/austinsr/loom-bench-20261210/probes/<LABEL>.loom) or an absolute path already on
# strix-play. Its sha is required and re-verified on the APU before the cell starts, so a
# cell can never serve something other than the artifact the campaign recorded.
#
# After the remote cell finishes, the whole cell directory is copied back into
# work/partA/<LABEL>/ and the status summary is re-printed from the copied artifact — the
# campaign record is the copy on NFS, not a file that only exists on a laptop-host (the
# failure mode the apu-kv-fp4-l2 lane documented: "an artifact in /tmp on a GPU host is one
# reboot from gone").
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
APU=austinsr@192.168.6.143
BASE=/home/austinsr/loom-bench-20261210
LABEL=${1:?LABEL}; PKG=${2:?PKG}; DECK=${3:?DECK}; MEM=${4:?MEM}
PROGRAM=${5:?PROGRAM}; PROG_SHA=${6:-}; CAP=${7:-600}

ssh -o StrictHostKeyChecking=no $APU "mkdir -p $BASE/probes" >/dev/null
scp -q -o StrictHostKeyChecking=no "$HERE/cell.sh" "$HERE/status_read.py" "$APU:$BASE/"

if [ -f "$PROGRAM" ]; then
  REMOTE=$BASE/probes/$LABEL.loom
  want=$(sha256sum "$PROGRAM" | cut -d" " -f1)
  [ -n "$PROG_SHA" ] && [ "$want" != "$PROG_SHA" ] && { echo "run.sh: local $PROGRAM sha $want != $PROG_SHA"; exit 2; }
  cur=$(ssh -o StrictHostKeyChecking=no $APU "[ -f $REMOTE ] && sha256sum $REMOTE | cut -d' ' -f1 || echo none")
  if [ "$cur" != "$want" ]; then
    scp -q -o StrictHostKeyChecking=no "$PROGRAM" "$APU:$REMOTE"
    cur=$(ssh -o StrictHostKeyChecking=no $APU "sha256sum $REMOTE | cut -d' ' -f1")
    [ "$cur" = "$want" ] || { echo "run.sh: scp verify failed for $REMOTE"; exit 2; }
  fi
  REMOTE_PROG=$REMOTE
  SHA=$want
else
  REMOTE_PROG=$PROGRAM
  SHA=$(ssh -o StrictHostKeyChecking=no $APU "sha256sum $PROGRAM | cut -d' ' -f1")
  [ -n "$PROG_SHA" ] && [ "$SHA" != "$PROG_SHA" ] && { echo "run.sh: remote $PROGRAM sha $SHA != $PROG_SHA"; exit 2; }
fi
echo "run.sh $LABEL: program $REMOTE_PROG sha $SHA"

ssh -o StrictHostKeyChecking=no $APU "bash $BASE/cell.sh '$LABEL' '$PKG' '$DECK' '$MEM' '$REMOTE_PROG' '$SHA' '$CAP'" \
  | tee "$HERE/$LABEL.cell.stdout"

rm -rf "$HERE/$LABEL"
scp -q -r -o StrictHostKeyChecking=no "$APU:$BASE/$LABEL" "$HERE/$LABEL"
echo "run.sh $LABEL: copied back $(find "$HERE/$LABEL" -type f | wc -l) files to work/partA/$LABEL"
python3 "$HERE/status_read.py" "$HERE/$LABEL/status-final.json" --json > "$HERE/$LABEL.summary.json"
cat "$HERE/$LABEL.summary.json"
