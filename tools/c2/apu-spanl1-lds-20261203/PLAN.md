# PLAN — apu-spanl1-lds-20261203: how to measure the patched kernel (pre-registered, NOT run by this window)

Written and committed **before** any timing of the patched program on strix-play. Nothing in this file may
be edited after the first measured round except by appending; the pass rule is computed by script
(`gate_spanl1.py`, §6), not by hand (AGENTS.md rule 20, as practised by
`tools/c2/apu-scaling-20261203/gatescal.py`).

## 1. The question, in one line

Does staging the KV page through LDS in `g_ink_attn_split_span_l1` (`patched_a.llm`,
`bbd1589a3001d31d…`) lower the decode-step period at 4 × 191,996-token sessions, against the deployed
program `4632583b80b36cfe…` whose step period is **192.7 ms** (`tools/c2/apu-scaling-20261203/REPORT.md:259`,
E1M4)? Predicted direction: down. Predicted magnitude: not claimed — this plan only tests "≥ 5 % faster".

## 2. The two arms

| | arm A (control) | arm B (treatment) |
|---|---|---|
| program | `$HOME/models/Inkling-attnv2-pool64/program/llm.loom` | `$HOME/models/Inkling-attnv2-pool64-spanl1lds/program/llm.loom` |
| sha256 | `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef` | `bbd1589a3001d31d9e8b5ca325a654cffe7ec1ae2846270e9fcc9ad69e59d426` |
| deck | `$HOME/loom-decks/inkling-apu-pool64.json` | `deck-inkling-apu-pool64-spanl1lds.json` (in this window; every field identical except `name` + `model.path`) |
| service | `loom-serve-apu.service` @ `--memory_bytes=64gib`, port 8402 | same unit, only `--model=` swapped |

Arm B is installed as a **new package** (never by editing arm A's package): copy arm A's `model.json` next to
the patched `llm.loom`. `programs: "source"` means the card compiles `llm.loom` itself — which is the point:
arm B's gfx1151 codegen is the code under test (the emulator proved the IR, not this codegen).

## 3. Protocol

1. **Round** = one `burstn.py` 4-session run at the pool64 shape (`--mode fresh --rows 4 --tokens 192000
   --max-tokens 512 --temperature 1.0`), exactly the driver call pool64 used
   (`tools/c2/apu-pool64-20261203/REPORT.md:84`), with `--tag` naming arm and pair index. Every health check
   that tool runs must pass (registration `ready`, one real completion) before the round counts.
2. **Pair** = arm A round immediately followed by arm B round, then a second pair as B,A, alternating
   (AB, BA, AB, …) so warm-up/thermal drift cannot favour one arm. **≥ 16 pairs** (32 rounds).
3. **Swap per arm** — one program swap per arm per pair, via `serve_deck.sh` (it backs the units up to
   `$HOME/deploy-backups/<unit>.pre-<label>.<UTC>Z`, refuses to overwrite a backup, and restores the backup
   automatically if the new combination does not come up ready).
4. Cost, stated up front: a round is ~1,143 s wall and a swap ~5 min ⇒ 32 rounds + 32 swaps ≈ 11 h. If the
   executing window cannot afford 16 pairs it records how many it ran; **fewer than 16 pairs is
   `insufficient`, never `no effect`.**
5. Recorded per round in `data/rounds.jsonl`: `pair_index`, `arm`, `program_sha` (read back from the
   service), `tag`, `aggregate_tok_s`, per-session `tok/s` + `ttft` + `err`, `wall_s`, and the
   `/v1/status` snapshot (`data/status-<arm>-<pair>.json`). Plus the driver's own jsonl/csv, untouched.
6. Derived statistic per round: `step_ms = 1000 × rows ÷ aggregate_tok_s` (the definition
   `tools/c2/apu-scaling-20261203/REPORT.md:266` uses; rows = 4 here). Recorded, not re-derived by hand.
7. Secondary, recorded and reported but **unable to rescue a failed primary**: per-session tok/s spread,
   TTFT, and whether arm B's completion texts equal arm A's for the same prompts (a second numerics check
   on top of the emulator diff).

## 4. The statistic and the pass rule (fixed now)

Let `d_i = step_ms(A_i) − step_ms(B_i)` for `i = 1..n`, `n ≥ 16`. Arm B **passes** iff **both**:

* **P1 (size):** `median(d) > 0` **and** `median(d) / median(step_ms(A)) ≥ 0.05`. The 5 % bar is the
  cross-session noise band measured by `tools/c2/apu-scaling-20261203` (±2.5 % within session, ±5 % across
  sessions), so a pass must clear the noise, not just the sign.
* **P2 (consistency):** `#{i : d_i > 0} ≥ 13` for `n = 16` (exact binomial one-sided `p = 0.0106`); for
  `n > 16`, the smallest `k` with `P(X ≥ k | n, 0.5) ≤ 0.01`.

Verdicts are `PASS`, `FAIL` (measured, not faster), `INSUFFICIENT` (n < 16 or too many excluded rounds),
`DEPLOY-FAILED` (arm B never came up — see §5). **Exclusion rule, fixed now:** a round whose `wall_s` deviates
> 25 % from its own arm's median is flagged `suspect` and excluded from both medians but still reported; no
other exclusions are permitted.

## 5. Abort and restore

* If arm B fails to start (`registration != ready`, a `TARGET/059`-class compile diagnostic, or the smoke
  completion fails): stop immediately, restore arm A, record `DEPLOY-FAILED` with the log, and do **not**
  count the pair. Production must never be left on a failing arm.
* Restore (also the end-of-experiment action): put the saved pre-experiment unit files back
  (`$HOME/deploy-backups/loom-serve-apu.service.pre-<label>.<UTC>Z`,
  `loom-pool-guard-apu.service.pre-<label>.<UTC>Z`), `systemctl daemon-reload`,
  `systemctl restart loom-serve-apu loom-pool-guard-apu`, then verify the served program sha is
  `4632583b80b36cfe…`, `/v1/models` answers, and one real completion returns. `tools/serve-variant.sh
  restore --from <saved>` is the scripted equivalent. Both packages stay on disk afterwards.

## 6. The gate script (written before the first round, run after the last)

`gate_spanl1.py --selftest` (synthetic windows: all-B-faster, all-A-faster, 12/16, 13/16, a 4 % win, a
`suspect` round excluded, n = 15 → `INSUFFICIENT`, arm-B-deploy-failed) and then
`gate_spanl1.py <window-dir>` reading `plan.json` + `data/rounds.jsonl` only — no live service query, no
re-measurement. Its output is pasted into the measurement window's REPORT.

## 7. Exact commands (on strix-play; `sshpass` only if the dispatch route needs it)

```bash
# 0. read the control program back
ssh strix-play 'sha256sum $HOME/models/Inkling-attnv2-pool64/program/llm.loom'      # 4632583b…
# 1. install arm B as its own package (arm A untouched)
ssh strix-play 'mkdir -p $HOME/models/Inkling-attnv2-pool64-spanl1lds/program \
   && cp $HOME/models/Inkling-attnv2-pool64/model.json $HOME/models/Inkling-attnv2-pool64-spanl1lds/'
scp venus:/home/user/projects/loom-optimized/tools/c2/apu-spanl1-lds-20261203/patched_a.llm \
    strix-play:$HOME/models/Inkling-attnv2-pool64-spanl1lds/program/llm.loom          # bbd1589a…
scp venus:/home/user/projects/loom-optimized/tools/c2/apu-spanl1-lds-20261203/deck-inkling-apu-pool64-spanl1lds.json \
    strix-play:$HOME/loom-decks/inkling-apu-pool64-spanl1lds.json
# 2. serve one arm (backs units up, restarts, verifies, auto-restores on failure)
ssh strix-play '$HOME/serve_deck.sh $HOME/loom-decks/inkling-apu-pool64-spanl1lds.json \
   inkling-apu-pool64-spanl1lds 64gib spanl1-lds'
# 3. one round
ssh strix-play 'burstn.py --url http://127.0.0.1:8402 --model inkling-apu-pool64-spanl1lds \
   --tag lds-p01B --mode fresh --rows 4 --tokens 192000 --max-tokens 512 --temperature 1.0'
# 4. swap to the other arm and repeat; per pair write data/rounds.jsonl + data/status-<arm>-<pair>.json
# 5. after >= 16 pairs: python3 gate_spanl1.py .   ->  GATE.txt (paste into the measurement REPORT)
# 6. restore arm A (§5) and confirm the served sha is back to 4632583b…
```

## 8. Not touched by the measurement window

`models/Inkling-attnv2-pool64/program/llm.loom` (read-only), `/opt/loom`, casper, the inference service unit
files apart from the documented swap + restore, and anything in `tools/c2/apu-pool64-20261203/`.

---

# AMENDMENT 2026-12-03 — decode-only protocol (plan version 2), written with no arm-B data in existence

## A1. Why the committed protocol above is unusable as written

§3 of the original plan requires **>= 16 pairs of FULL 4 x 191,996 rounds** (pair = one fresh A round +
one fresh B round). Measured on 2026-12-03, in the window of this amendment:

- one fresh four-row 192K round (256 completion tokens/row): **1,249.7 s wall**,
- one fresh single-row 192K round (256 completion tokens): **271.1 s wall**.

The defect is in **decode**, and decode is a small fraction of the 1,249.7 s: the prefill of ~191,996
new tokens/row dominates the wall time, so a protocol that re-prefills every pair measures almost
nothing but prefill, and 32 such rounds take ~11 h (and, with the original 18 h budget, leave no
margin for rejections, re-warms, or a re-run). The original wall-time statistic (`wall_s`) therefore
cannot support the pass bar it was paired with.

## A2. The amended protocol (this is the protocol that will be executed; `plan.json` is the
machine-readable pre-registration of every number below, committed with this amendment)

1. **Warm once per arm (never per pair).** Serve an arm, then fire the four 192K prompts
   (the same pool64 prompt set: `driver.py::prompt_for`, seeds 11..14, each fitted to the band
   [191,500, 192,000] measured tokens — the pool64 prompts measured 192,011 — via the server's own
   `POST /tokenize`, exactly once per arm, never refit) in one 4-row round at `max_tokens 256`.
   That round prefills all four prefixes into the server's prefix cache. It is recorded
   (`rec=warmup`), never counted, and its `cached_tokens` is expected 0.
   - The fitted prompt texts + sha256 are written to `data/prompts-<arm>.json`; every later round of
     that arm sends those exact bytes, sha256 re-verified before firing. Arm B's fitted sha256s must
     equal arm A's (same tokenizer, byte-identical control program); a mismatch aborts the window
     to restore.
   - **Block structure is forced, not chosen:** the prefix cache lives in the `loom-serve` process,
     and every arm swap restarts that process (serve_deck.sh). Per-pair A/B alternation as in the
     original §3 would therefore re-warm after every swap — 2 x ~1,250 s of prefill per pair, > 11 h
     for 16 pairs, the infeasibility this amendment fixes. "Warm once per arm" is satisfiable only in
     blocks: **Block A = 16 valid adjacent arm-A rounds (A1..A16), one swap to B, Block B = 16 valid
     adjacent arm-B rounds (B1..B16)**, paired by index (pair i = (A_i, B_i), arm A first).
   - Drift protection: the statistic is paired at matched index, plus the sign test, plus the
     reported within-block trend (first 8 vs last 8 per arm). The A-then-B order means any monotonic
     drift over the window biases **against** a PASS (it makes A look relatively slower).
2. **Decode-only rounds.** Each measured round re-sends the same four byte-identical prompts
   concurrently, `max_tokens 256`, `temperature 1.0`. A round **counts** only if **every row** has
   `cached_tokens >= 180,000`, `ttft_s <= 120`, `ok`, and `finish in {stop, length}`, and the round
   `wall_s <= 300` (enforced by a hard `timeout -k 15 300` around the round process; a killed round
   is a rejection, not a round).
   - Rationale for the bounds (measured, same window): warm-round TTFT at 97.1% cached is 56.8-57.0 s
     (pool64 `head192p64` r2, 5,592 uncached tokens/row); cold single-row 192K prefill TTFT is 271.1 s.
     So `ttft <= 120 s` is 2x the observed warm TTFT and less than the observed cold prefill, and
     `cached_tokens >= 180,000` (93.7% of the 192,011 reported prompt) is the same rule from the cache
     side. Together they guarantee the round is decode-dominated; **any round failing them is refused,
     never counted**.
3. **Statistic (unchanged in kind from the original plan).** Per row: `decode_ms_tok = 1000 * gen_s /
   completion_tokens`, where `gen_s` is first-to-last content chunk (burstn.py `chat()`, the pool64
   driver). Per round: the **median of the four rows**. Pair i: `d_i = A_i - B_i`. Over the n = 16
   pairs (after suspect exclusion, below): PASS iff
   - **P1 (size):** `median(d) > 0` AND `median(d) / median(A) >= bar`, and
   - **P2 (sign):** `count(d_i > 0) >= 13` (exact one-sided binomial p = 0.0106, as in the original
     plan; ties count for neither side). If more than 16 valid pairs exist (they cannot under this
     protocol; n is capped at 16), k would be the smallest with P(X >= k | n, 0.5) <= 0.01.
   - **bar = 5 %** (the original pass bar), with the one-time adjustment rule below.
4. **Suspect rounds.** A valid round whose `decode_ms_tok` deviates **> 25 %** from its own arm's
   median (over that arm's valid rounds) is flagged suspect, **excluded from both medians, but still
   reported** in the data and the report. If exclusion leaves n < 16 the verdict is INSUFFICIENT.
   (The original plan applied the suspect rule to `wall_s` of full rounds; the statistic measured here
   is the decode rate, so the rule is applied to the statistic it protects.)
5. **Rejections and re-warm.** Max **2 rejected rounds per arm** (rejected = refused validity or
   killed by the timeout; each is recorded with its reason). If a round fails specifically on
   `cached_tokens < bound` (cache evicted), **one re-warm of that arm** is allowed before the next
   attempt (the warm round of step 1, again uncounted); max 1 re-warm per arm. The 10 s gap between
   rounds of a block is fixed; nothing else runs between rounds of a block.
6. **The one-time bar adjustment (allowed by the task; pre-registered, applied once).** After
   arm A's block and **before the first arm-B round request**, compute from **arm A's own data only**:
   `mad_ratio = median(|v_i - median(v)|) / median(v)` over A's 16 valid rounds. If `mad_ratio >
   0.025`, the bar becomes `min(0.10, max(0.05, 2 * mad_ratio))`; otherwise the bar stays 0.05. The
   decision (data, mad_ratio, bar, UTC timestamp) is written to `data/bar-decision.json` at that
   moment; the gate verifies the file's timestamp precedes the first B round. The rule only ever
   **raises** the bar (conservative), capped at 10%. Rationale: the 5 % bar is the cross-session
   noise band of `apu-scaling-20261203`; if arm A's own decode-only rounds are noisier than that
   band, a 5 % bar would pass noise.
7. **Pass bar and verdicts (kept, except where stated).** PASS iff n >= 16 (after suspect
   exclusion) and P1 and P2; FAIL iff n >= 16 and not PASS; INSUFFICIENT iff n < 16 (fewer valid
   rounds, or exclusions drop below 16, or the window was short); DEPLOY-FAILED iff arm B never
   came up ready or produced zero B rounds. The per-round table in the report carries, for both
   arms: `cached_tokens` (per row), TTFT (per row), and the derived decode rate (per row + the
   round median).
8. **Budget.** 240 min from the first warmup request. Expected path: ~21 min (fit + warm A) +
   ~37 min (block A) + ~21 min (warm B) + ~37 min (block B) + restore ≈ **~2 h**, well inside the
   budget. If the budget is exhausted, stop the loops, restore production, report the rounds on
   hand with the gate applied; fewer than 16 valid pairs is INSUFFICIENT, and the report says the
   window was short.
9. **Everything else in the original plan stands** (host, one-service-per-device, the deck, the
   `/readyz` route, the restore command, the sha256 read-back on every round record, the gate's
   role, §6 restore evidence, §7 steps, §8 exclusions — including: **no** `--device_profiling_*`
   flag in this window, and no builds on the box).

## A3. Tooling (committed with this amendment, before the first graded request)

- `plan.json` — machine-readable pre-registration of A2 (every bound, the validity rule, the
  statistic, the bar rule, the budget). `spanwin.py` and `gate_spanl1.py` execute/read **only**
  this file and the records; nothing is decided ad hoc.
- `spanwin.py` — the phases: `preflight` (refuses to run unless the box is exactly in the expected
  state: units active, production sha served, no `--device_profiling_*`, device held only by the
  unit, memory headroom), `snapshot` (unit files + production deck copied to `data/restore/` for
  the hard fallback), `serve --what A|B|restore` (stop the guard, run the pool64 `serve_deck.sh`,
  record the swap; a failed B deployment records `deploy_failed` and the window restores),
  `fit-warm --arm` (step 1), `round --arm --index` (step 2, exit 0 valid / 4 invalid / 3 identity
  failure), `block --arm` (the 16-round loop with the hard timeout, rejection cap, re-warm, and
  budget; every index ends with exactly one terminal record), `bar-decision` (step 6),
  `restore-check` (§6 evidence), `gate`.
- `run_window.sh` — runs the phases in protocol order with the hard timeouts; any failure or
  signal takes the restore path (serve_deck.sh restore, verified by `restore-check`; hard fallback
  to the snapshot units if that does not verify); `data/GATE.txt` is produced on **every** exit
  path.
- `gate_spanl1.py` — the gate: G1 (plan compliance: every announced round index has exactly one
  terminal record, nothing unannounced), G2 (validity recomputed from the raw row data — never
  trusted from the record; read-back program sha256 must match the arm's declared sha; the round
  value must recompute), G3 (pairing + suspect exclusion), G4 (the bar rule: if a bar-decision.json
  exists, re-derive it from arm A's data and verify its timestamp precedes the first B round).
  Verdicts: PASS / FAIL / INSUFFICIENT / DEPLOY-FAILED. `gate_spanl1.py --selftest` exercises the
  decision logic on 13 synthetic windows (each mutating exactly one thing); the selftest was run
  **before the first request** and its output is kept as `gate-selftest.txt` in this directory.

This amendment, `plan.json`, and the tooling are committed **before the first graded request of the
window**. No arm-B data exists at the time of writing; no arm-B observation has informed any number
in this amendment. The measured numbers it cites (1,249.7 s, 271.1 s, 56.8-57.0 s, 192,011 tokens)
were taken 2026-12-03 with arm A (the deployed program) only.
