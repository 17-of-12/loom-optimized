# PLAN — paired attention-split window, casper R9700 (GPU 1), 2026-12-13

**Measurement only. No deployment. The live program stays `113c95b7…` at the end.**
This plan is pre-registered and committed **before the first measurement**. Any
decision number taken before this plan existed is void. The decision is the
output of `analyze.py` (committed with this plan, frozen for the window);
never a mean of means (AGENTS.md trap 20).

## Arms

| arm | what | program sha256 | size |
|---|---|---|---|
| **A** | stock = live program | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` | 5,849,037 B |
| **B** | v1: one `vector<16xf32>` subgroup reduce per 16-token page replaces 16 scalar reduces; stock loads, stock softmax op order | `eecaa2ddb47b4373dacb16e3abf05f1f96dcdaef893dd4c3277cc785fad4bae5` | 5,894,310 B |
| **C** | v2: wave 0 stages one 16-token page of K+V (4,096 B) into workgroup LDS with `pipeline(16)` read-ahead, barrier, all three waves consume from LDS, stock compute order | `9f9f0426a1bd3ea4db69a9206e006b8e2fe399bf7199bb5a9948170bf3102343` | 5,855,509 B |

Each variant differs from stock in exactly one def: `g_ink_attn_split`
(194/195 bodies byte-identical; verified 2026-12-01, `patch_v1.py` /
`patch_v2.py` docstrings in
`/home/user/projects/inkling/tools/c2/attnvar-20261202/`).

**Correctness is pre-established — not re-done in this window.**
`check_result.json` in that directory: cases A (pos 4095, sliding 0),
B (pos 4099, sliding 0), C (pos 4095, sliding 1): `stock`/`v1`/`v2` all
PASS; negative controls `v1bad`/`v2bad` FAIL on A and B (PASS on C, by
construction — C is the partial-page case their corruptions do not touch);
`cross_stock_v1` and `cross_stock_v2` worst diffs are exactly 0.0
(bit-identical outputs).

## Deck (all arms)

Undrafted: `/home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json`,
sha **`50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516`**
(read on casper 2026-12-13). `draft_depth 0`, `context_capacity 196608`,
model id `inkling-fp8-4x192k`. Drafting variance would swamp a one-kernel
delta, so every arm — including the stock arm — runs undrafted. The production
service is found under the drafted `inkling-4x192k-agent` deck
(drop-in sha `7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302`);
that exact drop-in is backed up (with sha sidecar) before the first swap and is
restored, byte-identical, at the end.

## Workload (shape)

- 4 concurrent sessions (the production four-session decode step, t=4).
- **Fixed prompts** — the same 4 prompts in every run of every arm.
  Builder (pre-registered): session k gets
  `"Report %d of four. " % k` + `FILLER * reps` +
  `"In one word, what was inspected?"` where
  `FILLER = "The maintenance log records routine inspection of the cooling "
  "loop, the pump duty cycle and the pressure differential across the filter "
  "bank. "` (the c4_ladder filler). The four heads share no token, so no
  cross-session prefix-cache hit is possible.
- `reps` is fixed by **one calibration request** (see below) so the measured
  `prompt_tokens` land near 32,000; the final prompt file is pinned by sha256
  in `preflight.log` and in `pins.json`.
- **Shape gate**: a run in which any session reports `prompt_tokens` outside
  **[30,000, 34,000]** is REFUSED by the harness (`SHAPE_REFUSED`, exit 1, no
  summary written) — a miscalibrated prompt is not a measurement.
- 256 decode tokens per session, `temperature 0.0`, `seed 7`, streaming.
- **Prefix-cache gate** (kept from `c4_ladder.py`): a run in which any
  session reports non-zero `prompt_tokens_details.cached_tokens` is REFUSED
  (`PREFIX_CACHE_REFUSED`, exit 1, no summary). With a fresh service restart
  before every run and four token-disjoint prompts this must never fire; if it
  does, the pair is incomplete (falsifier 3).
- **Metric**: per session `tok_s = (completion_tokens - 1) / (t_last - t_first)`
  (decode-only, first generated token to last). The run's **aggregate decode
  tok/s** = sum of the four sessions' `tok_s`. This is the only measured
  metric.

**Temperature-0 note.** `BENCHMARK-METHOD.md §0` forbids temperature 0 for
campaign benchmark numbers (greedy decoding degenerates on this model). This
window is a paired one-kernel comparison dispatched at temperature 0 with
fixed prompts: the decode stream is then deterministic, and the variants are
bit-identical to stock in output (`cross_stock_*` worst diff 0.0 above), so
every arm decodes the same token stream and the paired ratio isolates the
kernel. **No campaign benchmark number is claimed from this window.**

## Round structure (interleaved A,B,C — stated option)

- **17 cycles**, cycle i = `(A_i, B_i, C_i)` in that order. 51 workload runs.
- **Every slot starts from a fresh service**: drop-in swap + `systemctl
  restart` (empty pool, empty prefix cache, cold page tables) — the same
  fresh-start state for every run of every arm.
- **Cycle 1 is discarded as warm-up per arm** (A_1, B_1, C_1 are not decision
  inputs; they are reported for the record).
- Cycles 2..17 = **16 measured cycles**. Each measured cycle yields one
  adjacent **(A,B) pair** (B immediately after A) and one **(A,C) pair** (C
  two slots after A, with B between — the pre-registered interleaved option,
  so both arms share the same-cycle stock baseline).
- **Decision input per arm**: 16 per-pair ratios.

## Statistic and decision rule (computed by `analyze.py`)

- Per measured cycle i: `rB_i = agg(B_i) / agg(A_i)`,
  `rC_i = agg(C_i) / agg(A_i)`.
- Decision per arm on its 16 ratios, **median + sign test** (never a mean of
  means):
  - **SHIP** if `median(r) >= 1.025` **and** `count(r > 1) >= 13`
    (sign test: one-sided binomial tail under H0, P(X>=13), X~Bin(16,1/2) =
    697/65536 = 0.0106).
  - **REJECT** if `median(r) <= 0.975` **and** `count(r < 1) >= 13`
    (symmetric).
  - otherwise **INCONCLUSIVE**, naming the unmet clause(s).
- Bar rationale (set now, before any number): the measured within-session
  noise floor is ~2.5 % (AGENTS.md trap 21), so a 1–3 % kernel delta needs
  >= 16 adjacent pairs; a verdict requires the median to clear the noise
  floor by the full 2.5 % **and** the sign test at p <= 0.0106. A result
  inside the noise floor is INCONCLUSIVE and says which bar it failed.

## Falsifiers (window-level, computed by `analyze.py`)

1. **DRIFT**: `|median(agg A, cycles 14..17) / median(agg A, cycles 2..5) - 1| > 0.05`
   → window void, all arms INCONCLUSIVE-DRIFT (card/thermal drift is not a
   kernel delta).
2. **CARD_FAULT**: any measured run with GPU-1 page-fault delta > 0
   (cumulative `dmesg` `0000:64:00.0 … page fault` counter) → window void;
   the driver halts, restores once, and does **not** retry (AGENTS.md trap 46).
3. **UNDERPOWERED**: < 16 complete measured pairs for an arm (refused run,
   non-zero rc, cap stop) → the rule is applied literally to the pairs on
   hand, flagged UNDERPOWERED; with < 12 pairs an arm can never SHIP.
4. **SHAPE / CACHE refusals**: refused runs write no summary → incomplete
   pair (feeds 3).
5. **HARD CAP**: 240 min from driver start, 15 min stop buffer. After each
   completed cycle the driver projects completion (elapsed + remaining slots ×
   (measured mean run wall + 45 s transition)); if the projection exceeds
   cap − buffer it stops after that cycle, restores, writes `cap_stop.json`,
   and the verdict is flagged UNDERPOWERED.
6. **Slot failures**: a workload rc != 0 marks the pair incomplete and the
   driver continues; **3 cumulative failed slots halts** the window
   (systematic problem), restore, UNDERPOWERED.

## Calibration exception (pre-registered)

Exactly **one** request with `max_tokens 1` to the *current production
service* (drafted `inkling-4x192k-agent` deck, no swap) fixes `reps` so the
shape gate passes. It is not an arm, produces no decision number, and is
recorded in `preflight.log` with its `prompt_tokens`. It may be repeated once
if the first calibration lands outside the gate (adjust, re-fire, verify);
each repeat is recorded. The final `prompts.json` sha is then pinned.

## Exit paths

Every exit path — normal completion, slot failure, cap stop, ERR, SIGINT,
SIGTERM — runs the same final restore: install the saved production drop-in
(byte-verified), restart, and verify: unit active, program sha
`113c95b7…`, prepare sha `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54`,
`/v1/models` id `inkling-4x192k-agent`, a real completion, VRAM and
page-fault state. A window that leaves the service down is an outage on the
fleet host — the restore is mandatory, not best-effort.

## Boundaries

GPU 1 (`GPU-df296ae94fa9916a`, BDF `0000:64:00.0`) only. No builds on casper.
`loom-serve-qwen35` (GPU 0) and `casper-gpu-api` untouched. On a GPU fault
(`DATA_LOSS(15)`, reset, `gpu.event_wait`): stop, restore once, report
verbatim, no retry. Scratch under `/home/austinsr/wt/attnwin/work` on casper;
nothing large in `/tmp`.

## Reproduce

```
# this box (NFS): plan, analyzer, harness are committed in this directory
python3 tools/c2/attnvar-window-20261213/analyze.py --selftest
# casper (as austinsr):
#   scp the three candidate programs + this directory's bin/ into
#   /home/austinsr/wt/attnwin/work/
#   bash bin/setup_casper.sh      # pkgs B/C, docs, production backup, drop-ins, pins.json
#   bash bin/preflight.sh         # pin every value; REFUSES on any mismatch
#   nohup timeout -k 60 250m bash bin/run_window.sh &
# this box:
#   python3 tools/c2/attnvar-window-20261213/analyze.py <runs_dir>
```
