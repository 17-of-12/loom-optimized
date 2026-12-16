# RUN-SHEET — W17-C cache-capacity ablation window (staged by W18-B, card-free)

Executor: the card lane, on casper, one `loom-serve` per device, serialized. Every command below
is bounded (`timeout`); every pin is read back and compared — mismatch ⇒ stop with the named
error. This sheet implements `../w17c-hb-determinism/PLAN.md` **as amended by `ADDENDUM.md`**
(D1 deck staging, D3 cap-0 rejection path, D4 mkdir, D5 scan-probe placement, D6 scan scorer,
D7 S1 gate, D8 timing). No pre-registered rule is changed here.

Constants (casper):

```
UNIT=loom-serve-gfx12
PKG=/opt/loom/Inkling-2-Mini-fp8kv
DDIR=/etc/systemd/system/loom-serve-gfx12.service.d
DEVICE=amdgpu://GPU-df296ae94fa9916a
PORT=8402
MODEL_ID=inkling-4x192k-agent          # name field is identical in every staged deck
WORK=/home/austinsr/w18b-$(date -u +%Y%m%dT%H%M%SZ)
LIVE_DECK=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json   # NEVER written
```

Package pins (production, `w15a-gates-window/bin/window.sh`):
`llm.loom 534f6e73…`, `prepare.loom 3a111c8a…`, `control.loom ebe653e0…`,
`service.loom a390abcf…`, `storage.loom 5133094f…`, `model.json 00c66e64…`.

## 0. Staging (venus → casper)

```
# venus side — all sources exist and are sha-verified (w17c artifacts.sha256: 18/18 OK)
SRC=/home/user/projects/loom-optimized/tools/c2/refbase-20261215
STAGE=$SRC/w18b-det-ablation-stage
ssh austinsr@192.168.4.15 "mkdir -p $WORK/{stage,decks,dd,log,records,backup,armA,armB,scan,hb,s1}"
scp $SRC/w8a-combined/build/casper-deployed.w8a-combined.loom \
    $STAGE/decks/deckA-draft2-ab5de9d3.json $STAGE/decks/deckA-draft0-7581042b.json \
    $STAGE/decks/deckB-draft2-cap0.json     $STAGE/decks/deckB-draft0-cap0.json \
    $SRC/w17c-hb-determinism/casper-deployed.w17c-hb.loom \
    $SRC/w9a-combined-proddeck/bin/w6a_workload.py \
    $SRC/w11a-determinism-a/bin/fingerprint_gate.py \
    $SRC/w17c-hb-determinism/bin/ablation_decision.py \
    $STAGE/bin/scan_score.py \
    /home/user/projects/loom-optimized/tools/c2/windowlib/registration_poll.py \
    $SRC/w10a-deploy/evidence/casper-work/prompts_base.json \
    $SRC/w15a-gates-window/bin/s1-prompts.json \
    austinsr@192.168.4.15:$WORK/stage/
```

Expected shas (all verified on venus at staging time, `evidence/staged-shas.txt`):

| file | sha256 |
|---|---|
| `casper-deployed.w8a-combined.loom` (prod program) | `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` |
| `casper-deployed.w17c-hb.loom` (H-B candidate) | `0a080d3553e0f6b83c1c6e160c80e9f60659b3bb2397d4b0a550c939a02e369c` |
| `deckA-draft2-ab5de9d3.json` | `ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed` |
| `deckA-draft0-7581042b.json` | `7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e` |
| `deckB-draft2-cap0.json` | `22ce47381a9810ad4d81fc0331ee10cbede68ff0239cdf0d461517030cf76609` |
| `deckB-draft0-cap0.json` | `b7021141c914894706aa485f0c26c0e5c2545623fd954de25fbeb11c374d8396` |
| `prompts_base.json` | `9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c` |
| `s1-prompts.json` | `c8d7752a64bf71ac0aed810ac6ba7b27f3ed1cfabf08701c15434992a4e2e665` |
| `w6a_workload.py` | `6b142a9675ad94fd0ea64d321108633a167e00186d15730a5db72e0af892643d` |
| `fingerprint_gate.py` | `d433e6f736ef57a8ddef242db6f656c5a5866b27a8213282b4a702017aecaeef` |
| `ablation_decision.py` | `60b0b65039464e9b46119473bde2e4a50d9928ab804dae08ec0177786946fe81` |
| `scan_score.py` | `6c977b126ae636210e36e1b9fe9bca7f2d6da0ccb3e84e580881c7621dcc25a0` |
| `registration_poll.py` (windowlib) | `06a414420630c85e107a93d70e890531fbefdc2f85c8ef6952ffbde51d307725` |

Deck copies: the cap-0 files were built on venus by exactly one byte-sequence substitution
(`"prefix_cache_capacity": 2` → `0`, asserted single-occurrence, diff = 1 line pair) from copies
of the two arm-A decks whose shas reproduce the pins above. The PLAN's "re-read from the live deck
at window time" requirement is satisfied by preflight P4: the live deck sha is read back and
recorded; if it is neither candidate, stop (`LIVE_DECK_UNEXPECTED`) and have the controller
re-stage.

## 1. Preflight (fail closed; any mismatch ⇒ stop, named error)

```
P1  systemctl is-active $UNIT | grep -q active            || die PRODUCTION_NOT_ACTIVE
    curl -s --max-time 10 http://127.0.0.1:$PORT/v1/models | grep -q $MODEL_ID
                                                        || die MODEL_NOT_SERVED
P2  sudo -n systemctl is-active $UNIT >/dev/null         || die SUDO_N_UNAVAILABLE
P3  sha256sum of the six package files == pins above    || die PKG_PIN_MISMATCH <file>
    cp -p each to $WORK/backup/ and re-verify          || die BACKUP_MISMATCH <file>
P4  sha256sum $LIVE_DECK                                # record; expect 7581042b… (W18-A)
                                                        # else LIVE_DECK_UNEXPECTED
    sha256sum /home/austinsr/deploy/deploy-inkling-4x192k-agent.json.pre-w18adraft0.20261216T192239Z
                                                        # == ab5de9d3… (record)
P5  sudo -n ls $DDIR > $LOG/ddir-before.txt             # expect exactly:
                                                        #   10-variant.conf, 20-stop-timeout.conf
P6  ( cd $WORK/stage && sha256sum -c PINS --quiet )     # PINS written from §0 table
                                                        #   || die STAGED_PIN_MISMATCH
P7  python3 $WORK/stage/w6a_workload.py --selftest      || die WORKLOAD_SELFTEST
    python3 $WORK/stage/ablation_decision.py --selftest || die SCORER_SELFTEST
    python3 $WORK/stage/scan_score.py --selftest        || die SCAN_SCORER_SELFTEST
P8  pi-dispatch ./bin/status  — serial-investigation drain clear
                                                        # (W15-B WINDOW-NOTES §2 item 3)
    df -h /home/austinsr | tail -1                      # > 20 GiB free
P9  **ARM-A DECK CHOICE (ADDENDUM D1):** record in $RECORDS/preflight.json, BEFORE any round:
    which of deckA-draft2-ab5de9d3.json / deckA-draft0-7581042b.json is arm A,
    the live-deck read-back from P4, the ddir listing, the backup shas, and the number
    that forced the choice (PLAN §10). The choice does not change the decision rule;
    W16-B acceptance (i) (arm A reproduces ≥ W15-A's 14-fingerprint level) is the guard.
```

## 2. Arm start/stop mechanics (W15-A `start_arm`/`stop_arm` pattern, verbatim shape)

Drop-in per arm (write `$WORK/dd/30-w18b-<arm>.conf`, `sudo -n cp` to `$DDIR`, daemon-reload):

```
[Service]
ExecStart=
ExecStart=/opt/loom/venv03/bin/loom-serve --device=$DEVICE --pool_backing=elastic \
  --memory_bytes=32256mib --parameter_idle_ms=0 --listen=0.0.0.0:$PORT \
  --model=$WORK/decks/<deck-file>
Restart=on-failure
RestartSec=10
```

Per round (every round of every arm — cold restart is the defect's trigger surface):

```
sudo -n systemctl restart $UNIT                                    # timeout 60
timeout 900 python3 $WORK/stage/registration_poll.py \
    --url http://127.0.0.1:$PORT --model $MODEL_ID --timeout 840 --interval 3
timeout 300 python3 $WORK/stage/w6a_workload.py fp_$r \
    --model $MODEL_ID --prompts $WORK/stage/prompts_base.json \
    --expect-sha 9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c \
    --temperature 0.0 --seed 7 --nsess 4 --max-new 256 \
    --out $WORK/<arm>/fp_$r.json            # dir pre-created (ADDENDUM D4)
```

Per-round timeouts: restart 60 s, registration 840 s (outer 900), workload 300 s
(W15-A values). A refused round (PREFIX_CACHE_REFUSED / SHAPE_REFUSED / TOKEN_COUNT_REFUSED /
RUN_ERROR) writes no summary; record the refusal line, it does not count toward 32.

**Round-1 timing gate (PLAN §4):** wall-clock round 1 of arm A; if > 320 s, stop the window and
report `timeout` with the measured number. Anchors: W15-A measured 49.6 s/round (ADDENDUM D8);
tier-scaled upper anchor 106 s.

**Stop production before any arm** (`sudo -n systemctl stop $UNIT`; verify inactive; verify no
stale listener on :8402/:8405 — `ss -ltn | grep -E ':(8402|8405)\b'` empty, W13-A/W14-A pattern).

## 3. Arm A — deckA (cap 2), production program (positive control, expect FAIL)

1. Confirm `$PKG/program/llm.loom` == `534f6e73…` (never swapped in this arm).
2. Stop production; install drop-in `30-w18b-armA.conf` → `--model=$WORK/decks/<chosen deckA>`;
   start; poll registration.
3. Read back the served deck fields (telemetry `prefix_cache.capacity` + `/v1/models`); record.
4. `mkdir -p $WORK/armA`; run 32 rounds (§2 protocol), label `fp_01`…`fp_32`.
5. Gate (independent receipt):
   `python3 $WORK/stage/fingerprint_gate.py $WORK/armA > $RECORDS/armA-verdict.txt 2>&1`
   — expect exit 1 (FAIL). Exit 0 (PASS) does **not** stop the window; the scorer returns
   INVALID per the rule (§5).

## 4. Arm B — deckB (cap 0), same program

1. Swap drop-in to `--model=$WORK/decks/<matching deckB>` (draft2↔draft2, draft0↔draft0);
   daemon-reload; stop/start; poll. Registration failure ⇒ **`DECK_REJECTED_CAP0`**
   (ADDENDUM D3): remove the arm drop-in, restore §6, report; no cap-1 retry.
2. Served-field read-back: telemetry prefix-cache capacity == 0, else **`CAP0_NOT_HONOURED`**
   → restore, stop (PLAN §5).
3. Round 1 (§2), timed. Then the one-sided canary — same prompt twice in this service lifetime,
   no restart, expect `cached_tokens == 0` on the second:

```
timeout 700 python3 - "$PORT" "$MODEL_ID" "$WORK/stage/prompts_base.json" \
    "$RECORDS/canary.txt" <<'PYEOF'
import json, sys, urllib.request
port, model, prompts_path, out_path = sys.argv[1:5]
prompt = json.load(open(prompts_path))[0]
vals = []
for i in (1, 2):
    body = json.dumps({"model": model,
                       "messages": [{"role": "user", "content": prompt}],
                       "max_tokens": 1, "temperature": 0}).encode()
    req = urllib.request.Request("http://127.0.0.1:%s/v1/chat/completions" % port,
                                 data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        usage = None
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            try:
                ev = json.loads(line[5:].strip())
            except Exception:
                continue
            if ev.get("usage"):
                usage = ev["usage"]
    vals.append((usage or {}).get("prompt_tokens_details", {}).get("cached_tokens", 0))
open(out_path, "w").write(json.dumps({"cached_tokens_per_probe": vals}) + "\n")
print("canary cached_tokens:", vals)
PYEOF
```

   Second value > 0 ⇒ `CAP0_NOT_HONOURED` → restore, stop. `0` is ambiguous by design
   (docs/RESULTS.md:80 "not serving repeats") and does not block. Record both values.
4. Rounds 2…32; gate → `$RECORDS/armB-verdict.txt` (PASS 0 / FAIL 1 both admissible; the
   scorer decides).

## 5. Verdict (pre-registered rule; run WITHOUT --scan — ADDENDUM D6)

```
python3 $WORK/stage/ablation_decision.py \
    --armA $WORK/armA --armB $WORK/armB \
    --json $RECORDS/ablation-verdict.json
# exit 0 LOCALIZES_TO_PREFIX_CACHE | 1 ELSEWHERE | 2 INVALID | 3 input error
```

Agreement check: the scorer's per-arm `gate` column must equal `fingerprint_gate.py`'s verdict
for the same directory (FAIL/FAIL/PASS wording); disagreement stops the window (PLAN §5).
INVALID-under-powered ⇒ extend that arm to 48 rounds (pre-registered), re-score.

## 6. Depth scan (descriptive; placement per ADDENDUM D5; scorer = scan_score.py)

For each arm (A then B) and each primary depth {8183, 15990} (8 rounds/arm/depth):

1. **Probe search** (inside the arm's window, service already up on the arm's deck): for each of
   the 4 pinned prompts, bounded binary search (≤ 12 probes/probe-set) over character offsets,
   each probe a 1-token T=0 completion reading `usage.prompt_tokens`, until within ±2 of target.
   Log every probe to `$LOG/scan-probe-<depth>.log`. Unreachable ±2 ⇒ record achieved depth,
   mark bracketing-only.
2. Write scan prompt files; **sha-pin them** (`$RECORDS/scan-prompt-shas.txt`) before any scan
   round.
3. 8 rounds/arm/depth, §2 protocol with `--pmin <target-8> --pmax <target+8>` (workload gate)
   and `--prompts <scan file>`; label `sc_<depth>_$r`.
4. Score: `python3 $WORK/stage/scan_score.py --rounds $WORK/scan/<depth>/<arm> \
   --pmin <target-8> --pmax <target+8> --label <depth>/<arm> --json $RECORDS/scan-<depth>-<arm>.json`
   — descriptive table only; **no verdict** (PLAN §5). Do not pass `--scan` to
   `ablation_decision.py`.

Boundary probe {4090, 4096, 4097, 4100}: same protocol, droppable pre-registered if the
round-1 extrapolation exceeds 4 h (PLAN §4).

## 7. H-B arm — patched program `0a080d35…`, deckA (cap 2)

1. Restore deck to deckA (cap 2) drop-in; **then** swap the program (W10-A pattern — package
   files are hardlinked; truncating cp clobbers siblings):
   `cp <src> $PKG/program/llm.loom.w18b-new && sha verify 0a080d35… && mv` (atomic).
   The other five package files stay at production pins (re-verify).
2. 32 rounds (§2, `$WORK/hb/`, label `hb_$r`); gate → `$RECORDS/hb-verdict.txt`.
   Pre-registered expectation (PLAN §6): both arms FAIL at comparable repertoires ⇒ patch
   exonerated as a determinism fix. Patched PASS while arm A FAILs ⇒ H-B strongly implicated —
   `tested`, requires a replication window before any claim.
3. **S1 no-regression** (ADDENDUM D7): 3 rounds production program + deckA, then 3 rounds
   patched program + deckA — same deck both directions:
   `w6a_workload.py s1<p|b>_$r --prompts $WORK/stage/s1-prompts.json
   --expect-sha c8d7752a… --temperature 0.0 --seed 7 --nsess 4 --max-new 64 --pmin 1 --pmax 1024`.
   Acceptance: per-session 4-tuples of `sha256(content+NUL+reason)` identical between the two
   programs (`$RECORDS/s1-compare.json`). Mismatch ⇒ stop: the patch regressed short-context
   behaviour. W15-A's `4a06f06d6ac6…` is a cross-window reference only (different deck), not a
   gate.

## 8. Restore (every obligation; end state defined against the PRE-WINDOW live state — D1b)

1. Remove `$DDIR/30-w18b-*.conf`; `sudo -n systemctl daemon-reload`.
2. Restore `$PKG/program/llm.loom` from `$WORK/backup/` (pin `534f6e73…`, W10-A mv pattern);
   re-verify all six package pins.
3. `sudo -n ls $DDIR` == `$LOG/ddir-before.txt` (expect `10-variant.conf`,
   `20-stop-timeout.conf`); `diff` or die.
4. **`$LIVE_DECK` is never written by this window** — confirm its sha is still the P4 read-back.
5. Start the unit (production drop-in); poll registration (`$MODEL_ID`, 840 s).
6. Completion probes: 8-token probe → `$RECORDS/restore-completion.json` (`finish_reason` ∈
   {length, stop}, `completion_tokens == 8`; do not depend on `message.reasoning` — PLAN §9);
   independent 64-token probe → `$RECORDS/restore-64tok.json`.
7. Records: copy every round dir, verdict, scan, canary, pins and restore log to
   `tools/c2/refbase-20261215/w17c-hb-determinism/records/` on venus and commit **before** any
   document cites them (PLAN §8.4; AGENTS.md §3).

## 9. Records to produce (the window's receipt list)

```
records/preflight.json            # incl. arm-A deck choice + number (P9), live-deck sha (P4)
records/armA/fp_*.json  (32)      # + armA-verdict.txt
records/armB/fp_*.json  (32)      # + armB-verdict.txt + canary.txt
records/ablation-verdict.json     # scorer --json output
records/scan/<depth>/<arm>/fp_*.json (8 each) + scan-prompt-shas.txt + scan-*.json
records/boundary/…                # only if run
records/hb/fp_*.json (32)         # + hb-verdict.txt
records/s1/{s1p,s1b}_*.json (6)   # + s1-compare.json
records/restore-completion.json, restore-64tok.json, ddir-before.txt, ddir-after.txt
records/pins-after.txt            # six package shas + live deck sha at window end
log/driver.log                    # every phase, every refusal line
```
