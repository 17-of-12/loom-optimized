#!/usr/bin/env bash
# run_w12a.sh — W12-A expert-tap card window driver. Runs AS austinsr ON CASPER.
# Executes the pre-registered W11-B plan (tools/c2/refbase-20261215/
# w11b-expert-tap/PLAN.md) with ONE pre-authorized deviation, recorded here:
#
#   DEVIATION: the tap package is assembled as a SCRATCH package
#   ($W/pkg-tap) + a second drop-in, instead of patching the live package
#   files in place. Authorized by the dispatch ("you may run a second
#   drop-in or the same unit with a scratch package"). The live package is
#   NEVER modified; restore = remove the drop-in + restart, so even a
#   catastrophic driver failure leaves a one-command recovery. The plan's
#   Step-2 backup of the five program files + model.json is still taken and
#   verified (belt and braces), and the plan's Step-8 restore becomes a
#   sha-verification that the live files were never touched.
#
#   PROBE CORRECTION: the plan's Step-6 probe (512-token append -> expect a
#   magic row) cannot pass by design — the tap does not run on the prefill
#   path (t >= 64 takes the gemm branch; PLAN §1), and the tap kernel writes
#   nothing for t > 4. The probe is executed as the plan INTENDS it (bounded,
#   two attempts, then stop+restore): a 512-token session-creating append
#   (channel proof) followed by a single-token decode append (the row that
#   must carry magic 'EXPT', t=1, 48 visits, ids in [0,128)). Both parts are
#   recorded verbatim.
#
#   PARSER FIXES (run 1, 2026-12-16, verbatim from casper /v1/status +
#   journalctl; run-1 artifacts under work/run1-aborted/):
#     FIX-1: "model field 'max_tokens' does not apply to kind 'sequence'"
#            (configuration.c:570, code 3) -> max_tokens removed from deck.
#     FIX-2: "model field 'draft_depth' does not apply to kind 'sequence'"
#            (same site) -> draft_depth/continuation_epochs/
#            prefix_cache_capacity/admission_overtakes removed; deck reduced
#            to the proven e1dot4 sequence shape. draft0 semantics are
#            intrinsic to kind 'sequence' (no drafting; @llm_verify never
#            runs), so the PLAN's draft_depth-0 requirement is satisfied by
#            the kind itself.
#     FIX-3: run 2 rejected with the SAME draft_depth error on a deck that
#            contained no draft_depth -> the parser also validates the
#            selected preset's execution fields in model.json
#            (presets.sequence.execution.draft_depth removed in
#            assemble_tap_service_model.py; rows/context_capacity/
#            prefill_capacity passed the same parser in run 2). New
#            model.json sha 9aaead03...
#     FIX-4: run 3 (parse clean) failed registration with code 5
#            "unable to open file .../pkg-tap/program/service.loom" ->
#            service.loom moved into program/ (production layout).
#     FIX-5: run-3 dry-run of the FIXED layout reached compile phase and
#            failed: control.loom:406:1 PARSE/025 unexpected character —
#            the W11-B patcher's @prepare_request insertion used a lambda
#            re.sub replacement, so its "\g<lead>" group reference stayed
#            literal (pre-existing W11-B defect; pin 9537d2c5 was
#            unparseable; filed in REPORT.md). Lane copy of the patcher
#            fixed with mm.expand(); control sha re-pinned to 13cd2435...
#
# Phases: P0 preflight pins -> P1 step-0 pre-generation on production (4x33k,
# 256 tok, T=0, cached=0; one restart+retry allowed on PREFIX_CACHE_REFUSED)
# -> P1b teacher re-tokenization -> P2 tap package assembly (patcher +
# fail-closed service/model hunks; shas verified against the venus pins) ->
# P3 stop production -> P4 tap drop-in + start + bounded ready poll ->
# P5 bounded probe (2 attempts) -> P6 capture (4 sessions: 33k prompt in
# 4096-chunks + completion tokens one at a time; determinism replay of
# session 0) -> P7 restore + verify (trap on EVERY exit path).
set -Eeuo pipefail
W=/home/austinsr/wt/w12a-expert-window/work
BIN=$W/bin
SVC=loom-serve-gfx12
PORT=8402
PKG=/opt/loom/Inkling-2-Mini-fp8kv
DDIR=/etc/systemd/system/loom-serve-gfx12.service.d
PROD_DROPIN=$DDIR/10-variant.conf
TAP_DROPIN=$DDIR/10-w12a-tap.conf
DECK=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
TAP_DECK=$W/deck-tap-w12a.json
MODEL_PROD=inkling-4x192k-agent
MODEL_TAP=inkling-tap-w12a
PROMPTS=/home/austinsr/wt/w9a-combined-proddeck/work/prompts.json
WORKLOAD=$BIN/w6a_workload.py
LOG=$W/driver.log
TS=$(date -u +%Y%m%dT%H%M%SZ)
BACKUP=/home/austinsr/deploy/pre-w12a.$TS
RESTORED=0
MUTATED=0
STOP_REASON=""

# ---- pins (PLAN §6 + live-state record 2026-12-16) --------------------------
SHA_LLM_PROD=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
SHA_STORAGE=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
SHA_PREPARE=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
SHA_CONTROL=ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633
SHA_SERVICE=a390abcfc00a5cd0a2969751194f79bf064f8174d1ed045e985006a2cfd8832b
SHA_MODELJSON=00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607
SHA_DROPIN=7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
SHA_DECK=ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed
SHA_PATCHER=01c666ed03e994b3a1c88675507f33cac1a6904ea0004e7e392fe538e111b65c
SHA_TAP_LLM=af67361072fcbc008492b88133846b8195b3b60cbc274c72b4d005768d571739
SHA_TAP_STORAGE=c7ec05a30086f8303a7c7add4a6b9d24f20dfe069a9e1d5e5c433f1f252f9612
SHA_TAP_PREPARE=eb8f65bc272d6a304a92ce2eb8303606826e5956df0bb5ffff29107bc329d52f
SHA_TAP_CONTROL=13cd243577478470fc9ab300ec51ddc6c540c8c3b80e74997ad192bab2d600d9
SHA_TAP_SERVICE=b1c75c8e73e247da31266c75129bcfdb54f79f34e1766527727fd501185815f7
SHA_TAP_MODELJSON=9aaead0335a6fecbd07dd6d9f6738881e8aa274ad5b01f3d0c7960a24bc7d7f9
SHA_PROMPTS=9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c
SHA_WORKLOAD=6b142a9675ad94fd0ea64d321108633a167e00186d15730a5db72e0af892643d
SHA_TOKENIZER=a45fdc4e7e66a035de236d2694742fed5645327051caace5f8312013a879f9b1

ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
mark() { echo "=== $(ts) $*" | tee -a "$LOG"; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
gpu_state() {
  local vram faults pid
  vram=$( { rocm-smi -d 1 --showmeminfo vram 2>/dev/null || true; } | grep -m1 -oE 'Used Memory \(B\): [0-9]+' || true)
  faults=$(sudo -n dmesg 2>/dev/null | grep -c '0000:64:00.0.*page fault' || true)
  pid=$(systemctl show "$SVC" -p ExecMainPID --value)
  echo "$vram|$faults|$pid"
}
poll_ready() # <model|any> [timeout_s]
{
  local m=$1 t=${2:-900}
  if [ "$m" = "any" ]; then
    timeout 960 python3 "$BIN/registration_poll.py" --url "http://127.0.0.1:$PORT" --model-any --timeout "$t" --interval 5
  else
    timeout 960 python3 "$BIN/registration_poll.py" --url "http://127.0.0.1:$PORT" --model "$m" --timeout "$t" --interval 5
  fi
}
completion_check() # <model>
{
  python3 - "$PORT" "$1" <<'EOF'
import json, sys, urllib.request
port, model = sys.argv[1], sys.argv[2]
body = json.dumps({"model": model,
                   "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
                   "max_tokens": 12, "temperature": 1.0, "seed": 7}).encode()
req = urllib.request.Request("http://127.0.0.1:%s/v1/chat/completions" % port, data=body,
                             headers={"Content-Type": "application/json", "X-Loom-Model": model})
with urllib.request.urlopen(req, timeout=300) as r:
    code = r.status
    ev = json.loads(r.read())
m = ev["choices"][0]["message"]
text = (m.get("content") or m.get("reasoning_content") or "").strip()
if code != 200 or not text:
    sys.exit("completion code=%s text=%r" % (code, text[:40]))
print("completion ok (%s): %r" % (model, text[:60]))
EOF
}

restore_production() {
  [ "$RESTORED" = "1" ] && return 0
  if [ "$MUTATED" = "0" ]; then
    RESTORED=1
    mark "RESTORE: no mutation was made (failed before P1/P3) — production untouched, nothing to restore"
    return 0
  fi
  mark "RESTORE: removing tap drop-in, verifying live package untouched, restarting production"
  timeout 120 sudo -n systemctl stop "$SVC" || mark "RESTORE WARN: stop returned nonzero (unit may be down already)"
  timeout 30 sudo -n rm -f "$TAP_DROPIN" || mark "RESTORE CRITICAL: could not remove tap drop-in"
  local ddir_files
  ddir_files=$(ls -A "$DDIR" 2>/dev/null | tr '\n' ' ')
  mark "RESTORE: drop-in dir now: [$ddir_files]"
  [ "$(sha "$PROD_DROPIN")" = "$SHA_DROPIN" ] || mark "RESTORE CRITICAL: production drop-in sha changed: $(sha "$PROD_DROPIN")"
  [ "$(sha "$PKG/program/llm.loom")" = "$SHA_LLM_PROD" ] || mark "RESTORE CRITICAL: live llm.loom sha is NOT 534f6e73: $(sha "$PKG/program/llm.loom")"
  timeout 30 sudo -n systemctl daemon-reload || true
  timeout 600 sudo -n systemctl start "$SVC" || mark "RESTORE CRITICAL: start failed"
  if poll_ready any 900; then
    [ "$(systemctl is-active "$SVC")" = "active" ] || mark "RESTORE CRITICAL: unit not active"
    [ "$(sha "$PKG/program/llm.loom")" = "$SHA_LLM_PROD" ] || mark "RESTORE CRITICAL: llm sha wrong after restore"
    [ "$(sha "$PKG/program/prepare.loom")" = "$SHA_PREPARE" ] || mark "RESTORE CRITICAL: prepare sha wrong"
    [ "$(sha "$PKG/program/storage.loom")" = "$SHA_STORAGE" ] || mark "RESTORE CRITICAL: storage sha wrong"
    [ "$(sha "$PKG/program/control.loom")" = "$SHA_CONTROL" ] || mark "RESTORE CRITICAL: control sha wrong"
    [ "$(sha "$PKG/program/service.loom")" = "$SHA_SERVICE" ] || mark "RESTORE CRITICAL: service sha wrong"
    [ "$(sha "$PKG/model.json")" = "$SHA_MODELJSON" ] || mark "RESTORE CRITICAL: model.json sha wrong"
    local mid
    mid=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
    [ "$mid" = "$MODEL_PROD" ] || mark "RESTORE CRITICAL: model id $mid != $MODEL_PROD"
    completion_check "$MODEL_PROD" || mark "RESTORE CRITICAL: completion failed after restore"
    local strays; strays=$(ls "$PKG/program/"*.new 2>/dev/null || true)
    [ -z "$strays" ] || mark "RESTORE CRITICAL: stray .new files: $strays"
    local gs; gs=$(gpu_state)
    python3 - "$gs" "$SHA_DROPIN" "$(sha "$PROD_DROPIN")" "$(sha "$PKG/program/llm.loom")" \
        "$(sha "$PKG/program/prepare.loom")" "$(sha "$PKG/program/storage.loom")" \
        "$(sha "$PKG/program/control.loom")" "$(sha "$PKG/program/service.loom")" \
        "$(sha "$PKG/model.json")" "$(systemctl is-active "$SVC")" "$mid" "$STOP_REASON" \
        "$W/restore_receipt.json" "$(ts)" <<'EOF'
import json, sys
gs, dropin_pin, dropin_act, llm, prep, stor, ctl, svc, mj, unit, mid, reason, path, now = sys.argv[1:15]
vram, faults, pid = gs.split("|")
json.dump({
    "at": now, "stop_reason": reason or "completed",
    "unit_active": unit == "active", "model_id": mid,
    "dropin_sha_expected": dropin_pin, "dropin_sha_actual": dropin_act,
    "program_sha": llm, "prepare_sha": prep, "storage_sha": stor,
    "control_sha": ctl, "service_sha": svc, "model_json_sha": mj,
    "gpu": {"vram_used_B": vram, "gpu_page_faults_cum": int(faults), "ExecMainPID": int(pid or 0)},
}, open(path, "w"), indent=1)
print("restore receipt written: " + path)
EOF
    RESTORED=1
    mark "RESTORE VERIFIED: production active, program $SHA_LLM_PROD, model $mid"
  else
    mark "RESTORE CRITICAL: production not ready after restore — MANUAL INTERVENTION REQUIRED"
  fi
}
trap 'restore_production' EXIT
trap 'mark "DRIVER ERR line $LINENO: $BASH_COMMAND"; exit 1' ERR
trap 'mark "DRIVER received signal — halting"; exit 130' INT TERM

mkdir -p "$W/pregen/text" "$W/capture" "$W/pkg-src"
mark "=== W12-A driver start: $(ts) (pid $$), backup dir $BACKUP ==="

# ---- P0 preflight (read-only; any mismatch aborts before any mutation) ------
mark "P0 PREFLIGHT"
[ "$(systemctl is-active "$SVC")" = "active" ] || { STOP_REASON="preflight: unit not active"; exit 1; }
[ "$(sha "$PKG/program/llm.loom")" = "$SHA_LLM_PROD" ] || { STOP_REASON="preflight: llm.loom sha"; exit 1; }
[ "$(sha "$PKG/program/prepare.loom")" = "$SHA_PREPARE" ] || { STOP_REASON="preflight: prepare sha"; exit 1; }
[ "$(sha "$PKG/program/storage.loom")" = "$SHA_STORAGE" ] || { STOP_REASON="preflight: storage sha"; exit 1; }
[ "$(sha "$PKG/program/control.loom")" = "$SHA_CONTROL" ] || { STOP_REASON="preflight: control sha"; exit 1; }
[ "$(sha "$PKG/program/service.loom")" = "$SHA_SERVICE" ] || { STOP_REASON="preflight: service sha"; exit 1; }
[ "$(sha "$PKG/model.json")" = "$SHA_MODELJSON" ] || { STOP_REASON="preflight: model.json sha"; exit 1; }
[ "$(sha "$PROD_DROPIN")" = "$SHA_DROPIN" ] || { STOP_REASON="preflight: drop-in sha"; exit 1; }
[ "$(sha "$DECK")" = "$SHA_DECK" ] || { STOP_REASON="preflight: deck sha"; exit 1; }
[ "$(sha "$PROMPTS")" = "$SHA_PROMPTS" ] || { STOP_REASON="preflight: prompts sha"; exit 1; }
[ "$(sha "$WORKLOAD")" = "$SHA_WORKLOAD" ] || { STOP_REASON="preflight: workload sha"; exit 1; }
[ "$(sha "$PKG/tokenizer.json")" = "$SHA_TOKENIZER" ] || { STOP_REASON="preflight: tokenizer sha"; exit 1; }
[ "$(sha "$BIN/patch_expert_tap.py")" = "$SHA_PATCHER" ] || { STOP_REASON="preflight: patcher sha"; exit 1; }
ddir=$(ls -A "$DDIR" | tr '\n' ' ')
[ "$ddir" = "10-variant.conf 20-stop-timeout.conf " ] || { STOP_REASON="preflight: drop-in dir not in expected state: [$ddir]"; exit 1; }
strays=$(ls "$PKG/program/"*.new 2>/dev/null || true)
[ -z "$strays" ] || { STOP_REASON="preflight: stray .new files: $strays"; exit 1; }
MID0=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
[ "$MID0" = "$MODEL_PROD" ] || { STOP_REASON="preflight: model id $MID0"; exit 1; }
poll_ready any 120 || { STOP_REASON="preflight: production not ready"; exit 1; }
PRE_GPU=$(gpu_state)
mark "P0 OK: all pins match; model $MID0; gpu=[$PRE_GPU]; dropin dir [$ddir]"

# ---- P1 step-0 pre-generation on production (W8-A-style workload) -----------
mark "P1 PRE-GENERATION: 4 sessions x 33k prompt, 256 tokens, T=0, seed 7, cached=0"
PREG_RC=0
timeout 900 python3 "$WORKLOAD" pregen --model "$MODEL_PROD" \
  --prompts "$PROMPTS" --expect-sha "$SHA_PROMPTS" --nsess 4 \
  --max-new 256 --temperature 0.0 --seed 7 \
  --text-dir "$W/pregen/text" --out "$W/pregen/summary.json" \
  > "$W/pregen/stdout.txt" 2>&1 || PREG_RC=$?
if [ "$PREG_RC" != "0" ] && grep -q "PREFIX_CACHE_REFUSED" "$W/pregen/stdout.txt"; then
  mark "P1: PREFIX_CACHE_REFUSED — restarting production once (cold prefix cache) and retrying"
  MUTATED=1
  timeout 120 sudo -n systemctl stop "$SVC" || true
  timeout 30 sudo -n systemctl reset-failed "$SVC" || true
  timeout 600 sudo -n systemctl start "$SVC" || { STOP_REASON="pregen restart start failed"; exit 1; }
  poll_ready any 900 || { STOP_REASON="pregen restart not ready"; exit 1; }
  PREG_RC=0
  timeout 900 python3 "$WORKLOAD" pregen --model "$MODEL_PROD" \
    --prompts "$PROMPTS" --expect-sha "$SHA_PROMPTS" --nsess 4 \
    --max-new 256 --temperature 0.0 --seed 7 \
    --text-dir "$W/pregen/text" --out "$W/pregen/summary.json" \
    > "$W/pregen/stdout.txt" 2>&1 || PREG_RC=$?
fi
[ "$PREG_RC" = "0" ] || { STOP_REASON="pre-generation refused (see $W/pregen/stdout.txt)"; cat "$W/pregen/stdout.txt" | tee -a "$LOG"; exit 1; }
mark "P1 OK: pre-generation done"; tail -8 "$W/pregen/stdout.txt" | tee -a "$LOG"
{
  echo '{"record":"w12a-pregeneration","ts":"'$(ts)'","prompts_sha":"'"$SHA_PROMPTS"'",'
  echo '"workload_sha":"'"$SHA_WORKLOAD"'","summary_sha":"'$(sha "$W/pregen/summary.json")'",'
  echo '"text_files":{'
  for k in 0 1 2 3; do
    echo '"sess'"$k"'":{"content_sha":"'"$(sha "$W/pregen/text/pregen.sess$k.content.txt")"'","reason_sha":"'"$(sha "$W/pregen/text/pregen.sess$k.reason.txt")"'","content_bytes":'"$(wc -c < "$W/pregen/text/pregen.sess$k.content.txt")"',"reason_bytes":'"$(wc -c < "$W/pregen/text/pregen.sess$k.reason.txt")"'},'
  done
  echo '"prompt_bytes_sha_per_session":"in teacher.json (retokenize.py output)"}'
  echo '}'
} > "$W/pregen/record.json"
python3 -c "import json; json.load(open('$W/pregen/record.json'))" || mark "P1 WARN: record.json is not valid JSON (non-blocking)"

# ---- P1b teacher re-tokenization --------------------------------------------
mark "P1B RETOKENIZE (package tokenizer, sha pinned)"
/usr/bin/python3 "$BIN/retokenize.py" \
  --prompts "$PROMPTS" --text-dir "$W/pregen/text" \
  --tokenizer "$PKG/tokenizer.json" --label pregen \
  --out "$W/teacher.json" 2>&1 | tee -a "$LOG"
[ -s "$W/teacher.json" ] || { STOP_REASON="retokenize produced no teacher file"; exit 1; }

# ---- P2 backup + tap package assembly ---------------------------------------
mark "P2 BACKUP (plan Step 2: five program files + model.json)"
mkdir -p "$BACKUP"
for f in llm storage prepare control service; do cp "$PKG/program/$f.loom" "$BACKUP/"; done
cp "$PKG/model.json" "$BACKUP/"
( cd "$BACKUP" && sha256sum llm.loom storage.loom prepare.loom control.loom service.loom model.json > MANIFEST.sha256 )
( cd "$BACKUP" && sha256sum -c MANIFEST.sha256 ) || { STOP_REASON="backup sidecar check failed"; exit 1; }
mark "P2 backup OK: $BACKUP"

mark "P2 BUILD tap package (scratch; live package untouched)"
for f in llm storage prepare control; do cp "$PKG/program/$f.loom" "$W/pkg-src/base.$f.loom"; done
cp "$PKG/program/service.loom" "$W/pkg-src/service.loom.base"
cp "$PKG/model.json" "$W/pkg-src/model.json.base"
python3 "$BIN/patch_expert_tap.py" "$W/pkg-src" 2>&1 | tee -a "$LOG"
[ "$(sha "$W/pkg-src/llm.expert-tap.loom")" = "$SHA_TAP_LLM" ] || { STOP_REASON="patched llm sha != venus pin"; exit 1; }
[ "$(sha "$W/pkg-src/storage.expert-tap.loom")" = "$SHA_TAP_STORAGE" ] || { STOP_REASON="patched storage sha != venus pin"; exit 1; }
[ "$(sha "$W/pkg-src/prepare.expert-tap.loom")" = "$SHA_TAP_PREPARE" ] || { STOP_REASON="patched prepare sha != venus pin"; exit 1; }
[ "$(sha "$W/pkg-src/control.expert-tap.loom")" = "$SHA_TAP_CONTROL" ] || { STOP_REASON="patched control sha != venus pin"; exit 1; }
mkdir -p "$W/pkg-tap/program"
cp "$W/pkg-src/llm.expert-tap.loom" "$W/pkg-tap/program/llm.loom"
cp "$W/pkg-src/storage.expert-tap.loom" "$W/pkg-tap/program/storage.loom"
cp "$W/pkg-src/prepare.expert-tap.loom" "$W/pkg-tap/program/prepare.loom"
cp "$W/pkg-src/control.expert-tap.loom" "$W/pkg-tap/program/control.loom"
cp "$W/pkg-src/service.loom.base" "$W/pkg-tap/service.loom"
cp "$W/pkg-src/model.json.base" "$W/pkg-tap/model.json"
python3 "$BIN/assemble_tap_service_model.py" "$W/pkg-tap" 2>&1 | tee -a "$LOG"
[ "$(sha "$W/pkg-tap/service.loom")" = "$SHA_TAP_SERVICE" ] || { STOP_REASON="assembled service sha != rehearsal pin"; exit 1; }
[ "$(sha "$W/pkg-tap/model.json")" = "$SHA_TAP_MODELJSON" ] || { STOP_REASON="assembled model.json sha != rehearsal pin"; exit 1; }
# FIX-4 2026-12-16 (run 3, code 5): the server resolves service.loom under
# program/ ("unable to open file .../pkg-tap/program/service.loom ... No such
# file or directory"). Production layout: all five .loom files in program/.
mv "$W/pkg-tap/service.loom" "$W/pkg-tap/program/service.loom"
cp "$PKG/llm_config.json" "$W/pkg-tap/llm_config.json"
cp "$PKG/weights.loom" "$W/pkg-tap/weights.loom"
cp "$PKG/head_weights.loom" "$W/pkg-tap/head_weights.loom"
cp "$PKG/tokenizer.json" "$W/pkg-tap/tokenizer.json"
[ "$(sha "$W/pkg-tap/tokenizer.json")" = "$SHA_TOKENIZER" ] || { STOP_REASON="staged tokenizer sha"; exit 1; }
[ -e "$W/pkg-tap/parameter" ] || ln -s "$PKG/parameter" "$W/pkg-tap/parameter"
cat > "$TAP_DECK" <<EOF
{
 "name": "$MODEL_TAP",
 "model": {"path": "$W/pkg-tap/model.json", "preset": "sequence", "programs": "source"},
 "definition": {
   "kind": "sequence",
   "max_sessions": 1,
   "rows": 2,
   "context_capacity": 196608,
   "prefill_capacity": 4096,
   "options": {"notes": "W12-A expert-tap measurement deck (scratch package $W/pkg-tap; sequence service; W11-B PLAN Step 4). FIX-1/FIX-2 2026-12-16: max_tokens and draft_depth removed - SDK parser rejects them for kind 'sequence' (configuration.c:570); draft0 semantics intrinsic to kind sequence. Deck shape = proven e1dot4 sequence deck."}
 }
}
EOF
base_exec=$(sed -n 's/^ExecStart=//p' "$PROD_DROPIN" | grep -v '^[[:space:]]*$' | tail -1)
[ -n "$base_exec" ] || { STOP_REASON="cannot parse production ExecStart"; exit 1; }
tap_exec=$(echo "$base_exec" | sed -e "s|--model=[^ ]*|--model=$TAP_DECK|")
[ "$tap_exec" != "$base_exec" ] || { STOP_REASON="no --model substitution happened"; exit 1; }
{
  echo "[Service]"
  echo "ExecStart="
  echo "ExecStart=$tap_exec"
  echo "Restart=on-failure"
  echo "RestartSec=10"
} > "$W/10-w12a-tap.conf"
mark "P2 OK: tap package + deck + drop-in assembled (deck sha $(sha "$TAP_DECK"))"

# ---- P3 stop production ------------------------------------------------------
mark "P3 STOP production"
MUTATED=1
timeout 120 sudo -n systemctl stop "$SVC" || { STOP_REASON="stop failed"; exit 1; }
for i in $(seq 1 24); do
  [ "$(systemctl is-active "$SVC")" != "active" ] && break
  sleep 5
done
[ "$(systemctl is-active "$SVC")" != "active" ] || { STOP_REASON="unit still active after stop"; exit 1; }
STOP_GPU=$(gpu_state)
mark "P3 OK: unit down; gpu=[$STOP_GPU] (was [$PRE_GPU])"

# ---- P4 install tap drop-in + start ------------------------------------------
mark "P4 START tap arm"
timeout 30 sudo -n tee "$TAP_DROPIN" < "$W/10-w12a-tap.conf" > /dev/null || { STOP_REASON="drop-in install failed"; exit 1; }
[ "$(sha "$TAP_DROPIN")" = "$(sha "$W/10-w12a-tap.conf")" ] || { STOP_REASON="installed drop-in sha mismatch"; exit 1; }
timeout 30 sudo -n systemctl daemon-reload || { STOP_REASON="daemon-reload failed"; exit 1; }
timeout 600 sudo -n systemctl start "$SVC" || { STOP_REASON="tap start failed"; exit 1; }
if ! poll_ready "$MODEL_TAP" 900; then
  STOP_REASON="tap registration not ready / terminally rejected (poller output above)"
  exit 1
fi
MIDT=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
[ "$MIDT" = "$MODEL_TAP" ] || { STOP_REASON="tap model id $MIDT != $MODEL_TAP"; exit 1; }
mark "P4 OK: tap arm ready, model $MIDT"

# ---- P5 bounded probe (plan Step 6, probe-corrected; 2 attempts) -------------
mark "P5 PROBE"
PROBE_OK=0
for attempt in 1 2; do
  mark "P5 attempt $attempt"
  if timeout 600 python3 "$BIN/capture_tap.py" probe --url "http://127.0.0.1:$PORT" --model "$MODEL_TAP" --tokens 512 > "$W/probe-attempt$attempt.json" 2>&1; then
    PROBE_OK=1
    mark "P5 attempt $attempt OK"; break
  fi
  mark "P5 attempt $attempt FAILED (see $W/probe-attempt$attempt.json)"; tail -30 "$W/probe-attempt$attempt.json" | tee -a "$LOG"
done
[ "$PROBE_OK" = "1" ] || { STOP_REASON="probe failed twice (plan stop rule)"; exit 1; }

# ---- P6 capture ---------------------------------------------------------------
mark "P6 CAPTURE: 4 sessions (33k prompt in 4096-chunks + completion tokens one at a time)"
CAP_RC=0
timeout 2400 python3 "$BIN/capture_tap.py" capture \
  --url "http://127.0.0.1:$PORT" --model "$MODEL_TAP" \
  --teacher "$W/teacher.json" --out "$W/capture" --timeout 300 > "$W/capture.stdout" 2>&1 || CAP_RC=$?
tail -40 "$W/capture.stdout" | tee -a "$LOG"
[ "$CAP_RC" = "0" ] || { STOP_REASON="capture failed rc=$CAP_RC"; exit 1; }
mark "P6 capture done; determinism replay of session 0"
REPLAY_OK=0
if timeout 1200 python3 "$BIN/capture_tap.py" capture --replay \
    --url "http://127.0.0.1:$PORT" --model "$MODEL_TAP" \
    --teacher "$W/teacher.json" --out "$W/capture" --timeout 300 > "$W/replay.stdout" 2>&1; then
  REPLAY_OK=1
else
  mark "P6 replay attempt 1 failed — restarting the tap arm once and retrying"
  tail -20 "$W/replay.stdout" | tee -a "$LOG"
  timeout 120 sudo -n systemctl stop "$SVC" || true
  timeout 30 sudo -n systemctl reset-failed "$SVC" || true
  timeout 600 sudo -n systemctl start "$SVC" || true
  if poll_ready "$MODEL_TAP" 900; then
    if timeout 1200 python3 "$BIN/capture_tap.py" capture --replay \
        --url "http://127.0.0.1:$PORT" --model "$MODEL_TAP" \
        --teacher "$W/teacher.json" --out "$W/capture" --timeout 300 > "$W/replay.stdout" 2>&1; then
      REPLAY_OK=1
    fi
  fi
fi
[ "$REPLAY_OK" = "1" ] || echo '{"determinism":"UNVERIFIED","reason":"replay failed in-service and after one restart"}' > "$W/capture/replay-status.json"
mark "P6 done (replay_ok=$REPLAY_OK)"

STOP_REASON="window completed"
mark "=== capture complete; restoring production via trap ==="
exit 0
