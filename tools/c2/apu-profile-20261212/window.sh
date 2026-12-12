#!/bin/bash
# window.sh — the APU device-profiling window driver (lane bench9/profiling-20261212, L1).
#
# Runs ON strix-play. One job: serve the production deck with the HAL device-profiling flag
# from lean-kernel:docs/45-PROFILING-STACK.md Route B, prove a trace file is produced, run
# the workload the byte model models (4 rows x 196,608), restore production, verify.
#
#   window.sh preflight   read-only: host / units / deck / program / orchestrator checks,
#                         snapshot the two unit files (a backup is never overwritten), save
#                         the live /v1/status body as the "ready" fixture for the abort test.
#   window.sh aborttest   the C1 fail-fast proof: run the SHARED poller over saved status
#                         bodies (the real captured ready status + the synthetic C2 arm-B
#                         failed status) and record rc + wall for each. Touches nothing.
#   window.sh probe       the C2 probe-only rehearsal == the L1 SMOKE: render the profiling
#                         unit, restart, poll through the shared poller, ONE real completion,
#                         sample the trace file, restore, verify. (docs/45 open item 2 asked
#                         for exactly this: "Add --device_profiling_mode support to the window
#                         driver so a profiled run is one flag, and the restore path is
#                         unchanged".)
#   window.sh measure     serve -> one bounded 4x192K round -> restore -> verify.
#
# Every phase that writes a unit file installs an EXIT trap that restores the snapshot, so
# restore happens on success, on failure and on interrupt. Card discipline: the caller wraps
# every call in `timeout`; nothing in here waits unbounded (each wait is a bounded loop).
#
# The contract implemented: loom-optimized:docs/WINDOW-LOAD-REHEARSAL.md (C1 fail-fast,
# C2 rehearse, C3 one poller implementation). Evidence: $D/records/*.json + $D/logs/*.log.
set -uo pipefail

PHASE="${1:?usage: window.sh preflight|aborttest|probe|measure}"
D="${WD:-$HOME/apu-profile-20261212}"
HOST_WANT="strix-play"

SERVE_UNIT=/etc/systemd/system/loom-serve-apu.service
GUARD_UNIT=/etc/systemd/system/loom-pool-guard-apu.service
# systemd 261 resolves a *path* argument to show differently from the unit name (the path form
# answers ActiveState=inactive for a unit that is active) — query by name, read by path.
SERVE_NAME=loom-serve-apu.service
GUARD_NAME=loom-pool-guard-apu.service
URL=${URL:-http://127.0.0.1:8402}
MODEL=${MODEL:-inkling-apu-pool64-d3-rebased}
DECK=${DECK:-/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json}
DECK_SHA=${DECK_SHA:-6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07}
PROGRAM=${PROGRAM:-/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom}
PROGRAM_SHA=${PROGRAM_SHA:-c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3}

# The named instrument (docs/45 Route B; `loom-serve --help` omits it, libiree.so carries it).
PROFILE_MODE=${PROFILE_MODE:-executable-traces}
PROFILE_FLUSH_MS=${PROFILE_FLUSH_MS:-200}
PROBE_OUTPUT=${PROBE_OUTPUT:-/tmp/step.probe.irpf}      # the task names /tmp/step.irpf
MEASURE_OUTPUT=${MEASURE_OUTPUT:-/tmp/step.irpf}
PROBE_TIMEOUT=${PROBE_TIMEOUT:-900}

BACKUP_DIR=${BACKUP_DIR:-$HOME/deploy-backups}
LOCKFILE="${SERVE_DECK_LOCK:-$HOME/.serve-deck-loom-serve-apu.lock}"
POLL=${WINDOW_REGISTRATION_POLL:-$D/windowlib/registration_poll.py}
LABEL=bench9-prof
SERVE_LOG=/var/log/loom-serve-apu.log

log() { echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] $*"; }
now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# ---------------------------------------------------------------- lock + snapshot
take_lock() {
  [ "$(hostname)" = "$HOST_WANT" ] || { log "ABORT: not $HOST_WANT ($(hostname))"; exit 2; }
  exec 9>"$LOCKFILE" || { log "ABORT: cannot create lock $LOCKFILE"; exit 2; }
  flock -n 9 || { log "ABORT: another orchestrator holds $LOCKFILE"; exit 2; }
}

# A backup is never overwritten (serve_deck.sh rule); the ts is recorded so every phase of
# this window restores from the SAME snapshot it took.
snapshot() {
  mkdir -p "$D/records" "$D/logs" "$D/fixtures" "$D/bundle" "$BACKUP_DIR"
  local ts
  if [ -s "$D/.window-ts" ]; then
    ts=$(cat "$D/.window-ts")
  else
    ts=$(date -u +%Y%m%dT%H%M%SZ); echo "$ts" > "$D/.window-ts"
    sudo -n cat "$SERVE_UNIT" > "$BACKUP_DIR/loom-serve-apu.service.pre-$LABEL.$ts" || exit 2
    sudo -n cat "$GUARD_UNIT" > "$BACKUP_DIR/loom-pool-guard-apu.service.pre-$LABEL.$ts" || exit 2
    sudo -n chmod 644 "$BACKUP_DIR/loom-serve-apu.service.pre-$LABEL.$ts" \
                      "$BACKUP_DIR/loom-pool-guard-apu.service.pre-$LABEL.$ts"
    ( cd "$BACKUP_DIR" && sha256sum "loom-serve-apu.service.pre-$LABEL.$ts" \
        "loom-pool-guard-apu.service.pre-$LABEL.$ts" > "shas.pre-$LABEL.$ts" )
  fi
  SNAP_TS=$ts
  BK_SERVE="$BACKUP_DIR/loom-serve-apu.service.pre-$LABEL.$ts"
  BK_GUARD="$BACKUP_DIR/loom-pool-guard-apu.service.pre-$LABEL.$ts"
}

# ---------------------------------------------------------------- preflight (read-only)
preflight() {
  take_lock
  snapshot
  timeout 20 curl -s -m 15 "$URL/v1/status" > "$D/fixtures/status.ready.json" || {
    log "ABORT: /v1/status unreachable"; exit 1; }
  timeout 20 curl -s -o /dev/null -w '%{http_code}\n' -m 10 "$URL/health" > "$D/logs/healthz.txt" || true
  python3 - "$D/records/preflight.json" "$SERVE_UNIT" "$GUARD_UNIT" "$DECK" "$DECK_SHA" \
      "$PROGRAM" "$PROGRAM_SHA" "$POLL" "$MODEL" "$D/fixtures/status.ready.json" \
      "$D/logs/healthz.txt" "$SERVE_NAME" "$GUARD_NAME" <<'PY' || exit 1
import datetime, json, os, subprocess, sys
out, serve_u, guard_u, deck, deck_sha, prog, prog_sha, poll, model, status_f, health_f, SERVE, GUARD = sys.argv[1:]
def sh(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout.strip()
    except Exception:                                              # noqa: BLE001
        return ""
def sha(path):
    out = sh(["sha256sum", path])
    return out.split()[0] if out else None
doc = json.load(open(status_f))
entry = next((m for m in doc.get("data", []) if m.get("id") == model), None)
loom = (entry or {}).get("loom") or {}
r = {"rec": "preflight", "utc": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")}
r["hostname"] = sh(["hostname"])
r["units"] = {n: sh(["systemctl", "show", n, "-p", "ActiveState", "-p", "MainPID", "--value"]).split()
              for n in (SERVE, GUARD)}
r["unit_paths"] = {"serve": serve_u, "guard": guard_u}
r["serve_execstart"] = [l for l in open(serve_u).read().splitlines() if l.startswith("ExecStart=")]
r["guard_execstart"] = [l for l in open(guard_u).read().splitlines() if l.startswith("ExecStart=")]
r["serve_has_device_profiling"] = any("device_profiling" in l for l in r["serve_execstart"])
r["deck_path"] = deck; r["deck_sha256"] = sha(deck); r["deck_sha_ok"] = r["deck_sha256"] == deck_sha
r["program_path"] = prog; r["program_sha256"] = sha(prog)
r["program_sha_ok"] = r["program_sha256"] == prog_sha
r["poller_present"] = os.path.isfile(poll)
# Every other window driver family on this box, deliberately NOT matching this driver's own
# process (the single-orchestrator rule; apu-l2-bisect-20261204 restarted the same unit twice
# in one second and cost a GPU reset).
r["other_orchestrators"] = [l[:140] for l in sh(["bash", "-c",
    "pgrep -af 'spanwin_[bc]|run_window_c[12].sh|serve_deck\\.sh|serve-variant\\.sh|kl_arm_c1\\.sh|cell\\.sh'"
    ]).splitlines() if "pgrep" not in l]
r["healthz"] = open(health_f).read().strip()
r["model"] = model
r["registration"] = loom.get("registration")
r["compilation_errors"] = (loom.get("compilation") or {}).get("errors")
r["pass"] = bool(r["deck_sha_ok"] and r["program_sha_ok"] and r["poller_present"]
                 and not r["serve_has_device_profiling"]
                 and all(len(v) == 2 and v[0] == "active" for v in r["units"].values())
                 and r["healthz"] == "200" and r["registration"] == "ready"
                 and r["compilation_errors"] == 0)
json.dump(r, open(out, "w"), indent=1)
print(json.dumps(r, indent=1))
PY
}

# ---------------------------------------------------------------- abort test (contract C1)
# The same fixture pair the L4 lane certified (docs/WINDOW-LOAD-REHEARSAL.md §4): a TERMINAL
# registration (the C2 arm-B rejection block, code 12 buffer.alloca.init, preparation_duration_ns
# 4600189689) must return rc 10 in milliseconds — the old inline loop burned 921.7 s on it —
# and a ready status must return rc 0. Fixtures here are (a) the REAL status this window
# captured from the live service and (b) the documented synthetic arm-B body.
aborttest() {
  take_lock
  snapshot
  local t0 ms rc line
  : > "$D/logs/aborttest.txt"
  for f in failed ready; do
    local fx="$D/fixtures/status.$f.json"
    [ -s "$fx" ] || { log "ABORT: fixture $fx missing (run preflight)"; exit 2; }
    t0=$(date +%s%N)
    timeout 120 python3 "$POLL" --url "$URL" --model-any --timeout "$PROBE_TIMEOUT" \
        --status-file "$fx" > "$D/logs/poll-$f.txt" 2>&1
    rc=$?; ms=$(( ($(date +%s%N) - t0) / 1000000 ))
    line=$(head -1 "$D/logs/poll-$f.txt")
    echo "{\"fixture\":\"$f\",\"rc\":$rc,\"wall_ms\":$ms,\"probe_timeout_configured\":$PROBE_TIMEOUT,\"first_line\":$(python3 -c 'import json,sys;print(json.dumps(sys.argv[1][:200]))' "$line")}" >> "$D/logs/aborttest.txt"
  done
  cat "$D/logs/aborttest.txt"
  grep -q '{"fixture":"failed","rc":10' "$D/logs/aborttest.txt" || { log "ABORT: no fail-fast on the terminal status"; exit 1; }
  grep -q '{"fixture":"ready","rc":0'   "$D/logs/aborttest.txt" || { log "ABORT: ready status not accepted";        exit 1; }
  log "OK abort test: terminal -> rc 10 (fast), ready -> rc 0; neither waited out the ${PROBE_TIMEOUT}s timeout"
}

# ---------------------------------------------------------------- serve the profiling unit
# Render = the snapshot unit + the three profiling flags appended to ExecStart, everything
# else byte-for-byte. This is the flag-only variant serve_deck.sh cannot express (it copies
# the live ExecStart and only rewrites --model/--memory_bytes — the reason the flag leaked:
# investigation 916f0114 / tools/c2/apu-two-20261212/c2/records/live-unit-fix-20261212.md).
serve_prof() {                           # $1 = profiling output path, $2 = phase tag
  local out="$1" tag="$2" new t0 prc
  snapshot
  [ -s "$BK_SERVE" ] || { log "ABORT: no snapshot"; exit 2; }
  rm -f "$out"
  new=$(mktemp)
  python3 - "$BK_SERVE" "$new" "$PROFILE_MODE" "$out" "$PROFILE_FLUSH_MS" <<'PY' || { rm -f "$new"; exit 3; }
import re, sys
src, dst, mode, out, flush = sys.argv[1:6]
s = open(src).read()
s2, n = re.subn(r"(?m)^ExecStart=.*$", lambda m: m.group(0) +
                " --device_profiling_mode=%s --device_profiling_output=%s "
                "--device_profiling_flush_interval_ms=%s" % (mode, out, flush), s, count=1)
assert n == 1 and out in s2 and mode in s2, "serve ExecStart not rendered"
open(dst, "w").write(s2)
PY
  echo "--- rendered ExecStart:"; grep -E "^ExecStart=" "$new"
  t0=$(date +%s)
  sudo -n cp "$new" "$SERVE_UNIT" || { log "FAIL: install unit"; rm -f "$new"; return 3; }
  sudo -n chmod 644 "$SERVE_UNIT"
  sudo -n systemctl daemon-reload || { log "FAIL: daemon-reload"; rm -f "$new"; return 3; }
  sudo -n systemctl restart loom-serve-apu || { log "FAIL: systemctl restart loom-serve-apu"; rm -f "$new"; return 3; }
  sudo -n systemctl restart loom-pool-guard-apu >/dev/null 2>&1
  timeout $((PROBE_TIMEOUT + 120)) python3 "$POLL" --url "$URL" --model "$MODEL" \
      --timeout "$PROBE_TIMEOUT" --interval 3 > "$D/logs/poll.$tag.txt" 2>&1
  prc=$?
  echo "{\"rec\":\"serve\",\"phase\":\"$tag\",\"utc\":\"$(now)\",\"poll_rc\":$prc,\"ready_s\":$(( $(date +%s) - t0 ))," \
       "\"mode\":\"$PROFILE_MODE\",\"output\":\"$out\",\"flush_ms\":$PROFILE_FLUSH_MS}" > "$D/records/serve.$tag.json"
  cat "$D/logs/poll.$tag.txt"
  [ "$prc" = 0 ] || { log "FAILED: the profiled serve did not reach ready (poll rc=$prc)"; return 4; }
  rm -f "$new"
}

# one real completion (17 x 23 -> 391) + a trace-file sample (size/magic, twice, to prove
# the producer is writing while the service runs — a partial bundle is not yet parseable,
# finalization happens when the process exits)
probe_completion() {                     # $1 = tag  $2 = trace path
  local tag="$1" out="$2" ans s1 s2
  ans=$(timeout 620 python3 - "$MODEL" "$URL" <<'PY'
import json,sys,urllib.request
body={"model":sys.argv[1],"messages":[{"role":"user","content":"What is 17 x 23? Reply with only the number."}],
      "max_tokens":64,"temperature":0.0,"stream":False}
req=urllib.request.Request(sys.argv[2]+"/v1/chat/completions",data=json.dumps(body).encode(),
                           headers={"Content-Type":"application/json"})
d=json.load(urllib.request.urlopen(req,timeout=600))
print(((d.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
PY
) || { log "FAIL: completion probe errored on the profiled serve"; return 4; }
  echo "completion on the profiled serve: 17 x 23 -> '$ans'"
  s1=$(timeout 30 bash -c "stat -c 'size=%s mtime=%Y' '$out' 2>&1; od -An -c -N4 '$out' 2>/dev/null | head -1" || true)
  sleep 10
  s2=$(timeout 30 bash -c "stat -c 'size=%s mtime=%Y' '$out' 2>&1; od -An -c -N4 '$out' 2>/dev/null | head -1" || true)
  echo "trace $out"
  echo "  t1: $s1"
  echo "  t2: $s2"
  python3 - "$D/records/serve.$tag.json" "$ans" "$s1" "$s2" <<'PY'
import json, sys
rec = json.load(open(sys.argv[1]))
rec["completion_content"], rec["trace_sample_t1"], rec["trace_sample_t2"] = sys.argv[2:5]
json.dump(rec, open(sys.argv[1], "w"), indent=1)
PY
  case "$ans" in *391*) return 0 ;; *) log "FAIL: profiled serve did not answer 391"; return 4 ;; esac
}

# ---------------------------------------------------------------- restore + verify
restore() {
  [ -n "${BK_SERVE:-}" ] || return 0
  sudo -n cp "$BK_SERVE" "$SERVE_UNIT" || log "FAIL: restore serve unit"
  sudo -n cp "$BK_GUARD" "$GUARD_UNIT" || log "FAIL: restore guard unit"
  sudo -n systemctl daemon-reload
  sudo -n systemctl restart loom-serve-apu >/dev/null 2>&1
  sleep 20
  sudo -n systemctl restart loom-pool-guard-apu >/dev/null 2>&1
}

verify() {                                # $1 = tag
  local tag="$1" i ok=1
  for i in $(seq 1 60); do curl -fsS -m 3 "$URL/health" >/dev/null 2>&1 && break; sleep 3; done
  curl -fsS -m 3 "$URL/health" >/dev/null 2>&1 || ok=0
  {
    echo "=== verify $tag  $(now)"
    systemctl show loom-serve-apu.service -p ActiveState -p MainPID
    systemctl show loom-pool-guard-apu.service -p ActiveState -p MainPID
    echo "--- snapshot shas ($SNAP_TS) vs live"
    ( cd "$BACKUP_DIR" && sha256sum "loom-serve-apu.service.pre-$LABEL.$SNAP_TS" \
                                   "loom-pool-guard-apu.service.pre-$LABEL.$SNAP_TS" )
    sha256sum "$SERVE_UNIT" "$GUARD_UNIT"
    diff <(sudo -n cat "$SERVE_UNIT") "$BK_SERVE" >/dev/null \
      && echo "serve unit: IDENTICAL to snapshot" || { echo "serve unit: DIFFERS"; ok=0; }
    diff <(sudo -n cat "$GUARD_UNIT") "$BK_GUARD" >/dev/null \
      && echo "guard unit: IDENTICAL to snapshot" || { echo "guard unit: DIFFERS"; ok=0; }
    echo "device_profiling flags left in the serve unit: $(grep -c device_profiling "$SERVE_UNIT") (want 0)"
    [ "$(grep -c device_profiling "$SERVE_UNIT")" = "0" ] || ok=0
    echo "--- program sha"; sha256sum "$PROGRAM"
    [ "$(sha256sum "$PROGRAM" | cut -d' ' -f1)" = "$PROGRAM_SHA" ] || ok=0
    echo "--- deck sha"; sha256sum "$DECK"
    echo "--- device holder"; fuser -v /dev/dri/renderD128 2>&1 | head -3
    echo "--- /v1/models"; curl -s -m 10 "$URL/v1/models" | head -c 300; echo
    echo "--- /v1/status"
    curl -s -m 10 "$URL/v1/status" > "$D/logs/status.after-$tag.json" 2>/dev/null
    python3 - "$MODEL" "$D/logs/status.after-$tag.json" <<'PY' || ok=0
import json,sys
model, path = sys.argv[1], sys.argv[2]
d = json.load(open(path))
m = next((x for x in d.get("data", []) if x.get("id") == model), None)
L = (m or {}).get("loom") or {}; C = L.get("compilation") or {}
print("registration:", L.get("registration"), "ctx:", m.get("context_length"),
      "commands:", C.get("commands"), "kernels:", C.get("kernels"), "errors:", C.get("errors"))
assert L.get("registration") == "ready", "registration is not ready"
PY
    echo "--- completion probe"
    timeout 620 python3 - "$MODEL" "$URL" <<'PY' || ok=0
import json,sys,urllib.request
body={"model":sys.argv[1],"messages":[{"role":"user","content":"What is 17 x 23? Reply with only the number."}],
      "max_tokens":64,"temperature":0.0,"stream":False}
req=urllib.request.Request(sys.argv[2]+"/v1/chat/completions",data=json.dumps(body).encode(),
                           headers={"Content-Type":"application/json"})
d=json.load(urllib.request.urlopen(req,timeout=600))
c=((d.get("choices") or [{}])[0].get("message") or {}).get("content")
print("17 x 23 ->", repr(c))
assert "391" in (c or ""), "verify: no 391"
PY
  } > "$D/logs/verify.$tag.txt" 2>&1
  head -40 "$D/logs/verify.$tag.txt"
  [ "$ok" = 1 ] || { echo "VERIFY FAILED ($tag)"; return 5; }
  echo "VERIFY OK ($tag)"
}

journal_dump() {                          # $1 = tag — whatever the journal will give us
  timeout 30 journalctl -u loom-serve-apu --no-pager -n 120 --since "-90min" \
    > "$D/logs/journal.$1.txt" 2>&1 || echo "journalctl unavailable" > "$D/logs/journal.$1.txt"
}

finish() {                                # $1 = tag — restore then verify (success path)
  restore
  journal_dump "$1"
  verify "$1"
  RESTORED=1
}

# ---------------------------------------------------------------- phase dispatch
case "$PHASE" in
  preflight) preflight ;;
  aborttest) aborttest ;;
  probe)
    take_lock; snapshot
    trap 'rc=$?; [ -z "${RESTORED:-}" ] && restore; exit $rc' EXIT
    serve_prof "$PROBE_OUTPUT" probe || { log "RESULT: the profiling flag broke the serve — stopping here"; finish probe; exit 4; }
    probe_completion probe "$PROBE_OUTPUT" || { log "RESULT: served but the completion probe failed — stopping here"; finish probe; exit 4; }
    finish probe
    ;;
  measure)
    take_lock; snapshot
    trap 'rc=$?; [ -z "${RESTORED:-}" ] && restore; exit $rc' EXIT
    serve_prof "$MEASURE_OUTPUT" measure || { finish measure; exit 4; }
    timeout 4200 python3 "$D/capture.py" > "$D/logs/capture.log" 2>&1
    cp "$D/logs/capture.log" "$D/records/workload.measure.txt" || true
    restore; RESTORED=1
    # the bundle is finalised by the exiting process: archive it BEFORE verifying so a bad
    # bundle cannot be lost, then verify production.
    timeout 120 bash -c "mkdir -p '$D/bundle'; cp -f '$MEASURE_OUTPUT' '$D/bundle/step4x192k.irpf'; sha256sum '$D/bundle/step4x192k.irpf'" \
      > "$D/logs/bundle.measure.txt" 2>&1 || true
    cat "$D/logs/bundle.measure.txt"
    verify measure
    ;;
  *) echo "usage: window.sh preflight|aborttest|probe|measure"; exit 2 ;;
esac
