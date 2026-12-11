#!/bin/bash
# run.sh LABEL PKG DECK MEMORY_BYTES PROGRAM [PKG_PROGRAM_SHA] [CAP_S] — run one cell
# from Legion (works for Part A probe cells and Part B variant cells alike).
#
#   PROGRAM          the program to serve: a path inside this worktree (scp'd up to
#                    /home/austinsr/loom-bench-20261210/probes/<LABEL>.loom) or an absolute
#                    path already on strix-play. Its sha is recorded from the file and
#                    re-verified on the APU after transfer, so a cell can never serve
#                    something other than the artifact the campaign derived.
#   PKG_PROGRAM_SHA  the sha PKG/program/llm.loom carries (the package's own program) —
#                    what cell.sh must restore the package to. Empty = record, don't check.
#
# After the remote cell finishes, the whole cell directory is copied back into
# work/partA/<LABEL>/ and the status summary is re-printed from the copy: the campaign
# record lives on NFS, not only on the GPU host (the failure mode the apu-kv-fp4-l2 lane
# documented — "an artifact in /tmp on a GPU host is one reboot from gone").
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
APU=austinsr@192.168.6.143
BASE=/home/austinsr/loom-bench-20261210
LABEL=${1:?LABEL}; PKG=${2:?PKG}; DECK=${3:?DECK}; MEM=${4:?MEM}
PROGRAM=${5:?PROGRAM}; PKG_PROG_SHA=${6:-}; CAP=${7:-600}

ssh -o StrictHostKeyChecking=no $APU "mkdir -p $BASE/probes" >/dev/null
scp -q -o StrictHostKeyChecking=no "$HERE/cell.sh" "$HERE/status_read.py" "$APU:$BASE/"

if [ -f "$PROGRAM" ]; then
  LOCAL_SHA=$(sha256sum "$PROGRAM" | cut -d" " -f1)
  REMOTE=$BASE/probes/$LABEL.loom
  if [ "$(ssh -o StrictHostKeyChecking=no $APU "[ -f $REMOTE ] && sha256sum $REMOTE | cut -d' ' -f1 || echo none")" != "$LOCAL_SHA" ]; then
    scp -q -o StrictHostKeyChecking=no "$PROGRAM" "$APU:$REMOTE"
    REMOTE_SHA=$(ssh -o StrictHostKeyChecking=no $APU "sha256sum $REMOTE | cut -d' ' -f1")
    [ "$REMOTE_SHA" = "$LOCAL_SHA" ] || { echo "run.sh: scp verify failed for $REMOTE"; exit 2; }
  fi
  PROG=$REMOTE
else
  PROG=$PROGRAM
fi
echo "run.sh $LABEL: serving program $PROG (sha $(ssh -o StrictHostKeyChecking=no $APU "sha256sum $PROG | cut -d' ' -f1"))"
echo "run.sh $LABEL: package $PKG program sha to restore ${PKG_PROG_SHA:-<read from package>}"

ssh -o StrictHostKeyChecking=no $APU \
  "bash $BASE/cell.sh '$LABEL' '$PKG' '$DECK' '$MEM' '$PROG' '${PKG_PROG_SHA:-}' '$CAP'" \
  | tee "$HERE/$LABEL.cell.stdout"

rm -rf "$HERE/$LABEL"
scp -q -r -o StrictHostKeyChecking=no "$APU:$BASE/$LABEL" "$HERE/$LABEL"
echo "run.sh $LABEL: copied back $(find "$HERE/$LABEL" -type f | wc -l) files to work/partA/$LABEL"
python3 "$HERE/status_read.py" "$HERE/$LABEL/status-final.json" --json > "$HERE/$LABEL.summary.json"
cat "$HERE/$LABEL.summary.json"
