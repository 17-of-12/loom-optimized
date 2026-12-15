# PLAN — Lane W2-A falsifier window: reference R9700 at 4x33K, max_new 256, casper GPU 1 (2026-12-15)

**Pre-registered before the first measurement. This file's mtime precedes the run log; any
decision number taken before this plan existed is void.** The decision is the output of
`analyze_w2a.py` (frozen with this plan), never a mean of means. Measurement only, no deploy.
Production program `113c95b7…` on the `inkling-4x192k-agent` deck is restored and verified at
the end (restore contract below).

## Question

Does the reference R9700 package, at the **same 4x33K / max_new 256 shape** at which our own
program was measured, beat our aggregate decode rate of **164.36 tok/s** — i.e. does the
"rebase onto the reference" premise survive a like-shape falsifier window?

## Arms

| arm | what | identity |
|---|---|---|
| **REF** (measured here) | reference package `loom-fun-staging/unsloth-Inkling-2-Mini-loom-r9700`, programs sha256 `540ca170082badc9f8f257c47ed1bf71b8f19562948f9bb59355971d59bbf63e` (the package's own REPORT.md, present in `/home/austinsr/ref9700-scratch/REPORT.md`), served from `/home/austinsr/ref9700-scratch/model.json` (sha `81c47371aec3b190662cfbff361a354a98a2f9c92827fd0a7a54ef40a2768de6`, read 2026-12-15) on checkpoint `Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf_file` (17,629,760,736 B, sha256 `e64276656f072e9b2197a61723667cbdb71da66a716ffd966e572c21088f3cd3`, symlinked from `parameter/`). Undrafted — the reference has no draft path. |
| **baseline** (not re-run) | our program `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`, attnvar-window-20261213 arm A (stock), undrafted deck `deploy-fp8-4x192k-big.draft0.json` (sha `50b7453c…`), same workload shape, 16 measured rounds: median **164.36** tok/s (min 160.80, max 166.28; exact median of the 16 values 164.3619). Evidence: `tools/c2/attnvar-window-20261213/evidence/{ANALYZER-OUTPUT.txt,pins.json}`. |

The baseline is taken from the committed attnvar record, not re-measured: same workload file,
same harness (byte-identical `workload.py` sha `960dc56d…`), same metric.

## Service configuration (REF arm) — the staged refwin invocation, unchanged

Identical to `/home/austinsr/refwin-20261214/driver.sh` (the controller-verified working
reference driver), served via drop-in `99-refwin.conf` on unit `loom-serve-gfx12` (GPU 1,
`GPU-df296ae94fa9916a`), port 8402:

```
--device=amdgpu://GPU-df296ae94fa9916a?completion_spin_ns=4294967295
--model=/home/austinsr/ref9700-scratch/model.json --preset=chat-r9700
--pool_backing=fixed --workers=8 --listen=127.0.0.1:8402
--device_profiling_mode=dispatch-events
--device_profiling_output=<per-round bundle, deleted after each round>
--device_profiling_flush_interval_ms=100
```

**Confounds, pre-registered (direction noted, not adjusted — the dispatch directs reuse of this
staging, and these are the settings under which the reference's on-record numbers 229.8 / 238.72
were taken):**

- The baseline (attnvar arm A) ran under the production-shaped drop-in:
  `--pool_backing=elastic --memory_bytes=32256mib`, no `completion_spin_ns` override, no
  dispatch-events profiling. The REF arm runs fixed pool, max spin, workers=8, profiling ON.
- `completion_spin_ns=4294967295` (active wait) **favors** the reference relative to baseline;
  dispatch-events profiling **penalizes** it (overhead). Net direction undetermined; if the
  window lands inside the inconclusive band, the config gap is the first thing to revisit.
- The reference is measured as its own staging serves it: that is the falsifier's target.

## Workload (shape — identical to attnvar)

- Harness `workload.py` sha256 `960dc56dc2d8f3198825f985a272b8454c5b64faf408f596d6f93311fcb9f713`
  (byte-identical to the attnvar-pinned harness; verified on casper 2026-12-15).
- Prompts: the attnvar 4 fixed prompts, `prompts.json` sha256
  `9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c` (verified on casper
  2026-12-15; each session 33,390 prompt tokens).
- 4 concurrent sessions, **max_new 256**, temperature 0.0, seed 7, streaming.
- **Shape gate**: any session with `prompt_tokens` outside [30000, 34000] → round REFUSED
  (`SHAPE_REFUSED`, rc 1, no summary).
- **Prefix-cache gate**: any session with `cached_tokens > 0` → round REFUSED
  (`PREFIX_CACHE_REFUSED`, rc 1, no summary). Fresh restart before every round + token-disjoint
  prompts make this a should-never-fire gate.
- **Metric** (as attnvar's analyze.py computes it): per session
  `tok_s = (completion_tokens - 1) / (t_last - t_first)` (decode-only, first generated token to
  last); run aggregate = sum of the four sessions' `tok_s`. The only decision metric.
- Per round also recorded: per-session TTFT, decode_s, tokens, tok/s, cached_tokens.

Temperature-0 note: as in attnvar, this is a dispatched fixed-prompt comparison, not a campaign
benchmark number (BENCHMARK-METHOD.md §0); no campaign claim is made from this window.

## Round structure

- **17 rounds total = 1 warm-up (round 1, discarded) + 16 measured rounds (rounds 2..17)**,
  mirroring the baseline structure (attnvar: 17 cycles, cycle 1 warm-up, 16 measured).
- **Every round starts from a fresh reference service**: drop-in write + `systemctl restart`
  (empty pool, empty prefix cache, cold page tables), the same fresh-start state for every round.
- Wall-time basis for 16 measured rounds (fixed before running): observed reference
  restart→ready ≈ 3 s (refwin-20261214 driver.log); observed 4x33K wall at max_new 16 = 40.3 s;
  at max_new 256 the decode tail adds ~10-15 s → ≈ 55-70 s workload + ≈ 15-30 s
  stop/record/restart overhead → ≈ 70-100 s/round → 17 rounds ≈ **20-30 min**. The 120-min hard
  cap (below) therefore admits all 16 measured rounds with ≥ 4x margin; **no reduction needed**.
- Hard cap: **120 min from driver start, 15 min stop buffer**; after each round the driver
  projects completion (elapsed + remaining rounds x (mean workload wall + 60 s)); if the
  projection exceeds cap − buffer it stops, restores, writes `cap_stop.json`, verdict flagged
  UNDERPOWERED.

## Statistic and decision rule (computed by `analyze_w2a.py`; frozen)

On the 16 measured-round aggregates (warm-up excluded):

```
ref_median = median(aggregate tok/s, rounds 2..17)
ratio      = ref_median / 164.36          (baseline: attnvar arm A median)
```

| condition | verdict | meaning |
|---|---|---|
| ratio < 0.95 | **FALSIFIED-KEEP-OURS** | falsifier fires: the base choice flips to keep-ours |
| ratio >= 1.05 | **REBASE-STANDS** | rebase premise stands |
| 0.95 <= ratio < 1.05 | **INCONCLUSIVE** | inside the band; name it |

(Bands in tok/s at baseline 164.36: falsifier below 156.14; rebase at or above 172.58.)

Window-level falsifiers (adapted from attnvar, applied before the decision):

1. **CARD_FAULT**: any round with GPU-1 page-fault delta > 0 (cumulative `dmesg`
   `0000:64:00.0 … page fault` counter, baseline recorded pre-window) → driver halts, restores
   once, NO retry (AGENTS.md trap 46); window void.
2. **DRIFT**: |median(last 4 measured aggregates) / median(first 4 measured aggregates) − 1|
   > 0.05 → window void, verdict INCONCLUSIVE-WINDOW-VOID.
3. **UNDERPOWERED**: fewer than 16 measured rounds (refused round, rc != 0, cap stop) → the rule
   is applied literally to the rounds on hand, flagged UNDERPOWERED; with < 12 measured rounds
   the verdict is additionally flagged WEAK (median over < 12 points) — a REBASE-STANDS on < 12
   rounds cannot stand.
4. **Registration / hard failure**: reference fails to register at any round, service dies
   mid-round, or 3 cumulative refused/failed rounds → halt, restore immediately, report verbatim.
5. **REFUSED round** (rc 1 from the gates, service healthy): recorded, does not count toward the
   16, window continues; 3 cumulative → halt (rule 4).

## Known structural property of the reference at this shape (pre-registered observation)

The refwin-20261214 max_new-16 run (summary.json on casper) showed sessions 0/1/3 at TTFT
29.84 s and session 2 at TTFT 40.10 s — one session's prefill completing ~10 s late, decoding
alone at 91.45 tok/s vs 49.09 for the three concurrent streams; aggregate 238.72 was therefore a
mixture, not four truly concurrent decode streams. At max_new 256 the same scheduler behavior may
recur (the decode window is longer, so per-stream rates are measured over ~3-5 s instead of
~0.3 s). **Pre-registered handling**: the decision stays on the aggregate exactly as attnvar
computes it; per-session rates are reported alongside every round; a staggered-TTFT structure is
reported as a property of the reference service at this shape and is **not** a refusal criterion
(the only refusal criteria are cached>0 and the shape gate).

## Restore contract (every exit path: normal, failure, cap stop, ERR, SIGINT, SIGTERM)

1. Remove `99-refwin.conf`, `systemctl daemon-reload`, `reset-failed`, `systemctl start
   loom-serve-gfx12`.
2. Wait for model `inkling-4x192k-agent` to be listed (≤ 180 s).
3. Verify: unit active; `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` sha256 ==
   `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` (read-only check);
   a real completion returns text; write `restore_final.json` (gpu state, dropin absence,
   program sha, unit, model id).
4. From venus: `bash /home/user/projects/lean-kernel/scripts/casper-serve-ready.sh` must print
   `READY: models=1 probe=…`; read-back pasted into the report.

A window that leaves the service down or on a non-production program is an outage on the fleet
host — the restore is mandatory, not best-effort.

## Boundaries

GPU 1 (`GPU-df296ae94fa9916a`, BDF `0000:64:00.0`) only. GPU 0 (`radiance-qwen4` / `:8081`),
the qwen service and `casper-gpu-api` untouched. No writes under `/opt/loom` (read-only sha
checks only); the reference is served from `/home/austinsr/ref9700-scratch` via the drop-in.
No deploys, no builds on casper. One service at a time. Every invocation timeout-bounded.
Scratch on casper: `/home/austinsr/refw2a-20261215/` (work dir here:
`loom-optimized:tools/c2/refbase-20261215/w2a-ref256-window/`).

## Reproduce

```
# casper (as austinsr):
#   scp run_window.sh + this dir's evidence into /home/austinsr/refw2a-20261215/
#   sha-verify workload.py + prompts.json against the pins above
#   nohup timeout -k 60 130m bash /home/austinsr/refw2a-20261215/run_window.sh &
# venus:
#   python3 analyze_w2a.py runs/        # frozen rule; output pasted into REPORT.md
```