#!/usr/bin/env bash
# preflight.sh — verify every pinned value BEFORE the attnvar window.
# Runs AS austinsr ON CASPER. No service changes. Any mismatch REFUSES with a
# named error (fail closed): the window must not start on the wrong program,
# the wrong drop-in, or an unpinned harness. Order: setup_casper.sh,
# calibrate.py, then this script, then the smoke gate, then the window.
#
# This script finalizes pins.json: it verifies prompts.json against its
# recorded sha and stores the sha in pins.prompts_sha (the driver pins it).
set -Eeuo pipefail

W=/home/austinsr/wt/attnwin/work
PINS=$W/pins.json
SVC=loom-serve-gfx12
PORT=8402
MODEL_PROD=inkling-4x192k-agent
LIVE_PKG=/opt/loom/Inkling-2-Mini-fp8kv
DRAFT0=/home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf
SV=/home/austinsr/c2/serve-variant.sh

# Mission-critical pins (independent of pins.json; the single source of truth
# is PLAN.md).
SHA_STOCK=113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224
SHA_V1=eecaa2ddb47b4373dacb16e3abf05f1f96dcdaef893dd4c3277cc785fad4bae5
SHA_V2=9f9f0426a1bd3ea4db69a9206e006b8e2fe399bf7199bb5a9948170bf3102343
SHA_PREPARE=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
SHA_DRAFT0=50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516
SHA_PROD_DROPIN=7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
# Committed tooling (this directory, committed before the first measurement):
# preflight.sh and setup_casper.sh are not self-pinned (self-reference);
# their integrity is proven by scp-verification against the pre-measurement
# commit on the dispatch box (recorded in REPORT.md).
SHA_WORKLOAD=960dc56dc2d8f3198825f985a272b8454c5b64faf408f596d6f93311fcb9f713
SHA_DRIVER=3cde2a86a82e6932fa73c85ad04576a8d63afab6021b665ce5f59f947d2df253
SHA_CALIBRATE=f4955746b5d7afc9099c5917cb1393627ca4cc448b0fd499020ccba0b90b6453
SHA_ANALYZE=cd12f6276fdf1abe879b80bccb2b7282bcccbb7217a7f04b8851aa74437625e0

mkdir -p "$W"
LOG=$W/preflight.log
say() { echo "[preflight] $*" | tee -a "$LOG"; }
die() { echo "[preflight] REFUSING: $*" | tee -a "$LOG" >&2; exit 1; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
check() { [ "$2" = "$3" ] || die "$1 — expected $2, got $3"; say "ok: $1 = $3"; }
pin() { python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
for k in sys.argv[2].split("."):
    d = d[k]
print(d)' "$PINS" "$1"; }

say "=== preflight start: $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
[ -f "$PINS" ] || die "PINS_MISSING — run setup_casper.sh first"

# --- committed tooling (sha pinned to the pre-measurement commit) -------------
check "workload.py sha (committed)" "$SHA_WORKLOAD" "$(sha $W/bin/workload.py)"
check "run_window.sh sha (committed)" "$SHA_DRIVER" "$(sha $W/bin/run_window.sh)"
check "calibrate.py sha (committed)" "$SHA_CALIBRATE" "$(sha $W/bin/calibrate.py)"
check "analyze.py sha (committed)" "$SHA_ANALYZE" "$(sha $W/bin/analyze.py)"
check "pins.bin_sha.workload consistent" "$(sha $W/bin/workload.py)" "$(pin bin_sha.workload)"
check "pins.bin_sha.driver consistent" "$(sha $W/bin/run_window.sh)" "$(pin bin_sha.driver)"
check "pins.bin_sha.calibrate consistent" "$(sha $W/bin/calibrate.py)" "$(pin bin_sha.calibrate)"
check "pins.bin_sha.analyze consistent" "$(sha $W/bin/analyze.py)" "$(pin bin_sha.analyze)"

# --- service identity (production, pre-window) ---------------------------------
check "unit active" "active" "$(systemctl is-active "$SVC")"
check "current drop-in is production" "$SHA_PROD_DROPIN" "$(sha $DROPIN)"
check "production backup sha" "$SHA_PROD_DROPIN" "$(sha $W/backup/10-variant.conf)"
check "production backup sidecar" "$SHA_PROD_DROPIN" "$(head -1 $W/backup/10-variant.conf.sha256 | awk '{print $1}')"
check "pins.dropin_sha.PROD == production" "$SHA_PROD_DROPIN" "$(pin dropin_sha.PROD)"
check "live program sha" "$SHA_STOCK" "$(sha $LIVE_PKG/program/llm.loom)"
check "prepare.loom sha" "$SHA_PREPARE" "$(sha $LIVE_PKG/program/prepare.loom)"
check "draft0 deck sha" "$SHA_DRAFT0" "$(sha $DRAFT0)"

# --- arms ----------------------------------------------------------------------
check "A program (live) sha" "$SHA_STOCK" "$(pin program_sha.A)"
check "B program (scratch pkgs/B) sha" "$SHA_V1" "$(sha $W/pkgs/B/program/llm.loom)"
check "B program size" "5894310" "$(stat -c %s $W/pkgs/B/program/llm.loom)"
check "C program (scratch pkgs/C) sha" "$SHA_V2" "$(sha $W/pkgs/C/program/llm.loom)"
check "C program size" "5855509" "$(stat -c %s $W/pkgs/C/program/llm.loom)"
check "B doc model.path" "$W/pkgs/B/model.json" \
  "$(python3 -c 'import json; print(json.load(open("'"$W/docs/B-deploy.json"'"))["model"]["path"])')"
check "C doc model.path" "$W/pkgs/C/model.json" \
  "$(python3 -c 'import json; print(json.load(open("'"$W/docs/C-deploy.json"'"))["model"]["path"])')"
check "B doc draft_depth 0" "0" \
  "$(python3 -c 'import json; print(json.load(open("'"$W/docs/B-deploy.json"'"))["definition"]["draft_depth"])')"
check "C doc draft_depth 0" "0" \
  "$(python3 -c 'import json; print(json.load(open("'"$W/docs/C-deploy.json"'"))["definition"]["draft_depth"])')"
check "B doc context_capacity" "196608" \
  "$(python3 -c 'import json; print(json.load(open("'"$W/docs/B-deploy.json"'"))["definition"]["context_capacity"])')"
for a in A B C PROD; do
  check "dropin $a file sha == pins" "$(pin dropin_sha.$a)" "$(sha $W/dropins/dropin_$a.conf)"
done
check "dropin A model" "--model=$DRAFT0" "$(grep -oE -- '--model=[^ ]+' $W/dropins/dropin_A.conf)"
check "dropin B model" "--model=$W/docs/B-deploy.json" "$(grep -oE -- '--model=[^ ]+' $W/dropins/dropin_B.conf)"
check "dropin C model" "--model=$W/docs/C-deploy.json" "$(grep -oE -- '--model=[^ ]+' $W/dropins/dropin_C.conf)"

# --- serving identity (production) ---------------------------------------------
check "model id" "$MODEL_PROD" "$(curl -s "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')"

# --- prompts (calibrated before this script) -----------------------------------
[ -f "$W/prompts.json" ] || die "PROMPTS_MISSING — run calibrate.py first"
PROMPTS_SHA=$(sha $W/prompts.json)
python3 - "$PROMPTS_SHA" <<'EOF'
import json, sys
sha = sys.argv[1]
prompts = json.load(open("/home/austinsr/wt/attnwin/work/prompts.json"))
assert isinstance(prompts, list) and len(prompts) == 4
assert all(isinstance(p, str) and len(p) > 1000 for p in prompts)
assert len(set(prompts)) == 4
pins = json.load(open("/home/austinsr/wt/attnwin/work/pins.json"))
if "prompts_sha" in pins and pins["prompts_sha"] != sha:
    sys.exit("PROMPTS_SHA_CHANGED — %s already pinned to %s, refusing to re-pin"
             % (sys.argv[1], pins["prompts_sha"]))
pins["prompts_sha"] = sha
json.dump(pins, open("/home/austinsr/wt/attnwin/work/pins.json", "w"), indent=1)
EOF
check "prompts.json pinned" "$PROMPTS_SHA" "$(pin prompts_sha)"
say "recorded: prompts.json sha $PROMPTS_SHA (4 fixed prompts)"

# --- tooling selftests (hermetic, no card) --------------------------------------
OUT=$(python3 "$W/bin/workload.py" --selftest 2>&1) || die "workload selftest failed: $OUT"
echo "$OUT" | grep -q "selftest: PASS" || die "workload selftest did not PASS"
say "ok: workload.py selftest PASS"
OUT=$(python3 "$W/bin/analyze.py" --selftest 2>&1) || die "analyze selftest failed: $OUT"
echo "$OUT" | grep -q "selftest: PASS" || die "analyze selftest did not PASS"
say "ok: analyze.py selftest PASS"
OUT=$(bash "$SV" selftest 2>&1) || die "serve-variant selftest failed"
echo "$OUT" | grep -q "selftest: PASS" || die "serve-variant selftest did not PASS"
say "ok: serve-variant.sh selftest PASS"

# --- card state baseline ---------------------------------------------------------
MCLK=$(rocm-smi -d 1 --showclocks 2>/dev/null | grep -m1 -oE 'mclk clock level: [0-9]+: \([0-9]+Mhz\)' || echo "?")
TEMP=$(rocm-smi -d 1 --showtemp 2>/dev/null | grep -m1 -oE 'junction\) \(C\): [0-9]+' || echo "?")
VRAM=$(rocm-smi -d 1 --showmeminfo vram 2>/dev/null | grep -m1 -oE 'Used Memory \(B\): [0-9]+' || echo "?")
FAULTS=$(sudo -n dmesg 2>/dev/null | grep -c '0000:64:00.0.*page fault' || true)
say "recorded: mclk=$MCLK temp=$TEMP vram_used=$VRAM gpu_page_faults_cum=$FAULTS ExecMainPID=$(systemctl show $SVC -p ExecMainPID --value)"

# --- one real completion on production ------------------------------------------
COMP=$(python3 - "$PORT" "$MODEL_PROD" <<'EOF'
import json, sys, urllib.request
port, model = sys.argv[1], sys.argv[2]
body = json.dumps({"model": model,
                   "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
                   "max_tokens": 12, "temperature": 1.0, "seed": 7}).encode()
req = urllib.request.Request("http://127.0.0.1:%s/v1/chat/completions" % port,
                             data=body,
                             headers={"Content-Type": "application/json",
                                      "X-Loom-Model": model})
with urllib.request.urlopen(req, timeout=300) as r:
    ev = json.loads(r.read())
m = ev["choices"][0]["message"]
print((m.get("content") or m.get("reasoning_content") or "").strip()[:40])
EOF
)
[ -n "$COMP" ] || die "no completion text"
say "ok: completion: $COMP"

say "=== preflight PASS: $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
