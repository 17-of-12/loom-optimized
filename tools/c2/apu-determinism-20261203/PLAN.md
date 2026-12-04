# PLAN — apu-determinism-20261203: run the deciding experiments for the ≥32k greedy non-reproducibility

**Host:** `strix-play` (192.168.6.143, gfx1151 Strix Halo), service `loom-serve-apu.service`
(+ guard `loom-pool-guard-apu.service`), port 8402, `--memory_bytes=64gib`. Deck
`$HOME/loom-decks/inkling-apu-pool64.json` (rows 4, context_capacity 196,608, prefill
4,096, max_tokens 16,384, draft_depth 0, **prefix_cache_capacity 8**). Model
`inkling-apu-pool64`. Program sha256 (must be live throughout):
`4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`.
Written and committed **before any graded request** of this window.

**Question:** the production APU service is not bit-reproducible at t=0 at ≥32k context
(`apu-spanl1-lds-l2-20261203`: 2k A-vs-A byte-identical; 32k/180k not; one 3-replicate
diagnostic gave 3 distinct outputs; divergence always in the first ~35–70 reasoning
tokens). `apu-nondeterminism-20261203/FINDINGS.md` ruled out arithmetic (every float
reduction is order-fixed; the t=0 sampler is max-then-lowest-index, so different outputs
require different logits) and ranked the live candidates, all **state-reuse** mechanisms:
(1) reused-prefix conv-state replay reading a capture buffer indexed by `length-k`,
well-defined only for `length ≤ 8` (`g_ink_sconv_replay_all`); (2) split-vs-flash2 SWA ring
base (`ring_rd` vs `ring_wr`, fork copy gated on `length < 1024`); (3) fp8 K norm-clamp
compressing the top-2 score gap (amplifier, grows with `n_keys`); (4) page map not bounded
by `pool` (cross-plane aliasing). This window decides, by experiment, **which single
variable flips determinism at 32k** — or proves no deterministic condition exists in the
space tried — so the equivalence ladder can regain a usable ≥32k rung.

## 1. Request shapes (exact)

Every graded request: `temperature 0.0`, `max_tokens 256`, streaming
`stream_options.include_usage`, unique `X-Loom-Session`. One request at a time **except**
S-order-aside (two 4-way concurrent batches). Per-request HTTP timeout 600 s; the live
program sha256 is re-read from unit → deck → package → `program/llm.loom` before every
request (drift = abort + restore).

**Prompts (byte-exact; sha256 verified before first send):**

| id | source | tokens | sha256 (16) |
|---|---|---|---|
| P41 | L2 window `m32k-s41` (the prompt that diverged) | 31,996 | `43257ec0b6bb7521` |
| P42 | L2 window `m32k-s42` | 31,996 | `93c9955af6539dba` |
| P43 | L2 window `m32k-s43` | 31,996 | `76f45662d0b2dee3` |
| P44 | L2 window `m32k-s44` | 31,996 | `5cbed558a56c71ed` |
| P31 | L2 window `m2k-s31` | 1,996 | `4a5c194e84aecfa6` |
| P32/33/34 | L2 window `m2k-s32/33/34` | 1,996 each | `928a57dc`/`0392c249`/`d70fd245` |
| F45-d (d ∈ {2k,8k,16k,32k}) | pool64 generator `prompt_for` (same seed 45 at four char budgets ⇒ the log body at 2k/8k/16k is an exact line-boundary truncation of the 32k log body — the generator emits lines sequentially from `random.Random(45)`, so the prefix is stable per seed; the fixed task question is appended at the end of every depth; prefix-stability **asserted before send**) | fitted | recorded |

F45 is fitted through the server's own `POST /tokenize` (never estimated) to:

| depth | target | band |
|---|---|---|
| 2k | 2,000 | [1,900, 2,100] |
| 8k | 8,000 | [7,500, 8,500] |
| 16k | 16,000 | [15,500, 16,500] |
| 32k | 32,000 | [31,500, 32,500] |

**Deck conditions.** Only two decks, both served via `serve_deck.sh` (unit backup +
auto-revert built in):
- **cap8** = production deck `inkling-apu-pool64.json` (`prefix_cache_capacity 8`),
- **cap0** = `inkling-apu-pool64-cap0.json` (rendered on the box from the production deck
  by changing **only** `definition.prefix_cache_capacity` to `0`; same name, same
  `model.path`, every other field byte-identical).
The deployed program is **never changed**. cap0 condition self-check (in-band): every
request of S-cache0 must report `usage.cached == 0` and the
`loom_serve_model_observation{field="prefix_cache_endpoints"}` gauge must stay 0 — if any
request shows `cached > 0`, the cap0 group is marked **INVALID** (condition not active),
production is restored, and that group is excluded from the matrix with the failure
recorded.

## 2. Experiment sets (execution order; all graded unless marked)

| set | condition | shape (replicates) | requests |
|---|---|---|---|
| S0 warmup (not graded) | cap8 | one 2k greedy, 64 tokens | 1 |
| **S-depth** (H-depth) | cap8, sequential | F45 at 2k/8k/16k/32k, **3 reps each** | 12 |
| **S-cache8** (H-cache, treatment) | cap8, sequential | P41 ×3, then P31 ×2 (control) | 5 |
| deck swap → cap0 (verify: reg ready, 391, deck readback `prefix_cache_capacity=0`, gauge 0) | | | |
| **S-cache0** (H-cache, control) | cap0, sequential | P41 ×3, then P31 ×2 (control) | 5 |
| deck swap → cap8 (verify) | | | |
| **S-replay** (H-replay) | cap8, sequential | pass1: P42, P43, P44; pass2: P42, P43, P44 — **no prompt is ever re-sent within a pass**; each prompt's two sends have the two other 32k prompts between them | 6 |
| **S-order-alone** (H-order, control) | cap8, sequential, no other traffic | P41 ×3 | 3 |
| **S-order-aside** (H-order, treatment) | cap8, two 4-way concurrent batches | batch1: P41 + P32 + P33 + P34; batch2: same four texts re-sent concurrently | 8 |

Graded requests total: **42** (+1 warmup, +4 short 391 probes).

**Interpretation of H-replay** (stated before running): the three prompts are different
from each other and from P41, and none is re-sent within a pass — the minimal design that
attributes the effect: if **all three** a-vs-b pairs diverge exactly like S-cache8, the
failure is "any 32k prompt" (depth-gated, e.g. amplifier #3 or a depth-opened state path);
if **all three** pairs are identical, the failure requires the *same prompt to be re-sent
in a tight sequence* (state-reuse-gated, candidates #1/#2). A mixed result is reported as
such, with no single variable claimed. The pass-1 single sends additionally carry
per-request `usage.cached`, so single-send behaviour is recorded even though a single send
has no pair.

## 3. Metrics (exact)

Per request (primary): `output_sha256 = sha256(content + "\n===REASONING===\n" +
reasoning)`; per-channel `sha256(content)`, `sha256(reasoning)`; `usage.cached`
(fresh vs prefix-hit); `ttft`, `gen_s`; finish reason.
Per group: **deterministic ⟺ exactly 1 distinct `output_sha256` over its replicates**
(pairs carry first-divergence char index per channel).
Per depth (content-channel stability, task item 5): content identical across reps
(yes/no) vs reasoning identical (yes/no) — decides whether an output-hash equivalence test
over the **content channel alone** is usable at that depth.
Per set (auxiliary, `/metrics` snapshots bracketing the set):
`loom_serve_model_observation{field="prefix_cache_endpoints"}`,
`loom_serve_model_observation_total{field ∈ {completed_epochs, prefill_tokens,
decode_tokens, model_duration, draft_proposed_tokens, draft_accepted_inputs}}` (draft
labels recorded to close the draft-recheck window's gap; `draft_depth 0` ⇒ expected 0),
`loom_serve_model_first_output_seconds_{sum,count}`,
`loom_serve_model_request_duration_seconds_{sum,count}`.
Cost (only if a deterministic condition is found, task item 4): per condition, TTFT of a
fresh 32k rep, TTFT of a cached 32k rep (cap8) / the same rep class under cap0, decode
tok/s (256 tokens / `gen_s`), and the `first_output_seconds` + `model_duration` metric
deltas — i.e. what the next equivalence window pays to adopt the condition.

## 4. Controls

- **2k A-vs-A at both conditions** (P31 ×2 in S-cache8 and S-cache0): the known-clean
  depth; must stay identical across the deck swap (else the swap itself, not the cache,
  moved determinism → window uninterpretable, restore, report).
- **S0 warmup** excludes lazy weight load from every measured request.
- **`usage.cached` per request** de-confounds fresh vs prefix-hit runs (the noise-floor
  window showed a cache hit can masquerade as "fresh").
- The **alone** condition of H-order is the control for the **aside** condition.

## 5. Decide rules (pre-registered)

- **R1 (H-cache decides mechanism #1/#2 vs not-cache):** S-cache0 distinct == 1 **and**
  S-cache8 distinct ≥ 2 ⇒ prefix-cache state is the enabling mechanism; the
  deterministic condition is `prefix_cache_capacity 0`. If S-cache0 distinct ≥ 2 ⇒ cache
  state is **not** the mechanism (FINDINGS E1 "informative outcome"); the matrix from the
  remaining sets is reported, with "no cache-off determinism at 32k".
- **R2 (H-depth):** the smallest depth with distinct ≥ 2 is the break depth; the step
  between the largest clean and smallest dirty depth bounds it.
- **R3 (H-replay):** all-3-pairs-diverge ⇒ "any 32k prompt"; all-3-pairs-identical ⇒
  "same-prompt re-send specific"; mixed ⇒ no single variable (reported as such).
- **R4 (H-order):** alone deterministic and aside non-deterministic (or distinct counts
  differ) ⇒ batch composition changes it; otherwise it does not.
- **R5 (content channel):** for each depth, whether content is identical across reps
  while reasoning is not ⇒ content-channel output-hash is (or is not) usable as-is.

## 6. Restore / trap / budget

- `run_det.sh` carries the EXIT trap: whenever any step fails, the production deck is
  re-served via `serve_deck.sh` (label `det-trap-restore`) and `verify A` (sha
  `4632583b…`, `registration ready`, 391, `/readyz`, both units active, `/dev/kfd` held
  only by the unit) runs; a failed restore is the first line of the report.
- Timeouts: per-request 600 s; per-set 3,600 s; per deck swap 1,000 s; window hard
  budget 3 h. Expected wall: ~45–60 min (~42 graded requests; 32k fresh prefill ~23 s,
  cached ~3 s + ~7 s decode, per the noise-floor window's timings).
- No builds on the box; no writes outside `$HOME`; no `--device_profiling_*`; `halogen`
  and casper untouched; the two loom units only.
- Data: box `$HOME/apu-determinism-20261203/data/` → repo `results/` after the window
  (requests.jsonl with full texts, prompts-fit.json, metrics-*.json, matrix.json,
  cost.json, records.jsonl, run.log). Re-derivation: `det.py --phase diff` recomputes the
  matrix from `requests.jsonl` + `metrics-*.json` only.
