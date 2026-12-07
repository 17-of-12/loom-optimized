# RESULTS — apu-determinism-20261203 (deciding experiments, APU greedy non-reproducibility)

Window run 2026-12-04 03:39:17Z → 03:48:03Z UTC (~9 min) on host `strix-play` (192.168.6.143),
service `loom-serve-apu` + `loom-pool-guard-apu`, model `inkling-apu-pool64`,
program sha256 `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`,
production deck `$HOME/loom-decks/inkling-apu-pool64.json` (prefix_cache_capacity 8),
context 196,608, `draft_depth 0`.

Pre-registration: `PLAN.md` in this directory, commit **`a09bb2be6b79d599c62fb80b438e0fe5ca8ab1ac`**,
timestamp **2026-12-04 03:36:44 UTC** — before the first graded request (first graded request
S-depth F45-2k r1 at 03:39:22Z; smoke `/chat` probe and `/tokenize` fits were the only
non-graded traffic before it).

Raw data: `results/` (matrix.txt, matrix.json, requests.jsonl, records.jsonl, cost.json,
metrics-*.json, prompts-fit.json, baseline.json, run.log).

---

## TL;DR

1. **The prefix cache is not the mechanism.** With `prefix_cache_capacity 0` (verified in-band:
   every request `usage.cached=0`, gauge `prefix_cache_endpoints 0.0`), three runs of the same
   32k prompt produced **three distinct outputs** (R1, FINDINGS E1 informative outcome).
2. **Determinism breaks between 2k and 8k, not at 32k.** 2k is byte-identical in all 7 rows
   (both caps). At 8k, 16k and 32k **every replicate pair diverges** (3 distinct each), always in
   the early reasoning channel, at the same character region (~126–367). 8k = the first prompt
   that needs a **second 4096-token prefill epoch**; 2k fits in one. This is a hard gate, not a
   gradual depth effect: a pure fp8 near-tie-density model (FINDINGS #3 alone) predicts 8k to be
   near-clean; it is 3/3 divergent.
3. **Nothing else moves it.** Prompt identity (3 different 32k prompts — R3), batch composition
   (alone vs 3 concurrent — R4), and cache on/off all give the same divergent behavior.
4. **No fully deterministic instrument exists at ≥8k.** The single knob that flips
   determinism is context depth crossing one prefill epoch (4,096 tokens).
5. **The content channel is deterministic at every depth tested (2k–32k here; 32k/180k in the
   L2 window).** A **content-only hash instrument** is usable at ≥8k; full-output
   (reasoning+content) hashes are only usable at ≤2k.

## Acceptance (task items 1–5)

| # | Item | Status |
|---|---|---|
| 1 | Pre-register the experiment set in PLAN.md before any graded request | **DONE** — commit `a09bb2b…`, 03:36:44Z; first graded request 03:39:22Z |
| 2 | Produce a deterministic instrument — or prove there is none | **Proved none exists at ≥8k** (R1+R2: cap0/cap8 × fresh/cached × alone/aside × same/different prompt all diverge). Instrument at ≥8k = content-only hash (R5, 13/13 groups content-stable); at ≤2k full-output byte/hash test |
| 3 | One instrument: exact request parameters, metric definition, pass/fail rule | §Instrument below (greedy `temperature 0`, `max_tokens 256`, `min_tokens 256`, `top_p 1`, `top_k 0`, `draft 0`, `ignore_eos true`; metric = sha256 of `reasoning+content` or content-only; pass = byte-identical across ≥3 spaced replicates; recipe: `det.py --phase run --set <name>` sets) |
| 4 | Cost of the deterministic condition, if one exists | §Cost. The only deterministic condition at ≥8k is "none". At ≤2k, determinism is free under both caps. cap0 vs cap8 single-request cost is identical (TTFT 22.7 s fresh / 2.9 s cached, ~37.7 tok/s decode); cap0's cost = losing cached-prompt TTFT (2.9 s → 22.7 s per repeat, ~8×) — and it does not buy back determinism at ≥8k |
| 5 | Run at least one graded window; production restored and verified | **DONE** — one window, 39/39 graded requests ok, final verify PASS (program sha, reg=ready, 391 probe, readyz 200, deckcap=8, units active, device held only by unit) |

## Results (matrix, verbatim from `results/matrix.txt`)

```
group (shape x condition)                            n    distinct   deterministic
depth-2k (cap8, H-depth)                             3    1          YES
depth-8k (cap8, H-depth)                             3    3          no (3)
depth-16k (cap8, H-depth)                            3    3          no (3)
depth-32k (cap8, H-depth)                            3    3          no (3)
32k same prompt (cap8, H-cache)                      3    3          no (3)
2k same prompt (cap8, control)                       2    1          YES
32k same prompt (cap0, H-cache)                      3    3          no (3)
2k same prompt (cap0, control)                       2    1          YES
32k diff prompt P42 (cap8, H-replay)                 2    2          no (2)
32k diff prompt P43 (cap8, H-replay)                 2    2          no (2)
32k diff prompt P44 (cap8, H-replay)                 2    2          no (2)
32k same prompt ALONE (cap8, H-order control)        3    3          no (3)
32k same prompt ASIDE 3 concurrent (cap8, H-order)   2    2          no (2)
```

All divergences are in the reasoning channel (content channel identical in every group);
divergence character positions: 8k @159–209, 16k @177–185, 32k @126–367 (per-pair detail in
`matrix.txt`). Replicate pairs include fresh-vs-fresh (cap0: cached 0/0 on all pairs),
fresh-vs-cached, and cached-vs-cached — the divergence does not require a cache hit on either side.

## Interpretation against FINDINGS candidates

- **Inter-request prefix-cache state: excluded.** cap0 = no prefix records at all (gauge 0.0,
  `cached=0` on every request) and 3/3 distinct. FINDINGS E1's "informative outcome" is what
  happened.
- **Reachability gate: in-request multi-epoch prefill.** The flip sits exactly at
  prompt length crossing one prefill chunk (4,096 tokens): 2k (1 epoch) clean, 8k (2 epochs)
  fully broken. Within a single request, continuation epochs run with `span start != 0` — the
  same gate FINDINGS §4 identified for the state-reuse kernels (#1 conv-state replay,
  #2 SWA ring fork base) — but without any inter-request prefix record. So #1/#2 as
  *in-request* paths (or an as-yet-unidentified source behind the same gate) remain the
  mechanism candidates; #3 (fp8 K norm-clamp, FINDINGS) is the amplifier, not the whole story
  (it cannot explain 3/3 divergence at 8k, where near-tie density at 8,192 keys is low).
- **What this does NOT prove:** which kernel/path corrupts or forks state — that needs the
  serve-side launch trace (FINDINGS gap #9). The experiments narrowed the mechanism space to
  "anything that turns on at prefill-epoch ≥ 2 and produces a 1-ulp logit difference that the
  fp8 path amplifies in the first ~30–150 decode tokens."
- **New (not in prior windows):** 8k and 16k were never tested before; both are broken, same
  signature as 32k. The "≥32k" characterization from prior windows was an artifact of only
  testing 2k/32k/180k.

## Instrument (task item 3)

**At ≤2k context:** full-output identity test.
- Request: production model, `{"temperature": 0, "max_tokens": 256, "min_tokens": 256,
  "top_p": 1, "top_k": 0, "draft": 0, "ignore_eos": true}` (ignore_eos so the 2k arith/391
  style answers still consume 256 tokens; any fixed max_tokens works for the count task).
- Metric: sha256 over `reasoning + "\n===REASONING===\n" + content` (or byte-compare).
- Pass/fail: identical across ≥3 replicates spaced by ≥1 different request (eviction-safe);
  A-vs-A only, same program sha, same incarnation, no batch overlap.
- Cost: ~7 s/replicate (2k, fresh). Free under both caps.

**At ≥8k context (up to 196,608):** content-only identity test.
- Same request shape; metric = sha256 over `content` (final answer) only.
- Pass/fail: content identical across ≥3 replicates; **do not require reasoning identity.**
- Evidence for the pass-rule: content stable in 13/13 groups here (2k/8k/16k/32k, both caps,
  alone/aside, same/different prompt) and in the L2 window at 32k/180k.
- Caveat: content-only equality is necessary-not-sufficient for full determinism — it certifies
  "same answer", not "same trajectory". The reasoning channel diverges within the first
  ~30–150 tokens at every depth ≥8k; no instrument certifies full-output determinism there.
- Recipe: `python3 det.py --phase run --set {depth,cache8,replay,order-alone}` (cap8) /
  `--set cache0` after the cap0 swap; `--phase diff` rebuilds this matrix from
  `data/requests.jsonl`. Full window: `PLAN_COMMIT=<sha> ./run_det.sh` (trap restores
  production on any exit and verify[A]s).

**What does not work as an instrument (proven):** full-output hashes at ≥8k under any
combination of {cap0, cap8} × {fresh, cached} × {alone, 3-concurrent} × {same prompt,
different prompts}.

## Cost (task item 4)

| Condition | fresh 32k TTFT | cached 32k TTFT | decode | notes |
|---|---|---|---|---|
| cap8 (production) | 22.72 s | 2.90 s | 37.7 tok/s | cached = 28,672-token prefix hit |
| cap0 | 22.74 s | n/a (always fresh) | 37.6 tok/s | server model_duration 20.55 s/req |

- Single-request cost is identical under both caps. cap0's price is paid only on repeated
  prompts: every 32k repeat costs 22.7 s TTFT instead of 2.9 s (~8×).
- Since cap0 does not restore determinism at ≥8k, it has **no determinism benefit** — do not
  deploy cap0 for reproducibility.
- ≤2k: determinism is free under both caps (7/7 identical rows).

## Failure evidence

- 0 failed requests (39/39 ok, finish=length).
- 0 compile errors at every serve (3 serves: cap8 preflight, cap0, cap8 restore) + 1 trap restore.
- Journal: 0 lines matching fault|error|fail|cannot|panic|gcvm for `loom-serve-apu` since
  03:38:00Z (window start). dmesg page-fault count flat at baseline (21 → 21).
- Baseline dmesg note (pre-existing, pre-window): last fault at kernel uptime 864,036 s
  (~9.9 days) — before this window.
- Final verify PASS @ 03:48:02Z: program `4632583b…`, reg=ready, 391 probe "391", readyz 200,
  deckcap=8, both units active, device held only by loom-serve-apu.
- Deck/snapshots: `serve_deck.sh` created `loom-decks/inkling-apu-pool64-cap0.json` and
  systemd/unit backups in `$HOME/deploy-backups/` (`*.pre-det-cap0.*`, `*.pre-det-restore.*`,
  `*.pre-det-trap-restore.*`, `shas.pre-det-*`).

## Deviations and notes (honesty section)

1. **First launch aborted; trap exercised before any graded traffic.** An initial
   `run_det.sh` start at 03:37Z failed in the `baseline` step due to a driver bug
   (`phase_baseline` returned a dict → `sys.exit(dict)` → exit 1). The EXIT trap fired,
   re-served the production cap8 deck and verify[A] PASSed. **No graded request was sent**
   before the fix (baseline is step 2 of 3; smoke is non-graded by pre-registration). The
   aborted run also demonstrates the trap path works. Fixed, resynced, relaunched 03:39:17Z.
2. **`cost.json` cap8 server-side delta is invalid** (bracket spans two restarts; counters
   reset → negative deltas). Annotated in `cost.json`; client-side cap8 numbers used instead.
   The cap0 bracket is valid (single incarnation).
3. **Hash granularity:** the L2 counting task produces a near-fixed reasoning template plus a
   deterministic counting suffix, so byte-identical 256-token outputs can legitimately occur
   across *different* prompts once both runs resolve into the count (e.g. sha `12e13ffd…`
   appears for P43 r1, P44 r2 and P41-aside b1; it also matches the L2 window's m32k-s42 A
   arm). The metric is therefore conservative: a "distinct" count is a lower bound on
   distinct trajectories. This does not affect any verdict (the cap0 fresh-vs-fresh triples
   are same-prompt, so their 3-distinct result is unambiguous).
4. **2k prompt identity check:** 2k outputs do depend on the prompt (seed-different lines
   visible in the 2k replicates), i.e. the model attends to the log at 2k — the 2k-clean
   result is not an artifact of prompt-ignoring.
5. **`completed_epochs` counter** is finer-grained than prefill epochs (260.2/req at 32k);
   treat as reference only. `req_duration_hist` is not populated (0 buckets) on this build.

## Suggested next window (not run here — outside this task's scope)

1. Fine depth scan 4k/5k/6k/7k (single prompt, 3 replicates each, cap8) to localize the flip
   to the 4,096-token epoch boundary vs. somewhere in (2k, 8k). If the flip is exactly at
   4,096+, that is direct evidence for an in-request epoch-2 state path.
2. Serve-side launch/state tracing (FINDINGS gap #9) at 8k vs 2k: diff the kernel sequence and
   span/fork metadata between a clean (2k) and a divergent (8k) run — this is now the single
   discriminating experiment.

---

## Correction (2026-12-07, record repair — appended; nothing above changed)

**The "Instrument (task item 3)" section above recommends a metric this lane's own code does not
implement.** Its ≤2k recommendation is `sha256(reasoning + "\n===REASONING===\n" + content)`
(reasoning-first), while this lane's pre-registered metric (`PLAN.md` §3 "Metrics (exact)") and the
driver `det.py:227` both compute `sha256(content + "\n===REASONING===\n" + reasoning)`
(content-first), and every committed receipt in `results/` is content-first. The two forms are
different hash functions of the same pair; a reader following the Instrument section with `det.py`
would hash the wrong one. No verdict in this lane is affected: the receipts were produced by the
code's content-first form, and the defect lane's M3 control of 2026-12-07 recorded both orderings
per rep and they agreed on all six graded reps
(`apu-determinism-defect-20261206/M3-REPORT-20261207.md`). The reasoning-first form survives as
the pre-registered decision observable of that lane (`M3-PREREG-20261207.md` P6, implemented as
`h_a5` in `m3_dirty_arena.py`); see that lane's `FINDINGS.md` §2 correction block.
