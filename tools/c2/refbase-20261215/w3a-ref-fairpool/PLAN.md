# PLAN — Lane W3-A fair-pool reference window: reference R9700 at 4x33K, max_new 256, casper GPU 1 (2026-12-15)

**Pre-registered before the first measurement. This file's mtime precedes the run log; any
decision number taken before this plan existed is void.** The decision is the output of
`analyze_w3a.py` (frozen with this plan), never a mean of means. Measurement only, no deploy.
Production program `113c95b7…` on the `inkling-4x192k-agent` deck is restored and verified at
the end (restore contract below).

## Question

With a pool that holds **all 4 sessions'** 33K KV — the configuration W2-A identified as
missing (`w2a-ref256-window/REPORT.md`: the reference's `--pool_backing=fixed` default holds
only 3 of 4 sessions' 33K KV and serializes the 4th, +16.2 s TTFT) — does the reference R9700
package beat our aggregate decode rate of **164.36 tok/s** at the same 4x33K / max_new 256
shape (attnvar-window-20261213 arm A, truly 4-concurrent, TTFT spread 0.003 s)?

W2-A measured the reference as its staging serves it (fixed, under-provisioned pool):
aggregate median 201.97 tok/s, but a 3-concurrent + 1-solo mixture; per-stream concurrent
rates are a tie (40.69 ref vs 40.97 ours, ratio 0.993) and the 4-session batch wall is worse
(55.3 s vs 37.3 s). W2-A pre-registered prediction (REPORT.md, finding 3): "a pool fix that
makes the reference 4-concurrent would likely land near 4x~40 = ~160, i.e. near our number,
not above it (prediction, not measured)." This window measures that prediction.

## Arms

| arm | what | identity |
|---|---|---|
| **REF-FAIR** (measured here) | reference package `loom-fun-staging/unsloth-Inkling-2-Mini-loom-r9700`, programs sha256 `540ca170082badc9f8f257c47ed1bf71b8f19562948f9bb59355971d59bbf63e`, served from `/home/austinsr/ref9700-scratch/model.json` (sha `81c47371aec3b190662cfbff361a354a98a2f9c92827fd0a7a54ef40a2768de6`) on checkpoint `Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf_file` (17,629,760,736 B, sha256 `e64276656f072e9b2197a61723667cbdb71da66a716ffd966e572c21088f3cd3`, symlinked from `parameter/`). Undrafted. **Pool policy: elastic** (see sizing below). |
| **baseline** (not re-run) | our program `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`, attnvar-window-20261213 arm A (stock), undrafted deck, same workload shape, 16 measured rounds: median **164.36** tok/s (min 160.80, max 166.28). Pool policy under which it was measured: `--pool_backing=elastic --memory_bytes=32256mib` (production-shaped drop-in; W2-A PLAN.md). Evidence: `tools/c2/attnvar-window-20261213/evidence/{ANALYZER-OUTPUT.txt,pins.json}`. |

The baseline is taken from the committed attnvar record, not re-measured: same workload file,
same harness (byte-identical `workload.py` sha `960dc56d…`), same metric.

## How the pool is sized — mechanism discovery (done before this plan, evidence below)

Candidate mechanisms named by the dispatch: `loom-serve --help`, `--memory_bytes`,
`--pool_backing=elastic`, preset pool field, deck. What was found, in order:

1. **`loom-serve --help` (0.3.0, casper, 2026-12-15)**: `--pool_backing=""` — "elastic shares
   demand-committed parameter/state/workspace slabs; fixed backs retained storage eagerly and
   supports device address sanitization. Single-device option; **default elastic**."
   `--memory_bytes=""` — "Shared **elastic** physical-backing budget; **a nonzero limit requires
   elastic backing**. … Zero selects physical source capacity; a nonzero budget can tighten it."
   `--weight_slab_bytes` / `--state_slab_bytes` are slab granularities, "Ignored for fixed
   backing". **`--help=all` shows no flag that sizes a fixed pool.**
2. **Published serving contract** (`https://rocm.github.io/hrx-system/loom/serving/model-documents/`,
   fetched 2026-12-15T04:2xZ, saved `evidence/model-documents.txt`), verbatim:
   > "Cache addressability is serving policy, not a model field. **Fixed backing reserves one
   > context_capacity shared across the model's resident rows.** Elastic backing derives each
   > model's addressable page count from the selected backing pool's physical capacity and the
   > source-declared bytes per cache page. An explicit memory_bytes budget can tighten that
   > bound. There is no fixed per-model token quota: a model can address the pages that could
   > fill the shared pool, without committing them or allocating a page directory for the entire
   > range. If the backend cannot report physical capacity, registration requires an explicit
   > pool budget instead of inventing a default."
3. **W2-A empirical confirmation**: fixed backing held 3 sessions' 33,390-token KV
   (3 × 33,390 = 100,170 positions) but not the 4th (4 × 33,390 = 133,560), every round, with
   a rotating late session — exactly consistent with a single `context_capacity` reservation of
   131,072 positions sitting between the two (100,170 < 131,072 < 133,560).
4. **Preset/deck fields**: reference preset `chat-r9700` (in the pinned model.json) carries
   `rows: 4`, `context_capacity: 131072`, `prefill_capacity: 2048`, `checkpoint_capacity: 4`,
   `max_tokens: 4096`, `session_cache_capacity: 0`, `prefix_cache_capacity: 16` — **no pool-size
   field**; its `memory.workload` note gives the reference's own cost model: "measured: 19.9 GB
   + 39.4 KB per context position". The production deck
   (`deploy-inkling-4x192k-agent.json`, sha `ab5de9d3…`) sets `rows: 4`, `context_capacity:
   196608`, `draft_depth: 2`, `prefix_cache_capacity: 2`, `admission_overtakes: 0` and is served
   elastic — deck fields are deployment capacities, not a pool-size knob for the reference.

**Decision — the fair pool is `--pool_backing=elastic --memory_bytes=32256mib`:**

- Elastic backing derives addressable KV pages from the pool's physical capacity (GPU 1:
  R9700, 32,624 MB VRAM) and commits demand slabs; the 32256mib budget (31.5 GiB) is the exact
  value production and the attnvar baseline use, so the W3-A pool policy is **identical to the
  policy under which our 164.36 was measured** — the comparison is like-for-like on the pool
  axis, which is the point of this lane.
- Sizing arithmetic (declared before running): KV demand = 4 × 33,390 = 133,560 positions ×
  39.4 KB/position (reference's own note) ≈ 5.3 GB; weights+overhead ≈ 19.9 GB (preset note) →
  ≈ 25.2 GB total, inside both the 31.5 GiB budget and physical capacity. The budget does not
  tighten below demand; admission of all four sessions is then decided by physical admission,
  which the per-round concurrency gate checks empirically (below). A pool that still cannot hold
  all 4 sessions shows up as staggered TTFT, never as a silent count.
- Fixed backing with a larger reservation is NOT used: no size flag exists for it (item 1), and
  editing the reference's `context_capacity` would change the model document under test (new
  sha) and conflate pool policy with a different preset.

## Service configuration (REF-FAIR arm)

Identical to the W2-A executed drop-in (`w2a-ref256-window/run_window.sh`, casper-run sha
`64c61894…`) **except the pool policy**, which is the single changed variable:

```
--device=amdgpu://GPU-df296ae94fa9916a?completion_spin_ns=4294967295
--model=/home/austinsr/ref9700-scratch/model.json --preset=chat-r9700
--pool_backing=elastic --memory_bytes=32256mib        # <-- W2-A had --pool_backing=fixed (default size)
--workers=8 --listen=127.0.0.1:8402
--device_profiling_mode=dispatch-events               # flags casper-verified, docs/45-PROFILING-STACK.md
--device_profiling_output=/home/austinsr/refw3a-20261215/ref-round.irpf
--device_profiling_flush_interval_ms=100
```

Served via drop-in `99-refwin.conf` on unit `loom-serve-gfx12` (GPU 1, `GPU-df296ae94fa9916a`),
port 8402; fresh `systemctl restart` before every round (empty pool, empty prefix cache, cold
page tables), same fresh-start state for every round.

**Confounds, pre-registered (direction noted, not adjusted — W3-A changes exactly one variable
against W2-A so the W2-A↔W3-A delta is the pool):**

- Versus the **baseline** (164.36): the baseline ran elastic 32256mib with **no**
  `completion_spin_ns` override and **no** dispatch-events profiling. `completion_spin_ns=
  4294967295` (active wait) **favors** the reference; dispatch-events profiling **penalizes**
  it (per-dispatch overhead; the bundle is recorded and deleted per round for hygiene). Net
  direction undetermined; if the window lands inside the inconclusive band, this config gap is
  the first thing to revisit, and the W2-A↔W3-A pair remains the clean pool A/B either way.
- Versus **W2-A**: identical staging except fixed→elastic (+budget). Any W3-A↔W2-A difference
  is the pool policy, up to run-to-run variance (W2-A measured ~1% aggregate variance, 197.3–204.6).
- The reference is measured as served here, under the pool policy this plan declares; no
  source, program or preset edit of the reference package (model.json sha pinned in preflight).

## Workload (shape — identical to attnvar and W2-A)

- Harness `workload.py` sha256 `960dc56dc2d8f3198825f985a272b8454c5b64faf408f596d6f93311fcb9f713`
  (byte-identical to the attnvar/W2-A-pinned harness; sha re-verified on casper after staging copy).
- Prompts: the attnvar 4 fixed prompts, `prompts.json` sha256
  `9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c` (re-verified after copy;
  each session 33,390 prompt tokens).
- 4 concurrent sessions, **max_new 256**, temperature 0.0, seed 7, streaming.
- **Shape gate**: any session with `prompt_tokens` outside [30000, 34000] → round REFUSED
  (`SHAPE_REFUSED`, rc 1, no summary).
- **Prefix-cache gate**: any session with `cached_tokens > 0` → round REFUSED
  (`PREFIX_CACHE_REFUSED`, rc 1, no summary). Fresh restart before every round + token-disjoint
  prompts make this a should-never-fire gate.
- **Metric** (as attnvar's analyze.py computes it): per session
  `tok_s = (completion_tokens - 1) / (t_last - t_first)` (decode-only, first generated token to
  last); run aggregate = sum of the four sessions' `tok_s`. The only decision metric.
- Per round also recorded: per-session TTFT, decode_s, tokens, tok/s, cached_tokens; wall time
  all-four-done; GPU state before/after (page-fault delta).

Temperature-0 note: as in attnvar/W2-A, this is a dispatched fixed-prompt comparison, not a
campaign benchmark number; no campaign claim is made from this window.

## Concurrency gate (NEW vs W2-A; per the dispatch)

A round is **concurrent** iff all four sessions' TTFTs lie within **1.0 s** of each other
(spread = max − min ≤ 1.0 s). Otherwise the round is **serialized**: it is reported as such in
the per-round table and structure census, and it is **excluded from the decision median** —
never silently counted as a 4-concurrent measurement. Threshold basis: the observed structure is
strongly bimodal — the baseline's truly-concurrent rounds had spread 0.003 s, W2-A's serialized
rounds 16.1–16.4 s — so any threshold in [0.1, 10] s classifies both populations identically;
1.0 s is the dispatch's "~1 s". The analyzer prints every round's spread so the classification
is auditable per round.

Decision set = the **concurrent** measured rounds (rc 0, gates passed, spread ≤ 1.0 s).

## Round structure

- **17 rounds total = 1 warm-up (round 1, discarded) + 16 measured rounds (rounds 2..17)**,
  mirroring the baseline and W2-A structure. Declared: fewer is acceptable if a round is
  refused/halted — the rule is then applied literally to the concurrent rounds on hand and
  flagged (below).
- **Every round starts from a fresh reference service**: drop-in write + `systemctl restart`.
- Wall-time basis for 16 measured rounds (fixed before running): W2-A measured ~63 s/round
  end-to-end (17 rounds in 17 min 51 s). W3-A expectation: 4-way prefill contends (TTFT likely
  above W2-A's 3-way 35.9 s; the reference prefills ~33.4K tok in ~9.9 s solo, W2-A REPORT),
  4-concurrent decode ≈ 6.2–7 s if per-stream rates land near W2-A's 40.7 — workload wall
  ≈ 47–60 s + ≈ 10–20 s stop/record/restart → ≈ 60–80 s/round → 17 rounds ≈ **17–23 min**.
  The 120-min hard cap (below) admits all 16 measured rounds with ≥ 5x margin; **no reduction
  needed**.
- Hard cap: **120 min from driver start, 15 min stop buffer**; after each round the driver
  projects completion (elapsed + remaining rounds × (mean workload wall + 60 s)); if the
  projection exceeds cap − buffer it stops, restores, writes `cap_stop.json`, verdict flagged
  UNDERPOWERED.

## Statistic and decision rule (computed by `analyze_w3a.py`; frozen)

On the 16 measured rounds (warm-up excluded), split by the concurrency gate:

```
conc      = measured rounds with TTFT spread <= 1.0 s   (decision set)
ref_median = median(aggregate tok/s over conc)
ratio      = ref_median / 164.36                        (baseline: attnvar arm A median)
```

| condition | verdict | meaning |
|---|---|---|
| ratio < 0.95 | **FALSIFIED-KEEP-OURS** | the fair-pool reference does not beat ours; base choice stays keep-ours |
| ratio >= 1.05 | **REBASE-STANDS** | the reference beats ours even with a fair pool; rebase premise stands |
| 0.95 <= ratio < 1.05 | **INCONCLUSIVE** | inside the band; name it |

(Bands in tok/s at baseline 164.36: falsifier below 156.14; rebase at or above 172.58.)
Boundary comparisons carry a 1e-9 epsilon (representation error only; W2-A's analyzer lesson).

Concurrency-census handling (fail-closed, declared before running):

- `n_conc == 0`: verdict **INCONCLUSIVE-NO-CONCURRENT-ROUNDS** — the fair pool did not produce
  4-concurrent decode; the question "does the fair-pool reference beat 164.36 at 4-concurrent"
  is not answerable from the data; the serialized structure is reported, and the all-rounds
  mixture median is printed for reference only, never as the verdict input.
- `1 <= n_conc < 12`: verdict + **WEAK** flag (REBASE-STANDS cannot stand on < 12 points).
- `12 <= n_conc < 16`: verdict + **UNDERPOWERED** flag.
- Serialized rounds are always reported (count, TTFT spreads, mixture medians) so the census is
  visible whichever way the verdict falls.

Window-level falsifiers (adapted from W2-A/attnvar, applied before the decision):

1. **CARD_FAULT**: any round with GPU-1 page-fault delta > 0 (cumulative `dmesg`
   `0000:64:00.0 … page fault` counter, baseline 89 recorded 2026-12-15T04:29Z) → driver halts,
   restores once, NO retry (AGENTS.md trap 46); window void.
2. **DRIFT**: |median(last 4 concurrent aggregates) / median(first 4 concurrent aggregates) − 1|
   > 0.05 → window void, verdict INCONCLUSIVE-WINDOW-VOID (needs >= 2 points per side).
3. **UNDERPOWERED / WEAK**: as above, on the concurrent-round count.
4. **Registration / hard failure**: reference fails to register under elastic backing at any
   round (a real possibility — the package's own REPORT.md only documents fixed backing),
   service dies mid-round, or 3 cumulative refused/failed rounds → halt, restore immediately,
   report verbatim. **A registration failure under elastic is itself a reported result.**
5. **REFUSED round** (rc 1 from the gates, service healthy): recorded, does not count, window
   continues; 3 cumulative → halt (rule 4).

## Restore contract (every exit path: normal, failure, cap stop, ERR, SIGINT, SIGTERM)

1. Remove `99-refwin.conf`, `systemctl daemon-reload`, `reset-failed`, `systemctl start
   loom-serve-gfx12`.
2. Wait for model `inkling-4x192k-agent` to be listed (≤ 180 s).
3. Verify: unit active; `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` sha256 ==
   `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` (read-only check);
   a real completion returns text; write `restore_final.json` (gpu state, dropin absence,
   program sha, unit, model id, verify_ok).
4. From venus: `bash /home/user/projects/lean-kernel/scripts/casper-serve-ready.sh` must print
   `READY: models=1 probe=…`; read-back pasted into the report.

A window that leaves the service down or on a non-production program is an outage on the fleet
host — the restore is mandatory, not best-effort.

## Boundaries

GPU 1 (`GPU-df296ae94fa9916a`, BDF `0000:64:00.0`) only. GPU 0 (`radiance-qwen4` / `:8081`),
the qwen service and `casper-gpu-api` untouched. No writes under `/opt/loom` (read-only sha
checks only); the reference is served from `/home/austinsr/ref9700-scratch` via the drop-in;
the reference package is not edited (model.json / program / GGUF shas pinned in preflight).
No deploys, no builds on casper. One service at a time. Every invocation timeout-bounded.
Scratch on casper: `/home/austinsr/refw3a-20261215/` (work dir here:
`loom-optimized:tools/c2/refbase-20261215/w3a-ref-fairpool/`; no git commit from this lane).

## Preflight pins (fail-closed, checked in the driver before round 1)

- production program `113c95b7…` active; production model `inkling-4x192k-agent` listed;
- `prompts.json` `9beebe04…`, `workload.py` `960dc56d…` (sha-verified after staging copy);
- reference `model.json` `81c47371…`; reference GGUF size 17,629,760,736 B + sha `e6427665…`
  (hashed in preflight, ~1 min);
- page-fault baseline recorded; disk on /home/austinsr > 5 GiB free;
- any mismatch → `REFUSING`, no rounds run, production untouched.

## Reproduce

```
# casper (as austinsr):
#   mkdir /home/austinsr/refw3a-20261215; scp run_window_w3a.sh + workload.py + prompts.json there
#   sha-verify workload.py + prompts.json against the pins above
#   nohup timeout -k 60 130m bash /home/austinsr/refw3a-20261215/run_window_w3a.sh &
# venus:
#   python3 analyze_w3a.py runs/ --json evidence/analysis.json   # frozen rule; output pasted into REPORT.md
```