#!/usr/bin/env bash
# soak_w18a.sh — W18-A trap-23 soak. Runs AS austinsr ON CASPER, AFTER deploy_w18a.sh.
# Pre-registered in w18a-deck-deploy/DEPLOY.md §5: two consecutive 4x33K/256/T=0/seed-7
# rounds, distinct derived salt per round at the FRONT (row 19 pattern + row 18
# correction; the harness REFUSES cached_tokens > 0), same server session, no restart
# between rounds. Any gate failure -> automatic rollback + exit nonzero.
# Gates: S3a dsum <= 25.63 s (W17-A arm A draft2 median 25.128 + 2%); S3b agg >= 155.0
# (below arm A's worst slot 159.85). Expected: near W17-A arm B medians 24.3445 / 167.5954.
set -Eeuo pipefail
W=/home/austinsr/wt/w18a-deck-deploy/work
W9=/home/austinsr/wt/w9a-combined-proddeck/work
SVC=loom-serve-gfx12
PORT=8402
PKG=/opt/loom/Inkling-2-Mini-fp8kv
SHA_PROG=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
SHA_DECK_TO=7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e
SHA_PROMPTS_33K=9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c
SHA_WORKLOAD=6b142a9675ad94fd0ea64d321108633a167e00186d15730a5db72e0af892643d
MODEL=inkling-4x192k-agent
DECK=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
DSUM_MAX=25.63  # S3a: W17-A arm A (draft2) dsum median 25.128 s + 2.0 %
AGG_MIN=155.0   # S3b: below W17-A arm A's worst observed slot (159.85)
mkdir -p "$W"/{bin,runs/text}
mark() { echo "[w18a-soak $(date -u +%Y-%m-%dT%H:%M:%SZ)] $*"; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
gpu_state() {
  local vram faults pid
  vram=$( { rocm-smi -d 1 --showmeminfo vram 2>/dev/null || true; } | grep -m1 -oE 'Used Memory \(B\): [0-9]+' || true)
  faults=$(sudo -n dmesg 2>/dev/null | grep -c '0000:64:00.0.*page fault' || true)
  pid=$(systemctl show "$SVC" -p ExecMainPID --value)
  echo "$vram|$faults|$pid"
}
registration() {
  curl -s -m 5 "http://127.0.0.1:$PORT/v1/status" 2>/dev/null | python3 -c '
import json,sys
try: d=json.load(sys.stdin)
except Exception: print("?"); raise SystemExit
print(((d.get("data") or [{}])[0].get("loom") or {}).get("registration") or "?")' 2>/dev/null || echo "?"
}
draft_counters() {
  curl -s -m 10 "http://127.0.0.1:$PORT/metrics" 2>/dev/null \
    | grep -E 'draft_proposed_tokens|draft_accepted_inputs' | tr '\n' ';' || true
}
needle() { # expects "391" in the answer text
  python3 - "$PORT" "$MODEL" <<'EOF'
import json, sys, urllib.request
port, model = sys.argv[1], sys.argv[2]
body = json.dumps({"model": model,
                   "messages": [{"role": "user",
                                 "content": "What is 17 x 23? Reply with just the number."}],
                   "max_tokens": 64, "temperature": 0.0, "seed": 7}).encode()
req = urllib.request.Request("http://127.0.0.1:%s/v1/chat/completions" % port, data=body,
                             headers={"Content-Type": "application/json", "X-Loom-Model": model})
with urllib.request.urlopen(req, timeout=300) as r:
    code = r.status
    ev = json.loads(r.read())
m = ev["choices"][0]["message"]
text = ((m.get("content") or "") + " " + (m.get("reasoning_content") or "")).strip()
if code != 200 or "391" not in text:
    sys.exit("needle probe FAILED code=%s text=%r" % (code, text[:80]))
print("needle ok (200): %r" % text[:60])
EOF
}
fail() { # <reason>
  mark "SOAK FAIL: $*"
  mark "invoking rollback_w18a.sh"
  local bk
  bk=$(python3 -c 'import json; print(json.load(open("'"$W"'/deploy_receipt.json"))["backup"])')
  if bash "$W/rollback_w18a.sh" "$bk"; then
    mark "rollback complete; service back on the pre-deploy deck"
  else
    mark "CRITICAL: rollback script failed — MANUAL INTERVENTION REQUIRED (backup at $bk)"
  fi
  exit 1
}

# ---- preflight -------------------------------------------------------------------
[ "$(systemctl is-active "$SVC")" = "active" ] || fail "unit not active"
[ "$(sha "$PKG/program/llm.loom")" = "$SHA_PROG" ] || fail "program sha != $SHA_PROG (deploy disturbed it?)"
[ "$(sha "$DECK")" = "$SHA_DECK_TO" ] || fail "deck sha != $SHA_DECK_TO (deploy did not land?)"
[ "$(sha "$W9/prompts.json")" = "$SHA_PROMPTS_33K" ] || fail "W9-A prompts.json sha mismatch"
cp "$W9/prompts.json" "$W/prompts_base.json"
cp "$W9/bin/w6a_workload.py" "$W/bin/w6a_workload.py" 2>/dev/null || cp /home/austinsr/wt/w17a-draft-ab/work/bin/w6a_workload.py "$W/bin/w6a_workload.py"
[ "$(sha "$W/prompts_base.json")" = "$SHA_PROMPTS_33K" ] || fail "prompts_base copy sha mismatch"
[ "$(sha "$W/bin/w6a_workload.py")" = "$SHA_WORKLOAD" ] || fail "w6a_workload.py copy sha mismatch"
BASE_PID=$(systemctl show "$SVC" -p ExecMainPID --value)
BASE_FAULTS=$(sudo -n dmesg 2>/dev/null | grep -c '0000:64:00.0.*page fault' || true)
draft_counters > "$W/draft_counters_soak_pre.txt" 2>/dev/null || true
mark "soak preflight OK: program $SHA_PROG, deck $SHA_DECK_TO, prompts $SHA_PROMPTS_33K, workload $SHA_WORKLOAD, pid $BASE_PID, faults $BASE_FAULTS, draft_counters=$(cat "$W/draft_counters_soak_pre.txt")"

# ---- two consecutive rounds -------------------------------------------------------
for R in 1 2; do
  SALTED=$W/prompts_r$R.json
  python3 - "$W/prompts_base.json" "$SALTED" "$R" <<'EOF'
import hashlib, json, sys
base_path, out_path, r = sys.argv[1], sys.argv[2], sys.argv[3]
salt = hashlib.sha256(("w18a-deploy-soak-20261216-round-" + r).encode()).hexdigest()[:12]
prompts = json.load(open(base_path))
assert len(prompts) == 4 and len(set(prompts)) == 4
salted = ["salt %s\n%s" % (salt, p) for p in prompts]
assert len(set(salted)) == 4
json.dump(salted, open(out_path, "w"))
print(salt, hashlib.sha256(open(out_path, "rb").read()).hexdigest())
EOF
  PSHA=$(sha "$SALTED")
  PRE_GPU=$(gpu_state)
  PRE_REG=$(registration)
  [ "$PRE_REG" = "ready" ] || fail "round $R: registration $PRE_REG != ready before round"
  mark "round $R: salted prompts sha $PSHA, pre-state reg=$PRE_REG gpu=[$PRE_GPU]"
  if ! timeout 1500 python3 "$W/bin/w6a_workload.py" "soak_r$R" \
       --model "$MODEL" --prompts "$SALTED" --expect-sha "$PSHA" \
       --max-new 256 --temperature 0.0 --seed 7 --nsess 4 \
       --text-dir "$W/runs/text" --out "$W/runs/soak_r$R.json"; then
    fail "round $R: workload refused or failed (rc nonzero) — see output above"
  fi
  # parse + gate the round
  python3 - "$W/runs/soak_r$R.json" "$DSUM_MAX" "$AGG_MIN" "$R" <<'EOF' || fail "round-gate arithmetic"
import json, sys
path, dmax, amin, r = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), sys.argv[4]
s = json.load(open(path))
rows = s["rows"]
assert len(rows) == 4, "round %s: %d sessions != 4" % (r, len(rows))
for row in rows:
    assert row.get("cached_tokens") == 0, "round %s: cached_tokens nonzero" % r
    assert row.get("tokens") == 256 or row.get("completion_tokens") == 256, \
        "round %s: session token count != 256" % r
dsum, agg = s["decode_time_sum"], s["aggregate_tok_s"]
print("round %s: dsum=%.3f (max %.2f)  agg=%.2f (min %.1f)  cached_all_zero=%s"
      % (r, dsum, dmax, agg, amin, s["cached_tokens_all_zero"]))
assert dsum <= dmax, "round %s: decode_time_sum %.3f > %.2f (S3a no-regression)" % (r, dsum, dmax)
assert agg >= amin, "round %s: aggregate_tok_s %.2f < %.1f (S3b)" % (r, agg, amin)
EOF
  POST_GPU=$(gpu_state)
  POST_REG=$(registration)
  [ "$POST_REG" = "ready" ] || fail "round $R: registration $POST_REG != ready after round"
  MIDR=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
  [ "$MIDR" = "$MODEL" ] || fail "round $R: model id $MIDR != $MODEL"
  needle || fail "round $R: needle probe failed"
  curl -s -m 10 "http://127.0.0.1:$PORT/v1/status" > "$W/status_soak_r$R.json" 2>/dev/null || true
  draft_counters > "$W/draft_counters_soak_r$R.txt" 2>/dev/null || true
  mark "round $R draft_counters=$(cat "$W/draft_counters_soak_r$R.txt")"
  PIDR=$(systemctl show "$SVC" -p ExecMainPID --value)
  [ "$PIDR" = "$BASE_PID" ] || fail "round $R: MainPID $PIDR != $BASE_PID (restart/crash between rounds, S5)"
  FAULTR=$(echo "$POST_GPU" | cut -d'|' -f2)
  DELTA=$((FAULTR - BASE_FAULTS))
  [ "$DELTA" -le 0 ] || fail "round $R: page-fault delta $DELTA > 0 (S4, trap 46)"
  mark "round $R OK: reg=$POST_REG model=$MIDR pid=$PIDR faults_delta=$DELTA gpu=[$POST_GPU]"
done

# ---- final state (S5) ----------------------------------------------------------------
[ "$(sha "$DECK")" = "$SHA_DECK_TO" ] || fail "final deck sha != $SHA_DECK_TO"
[ "$(sha "$PKG/program/llm.loom")" = "$SHA_PROG" ] || fail "final program sha != $SHA_PROG"
strays=$(ls "$PKG/program/"*.new 2>/dev/null || true)
[ -z "$strays" ] || fail "stray .new files: $strays"
FINAL_REG=$(registration)
[ "$FINAL_REG" = "ready" ] || fail "final registration $FINAL_REG != ready"
PIDF=$(systemctl show "$SVC" -p ExecMainPID --value)
FAULTSF=$(sudo -n dmesg 2>/dev/null | grep -c '0000:64:00.0.*page fault' || true)
python3 - "$W/runs/soak_r1.json" "$W/runs/soak_r2.json" "$BASE_PID" "$PIDF" "$BASE_FAULTS" "$FAULTSF" "$SHA_DECK_TO" "$SHA_PROG" "$W/soak.json" <<'EOF'
import json, sys, datetime
(r1p, r2p, pid0, pidf, f0, f1, deck, prog, out) = sys.argv[1:10]
r1, r2 = json.load(open(r1p)), json.load(open(r2p))
json.dump({"soaked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
           "deck_sha": deck, "program_sha_unchanged": prog,
           "gates": {"S3a_dsum_max": 25.63, "S3b_agg_min": 155.0,
                     "reference_w17a_armA_draft2": {"dsum_median": 25.128, "agg_median": 162.3678},
                     "reference_w17a_armB_draft0": {"dsum_median": 24.3445, "agg_median": 167.5954}},
           "rounds": [
               {"round": 1, "decode_time_sum": r1["decode_time_sum"],
                "aggregate_tok_s": r1["aggregate_tok_s"], "wall_s": r1["wall_s"],
                "prompts_sha": r1["prompts_sha"],
                "cached_tokens_all_zero": r1["cached_tokens_all_zero"]},
               {"round": 2, "decode_time_sum": r2["decode_time_sum"],
                "aggregate_tok_s": r2["aggregate_tok_s"], "wall_s": r2["wall_s"],
                "prompts_sha": r2["prompts_sha"],
                "cached_tokens_all_zero": r2["cached_tokens_all_zero"]}],
           "ExecMainPID_before": int(pid0), "ExecMainPID_after": int(pidf),
           "gpu_page_faults_before": int(f0), "gpu_page_faults_after": int(f1),
           "verdict": "SOAK_PASS"}, open(out, "w"), indent=1)
EOF
mark "SOAK_PASS — both rounds clean, receipt $W/soak.json"