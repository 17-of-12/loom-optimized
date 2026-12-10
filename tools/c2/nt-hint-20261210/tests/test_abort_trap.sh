#!/usr/bin/env bash
# tests/test_abort_trap.sh — prove the window restores production on every exit path.
#
# Simulated mode (default): run the window's real code path on one dry-run block, send it
# SIGINT, and require (a) exit 130 (the shell's SIGINT convention) and (b) that the restore
# ran. This is the cheap, always-runnable form of the test.
#
# Live mode (LOOM_TEST_LIVE=1): do the same against the card — deploy, one real rep, then
# interrupt — and afterwards verify the service really serves the pre-registered production
# program (sha + /v1/models + one completion), i.e. the trap did not merely print a line.
set -u
set -m                                # job control: SIGINT reaches the child
HERE="$(cd "$(dirname "$0")" && pwd)"
CAMPAIGN="$(dirname "$HERE")"
WINDOW="$HERE/../work/harness/window.sh"
DEPLOY="$HERE/../work/harness/deploy_program.py"
FAILED=0
note() { printf '%s\n' "$*"; }
fail() { printf 'FAIL: %s\n' "$*"; FAILED=1; }

if [[ "${LOOM_TEST_LIVE:-0}" == "1" ]]; then
  log="$(mktemp)"; rounds="$(mktemp)"
  # the live run writes into the real results dir; snapshot it so the test leaves no trace
  cp "$CAMPAIGN/results/rounds.jsonl" "$rounds" 2>/dev/null || : > "$rounds"
  bash "$WINDOW" --blocks A1 --reps 1 >"$log" 2>&1 &
  pid=$!
  sleep 45
  kill -INT "$pid" 2>/dev/null; wait "$pid"; rc=$?
  [[ "$rc" == 130 ]] || fail "live window exited $rc, expected 130"
  python3 "$DEPLOY" verify --quiet >/dev/null 2>&1 || fail "post-abort verify failed"
  last="$(tail -n1 "$CAMPAIGN/work/deploys.jsonl" 2>/dev/null)"
  [[ "$last" == *'"action": "restore"'* ]] || fail "last deploy-log entry is not a restore"
  cp "$rounds" "$CAMPAIGN/results/rounds.jsonl"       # discard the interrupted block's rows
  rm -f "$log" "$rounds"
else
  tmp="$(mktemp -d)"
  mkdir -p "$tmp/work/harness" "$tmp/results"
  cp "$WINDOW" "$tmp/work/harness/window.sh"
  cp "$HERE/../work/harness/run_block.py" "$tmp/work/harness/run_block.py" 2>/dev/null || :
  cp "$HERE/../work/harness/deploy_program.py" "$tmp/work/harness/deploy_program.py"
  out="$tmp/run.log"
  LOOM_STEP_DELAY=3 bash "$tmp/work/harness/window.sh" --blocks A1 --reps 1 --dry-run \
      >"$out" 2>&1 &
  pid=$!
  sleep 1
  kill -INT "$pid" 2>/dev/null
  wait "$pid"; rc=$?
  [[ "$rc" == 130 ]] || fail "window exited $rc on SIGINT, expected 130"
  grep -q "restore: dry-run (would run" "$out" || fail "the trap did not run the restore: $out"
  # and the normal (non-interrupted) path must also restore exactly once
  : >"$out"
  bash "$tmp/work/harness/window.sh" --blocks A1 --reps 1 --dry-run >"$out" 2>&1
  rc=$?
  [[ "$rc" == 0 ]] || fail "clean window run exited $rc"
  [[ "$(grep -c 'restore: dry-run' "$out")" == 1 ]] || fail "restore did not run exactly once"
  rm -rf "$tmp"
fi

[[ "$FAILED" == 0 ]] && echo "tests/test_abort_trap.sh: PASS"
exit "$FAILED"
