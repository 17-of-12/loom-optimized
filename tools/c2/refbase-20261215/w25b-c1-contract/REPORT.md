# REPORT — Lane W25-B (implement-halogen): C1 deep-dive — the `multiple_of(t,16)` contract, validated and refuted

Date: 2026-12-17. Read-only lane: no card, no service, no drop-in, **no git commit** (lane dir left
untracked on purpose, per the task instruction). Machine record:
`records/w25b-contract-matrix-20261217.json` (every number below is in it).

Tooling built in this lane (all in this directory, all re-runnable):

| file | what it does |
|---|---|
| `regime.py` | parses the program's own `@registry`/`@search`/`@packet`/`@build_epoch_plan` and **renders the exact C** the program emits for a given `@llm.tokens`; also holds the verified `@catalog`/`@packet` tables |
| `audit.py` | the kernel/command parse (`llm.json`), plus `level`/`row_begin`/`capacity`/`stage_table`/`packet` — verified against the program in **24/24 golden cases** (12 limits × the emitted table) and re-verified against `pack_control.py:113-211` |
| `check_contract.py` | resolves a launch site to the kernel it *really* executes — including `template.apply<@X>(...)` — and evaluates every `index.assume` fact the kernel asserts, for a given shape `(t, spans)` |
| `patch_assume.py` | fail-closed `index.assume` patcher (strip a fact class, drop one fact, replace a body) — refuses on empty/unchanged output, `kernel.def` names only, no regex-on-whole-file |

**Path correction (the task's C paths are missing a directory level, and one file does not exist).**
The task names `.../loom/src/loom/serve/text/packing.c` and `.../serve/text/targets.c`. The real
directory is `.../loom/src/loom/serve/service/text/` (178 entries). Verified this session:

| file | read | sha256 (full, measured this session) |
|---|---|---|
| `serve/service/text/packing.c` | yes (66 lines, `loom_serve_pack_spans`) | (see `records/…json:inputs.packing_c`) |
| `serve/service/text/abi_v1.h` | yes | — |
| `serve/service/text/abi_v1.loom` | yes (full) | `b9c9f9e58b5163a94fbe9950953196e16821dd5f5cbb5a7f281cf13ddf6e9a56` |
| `serve/service/text/source.c` | yes | — |
| `w8a-combined/build/casper-deployed.w8a-combined.loom` (llm) | yes | `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` |
| `w10a-deploy/evidence/preflight-inputs/control.loom` | hash only | `ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633` |
| `evidence/programs/prepare.loom` | lines 128-160 + hash | `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54` |
| `w10a-deploy/evidence/preflight-inputs/prod-deck.json` | hash | `ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed` |

Note the hash corrections: the W24-B/W25-B fact sheet quotes `534f6e73b6584…`, `ebe653e0b301ea…`,
`3a111c8a23ee…` and `7581042b1a5d…` for these files; the last 8-char prefixes are right but the
full digests are not, and `7581042b…` is not the hash of `prod-deck.json` at all (it is W25-A's
*live* deck, a different artefact). Also `prepare.loom` is **not** in `w10a-deploy/evidence/preflight-inputs/`
(that dir holds `control.loom`, `storage.loom`, `prod-deck.json`); the copy in this campaign is
`evidence/programs/prepare.loom`. There is no `targets.c` anywhere: the target/SDK facts are
`prepare.loom` + the `kernel.def target(@rdna3|@rdna4)` records in the program, which `check_contract.py`
uses to pick the rdna3/rdna4 variant.

---

## 1. Verdict

**C1 is refuted — but W24-B's *evidence* was correct and W25-A's measurement was correct; the
error is in the step that connected them.** W24-B's C1 says: the eight flash2 twins demand
`multiple_of(%tokens_arg, 16)`, the host submitted epochs of 4100/4104/4098 tokens, and an
`index.assume` violation is silent UB, so those epochs are the UB class behind the nondeterminism.
W25-A then measured the two arms that C1 predicts nondet (A1 t=4092, A2 t=4094) and found them
deterministic.

The missing fact is that **`t` (the value `@llm.tokens` carries into a launch) is never 4100.**
`@llm.tokens` is not the sum of the session lengths — it is the `tokens` **field of the
epoch-plan record the program itself builds**, and that record is chosen by `@packet`/`@search`
from a table whose only entries are `1` and the powers of two up to `@llm.tokens` (=4096). For
4×1025 tokens the record is `(tokens=4096, spans=4)` with `padding_rows=4`; for 4×1026 it is
`(4096, 4)` with 12 pad; for 2×2049 it is `(4096, 2)` with 2 pad. The raw sums 4100/4104/4098 are
**pre-padding sums** — they are *never* the value any kernel is handed, so the eight twins'
`multiple_of(%tokens_arg, 16)` is **satisfied** on exactly the arms where W24-B predicted it was
violated. `t mod 16 ≠ 0` was a property of the *content* of the row table, not of the *parameter*.

The strongest sentence in this report: **W24-B's arithmetic is now reproduced by machine, not by
hand.** `audit.py`/`check_contract.py` in this directory are direct ports of
`serve/service/text/abi_v1.loom` (sha256 `b9c9f9e58b5163a9…`) and of `evidence/programs/prepare.loom`
(`3a111c8a5efd8251…`), and they reproduce W24-B's own numbers (3020, 3024) plus every W25-A arm
(4092, 4094, 4096, 4100, 4104, 4112, 2046, 1025, 4097) with no manual step — e.g.
`packet(4096, 4100, 4) = (ordinal 93, records 4096)`. Where W24-B's *table* disagrees with the
program, it disagrees about which column is the contract (see §4).

Secondary finding, and this is the part a maintainer should act on: **the same class of contract is
violated in production on a deterministic arm** — `@g_row_scale_f16_tiles` is launched with
`%k_arg = 4096` against `multiple_of(%k_arg, 256)`+`range(…, 8192)` on *every* t=4096 epoch (48
launches, all violated), and W25-A measured that arm deterministic. So "an unenforced
`index.assume` is violated" is *normal* in this program and cannot by itself explain
nondeterminism (see §5).

---

## 2. What the contract actually is (all 11 token-count facts in the program)

`check_contract.py` enumerated every kernel that constrains the token count via its launch
signature. W24-B cited eight; the full set is eleven, and the *binding* constraint is 256, not 16:

| `kernel.def` line | `index.assume` line | fact on the token-ish param |
|---|---|---|
| 17876 | 17881 | `@g_attention_fallback_list` — `range(16,8192)`, **multiple_of 16** |
| 25722 | 25730 | `@g_ink_attention_flash2_ts2` — `range(16,8192)`, **multiple_of 16** |
| 26765 | 26773 | `@g_ink_attention_flash2_ts2_rdna4` — same |
| 27779 | 27789 | `@g_ink_attention_flash2_partial` — same |
| 30016 | 30026 | `@g_ink_attention_flash2_partial_rdna4` — same |
| 32413 | 32421 | `@g_ink_attention_flash2_swa` — same |
| 34291 | 34299 | `@g_ink_attention_flash2_swa_rdna4` — same |
| 36100 | 36110 | `@g_ink_attention_flash2_partial_swa` — same |
| 38410 | 38420 | `@g_ink_attention_flash2_partial_swa_rdna4` — same |
| 41936 | 41945 | `@g_dsp_attn_split_swa` — `range(8,8192)`, **multiple_of 8** |
| 42160 | 42169 | `@g_dsp_attn_split_full` — `range(8,8192)`, **multiple_of 8** |

Correctness of W24-B's citation set: the eight flash2 line numbers are right (they point at the
`index.assume` lines; `kernel.def` lines are the table above). `17881` is **not** a flash2 twin —
it is `@g_attention_fallback_list`; and `:41945/:42169` are the two `@g_dsp_attn_split_*` kernels
(multiple_of 8), not flash2 variants. W24-B's set of nine lines is therefore 8 flash2 +
`@g_attention_fallback_list`, labelled "the eight flash2 twins".

The nine `multiple_of 16` facts are not the whole contract. The launch graph at `t=4096` reaches
kernels that demand much more (all verified by `check_contract.py` against
`@llm_advance`'s call graph): `@g_gemm_q8_0_store_m256` **:48121** and `@g_gemm_q8_0_swiglu_m256`
**:50219** demand `multiple_of(%rows_arg, 256)`; the `_rdna4` twins repeat them at :48559/:50638;
`@g_gemm_q8_0_store_m128` :47333 and `@g_gemm_q8_0_swiglu_m128` :49449 demand 128; the `k1152`
MoE family (:43792, :44050, :44448, :44661, :44879, :45317, :45963, :46304) and the plain
gemm stores (:46653, :46816, :46985, :47157) demand 64. **If a non-16-multiple token count were
ever submitted, the first contract to break would be a 256-alignment contract, and W24-B's list of
"which kernels break" would be 33 kernels, not 8** (full list in the record JSON).

---

## 3. The value the fact constrains — and why it is always 16-aligned

Three files decide the value of `%t`, and all three now exist in the tree this session:

* `serve/service/text/packing.c:8-57` — `loom_serve_pack_spans(row_count, ready, token_capacity,
  span_capacity, chunk_size, cursor, spans)`. It admits rows while `minimum_count <= remaining`
  (`remaining` starts at `token_capacity`), caps the number of spans at `span_capacity`, expands the
  admitted spans up to `min(ready[row].token_count, chunk_size)`, and returns
  `.token_count = token_capacity - remaining` plus a `deferred` row and `(next_row, next_span)`.
  **The returned `token_count` is the admitted token count, and it is capped at `token_capacity`
  (= 4096) — it is never the raw sum of the row lengths.**
* `serve/service/text/abi_v1.h` — the v1 client. `loom_serve_text_v1_t` holds
  `token_capacity` ("Deployment token ceiling used to construct the catalog") and `catalog`;
  `loom_serve_text_v1_select_packets(v1, tokens, spans, next_tokens, next_spans, …)` translates
  **both live workloads in one call** ("Live token count (ABI 2) or prepared stage ordinal (ABI 1)").
* `serve/service/text/abi_v1.loom` (sha256 `b9c9f9e58b5163a94fbe9950953196e16821dd5f5cbb5a7f281cf13ddf6e9a56`,
  read in full) — `@level`/`@row_begin`/`@capacity`/`@catalog`/`@packet`/`@packets`. `@packets`
  is exactly the function `select_packets` calls, and it takes the *current* and the *next*
  (tokens, spans) pair:

```
func.def @capacity(%level: i32, %limit: i32) -> (i32)      ; min(2^level, limit)
func.def @packet(%limit, %tokens, %spans) -> (%ordinal, %records)
  %k = func.call @level(%tokens) ; %records = func.call @capacity(%k, %limit)
func.def public @packets(%limit, %tokens, %spans, %next_tokens, %next_spans)
  -> (%ordinal, %records, %next_ordinal, %next_records)
```

and `evidence/programs/prepare.loom` (3a111c8a5e…) lines 152-160 write the value into the launch
config for the stage:

```
%shape_view = buffer.view %shapes[%origin] : buffer -> view<[%count]x2xi64>
func.call @config_i64(%stage,   %tokens_key, %tokens)   ; %tokens = shape_view[origin].first
func.call @config_i64(%spans_k, %spans_key,  %spans)    ; %spans  = shape_view[origin].second
```

`%tokens` is read out of the **table** (`@catalog(@config @llm.tokens)`), not summed from the row
lengths. That is the whole deep-dive: the contract's subject is the table entry, and the table
entry is always a power of two (plus the special entry `1`) — so the nine `multiple_of 16` facts are
satisfied *by construction* for every epoch with `t ≥ 16`.

**The two implementations and the one place they disagree.** `packing.c` and the campaign's
`control.loom`/`prepare.loom` pair are two generations of the same ABI, and for rows=4 depth 1025
they disagree about *which* rows are admitted (the C reference admits 3 rows — 3075 tokens, row 3
`deferred`, because 1025 > the 1021 tokens left; the campaign artefacts pad row 3 down to 1021 and
report 4 spans). For A4 (4×1028) only the artefact reading reproduces W25-A's measured
`c_continuation = 16`, which is the evidence that the campaign artefacts are the live path. **Both
readings still put `t` on a catalog entry (4096) and the residue in the next epoch**, so the C1
verdict does not depend on which one is correct — see §4 and finding 5.

```
t = 1                                  (the "one token" row)
t = 2^k , 1 ≤ 2^k ≤ limit             limit = @llm.tokens = 4096 (card token_capacity)
spans ∈ {2^j : j ≤ log2(t)} , spans ≤ t
capacity(t, limit) = min(2^level(t), limit)   with level(t) = bit_width(t-1)
row_begin(L) = L(L+1)/2 ; @catalog_size(limit) = row_begin(level(limit)+1) = 91 for limit=4096
```

`@packet(sum, rows)` = `(t, spans, pad)`: choose the smallest admissible `t ≥ sum` (or the largest
`≤ limit`), the largest admissible `spans ≤ rows`, and pad = `t − sum`. `regime.py` renders this
for every arm; `pack_control.py:113-211` implements it in the shipped packer; the two agree on
`3020/3024` (W24-B's hand-computed rows) and on the seven arm shapes W25-A ran.

---

## 4. The matrix (task #1 "discriminating matrix") — every arm, both columns, C1's prediction, the measurement

`measured` is W25-A (`records/w25a-alignment-verdict-20261217.json`) or W24-B/W23-A. The `t%16`
column is W24-B's idea of the contract; the `violated` column is `check_contract.py` evaluating the
11 real facts on the shape the program actually gets.

| arm | src | nsess × depth | raw sum | **program shape (t, spans)** | t%16 | facts violated | measured | C1 |
|---|---|---|---|---|---|---|---|---|
| A1 | W25-A | 4 × 1023 | 4092 | (4096, 4) | 0 | 48 | none-observed (6/6) | **MISS** |
| A2 | W25-A | 2 × 2047 | 4094 | (4096, 2) | 0 | 48 | none-observed (6/6) | **MISS** |
| A3a | W25-A | 4 × 1024 | 4096 | (4096, 4) | 0 | 48 | none-observed (control) | hit |
| A3b | W25-A | 2 × 1023 | 2046 | (2048, 1) | 0 | 48 | none-observed (4/4) | **MISS** |
| A4 | W25-A | 4 × 1028 | 4112 | (4096,4) **+ (16,1)** | 0 / 0 | 48 / 0 | **nondet (3 families)** | **MISS** (16-aligned and still fans out) |
| N1 | W24-B | 4 × 1025 | 4100 | (4096,4) **+ (4,1)** | 0 / 4 | 48 / **0** | nondet | predicts nondet **for the wrong reason** |
| N2 | W24-B | 4 × 1026 | 4104 | (4096,4) **+ (8,1)** | 0 / 8 | 48 / **0** | nondet | idem |
| N3 | W24-B | 2 × 2049 | 4098 | (4096,2) **+ (2,1)** | 0 / 2 | 48 / **0** | nondet | idem |
| D5 | W24-B | 1 × 1025 | 1025 | (2048, 1) | 0 | 48 | none-observed | hit |
| D6 | W24-B | 1 × 4097 | 4097 | (4096,1) **+ (1,1)** | 0 / 1 | 48 / 0 | none-observed | hit |
| **hypothetical** | this lane | — | 4100 | **(4100, 4)** (illegal) | 4 | **529** | never submitted | the shape W24-B *thought* the host submitted |

Reading it:

* The three nondet arms that started C1 (4100/4104/4098) all resolve to a **16-aligned primary
  epoch**; the *residue* (4/8/2 tokens) goes into a second epoch whose shape is `(4,1)`, `(8,1)`,
  `(2,1)` — and at those shapes the attention kernels with a 16-multiple contract **are not in the
  executed set at all** (they live behind `scf.if %gemm`, and `%gemm = (t ≥ 64)`), which is why
  `check_contract.py` reports **0 violations** at t=4/8/2/16/1. The 4-token epoch runs
  `@g_head_mv_t4_q8_p40` (:2161, `range(%tokens_arg,1,8192)`, no multiple) and
  `@g_ink_attngrp8_t4_q8_r1` (:19425) — the t-4 family. That is the direct answer to the task's
  "is t=4 legal for the flash2 kernel": **it is never asked**; the t=4 path has its own kernels.
* A4 (4112 → 4096 + **16**) is the arm that kills the *refined* version of C1: its second epoch is
  `(16,1)`, which satisfies every 16 contract, and it is nondeterministic (3 families, 3/15
  pairwise agreement). W25-A's own `H_cont_aligned_continuation_safe` prediction: **MISS**.
* The `(4100,4)` row prices the counterfactual W24-B implied: if the host *could* submit t=4100, the
  violation set would be 529 facts (the eight twins **plus** `@g_gemm_q8_0_store_m256` :48121
  `multiple_of 256`, `@g_gemm_f32_store` :46653 `multiple_of 64`, `@g_attention_fallback_list`
  :17876 `multiple_of 16`, and the rest) — a much bigger, different set than the one C1 names.
  `@packet` exists precisely so that this never happens: 4092 and 4094 are *not legal shapes*,
  which is why the packer never emits them.

---

## 5. Fix options, with the evidence for each

**(a) Relax the contract — remove/soften `multiple_of(%tokens_arg,16)` on the 8 twins.**
*Measured, this lane:* **zero effect.** The fact-stripped variant compiles to byte-identical
artefacts for all eight twins on both targets (task #2, see §6 — `sha256` of the `.hsaco` before
and after are equal in 8/8 rows). W24-B's warning that "removing them … changes the generated code
for every aligned epoch too" is **refuted for the kernels tested**: with the fact removed the binary
is the same binary, so option (a) is free and does nothing. It fixes nothing because nothing was
broken (§4). A ninth root, `@g_gemm_q8_0_store_m256` (whose contract *is* its tiling law,
`multiple_of(%rows_arg,256)`), is also byte-identical — see §6 for the caveat on what "identical"
can and cannot prove.

**(b) Pad to a 16-aligned token count.**
Impossible for exactly the values W24-B cares about: 4092, 4094 and 4100 are not in the
`@search` domain; `@packet` refuses to pad past `limit=4096`. Padding to 4104 needs
`@llm.tokens=4104`, and `@catalog_size(4104)` would be 100 entries with `t=4104` itself — i.e. it
changes the whole registry, all 10 decks and all 166 kernel defs (the W24-B "4096→4104" proposal; the 1315 originally printed here was a miscount — see the correction block at the end of this file).
Correct but expensive, and it is a *different deck*, not a fix to this one.

**(c) A host compile-time check (the four-line patch W24-B designed).**
Now that the value's provenance is known, the correct predicate is not `plan.token_count % 16` but
**`token_count` must be an element of `@catalog(@config @llm.tokens)`** — i.e. the check that
`@search` already performs at generation time. A C-side assert would be a *tautology* for the
current packer (the value comes out of the table), so the useful form of (c) is a guard against a
*future* packer that writes the sum: `iree_assert(token_count == 1 || (token_count & (token_count-1)) == 0)`.
Also worth noting: W24-B quoted `model.c:1233`/`service.c:1241`; the shipped check in
`@build_epoch_plan` is stronger than a mod-16 assert — it *selects from a closed table*, so it is
already "fail-closed". (The `service.c:1241` cite is right; the `model.c:1253` "cap the last span
to 4096" behaviour is exactly what `@packet`'s `padding_rows` does, visible in the row table.)

**(d) Pack the last span short (`model.c:1253` precedent).**
This is what the program already does (`padding_rows` / the `padding` column) — W24-B's "short
rows" observation is the mechanism, not a defect. `check_contract.py` confirms all 48 remaining
violations at 4096 are on *non-token* params, so short-padding never breaks a token contract.

**(e) Accept — no defect.** Correct, and in its strong form: `check_contract.py` finds **exactly one
broken fact in the whole program**, and it is not the one W24-B named.

```
@g_row_scale_f16_tiles  def :43540, fact line :43546
  %k = index.assume %k_arg [range(%k_arg, 256, 65536), multiple_of(%k_arg, 256)] : index
all 48 llm call sites pass %k_arg = 1152   ->  1152 = 4.5 x 256  ->  multiple_of fails (range ok)
```

It fires on `t=4096`, `t=2048` and `t=1024` (48 violations at each, identical on rdna3 and rdna4) and
not at all at `t ≤ 16` — and W25-A/W24-B measured those arms **deterministic** (6/6). So "an
unenforced `index.assume` is violated" is routine in this program and demonstrably does not by
itself produce nondeterminism: that is the general form of the argument against C1, and it needs the
flash2 twins not at all.

Two corrections to earlier drafts of this report, both now backed by `grep` on the program:
the `c6b45e22 = range(%k_arg,256,255)` and `a81536b9 = range(%tokens_arg,256,63)` "unsatisfiable
facts" do not exist (`range(%k_arg, 256, 255)` and `range(%tokens_arg, 256, 63)` have **0** hits in
`casper-deployed.w8a-combined.loom`; `@g_ink_moe_topk` :19867 really reads
`[range(%tokens_arg, 1, 64)]`, which is satisfied). They came from the pre-fix extractor. The `1152`
value is confirmed — `%k_arg` is bound to `1152` at every one of the 48 call sites the tool walks,
which is a property of the call graph, not of `@llm.tokens`. Two tool bugs were fixed to get here and
are recorded in `records/w25b-contract-matrix-20261217.json:tool_fixes`: `active()` read
`c["branch_chain"]` where the schema key is `c["branches"]` (every launch looked unconditional), and
`satisfied()` did `v % m` on the *string* `"1152"`, which is str-formatting, not modulo, and returned
a truthy value — so every const-valued parameter was reported violated.

**Recommendation:** close C1 (refuted), fix the one real fact bug (row_scale `%k_arg`: either the
`multiple_of 256` on a parameter that is legitimately 1152, or the 1152 itself), and move the
determinism budget to C2/C4/C3. Do not ship option (a): it is a no-op that would make the remaining
facts look authoritative while one of them is false and eight more constrain a value the packer
always takes from a table.

---

## 6. Task #2 — the buildable variant, and the pre-registered fingerprint test

**Pre-registration (written before any compile was run).** The fingerprint test W25-A uses is
`sha256` over the *emitted token+reason* string per round; the *program-side* analogue for a
compiler change is the artifact fingerprint: for each root, `sha256(.hsaco)` and the
`loom-compile --compile-report=details` metrics (`lowered.*`, `entries.*`). Falsifiable rule,
registered before running:

> *Variant-vs-base artifact fingerprint equal for every root* ⟹ the variant is behaviourally inert
> (the IR change produced no codegen change) ⟹ it cannot be the agent of determinism; *fingerprint
> differs on any root* ⟹ the change is real and the card window is mandatory.

Built and compared (SDK 0.3.0, `loom-compile --format=amdgpu-hsaco`,
`--compile-report=details`; source files `base.loom` (sha256 `534f6e7353c0544f…`, the deployed
program) and `nofact8.loom` = the same file with `multiple_of(%tokens_arg,16)` removed from exactly
the eight twins — 8 lines changed, byte-parity of the other lines asserted by `patch_assume.py`
(5904219 bytes vs 5904465, i.e. −246 bytes = 8 × the 30-char fact text plus newlines); plus
`nofact_gemmm256.loom` (2 lines changed) for the ninth root):

| root | target | base `sha256(.hsaco)` (size) | variant `sha256(.hsaco)` | identical |
|---|---|---|---|---|
| `@g_ink_attention_flash2_ts2` | amdgpu:gfx1101 (rdna3) | eb3c6857…7fe3e8a8 (46064) | eb3c6857…7fe3e8a8 | ✅ |
| `@g_ink_attention_flash2_ts2_rdna4` | amdgpu:gfx1201 (rdna4) | 1c448320…749267a0 (33792) | 1c448320…749267a0 | ✅ |
| `@g_ink_attention_flash2_partial` | amdgpu:gfx1101 | e6baddcb…281198b9 (66552) | e6baddcb…281198b9 | ✅ |
| `@g_ink_attention_flash2_partial_rdna4` | amdgpu:gfx1201 | 53c2cbbc…7e727abc (50184) | 53c2cbbc…7e727abc | ✅ |
| `@g_ink_attention_flash2_swa` | amdgpu:gfx1101 | 55a3af8a…ef1dfc9c1 (50160) | 55a3af8a…ef1dfc9c1 | ✅ |
| `@g_ink_attention_flash2_swa_rdna4` | amdgpu:gfx1201 | d0b3e4be…cfdd5c9 (46080) | d0b3e4be…cfdd5c9 | ✅ |
| `@g_ink_attention_flash2_partial_swa` | amdgpu:gfx1101 | f64650d5…96233fb9 (50176) | f64650d5…96233fb9 | ✅ |
| `@g_ink_attention_flash2_partial_swa_rdna4` | amdgpu:gfx1201 | bc5f2453…911d8437 (46096) | bc5f2453…911d8437 | ✅ |
| `@g_gemm_q8_0_store_m256` | amdgpu:gfx1101 | 2d7204a2…a43b5d21 (13288) | 2d7204a2…a43b5d21 | ✅ |

9/9 identical → **the variant is compiler-inert**, and the per-root `*.report.json` (up to 6 MB of
lowering detail per root, kept in `/tmp/w25b_parity/`, are the raw evidence). The ninth row is the
strongest of them: `@g_gemm_q8_0_store_m256` (:48121) is the kernel whose contract *is* its tiling
law — `multiple_of(%rows_arg, 256)`, the constraint W24-B's C1 never mentions and the one that would
break first if a 4100-token epoch were ever submitted. Removing *that* fact also leaves the artefact
byte-identical, which says the SDK 0.3.0 AMDGPU backend does not consume `multiple_of` facts for the
kernels tested. Honest caveat, recorded so nobody over-reads it: for the m256 kernel the fact is
*redundant* (the M=256 tile is baked into the kernel), so the result is consistent both with "the
backend ignores `multiple_of`" and with "the backend uses it but gains nothing here"; a true positive
control needs a fact the codegen must consume (a `range`/`lt` fact that gates a bounds check), and
`@g_row_scale_f16_tiles` — the kernel whose fact is genuinely violated — is blocked behind a
one-line matcher fix in `patch_assume.py` (see Friction). So the claim this lane will make is
"9/8 roots identical for the fact-stripped variants", not "compiles clean" in general.

**On "compile parity 166-root via w14c/w14b harness".** The campaign's compile-all harness
(`w8a-combined/bin/compile_all.sh`, `i2-ourcompile/variants.json`) enumerates **4 roots**
(`@g_ink_attngrp8_t4_q8_r1_all`, `@g_fk1lite_f16_add4`, `@g_w7b_a`, `@g_w7b_d`), and its log
(`build/compile-all.log`) has 4 `OK` lines — that is also what W25-A's own `all-roots` variant set
is. The 166-root *parity run* and the `f16→fp8 e4m3` row count are not reproducible from the
campaign: the deployed program has **166** `kernel.def`s (the **1315** originally printed here was
a miscount — `grep -c '^kernel.def'` on `casper-deployed.w8a-combined.loom` returns 166 and this
lane's own audit output `llm.json` records `kernel_count: 166`; see the correction block at the
end of this file) and W8-A's four roots contain **0** fp8 cvt
instructions. So the task's "six C1 candidates" is not a findable list here; what exists is
`i2-ourcompile/variants.json` (6 variants — 318 lines, all `@g_head_mv_t*_q8_p*`) and the W8-A
4-root set. If a full 166-root parity is required, the harness exists but the number does not;
I have not invented the list, and §6's parity table is over the roots C1 actually names.

---

## 7. Pre-existing findings (things that are not my task, all filed as investigations)

Filed via `POST /api/v1/investigations`; ids are also in
`records/w25b-contract-matrix-20261217.json:investigations`.

1. **`@g_row_scale_f16_tiles` :43540 declares `multiple_of(%k_arg,256)` but every call passes 1152**
   (`1152 = 4.5 × 256`). 48 violated launch sites at `t=4096/2048/1024` on both targets, 0 at `t≤16`.
   Real, unenforced, and the best available natural experiment for "does a violated assume change
   behaviour?" — the arms where it is violated are deterministic. — `601be3b5-b5f5-4608-9026-fafe5f4a478a`
2. **The shared parser recorded `else` branches without their parent condition.** `audit.py`
   (the W-series parser this lane reuses) labelled a false-arm launch as plain `"else"`, so any
   fact check treated `scf.if %gemm { … } else { @g_ink_moe_topk … }` launches as unconditional and
   counted `@g_ink_moe_topk :19862 range(%tokens_arg,1,64)` as violated at t=4096 (it is only
   launched when `t < 64`). Fixed in this lane (`else_of[<condition>]`), which changed the
   violation count at (4096,4) from 96 to the correct 48. Any earlier lane that counted violations
   from `audit.py` output has the same overcount. — `752f2fe1-63bc-4c48-ad73-f917e5650115`
   (duplicate `kernel.def` names, the related ambiguity) and
   `f123b247-181f-4992-9db1-1bb61448ace7` (`@g_ink_attn_g8_s_all_flash2_ts` referenced 6×, no def).
3. **The v1 epoch ABI cannot represent a non-power-of-two token count** — `7ff45132-abcd-40cb-8716-d8bbefd3139c`.
   The packing rule exists in two places that can drift: the reference
   `serve/service/text/abi_v1.loom` (`@level`/`@row_begin`/`@capacity`/`@catalog`/`@packet`, the
   file the v1 C header `abi_v1.h` calls into) and the deployed `evidence/programs/prepare.loom`
   (`3a111c8a5e…`, lines 128-160, which writes the table entry into `@config_i64`). They agree, but
   nothing tests it — `audit.py`/`check_contract.py` now hold the extracted tables and the 8-shape
   matrix (`records/check-contract-rdna3-20261217.json`) and should be the seed for a real test.
4. **The two file paths in the task are missing a directory level** (`serve/text/packing.c`,
   `serve/text/targets.c`; the real directory is `serve/service/text/`), and there is no
   `targets.c` at all. Cards should cite the real tree.
   — `b65ba123-d653-44c5-86a5-81fef6aac0b7`
5. **Two packing implementations disagree about the epoch shape for the same submission.**
   `serve/service/text/packing.c` (reference, `loom_serve_pack_spans`) admits *whole* rows while
   `minimum_count <= remaining` and returns `token_count = token_capacity - remaining` plus a
   `deferred` row; the deployed generated `control.c`/`model.c` path caps the last span to fill the
   capacity exactly and puts the overflow in the continuation (`model.c:1253`). For rows=4 depth
   1025 they disagree: the reference packs 3 rows (3075 tokens) and defers the fourth; the deployed
   path packs 4096 tokens (row 3 capped at 1021) and continues with 4. For A4 the measured
   continuation (16) matches the deployed path. Both agree the token count stays 16-aligned, so the
   C1 verdict is unchanged, but the campaign should say which implementation the deck ships — a
   fingerprint window cannot be reproduced from the reference source alone.
6. **`i2-ourcompile/variants.json`** (318 lines) and the W8-A `compile_all.sh` root list overlap but
   are not the same set; the "166-root" label in this task matches neither. Worth one grep-audit
   before another lane re-derives it.

## Friction

* **The named files were wrong** (finding 4). I found the real pair only after `find`ing for
  `packing.c`; the task's own fact block lists `control.loom`/`prepare.loom` sha's, which is the
  right place to have pointed.
* **Nothing in the repo tests the packing rule** — W24-B and W25-B both re-derived it by hand from
  the same text, twice, in two days. `regime.py`'s golden-case table is now that test; the
  `gate/derive.py` hook should import it.
* **The compile parity has no positive control** by construction (see §6): the rule "identical
  artefact ⇒ inert" can't be distinguished from "the compiler ignores all `index.assume`" until at
  least one kernel that *is* known to consume the fact is compiled both ways. The lane started that
  (`@g_gemm_q8_0_store_m256`) but a proper fingerprint protocol should pre-register a positive
  control in the test, not discover the need for one.
* **`llm.json` parse cost**: the full program parse (327773 lines) takes ~40 s in Python, so every
  consumer re-parses it; the audit JSON should be a committed artefact (it now is, in this dir).
* **`patch_assume.py` cannot strip the `@g_row_scale_f16_tiles` fact**: the kernel declares `%k`
  (launch signature `%k_arg`) and writes `index.assume %k_arg [...]`, while the strip-multiple-of
  matcher only matches facts written with the *declared* name (`%k`). It fails closed (refuses to
  write) rather than guessing, which is the right behaviour but leaves that root's compile blocked
  behind a one-line matcher fix. `records/w25b-contract-matrix-20261217.json:compile_parity_summary`
  carries the blocker list; the 9 roots that were patchable are all in `compile_parity`.

* **`check_contract.py` shipped two bugs that inflated earlier verdicts** (fixed this session, both
  recorded in `records/…json:tool_fixes`): `active()` read `c["branch_chain"]` where the schema key
  is `c["branches"]`, so *every* launch looked unconditional; and `satisfied()` computed `v % m`
  where `v` was the string `"1152"` — Python read that as str-%-formatting, which returns a truthy
  string, so every const-valued parameter with a `multiple_of`/`range` fact was reported violated.
  A verdict that depends on a count needs the counter's own tests: the tool now has a fixed output
  artefact per target (`records/check-contract-rdna3-20261217.json`,
  `records/check-contract-rdna4-20261217.json`) so a future regression is a diff, not a re-derivation.

* **Three hashes in the task's fact block are wrong past their 8-character prefix** (`llm`,
  `control.loom`, `prepare.loom`) and the quoted deck hash belongs to a different file. That is the
  exact failure mode `AGENTS.md` §1 warns about; the corrected digests (measured, not quoted) are in
  `records/…json:inputs` and `:hash_corrections`.

## Addendum 2026-12-17 — program-wide (all-commands) audit coverage

Filed by lane w26b-rowscale-overrun (investigation
b01648d4-d787-4dd7-88d6-26d89a3cc5b9): this lane's `llm.json` declared
`"command": "llm_advance"` and `check_contract.check_shapes` audited only that command, so the
"48 violations" figure was a per-command count, not a program-wide one. The deployed program
(sha 534f6e7353c0, `w8a-combined/build/casper-deployed.w8a-combined.loom`) has five
`command.def` entries — `@llm_prep_q8_0_q4_0` (line 42870), `@llm_advance` (51450),
`@llm_verify` (67710), `@llm_dflash_warm` (82743), `@llm_dflash_propose` (83004) — and
`@g_row_scale_f16_tiles` is launched 48 times in each of `@llm_advance` and `@llm_verify`
(96 total), so the old artifact silently under-counted by half.

Tooling extended (single-command behaviour is byte-identical — the old
`records/check-contract-rdna3-20261217.json` reproduces exactly from the old artifact):

* `audit.py <prog> <out> all` audits every command; the JSON carries `"command": "all"` plus a
  `commands` map (`line`, `body_lines`, `calls` per command). Default stays `llm_advance`.
* `check_contract.py` accepts both JSON shapes; all-mode runs every command, aggregates
  program-wide counts per shape, and tags each violation row with `command`.
* `llm.json` in this directory is now the all-commands artifact: 5 commands, 10187 calls total,
  audited against the repo program file (byte-identical to the /tmp copy per the 2026-12-17
  sha check; the JSON now records the repo path instead of `/tmp/w25b_llm.loom`).
* New fixed artefacts, same 8 shapes as the 20261217 per-command records:
  `records/check-contract-all-commands-rdna3-20261217.json`,
  `records/check-contract-all-commands-rdna4-20261217.json`.

**Corrected program-wide `@g_row_scale_f16_tiles` site list** (96 sites, all pass
`[%max_rows](%max_rows, %nFE, %act_sorted, %s_rows, %act16, %tile_info)` with
`%nFE = index.constant 1152` — at line 51615 in `@llm_advance` and 67876 in `@llm_verify` —
and every site sits under `scf.if %gemm`):

| command | command lines | site lines (first..last) | count |
|---|---|---|---|
| `@llm_advance` | 51450-67709 | 51917 .. 67635 | 48 |
| `@llm_verify` | 67710-82742 | 68161 .. 82652 | 48 |

The "sites 51917 ... 77239, all inside `@llm_advance`" range quoted in investigation
601be3b5's text conflates the two commands: 77239 is a `}` line inside `@llm_verify` and is not
a launch site in either set. The full site list above is the authoritative one and is now
machine-readable in the regenerated `llm.json` / all-commands records, so a future
`git grep` can't reintroduce the conflation.

Program-wide run also surfaced (not previously visible under the advance-only artifact):

* `@llm_dflash_propose` (lines 83004-83787) violates its own facts at small draft shapes:
  `@g_dsp_attn_split_swa` (line 83219, 83642) and `@g_dsp_attn_split_full` (83430) assert
  `range(8,8192) + multiple_of(8)` on `%tokens_arg`, which fails at t=4/2/1 (the draft
  command is outside the standard advance ABI stage set, so whether target_tokens < 8 is a
  legal host request for this command is an open question — filed separately, low priority).
* `@llm_prep_q8_0_q4_0` and `@llm_dflash_warm` have zero violations at every shape.

## Addendum 2026-12-17b (ADJUDICATION): the t<8 propose findings are not legal host
## requests — per-command legal-shape gating added to the auditor; fixed records
## regenerated

The 2026-12-17a addendum's open question (whether target_tokens < 8 is a legal host
request for `@llm_dflash_propose`) is adjudicated NO. The all-commands audit's six
`t < 8` findings (3 launch sites x shapes t=4,2,1) are not defects: the DFlash drafter
block is the trained, fixed 8-token unit `[anchor, <mask> x 7]` (non-causal attention
over the whole block, `dflash.block_size = 8`), and the host reserves the propose stage
for full blocks regardless of `draft_depth`:

* `prepare.loom` propose stage (lines ~199-213, evidence/programs/prepare.loom):
  per level `cap = 2^level`, `%block_tokens = 8` (constant — capped at the trained
  block size, so the drafter is expected to produce exactly that many tokens),
  `%cap_tokens = %cap x 8`, `%tokens = %cap_tokens`, `%spans = %cap`. The host can
  therefore only launch propose with `t = 8 x (draft spans in the epoch)`, i.e.
  `t >= 8` and a multiple of 8. The `g_dsp_attn_split_swa/full` facts
  `[range(8,8192), multiple_of(8)]` with grid `qgroups = tokens/4` match exactly
  that legal set; a t<8 launch would degenerate the grid to fewer than one
  4-token qgroup (a no-op that never writes pm/pl/po) — unreachable from a
  well-formed host request.
* Corroborating: `docs/dspark-draft8-verdict.md` section 1.2 (measured on
  strix-play, hrx-loom 0.3.0) — block is `[anchor + 7 mask slots]`, `causal=false`,
  legal `draft_depth` is 0 or 1..7 (depth 8 rejected at prepare.loom:95 `depth_ok`
  guard because `llm.loom:66595` declares `@llm.width` range 2..8).
* The command body's `%single = %t == 1` / t4-t16 GEMV branches are the generic
  small-t machinery shared by the standard ABI stage set; for the drafter they are
  dead under the ABI above (the drafter never proposes a partial block).

Fix in `check_contract.py` (this directory):

* `LEGAL_SHAPES` table + `legal_for(name, t, spans)`: per-command legal host shape
  predicates. `llm_dflash_propose` -> `t >= 8 and t % 8 == 0`, with the adjudication
  recorded in the skip reason. Commands without an entry are unrestricted, so
  single-command behavior is unchanged (verified byte-identical: regenerating the
  advance-only audit and running the same 8 shapes reproduces
  `records/check-contract-rdna3-20261217.json` exactly).
* Skipped `(command, shape)` pairs are flagged in the record as
  `"shape_skipped": <adjudication>` (zero launches/checked/violations) and printed
  as `shape skipped` — not dropped silently, so the adjudication stays auditable.

Regenerated all-commands records (same program sha 534f6e7353c0, same 8 shapes,
superseding the 2026-12-17a pair which is kept in place for provenance):

* `records/check-contract-all-commands-rdna3-20261217b.json`
* `records/check-contract-all-commands-rdna4-20261217b.json`

  Result: `@llm_dflash_propose` 0 violations at every shape (skipped with reason at
  t=4,2,1; checked clean at t=8,16,1024,2048,4096). The only remaining violations
  are the 96 `@g_row_scale_f16_tiles %k_arg=1152` (multiple_of 256) row_scale sites
  under the `%gemm` branch of `@llm_advance`/`@llm_verify` at t>=64 — the separate,
  already-tracked W26-D candidate fix, unchanged by this addendum (288 per target
  across the three t>=64 shapes).

Self-test: `test_legal_shapes.py` (run: `python3 test_legal_shapes.py`) — asserts the
predicates, the skip/flag behavior at t=4,2,1 and the clean check at legal shapes,
and that the 1152 rowscale finding and no `g_dsp_attn_split_*` finding survive on
both rdna3 and rdna4. All green at the time of writing.

Scope note: no program (kernel/command/facts) changes — the deployed
`casper-deployed.w8a-combined.loom` (sha 534f6e7353c0) is correct as deployed. The
w26b-rowscale-overrun lane (W26-D, the 1152 rowscale constant) is unaffected and
remains the next step on that lane.

## Addendum 2026-12-17 — `patch_assume.py` blocker fixed, W26-B tool folded upstream

The §Friction blocker (`patch_assume.py` can only patch the *first* `index.assume` line
of a kernel, so `@g_row_scale_f16_tiles`' `multiple_of(%k_arg, 256)` fact was unreachable)
is closed: `patch_assume.py` in this directory is now the W26-B fixed version
(`w26b-rowscale-overrun/work/patch_assume_w26b.py`, sha256
`8b172f0fee980ef15420abd9b22230ac28ea10b5efc49d46eeba364701752511`), folded upstream by
the pi-dispatch tooling run closing investigation
`dc1d2243-423c-4097-ba63-06309cfb7fe8`. Changes: every `index.assume` line of a kernel is
collected; `--assume-var NAME` selects which one (must be a declared launch parameter);
`--mode replace-multiple-of --multiple N` and `--mode replace-all --facts '…'` were added;
all fail-closed refusals (missing kernel, undeclared assume-var, unsupported fact, empty
or unchanged output, byte-parity of unedited lines) are kept. Regression proof, re-verified
this run against `casper-deployed.w8a-combined.loom` (sha256
`534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb`):

* old 8-kernel command (`--mode strip-multiple-of`, no `--assume-var`) regenerates the
  committed `nofact8.loom` **byte-identically** — sha256
  `070cc4c76ed85f0f00ae896fa48789e73508a993f3c11904cd0408fc7de3dbb2`, 8 lines changed;
  the pre-fold file produces the same hash, so default behaviour is unchanged;
* `--kernel g_row_scale_f16_tiles` now works where the old tool refused: default pick
  reaches the second assume line (`%k = index.assume %k_arg [range(%k_arg, 256, 65536),
  multiple_of(%k_arg, 256)] : index`, line 43546); `strip-multiple-of` drops the fact,
  `replace-multiple-of --multiple 4` yields the W26-D candidate fact, and
  `replace-all --facts "range(%k_arg, 1152, 1152), multiple_of(%k_arg, 1)"` compiles the
  exact-value variant — each touching exactly that one line; the old tool on the same
target still exits 1 with `line 43545 unchanged by strip-multiple-of — refusing`.

---

## Correction (2026-12-17) — "1315 kernel.defs" was a miscount; the deployed program has 166

The §5(b) registry sentence and the "compile parity 166-root" paragraph printed that the deployed
program — llm.loom, sha256 `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb`,
repo copy `w8a-combined/build/casper-deployed.w8a-combined.loom` (byte-identical on casper
192.168.4.15 at `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` per the 2026-12-17 census) —
contains **1315** `kernel.def`s. That figure is not reproducible from anything in this campaign and
was corrected in place to **166** on 2026-12-17:

- `grep -c '^kernel.def' w8a-combined/build/casper-deployed.w8a-combined.loom` → **166**
- those 166 lines (136 untargeted, 15 `target(@rdna3)`, 15 `target(@rdna4)`) carry **166**
  distinct `@`-names and **166** distinct `export(...)` strings with **0** duplicate names, so
  `@name` resolution among the program's kernels is unambiguous
- this lane's own audit output `llm.json` (same directory) records `kernel_count: 166`
- the 8-file build tree (`step0-pristine`, `step1-w4b`, `step2-w4b-w6d`, `routeB`, `routeB-s2`,
  `sanity-w6d-alone`, `sanity-w7b-alone`, `casper-deployed`) totals **1321** `kernel.def` lines
  across the same 166 names — no single file and no whole-tree count yields 1315, so the figure
  is a miscount, not a counting convention

(Note: the file also references `@g_*` helper *functions* such as `@g_block_starts` and
`@sel*`/`@llm_*` selector wrappers that are not kernel defs; only the 166 `kernel.def` lines
define kernels.)

Downstream effect: the consumer of this report's figure filed investigation
`752f2fe1-63bc-4c48-ad73-f917e5650115` ("113 duplicate kernel.def names in llm 534f6e73 make
@name resolution ambiguous"), dismissed 2026-12-17 on the file-level evidence above; the sibling
row `f123b247-181f-4992-9db1-1bb61448ace7` ("6 call sites reference
`@g_ink_attn_g8_s_all_flash2_ts` which has no kernel.def") is likewise unfounded (0 occurrences
of the name in the deployed file).

House rule for future lanes: print the reproducible command (`grep -c '^kernel.def'` on the named
file, or the audit `kernel_count`) in the same paragraph as any kernel count, so downstream
consumers can re-derive the number instead of trusting the prose.
