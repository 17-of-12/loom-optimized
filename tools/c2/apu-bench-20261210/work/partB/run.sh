#!/bin/bash
# run.sh MODE [BASE] [ROUNDS_FILE] — drive a Part B window on strix-play from the worktree.
#
#   abort  the trap 29 abort test: start the window, SIGTERM it mid-round, show the trap's
#          restore line and the sha read back from the live package.
#   gemm|gdn|both   the pre-registered window, run in the background so the ssh session
#          stays short; progress is polled out of rounds.<mode>.jsonl.
#
# Everything staged on the APU lives under $BASE (default /home/austinsr/loom-bench-20261210)
# and every artefact is copied back to the worktree — nothing lives only on the GPU host.
set -u
HOST=${HOST:-austinsr@192.168.6.143}
SSH="ssh -o StrictHostKeyChecking=no -o ConnectTimeout=10 $HOST"
MODE=${1:?abort|gemm|gdn|both}
LOCAL=$(cd "$(dirname "$0")/../.." && pwd)          # .../apu-bench-20261210
RLAB=$([ "$MODE" = abort ] && echo abort || echo "$MODE")
LOCAL_DIR=$LOCAL/work/partB
REMOTE_BASE=${2:-/home/austinsr/loom-bench-20261210}
set -e
mkdir -p "$LOCAL_DIR"
# registration + probe + programs (programs come from work/variants; the baseline is fetched
# from the live package only if it is not already staged and matches the registered sha)
$SSH "mkdir -p $REMOTE_BASE/prog $REMOTE_BASE/partB"
cat "$LOCAL/work/partB/preregistration.json" | $SSH "cat > $REMOTE_BASE/preregistration.json"
cat "$LOCAL/work/partB/probe.py"        | $SSH "cat > $REMOTE_BASE/probe.py"
cat "$LOCAL/work/partB/probe-spec.json" | $SSH "cat > $REMOTE_BASE/probe-spec.json"
# the baseline is staged from the live package only when the live package really is the
# registered baseline — never snapshot a program that is mid-window someone else's.
$SSH "test -f $REMOTE_BASE/prog/base.loom || { \
  sha=\$(sha256sum /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom | cut -d' ' -f1); \
  want=\$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))[\"baseline\"][\"program_sha\"])' $REMOTE_BASE/preregistration.json); \
  [ \"\$sha\" = \"\$want\" ] || { echo \"run.sh: live program sha \$sha != registered baseline \$want — refusing to stage\"; exit 3; }; \
  umask 022; sudo -n install -m 644 -o austinsr /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom $REMOTE_BASE/prog/base.loom; }"
for v in gemm gdn; do
  cat "$LOCAL/work/variants/llm.$v.loom" | $SSH "cat > $REMOTE_BASE/prog/$v.loom"
done
cat "$LOCAL/work/partB/window.sh" | $SSH "cat > $REMOTE_BASE/window.sh; chmod +x $REMOTE_BASE/window.sh"
$SSH "cd $REMOTE_BASE && sha256sum preregistration.json probe.py probe-spec.json prog/*.loom" \
  | tee "$LOCAL_DIR/stage-remote-$RLAB.txt" | sed -e "s|$REMOTE_BASE/||"

if [ "$MODE" = abort ]; then
  # start the window, let it complete the base cycle, then SIGTERM it and read the trap output
  $SSH "cd $REMOTE_BASE && rm -f partB/window.log partB/rounds.abort.jsonl; \
         setsid nohup bash window.sh abort $REMOTE_BASE > partB/window.abort.out 2>&1 < /dev/null & \
         echo \$! > partB/window.abort.pid"
  sleep 8
  for i in $(seq 1 40); do
    n=$($SSH "wc -l < $REMOTE_BASE/partB/rounds.abort.jsonl 2>/dev/null || echo 0" | tr -d '[:space:]')
    [ "${n:-0}" -ge 1 ] && break
    sleep 3
  done
  say_kill=$($SSH "cat $REMOTE_BASE/partB/window.abort.pid")
  $SSH "kill -TERM $say_kill" | tee "$LOCAL_DIR/abort-test.log"
  for i in $(seq 1 240); do
    $SSH "pgrep -F $REMOTE_BASE/partB/window.abort.pid >/dev/null 2>&1" || break
    sleep 3
  done
  $SSH "cat $REMOTE_BASE/partB/window.log" >> "$LOCAL_DIR/abort-test.log"
  $SSH "sha256sum /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom; \
        systemctl is-active loom-serve-apu; systemctl is-active loom-pool-guard-apu; \
        curl -fsS -m 5 http://127.0.0.1:8402/v1/models" >> "$LOCAL_DIR/abort-test.log" 2>&1
  cat "$LOCAL_DIR/abort-test.log"
  exit 0
fi

$SSH "cd $REMOTE_BASE && rm -f partB/window.log partB/rounds.$RLAB.jsonl; \
       setsid nohup bash window.sh $MODE $REMOTE_BASE > partB/window.out 2>&1 < /dev/null & \
       echo \$! > partB/window.pid"
echo "started window $MODE pid=$($SSH 'cat '"$REMOTE_BASE"'/partB/window.pid')"
