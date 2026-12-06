#!/bin/bash
# stage.sh - stage the apu-decode-idle-20261206 window onto strix-play ($HOME/apu-decode-idle-20261206).
# Local-only operations: scp of the window scripts + the 32k document; the benchmark kit is
# copied ON THE BOX from the sha-verified apu-bf-profile-20261206 staging (byte-identical kit,
# one documented deviation: warmup/prefill max_tokens 2 -> 4 for the hidden thinking preamble).
# window.py re-verifies the kit shas in its preflight before any unit is touched.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
HOST="austinsr@192.168.6.143"
export SSHPASS='n0t@g00d1!'
SSH="sshpass ssh -o StrictHostKeyChecking=no"
SCP="sshpass scp -o StrictHostKeyChecking=no"
BASE=$HOME/apu-decode-idle-20261206

$SSH $HOST "mkdir -p $BASE/data $BASE/logs $BASE/results $BASE/state"
$SCP "$HERE/window.py" "$HERE/rows32k.py" "$HOST:$BASE/"
$SCP /home/austinsr/.agents/skills/loom-benchmark/data/doc_32000.txt "$HOST:$BASE/data/"

$SSH $HOST "rm -rf $BASE/kit && cp -r $HOME/apu-bf-profile-20261206/kit $BASE/kit && \
  cd $BASE/kit/loom-benchmark/scripts && \
  sha256sum profile_requests.py profile_stats.py bench_common.py profile_families.json"

# sanity: the staged driver must be the kit's driver with exactly the documented deviation
$SSH $HOST "cat $BASE/kit/loom-benchmark/scripts/profile_requests.py" > /tmp/apu-di-kit.py
sed -e 's/else 4)}/else 2)}/' \
    -e 's/   # kit: 2; +2 hidden thinking preamble (NOTES)//' \
    -e 's/doc(n), 4)/doc(n), 2)/' \
    /tmp/apu-di-kit.py > /tmp/apu-di-kit-reverted.py
diff /home/austinsr/.agents/skills/loom-benchmark/scripts/profile_requests.py /tmp/apu-di-kit-reverted.py
# (no output = the only deviation is the documented 2 -> 4 max_tokens lines)
echo "staged: $BASE (window.py, rows32k.py, data/doc_32000.txt, kit/)"
