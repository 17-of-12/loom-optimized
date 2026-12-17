# REPORT — Lane W24-B (implement-halogen): determinism — what happens mechanically at the boundary case

Date: 2026-12-17. Read-only lane: no card, no service, no drop-in, no git commit (lane dir
created by this report only, untracked). Every claim below is a file read (path:line given) or an
inference explicitly marked as such. No measurement was taken by this lane.

Sources read:
`/home/user/projects/inkling/reference/hrx-system/loom/src/loom/serve/service/text/{packing.c,packing.h,epoch_plan.c,epoch_plan.h,service.c,control.c,model.c,abi_v1.c}`,
`.../serve/server/model_registration.c`, the deployed program
`tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom`
(sha256 `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb`, re-hashed this lane;
matches the pin in `inkling/reference/inkling-package/PINS.md` "live program llm.loom"),
`w10a-deploy/evidence/preflight-inputs/{control.loom,prod-deck.json}` (control `ebe653e0…`,
storage `5133094f…`, both re-hashed this lane), and the reports
`w21b-hypothesis-audit/REPORT.md`, `w22a-exact-bisect/{PLAN,REPORT}.md`,
`w23a-rows-geometry/{PLAN,REPORT}.md`, `w19c-prefill-gap/REPORT.md`.

**Version caveat (applies to every host citation):**
`/home/user/projects/inkling/reference/hrx-system` is a dated snapshot (tree dated Nov 22; the
deck's SDK pin is hrx-loom 0.3.0, and `serve/text/model.h` includes
`loom/runtime/program/variant_pool.h`, which does not exist in this snapshot). It is the source
the task names, and it is the source W19-C/W21-B cited, but it is not provably the code running on
casper. Where the measured record disagrees with this source, the disagreement is reported as a
disagreement, not resolved.

---

## 1. Epoch shapes (host + program)

### 1.1 What the host actually does with tokens (ref `packing.c`)

* `service.c:900-901` — `const iree_host_size_t token_capacity = loom_serve_text_model_token_capacity(model);`
  and `service.c:929-930` — `.token_capacity = token_capacity, .span_capacity = span_capacity ? … : options->row_count`.
* `model.c:159-160` — `model->token_capacity = options->prefill_capacity; model->span_capacity = options->span_capacity;`
  → with the live deck (`w10a-deploy/evidence/preflight-inputs/prod-deck.json`: `rows 4`,
  `max_sessions 4`, `prefill_capacity 4096`, `context_capacity 196608`) the per-epoch token budget is
  **`token_capacity = 4096` total, shared by all rows**, and `span_capacity = 4`.
* `server/model_registration.c:759` — `.chunk_size = text->prefill_capacity` → `chunk_size = 4096`
  (`service.c:902` `chunk_size = iree_min(options->chunk_size, token_capacity)`).
* `control.c:29-30` — `uint64_t input_length = span_capacity ? 2ull * token_capacity * sizeof(int32_t) : 0;`
  → the token-ID buffer holds **exactly 2 × 4096 = 8192 token entries**: one epoch plus its
  continuation. The program agrees: `casper-deployed.w8a-combined.loom:51446`
  `config.decl @llm.tokens : %value: index where [range(%value, 1, 8192)]`. **A hard t ≤ 4096
  per epoch is therefore a compiled-in fact of the deployed program, not a policy knob.**
* `model.c:1253` — `span->token_count > model->token_capacity - token_count` → INVALID_ARGUMENT;
  i.e. Σ span lengths may never exceed 4096.
* `packing.c:8-57` (`loom_serve_pack_spans`) — the exact algorithm: every eligible row first gets
  `minimum_count` (= 1 in the PREFILL phase, `service.c:400-403`), **then** the budget is spent
  filling span 0 to `min(ready[row0], chunk_size)`, then span 1, in span order (`packing.c:37-49`).
  `next_row`/`next_span`/`deferred` (`packing.h:41-50`) carry the rotation.
* `service.c:1223-1228` — `memset(ready, 0, row_count * sizeof(*ready))` then
  `loom_serve_text_prepare_ready` per row; `service.c:362-365` — a row with **no attached request
  contributes `{0,0}`**, i.e. idle rows contribute no tokens and no spans.
* `epoch_plan.c:18-53` — the plan record written per span is
  `{length, position, source_position, row, input_begin, input_count, flags, output_limit, first_span}`;
  the program reads exactly this table (`w8a-combined/build`: `@g_token_info` at
  `casper-deployed…loom:17470-17521` walks `view<[%spans]x9xi32>` at `metadata+16` and emits the
  per-token `{row, position, live, span}` info table; `w10a-deploy/evidence/preflight-inputs/control.loom:2456-2488`
  `@encode_state` copies `{read,write,position}` into `rows[row,0/1/3]` and never writes `row[2]`/`row[4]`).
* Two-epoch case (depth > capacity): `model.c:1310-1360` (`continuation`) +
  `epoch_plan.h:66-71` ("A continuation supplies first_indices and writes after the first plan and
  its known IDs") + `control.c:29-30` (`2ull * token_capacity`) — epoch 2 exists only when Σ
  exceeds the budget.

### 1.2 The three competing shape models

| model | epoch shape at rows R, nsess N, depth D | source |
|---|---|---|
| **M1 (ref code)** | one epoch of `min(N·D, 4096)` tokens, filled **span 0 first**: spans get `min(D, leftover)`; a second epoch exists only when `N·D > 4096` | `packing.c:8-57`, `model.c:159,1253`, `control.c:29-30` |
| **T (task / W22-A / W23-A rule)** | per-row cap `prefill_capacity/R`; epoch 1 = R × min(D, cap/R) (or N × cap/R), epoch 2 = the remainder, one token per active row | W22-A PLAN L16 (`packing.c:15` quoted as "token_capacity shared by rows" but used as 1,024/row), W23-A PLAN L20 (`token_capacity/rows`) |
| **W19-C** | "33 prefill epochs of 1,024 tokens/session" for 33,390 tokens | `w19c-prefill-gap/REPORT.md` L14/L41 |

M1 and T agree on epoch shapes **only when N == R**. They differ for every N < R arm, and the
W22-A/W23-A record contains three such arms:

| arm | measured (W22-A / W21-A) | M1 shape | T shape |
|---|---|---|---|
| rows=4 nsess=1 depth 1025 | deterministic 6/6, text identical to the rows=1 deck's 1025 text (W23-A B1) | **one epoch, t=1025, 1 span** | epoch1 1024 + epoch2 1 token |
| rows=4 nsess=2 depth 1025 | deterministic 4/4 and **byte-equal to the nsess=4 majority texts** (W23-A B2) | **one epoch, t=2050, 2 spans** | epoch1 2×1024, epoch2 2 tokens |
| rows=4 nsess=4 depth 4096→4097 | W21-A: nondet 4/4 | **one epoch, t=4096, 4 spans** (budget exhausted; `@llm.tokens ≤ 8192` allows exactly this) | epoch1 4×1024, epoch2 4 tokens |

Inference (strong): the T model is a misreading of `packing.c:15`. The line is
`iree_host_size_t remaining = token_capacity;` — there is **no division by `row_count` anywhere in
`packing.c`**; `row_count` only sizes the output array (`packing.h:56`). The task's
"per-span cap = chunk_size = prefill_capacity 4096" and its "epoch1 = 4×1024" are mutually
contradictory: with chunk 4096 the four 1025-token rows fit in one epoch as 4 spans totalling 4100;
there is no trailing epoch. The same misreading produced W19-C's "33 epochs" (its own record shows
the alternative "8-9 at 4096", and its own table says `max_new 256` for that reference round).

### 1.3 Program-side dispatch of the epoch (the part the task asks about)

`command.def public target(@device) @llm_advance()` (`casper-deployed…loom:51449`), body at
51449-…; the shape-dependent branches are:

```
51483  %blocks = index.div %context, %c16 : index
51484  %single = index.cmp eq, %t, %c1 : index        // t == 1
51485  %gemm   = index.cmp uge, %t, %c64 : index      // t >= 64  → prefill/GEMM path
51486  %big    = index.cmp uge, %t, %c128 : index
51487  %huge   = index.cmp uge, %t, %c256 : index
51543  %t_dec  = scf.select %gemm, %c1, %t : index    // decode scratch (1 dummy token on prefill)
51561  %t_pre  = scf.select %gemm, %t, %c1 : index    // prefill scratch (1 dummy token on decode)
51662  kernel.launch @g_token_info[%t](%t, %spans, %metadata, %info)
51664  scf.if %gemm {
51665    kernel.launch @g_attention_fallback_list[%t](%t, %info, %flash_tiles, %fallback_list, %fallback_count) }
51835  template.apply<@sel_f2_3_g_ink_attention_flash2_swa>(%t, %t, %spans, …)
51836  template.apply<@sel_f2_4_g_ink_attention_flash2_partial_swa>(%t, %t, %spans, …)
51837  kernel.launch @g16_ink_attn_split_listed_swa[%fallback_count](…)
51838  kernel.launch @g16_ink_attn_combine_listed[%fallback_count](…)
```

Corrections to the geometry the task states (all from the same file):

* `@llm.tokens` is **t = Σ span lengths across the epoch**, not "per row". The `t ≥ 64 → prefill`
  rule is a rule about the epoch total (`:51485`), not about rows.
* "the four `flash2_*` twins" are not two twins. The four `sel_f2_*` template families named at
  `:51835/51836` (and `:53191/53192`) are declared at `:42833/42842/42851/42860` and each defines a
  `@rdna3` and a `@rdna4` kernel — eight kernels:
  `g_ink_attention_flash2_ts2(_rdna4)` `:25730`, `…_partial(_rdna4)` `:26773`,
  `…_swa(_rdna4)` `:32416-32421`, `…_partial_swa(_rdna4)` `:34294-34299`.
* **Every one of them declares `index.assume %tokens_arg [range(%tokens_arg, 16, 8192),
  multiple_of(%tokens_arg, 16)]`** (lines `17881, 25730, 26773, 27789, 30026, 32421, 34299, 36110,
  38420` — 16-token variants — plus `41945/42169` with `multiple_of(…, 8)`). So does
  `@g_attention_fallback_list` (`:17881`), whose body uses `chunk = ceil(t/256)` and indexes token
  slots up to `256·chunk`.
* Per the Loom docs (`reference/hrx-system/loom/docs/src/guide/facts-and-specialization.md:184`:
  "An assumption is not an executable check. It records a fact established by the [caller]"),
  a violated `index.assume` is **undefined behaviour, not a failure**: the build runs, the fact is
  simply wrong, and the optimiser/provider choice is made against a false promise.
* The MoE/decode side has the same class of promise, correctly satisfied on the gemm branch
  (`%t_dec = 1` dummy; `:51645` `%max_rows = (%t·8/64 + 128)·64` ≥ t·8, `:51650` `%pos_size` = t·4 —
  exact, as W21-B already established).
* `%single` (`:51484`) branches ~20 sites on `t == 1`. It is not the rows≥2 gate the task looks for:
  W22-A's and W23-A's deterministic **single-span** arms at depth 1025 are exactly the t=1025
  (t>1, gemm=true) shape, and they compute byte-identically to each other (W23-A B1 == the rows=1
  deck text) and, at nsess=2, to the nsess=4 majority (W23-A B2) — behaviour that needs no
  tie-flip story: **same t ⇒ same program ⇒ same output**.

### 1.4 The epoch-shape table for the tested arms (M1 applied to `packing.c:8-57`)

| arm | N | D | t | spans | t mod 16 | measured |
|---|---|---|---|---|---|---|
| rows=4 | 4 | 512 | 2048 | 4×512 | 0 | det (W22-A 6/6) |
| rows=4 | 4 | 640 | 2560 | 4×640 | 0 | det (4/4) |
| rows=4 | 4 | 768 | 3072 | 4×768 | 0 | det (4/4) |
| rows=4 | 4 | 896 | 3584 | 4×896 | 0 | det (4/4) |
| rows=4 | 4 | 1020 | 4080 | 4×1020 | 0 | det (4/4) |
| rows=4 | 4 | **1024** | **4096** | 4×1024 | **0** | det (6/6) |
| rows=4 | 4 | **1025** | **4100** | 4 spans | **4** | **nondet** (4 FPs) |
| rows=4 | 4 | **1026** | **4104** | 4 spans | **8** | **nondet** (3 FPs) |
| rows=4 | 4 | **4096/4097** | **4096** | 4×1024 | **0** | nondet (W21-A) ← task attributes it to "depth>1024" |
| rows=1 | 1 | 1024 | 1024 | 1 | 0 | det (4/4) |
| rows=1 | 1 | **1025** | **1025** | 1 | **1** | det (6/6, W22-A) ← task rule predicts nondet |
| rows=1 | 1 | **4097** | **4097** | 1 | **1** | det (4/4, W22-A) ← task rule predicts nondet |
| rows=2 | 2 | **2048** | **4096** | 2×2048 | **0** | det (6/6) ← task rule predicts nondet |
| rows=2 | 2 | **2049** | **4098** | 2 spans → `[2049, 2047]` (see note) | **2** | **nondet** (2 FPs) |
| rows=4 | 1 | **1025** | **1025** | 1 | **1** | det (6/6) ← task rule predicts nondet |
| rows=4 | 2 | **1025** | **2050** | 2 (1025+1025) | **2** | det (4/4) — task rule det, M1 says unaligned |

Note (rows=2, D=2049, N=2): `packing.c:37-49` fills span 0 to `min(2049, 4096)` = 2049, leaving
1999 for span 1 → spans `[2049, 2047]`. Every multi-row epoch at the boundary has **two rows of
unequal, unaligned length**, and that is exactly the set that fans out.

---

## 2. Candidates (ranked) and falsifiable predictions

### C1 — **Broken `multiple_of(t, 16)` contract on multi-span epochs** (new this lane; best fit)

The program family that consumes the epoch always promises `t ≡ 0 (mod 16)`
(`@g_attention_fallback_list` `:17881`, the four `sel_f2_*`/flash2 bodies `:25730 … :38420`); the
host packer promises no such thing (`packing.c` has no alignment term; `control.c:29-30` sizes the
buffer `2·4096`, so only `t ≤ 4096` is checked). The **measured nondet set is exactly the set of
measured epochs with `t > 2048` and `t mod 16 ≠ 0`**: {4100, 4104, 4098} — and every measured
deterministic multi-span or full-capacity epoch is 16-aligned ({4096, 2048, 2560, 3072, 3584,
4080, 1024}). W21-B audited producer/combiner pair consistency, the SWA ring modulus and the
sizing of the scratch (`:51542-51558`, `:24032`, `:21904-21911`) but never checked the
`t mod 16` contract itself, so this candidate is not covered by "W21-B found no defect".

Why it reproduces each fact in the task's fact list:
* "rows≥2 and nsess==rows" is a **proxy**: with N=R, `t = min(R·D, 4096)`, and `t` is unaligned
  exactly when `R·D > 4096` and the budget leaves a ragged remainder (D=1025 → 4100; rows=2 at 2049
  → 4098). The rule and the alignment condition are confounded in every arm W22-A/W23-A ran.
* "rows=4 nsess=2 depth 1025 is det (4/4, and equal to the nsess=4 majority)": the task calls the
  4/4 "underpowered". Under C1 it is not a coin-flip at all — t=2050 computes deterministically
  (4/4), and the equality with the nsess=4 majority is the expected consequence of there being a
  *different, deterministic* t=2050 shape (W23-A itself noted B2 lands on the majority branch).
* "rows=1@1025 and rows=1@4097 are det": the task calls these the refutation of H1/H2; under C1
  they are single-span unaligned epochs, i.e. the same broken contract — and they still came out
  deterministic, which **weakens** C1. C1 therefore needs one extra premise, which the task's own
  data supplies: the ragged case that hurts is a multi-span epoch (see C1-predictions) —
  single-span epochs still ran (W22-A 6/6), so the violation must become observable through the
  *per-span* structures (`@g_head_select`/`@encode_state`/`@g_token_info` indexed by `spans`,
  `:51609-51612`, `control.loom:2456-2488`), not by the raw alloca sizes. This is stated as a
  weakness, not hidden.
* "nondet arms have 3-4 FPs with sessions paired" (W22-A [2,2,1,1]; W23-A [4,2] with both sessions
  flipping together): a per-epoch shared garbage source (UB on the epoch-wide list builder) flips
  all rows together, which is exactly the observed round-level correlation.

Falsifiable predictions (each one card-minute-set cheap):
1. **rows=2, nsess=1, depth 2049** (exact cut method exists, `w23a-…/bin/w23a-cut.py`):
   task rule predicts **det**, C1/M1 predict **nondet**. One arm, N=6, separates the three models.
2. **rows=3 deck (rows 4→3, max_sessions 4→3), nsess=3, depth 1365** → `min(3·1365, 4096) = 4095`
   → C1 **nondet**, task rule det (1365 ≤ 4096/3 = 1365.33). Its pair **depth 1366** → t=4096
   (aligned: both predict det) and **depth 1367** → t=4098 (both predict nondet). This is the only
   cheap way to test the 16-alignment axis *without* also moving the task rule's `depth > cap/rows`
   axis: at rows=3 the task rule flips at 1365→1366 while C1 flips at 1366→1367.
3. If C1 is right, **the 1025-fanout text set must depend on t** (t is the only input): an arm that changes t while
   keeping the per-session text constant (rows=4 nsess=4 depth 1025 → t=4100 vs rows=2 nsess=2
   depth 2049 → t=4098) already shows two different family sets; a further arm at t=4104 (W22-A
   1026) shows a third. Consistent so far (4, 3 and 2 FP families respectively).

### C2 — **Unfair fill leaves two rows of unequal length; the `spans`-indexed state and the run tables disagree**

`packing.c:37-49` fills span 0 to its full `min(ready, chunk)` before touching span 1: at the
boundary the rows are `{1025, 1024×2, 1028}` (rows=4@1025) or `{2049, 2047}` (rows=2@2049) —
i.e. the program sees per-row token counts that no other configuration produces. The per-span
artefacts are sized `spans × 12504` (`%partials`, `:51609-51612`) and populated per span; if any
per-span structure is produced from the *plan* but consumed by a per-token table (or vice versa),
the mismatch appears only in this regime. Predictions: rows=2 nsess=1 depth 2049 → nondet (shared
with C1); rows=4 nsess=3 depth 1366 → nondet; and **any arm where the packer can be forced to emit
16-aligned spans** (e.g. an odd-depth single row, or a hand-cut `nsess=2` at [2048, 2048] with
depth 2048+… ) → det. Distinguishing C2 from C1 without a program rebuild needs the
`@g_head_select`/`@encode_state` dump (EXP-2 of W21-B, plus a `@g_token_info` dump).

### C3 — **relaxed MoE bucket atomics** (W21-B H5) — parked, still unfalsified cheaply
`@g_moe_bucket` `:43585` (and `@g_moe_route_tr_live` `:42881`) write t rows with relaxed atomics
plus row-ordering assumptions tied to `%rowmap` (`:51646-51653`). At every measured arm
`t·8` is a multiple of 64 (4096·8, 4100·8=32800=64·512·8 → yes 512), so nothing in the sizing
distinguishes 4096 from 4100. W21-B's one-command check (dump `rowmap`/`pos` twice in one process
and diff) is still the cheapest way to close it; it has never been run.

### C4 — **`@encode_state` never writes `rows[row,2]` / `rows[row,4]`** (W21-B row 6 + W7-D/M1)
`control.loom:2471-2486`. Alive as a locus only; W16-B measured `diff_slot` 0/207 and `at_fork`
only at first-publish, and cap-0 forbids the COW path. Adds nothing that C1/C2 do not already
cover for the multi-row regime. Not re-argued here.

### C5 — **no defect** (honest alternative)
If `t mod 16 ≠ 0` is simply the regime in which the sanctioned variant set does not guarantee bit
reproducibility, then the correct next action is not a code hunt but the W21-B EXP-2 logit export
(`config.def @llm.logits = false`, `:51437`; `@llm.logit_slots` `:51440`): hash the logit vectors
instead of the text. If the logits are bit-identical across the 6 rounds, the fanout is pure
tie-flip and C1-C4 all retire. This remains the highest-value single measurement on the card.

---

## 3. Patch design (for C1) and the smallest discriminating experiment

Patch (host, fail-closed) — in `service/text/service.c` at the single call site
(`service.c:1241-1244`), reject/pad any plan whose `token_count` is not a multiple of 16:
`if (plan.span_count && (plan.token_count % 16)) → do not submit` (or cap the last span by
`token_count % 16` so Σ stays 16-aligned, which `model.c:1253` already permits), and only then call
`loom_serve_text_submit_epoch`. This matches the program's promise (`:17881` etc.) instead of
relaxing it. Secondary: `model.c:1233` (`submit_epoch` validation) should fail
`IREE_STATUS_OUT_OF_RANGE` on `token_count % 16` when the selected variant declares the promise, so
a future packer cannot silently re-break it. Do **not** patch the program by deleting the
`multiple_of` facts unless the host fix lands first: the facts feed view construction in
`@g_attention_fallback_list` (`:17886-17888`), and removing them without the padding changes the
generated code for every aligned epoch too.

Smallest discriminating experiment (one window, ~15 card-minutes at the W23-A driver's rate of
387 s / 22 rounds):
1. **rows=2 deck (`18c0c02b…`), nsess=1, depth 2049**, exact cut (`k = D−15`, `--pmin/--pmax 2049`),
   N=6, cold restart per round. Decides C1/M1 vs the task rule with one arm.
2. **rows=4 deck as-is, nsess=4, depth 4096** re-run as the positive control for the alignment
   class at 4 spans (t=4096) — and the rows=4 **depth 4096** arm should be recorded as *the M1
   arm*, not as "4×1024 + 4 trailing tokens" (W21-A's 4096-arm wording).
3. If (1) comes out nondet, do the C2-vs-C1 discriminator on the same window:
   **rows=3 deck (rows 4→3, max_sessions 4→3), nsess=3, depth 1365** → t=4095 (C1 nondet / task-rule
   det) and **depth 1366** → t=4098 (both nondet).
4. Only after (1): schedule W21-B EXP-2 (logit hashing) on the same deck, which prices whether any
   further kernel hunt is warranted at all.

---

## 4. Honest statement

There is a new program-side candidate (C1: the `multiple_of(t, 16)` contract broken by the host
packer at exactly the unaligned epochs), and it fits the measured set better than the rule it is
compared against. It is **not proven**: it needs one card arm (rows=2, nsess=1, depth 2049) to be
separated from the task's rule, and it has one acknowledged weakness (rows=1@1025 and rows=1@4097
are unaligned single-span epochs that ran deterministic). The C1 mechanism also does not yet
explain *why* the UB becomes observable only in multi-span epochs; that requires the sanitizer/
dump step in §3, not more reasoning.

---

## Friction

**Unclear directions**
1. The task's "Host packing … per-span cap = chunk_size = prefill_capacity 4096; so rows=4, depth
   1025: epoch1 = 4×1024 tokens (4096 rows total)" is internally inconsistent (chunk 4096 cannot
   produce a 1024-per-row cap) and is not what `packing.c:8-57` does. The task named `packing.c`
   as the authority, so the first thing I had to do was contradict the epoch table the task asked
   me to confirm.
2. "no card; no service (read-only ssh allowed)" — with no card and no service, the only way to
   falsify any of C1-C5 is a card run; the task simultaneously asks for "the smallest discriminating
   experiment (card minutes)" and forbids one. Fine, but the report can only restate predictions.
3. The task's evidence list merges W22-A's exact-cut arms with W21-A's ±2 probe arms without saying
   which is which (`rows=1: 1025 det (6/6), 4097 det (4/4)` is W22-A window 2; `rows=4 … 4097` is
   W21-A's 4096-target arm). The two have different evidential weight, and the answer depends on
   which one is quoted.

**Surprising defaults**
1. `model.c:159` — `model->token_capacity = options->prefill_capacity`: `prefill_capacity` is the
   per-epoch **total** token budget for all rows, not a per-row chunk; and `control.c:29-30` fixes
   the program's max tokens to `2 ×` that. W21-A/W22-A/W23-A built their model on
   `token_capacity/rows` without re-reading `model.c:159`.
2. `packing.c:37-49` spends the whole budget on span 0 before span 1 gets anything — the packer is
   deliberately unfair to later rows, which is the mechanism behind "idle rows" behaving differently
   from active ones.
3. The four `flash2_*` names in AGENTS rule 4 are actually eight kernels (rdna3 + rdna4 variants of
   `ts2/partial/swa/partial_swa`, `:25730…:38420`), and the `sel_f2_*` names at `:51835/51836/53191/53192`
   are template families, not kernels. Citing "the four flash2_* twins" has been hiding the fact
   that every variant, including the rdna4 one actually used on casper, carries the same 16-alignment
   promise.
4. `index.assume` is documented as "not an executable check" (`docs/src/guide/facts-and-specialization.md:184`),
   so a violated contract is silent UB — which is exactly the profile of a determinism defect and
   exactly why no run ever failed.

**Missing tooling**
1. No way to enumerate, from the host side, the `index.assume`/config contracts of a compiled program
   (the compile reports — `comb-attngrp8.report.json` etc. — contain no `assume` entries). Every
   audit of "what the program promises the host" is a manual grep over a 5.9 MB `.loom`.
2. No driver/library for `nsess≠rows` arms (W23-A already filed the two `w22a-driver.sh` defects);
   any of the §3 arms needs the `20b9fd69…` driver.
3. No tool to compute the epoch shape from (deck, nsess, depth) — this lane did it by hand; a
   30-line `pack_spans` port in Python next to `w22a_fp_table.py` would let every future lane check
   its own epoch arithmetic.

## Pre-existing findings (max 5)

1. **W19-C's epoch figure is wrong and is the origin of the W22-A/W23-A rule.**
   `w19c-prefill-gap/REPORT.md:14,41` derives "33 prefill epochs of 1,024 tokens/session" from
   `packing.c:15`, but that line is `remaining = token_capacity` (no `/row_count`; W19-C's own table
   lists the alternative "8-9 at 4096" and records the workload as `max_new 256`). W22-A PLAN L16
   then quotes `packing.c:15` and uses 1,024, and W23-A PLAN L20 generalises it to
   `token_capacity/rows`. Worth an investigation so the rule is corrected at the source rather than
   re-derived per lane.
2. **W23-A's joint rule is contradicted by W22-A's own arms.** `rows=1@1025` and `rows=1@4097`
   (W22-A, det 6/6 and 4/4) and `rows=2@2048` (W23-A A1, det 6/6) are all "depth > 4096/rows AND
   rows≥2 AND nsess==rows" — three of the rule's own supporting data points predict nondet and
   measured det. W22-A logged the first two as "an anomaly falsifying the epoch/window model"; it
   was a falsification of the rule, and W23-A fitted the rule anyway.
3. **The reference tree is stale relative to the deployed service and there is no pin for it.**
   `inkling/reference/hrx-system` is dated Nov 22 and is missing headers that `serve/text/model.h`
   includes (`runtime/program/variant_pool.h`); the deck pins hrx-loom 0.3.0
   (`q1-build/hf-fetch/llm_config.json` `sdk.wheel_sha256 6252bb0d…`). Program files are pinned
   (PINS.md, re-checked) but **the C service source running on casper has no pin** — the same class
   of gap PINS.md closed for the program.
4. **W21-B EXP-2 (logit hashing) and EXP-3 (`@g_moe_bucket` rowmap/pos double-dump) are still
   unrun** although both were pre-registered as the cheap deciders, and both are prerequisites for
   spending more card time on C1-C4 (see §2 C5, §3 step 4).
5. **`w24b-determinism-boundary/` created by this report, uncommitted** (task says no git commit).
   The lane follows AGENTS.md §3 (report in the campaign tree) but no `records/*.json` is written
   because this lane measured nothing.

---

## Correction, 2026-12-17 (added by W26-C consolidation; the text above is unchanged)

**§2 C1 (`multiple_of(t, 16)` contract on multi-span epochs — "best fit") is REFUTED**, by
measurement, not argument:

- **W25-A alignment probes** (`tools/c2/refbase-20261215/w25a-alignment/records/w25a-alignment-verdict-20261217.json`
  sha `f972d5983f1cb018af577001e3b49c802034aa7c267b49a3b29624293973f249`,
  `verdict_on_hypotheses.C1_A_task_alignment_multiple_of_16: REFUTED`): A1 rows=4 depth 1023
  (raw sum 4092, t mod 16 = 12) **deterministic 6/6**; A2 rows=2 depth 2047 (raw sum 4094,
  t mod 16 = 14) **deterministic 6/6**; A4 rows=4 depth 1028 (raw sum 4112, mod 16 = 0)
  **nondeterministic** (3 fp families, 3/15 pairwise). "The mod-16 pattern of the previously
  observed set {4098, 4100, 4104} was a coincidence of the tested depths, not the mechanism."
- **W25-B contract deep-dive** (`tools/c2/refbase-20261215/w25b-c1-contract/REPORT.md`;
  `records/w25b-contract-matrix-20261217.json` sha
  `315d3ef651cb072c4dbbc4a86c994b4dc684803752571234be20b0d06296191b`): the submitted epoch token
  count `t` is the **catalog capacity** (`@catalog(@config @llm.tokens)` — a power of two ≤ 4096,
  plus 1), never the raw row sum. The host never submits the t=4100/4104/4098 shapes this
  report's §1.4 table prices; the real shapes are (4096, rows) **plus a residual epoch**
  (4,1)/(8,1)/(2,1)/(16,1) whose token counts sit below the flash2 kernels' 16-contracts
  entirely — `%gemm = t ≥ 64` gates those kernels out of the executed set at those shapes
  (W25-B §4). And the one genuinely broken fact in the program (`@g_row_scale_f16_tiles`,
  `%k_arg = 1152` vs `multiple_of(%k_arg, 256)`, 48 call sites) is violated on **deterministic**
  arms (t = 4096/2048/1024, measured 6/6 deterministic): an unenforced `index.assume` violation
  is routine here and cannot by itself produce nondeterminism (W25-B §5(e)).

**What survives:** §1.2's T-model misreading finding (confirmed — the same defect W19-C's
"33 epochs of 1,024/session" text carries; W19-C corrected at source 2026-12-17); the M1
epoch-shape model as the geometry reading, refined by W25-A to: nondet iff nsess == rows ≥ 2 AND
nsess·depth > 4096 (a continuation epoch exists; boundary = the 4096 epoch budget under full
occupancy); every measured determinism label in §1.4 (the t/spans decomposition of the boundary
arms is corrected per W25-B: primary epoch = catalog capacity, residual in a second epoch); and
the C2–C5 candidate list, which loses C1 and is otherwise untouched. The report's own
discriminator "rows=4 nsess=3 depth 1365 → det, 1366 → nondet" (§2, C1-predictions) remains
valid: the refined rule flips at 1366 (3 × 1366 = 4098 > 4096), the alignment axis is dead.

Pre-existing finding 1 is confirmed and closed at source: the 1023/1024/1025 epoch numbers trace
to W19-C's own report (`w19c-prefill-gap/REPORT.md` headline bullet 5 — correction block added
2026-12-17), not to W22-A/W23-A measurement.

## Correction, 2026-12-17 (pi-dispatch investigation b65ba123-d653-44c5-86a5-81fef6aac0b7; the text above is unchanged)

**Two stale path/source claims in this sheet, and the W25-B card fact block derived from it.
Cards for future lanes should cite the campaign index, not re-derive these paths.**

- The two `serve/text/model.h` mentions in the Version caveat above are missing the `service/`
  directory level: the real paths are `loom/src/loom/serve/service/text/model.h` and
  `serve/service/text/model.c`, both present in the reference checkout
  `54b42d1d0c4c91a4cfd29b554152ca173a02ce39` (re-checked 2026-12-17; same commit as
  `casper:/home/austinsr/build/hrx-system`).
- The Version caveat's claim that `loom/runtime/program/variant_pool.h` "does not exist in this
  snapshot" is stale: the header is present in `54b42d1d` at
  `loom/src/loom/runtime/program/variant_pool.h`. The caveat's deeper point — the reference tree
  is not provably the code running on casper for the deck's hrx-loom 0.3.0 pin — stands (see
  `w25c-abi-v1-surface/sources/PINS.md` provenance notes).
- The W25-B card fact block (dispatch prompt; transient, not recoverable) cited
  `loom/src/loom/serve/text/packing.c` and `loom/src/loom/serve/text/targets.c`: neither path
  exists. The host-side span packer is `serve/service/text/packing.c`
  (`75f0f1dd65d809b945f5ec5221789bd7ad26c1564511a4a301b7a099b4de525b`,
  `loom_serve_pack_spans`) + `packing.h`
  (`bb8a45463a048c60bbd1f8ada3c847b0540e67352c8c022f1e7b5a76fbe7ac09`). There is **no
  `targets.c`** anywhere in the checkout (bounded find 2026-12-17); the target/SDK facts are the
  deployed generated artefacts `control.loom` (`ebe653e0...`) / `prepare.loom` (`3a111c8a...`)
  plus the `kernel.def target(@rdna3|@rdna4)` records inside the program (`534f6e73...`).
  Likewise `serve/service/pack/pack_control.py` (the "generator of control.loom") does not exist
  anywhere — see the dated entry in `records/pins-index-20261216.json:corrections` (this fix),
  which is now the source-of-truth mapping for all future lane cards in this campaign.
