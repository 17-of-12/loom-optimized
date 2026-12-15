# W7-D (halogen) — deep-context nondeterminism: locate the defect and design the fix (2026-12-15)

Lane: W7-D. Scope per task: no card, no service, no casper writes, writes only in this dir, no git commit.
Program under analysis: `tmp/from-tmp-20261210/feat/casper-deployed.loom` (83,582 lines; md5 in
`evidence/sites.txt`). All line numbers below are in that file unless another file is named.
Every quoted line is reproduced in `evidence/sites.txt`, which is the raw output of the commands I ran.

Inputs read: W6-B `tools/c2/refbase-20261215/w6b-determinism/REPORT.md` + `evidence/variant-matrix.txt`;
APU determinism lane `tools/c2/apu-determinism-defect-20261206/FINDINGS.md`; the **APU span-L1/L2
window record** `lean-kernel/docs/23-EQUIVALENCE-METRICS.md:125-166` ("Measured floor (2)",
2026-12-03, pi-dispatch investigation `46e5626b-4924-44f2-bad9-d4cf45c9d349`) and its sibling
`tools/c2/apu-spanl1-lds-20261203/`; the equivalence ladder (`23-EQUIVALENCE-METRICS.md:87-101`,
`:28-86`); the program source itself.

---

## 1. The suspect code, exactly

### 1.1 One channel: the 40-byte per-row origins record

The program receives per-row bookkeeping through exactly one structure — a 40-byte record per row in the
`%origins` buffer — plus the per-step metadata packets. Everything on the state path is derived from it.

| site | what it reads |
|---|---|
| `@g_gdn_slots` `:18016-18035` | `records[0]` = **read** base, `records[1]` = **write** base, `records[3]` = **fork** position |
| `@g_kv_offset` / `@g_kv_offset8` `:37-62` (and `:18-35`) | `records[4]` = **page-map pointer** (the paged-KV block table) |
| `g_ink_swa_fork_copy_all` `:21101-21103` | `recs[0]`, `recs[1]`, `recs[3]` (the same three, re-derived inline) |

**[observed, new] Field `[2]` of the record is never loaded anywhere in the program.**
`grep -o 'view.load %records\[[0-9]\]'` → `records[0]`×1, `records[1]`×1, `records[3]`×1, `records[4]`×2;
`grep -o 'view.load %recs\[[0-9]\]'` → `recs[0]`, `recs[1]`, `recs[3]`; `records[2]`/`recs[2]` → **0 hits**.
40 bytes = 5 × i64, and the compiler-generated accessors name four of them. The fifth is documented in
nobody's comment and read by nothing. This matters for the fix (§3): the program has no way to ask the
record "does the state you point at actually cover position *start*?", and that is precisely the question
the nondeterminism turns on.

The rule the program applies, verbatim (`:18013-18026`):

```
// (reader, writer, fresh) for the span of `row` starting at `start`: the reader slot at the
// fork position, otherwise the row's own writer; position 0 starts from zeros.
func.def inline @g_gdn_slots(%origins: buffer, %row: index, %start32: i32, %layer_bytes: offset) -> (offset, offset, i1) {
  %record_stride = index.constant 40 : offset
  ...
  %at_fork   = scalar.cmpi eq, %start64, %fork64 : i64
  %reader64  = scf.select %at_fork, %read64, %write64 : i64
  ...
  %fresh     = scalar.cmpi eq, %start32, %zero32 : i32
```

i.e. **`reader = (start == fork) ? read : write`**, and `fresh` (read zeros) only when `start == 0`.
`start` comes from `metadata.packets[span,1]` (`@g_gdn_span` `:18052+`, packet row length 9 i32 at byte 16;
`%tokens ≤ 8192`), so *every* state address of *every* kernel in a step is a function of
(program, prompt, the runtime's packets, the runtime's record values). Nothing else is possible.

### 1.2 M2 — the fork gate (the rule written a second time, with extra conjuncts)

`g_ink_swa_fork_copy_all` `:21075-21080` is launched **once per command** with
`workgroups(%spans, %cN=40, %c1) workgroup_size(%c256,1,1)` — i.e. it covers all 40 short-conv/SWA
layers of all spans of the step in a single launch — and its gate is `:21106-21112`:

```
  %nz_start   = scalar.cmpi ne, %start32, %c0_i32 : i32
  %at_fork    = scalar.cmpi eq, %start64, %fork64 : i64      // same test as :18025
  %diff_slot  = scalar.cmpi ne, %read64,  %write64 : i64
  %short_span = index.cmp ult, %length, %cWIN : index         // %cWIN = 1024  (:21093)
  %a0   = scalar.andi %nz_start, %at_fork : i1
  %a1   = scalar.andi %a0, %diff_slot : i1
  %need = scalar.andi %a1, %short_span : i1
  scf.if %need { ... copy the parent ring (1040 positions, %cRING :21094) read -> write ... }
```

So the *only* code in the program that transfers a parent's state into a fresh writer slot runs iff
`start != 0 ∧ start == fork ∧ read != write ∧ length < 1024`. Three consequences, all mechanical:

* **Multi-epoch prefill never takes it.** An epoch from the deck's `prefill_capacity 4096` has
  `length = 4096 ≥ 1024`, so `%short_span` is false. For those steps the transfer is *supplied by the
  step itself* (`g_ink_swa_commit` `:21295` republishes `min(length, 1024)` window positions from the
  step's own activations) — but see §1.4: in the prefill branch that commit runs **after** the attention
  reads, so within the step it is fine, and the gate's correctness rests entirely on the assumption that
  `read == write` for every non-forking row.
* **The two copies of the rule must agree, and the pair encodes one unfalsifiable assumption.**
  `@g_gdn_slots` (`:18025`) picks the reader slot from `start == fork`; the copy kernel (`:21107`) copies
  only when `start == fork` *and* `length < 1024`. If the runtime ever emits a step whose packet `start`
  is neither `fork` nor the position the writer slot actually covers, the program reads a slot nobody
  filled and has no way to notice — the value it reads is a legal, plausible, *wrong* state.
* **`@g_gdn_publish` (`:18034-18049`)** adds a second, orthogonal runtime switch:
  `publish = (packets[span,6] & 4) == 0` - "speculative verification spans carry flag bit 4 and do
  not". Non-publishing spans are served by the `cap` variants (`g_ink_sconv_commit_cap_c1024` `:19748`,
  `g_ink_sconv_commit_cap_c2304` `:20291`; the publishing ones are `g_ink_sconv_commit_c1024` `:19646`
  and `g_ink_sconv_commit_c2304` `:20218`), which write the cap arena instead of the row slot. So the
  *decision to publish* is also a runtime-provided bit, and the `cap`/non-`cap` kernel choice follows
  from it.

### 1.3 M1 — collision / staleness of the paged KV (the 8 FULL layers have no other state)

`@g_kv_offset8` `:37-62` is the whole state model for full attention:

```
  %records  = buffer.view %origins[%record_offset] : buffer -> view<5xi64>
  %map64    = view.load %records[4] : view<5xi64> -> i64
  %map      = buffer.view %origins[%map_origin] : buffer -> view<[%blocks]xi32>
  %page     = index.assume %page_value [range(%page_value, 0, %last), lt(%page_value, %blocks)] : index
  %physical32 = view.load %map[%page] : view<[%blocks]xi32> -> i32
  %bounded_physical = scalar.assume %physical32 [range(%physical32, 0, 134217727)] : i32
  %page_base = index.mul %physical, %c16 : index          // 16 positions per page, 1024 B/position
  %plane_slot = index.madd %plane, %pool, %slot : index   // 2 planes per layer (K then V)
```

Note what is and is not asserted. `page < blocks` and `physical < 2^27` are `assume`d; **injectivity of
`map` is asserted nowhere** — no IR construct can express it. Two logical pages mapping to one physical
page is representable and silently wrong. And unlike the short-conv/SWA path (§1.1), the paged path has
**no read/write duality at all**: one table per row, indexed by position, shared by all 8 full layers.
So for full attention, *the map is the state*, and the only failure modes are (a) a page that was never
written (staleness) and (b) a doubled page (collision) — exactly the M1 pair. W6-B/FINDINGS §7 proved the
*relabelling* form numerically neutral (fp8 K/V bytes are a function of the value, not the address, and
the softmax sum is in ascending index order), which leaves staleness and collision — and both are
properties of a runtime-supplied table that the program cannot check.

Callers of `@g_kv_offset8` (verified, one call site per kernel): `g_ink_sconv1_dyn_kv_prep_store`
`:20745`/call `:20786`, `g_ink_sconvt_dyn_kv_prep_store` `:21818`/`:22002`, `g_ink_kv_prep_store`
`:23348`/`:23386` (layer 0-7), `g_ink_attn_split` `:23419`/`:23528` (the LDS-diff attention whose `:23452`
scale constant and `:23489` `s_eff` W6-B cites), `g_ink_attn_split_span` `:23987`/`:24137`,
`g_ink_attn_split_span_l1` `:24535`, `g_ink_attention_flash2_ts2` `:25361` and its `_rdna4` twin `:26415`,
`g_ink_attention_flash2_partial` `:27459` / `_rdna4` `:29707`, `g16_ink_attn_split_listed`
`:31573`/`:31665`, `g_ink_kv_prep_store_lv` `:83366`. `@g_kv_offset` (the non-8 variant, `:18-35`) is used
only by the drafter - `g_dsp_kv_store_paged` `:40742`, `g_dsp_attn_split_full` `:41649`. **None of these
calls `@g_gdn_slots`**: the paged state family and the slot-based state family are addressed by disjoint
mechanisms, which is why M1 and M2 are separable questions.

### 1.4 The prefill-state assembly path — what an "epoch" is, and the per-step chain

* **Epoch** = one `@llm_advance` invocation over one step's worth of tokens. The program caps a step
  hard: all 124 `index.assume %tokens_arg` sites in the file bound a step's token count - 119 of them to
  `[range(%tokens_arg, 1, 8192)]`, four to 65,536 and one to 64 (`evidence/sites.txt` §8), and
  `g_attention_fallback_list :17879` additionally requires `multiple_of(%tokens_arg, 16)`.
  `%spans ≤ 8192` likewise. With the deployed deck's `prefill_capacity 4096`, a 33,390-token prompt is
  **9 epochs** (8 × 4,096 + 3,422); W6-B's own pattern statement says below one epoch (4,096) output is a
  pure function of (program, prompt) — 22 run-pair observations, perfect.
* Chain inside one step (`@llm_advance` `:51048+`): `:51047` `g_token_info` builds `%info` —
  `view<[%tokens]x4xi32>` of (row, position, live, span) — by scanning `packets`; `:51048`
  `g_ink_swa_fork_copy_all` (§1.2); then per layer 0..47 the
  `@g_gdn_slots`-addressed state kernels (`g_ink_sconv_stat_*`, `g_ink_sconv_commit_*`,
  `g_ink_kv_prep_store*`, `g_ink_swa_commit`) and the attention kernels; then `g_row_scale_f16_live_lv`,
  `g_router_topk*`, `g_ffn_*`. **`%info` is the single point where the runtime's per-span bookkeeping
  enters every kernel of the step**: every K/V page address, every ring offset, every reader/writer slot
  and every `n_keys` derives from `packets[span].row/.start/.length/.first`.
* Ordering (this is the part that is *not* broken): in both branches of every step kind, the store precedes
  the read. Full step: `:52508` (t==1) / `:52510`+`:52511` (t>1) store, then `:52514-:52516` attention.
  SWA step: `:51220` store → `:51224` read (gemm branch `:51205-51212` mirrors it). Commands cannot
  overlap: every command declares `%arena` and `%origins` as shared buffers, so epoch N+1 cannot start
  before epoch N retires. The only intra-command concurrency is *between workgroups of one kernel*, and
  each workgroup there owns disjoint channels (§1.2 grid, §1.3 page math), which I checked.

### 1.5 The atomics and what they actually synchronise

`:17979` and `:17991` (both verbatim in `evidence/sites.txt`) are

    %slot32  = view.atomic.rmw<addi> %c1_i32, %scratch_view[%c256_slot]
                             {ordering = relaxed, scope = workgroup} : i32, view<260xi32> -> i32
    %pslot32 = view.atomic.rmw<addi> %c1_i32, %scratch_view[%c258_slot]
                             {ordering = relaxed, scope = workgroup} : i32, view<260xi32> -> i32

on a `buffer.alloca<workgroup>` scratch (`1040 B`, `view<260xi32>`; slots 256, 257 and 258 of it are the
three counters) inside `g_attention_fallback_list` `:17876-18007`, whose launch config is
`workgroups(%c1,%c1,%c1) workgroup_size(%c256,1,1)` - **a single workgroup**. So these atomics
synchronise nothing device-wide: they are a lane→slot distribution mechanism for building the three
lists - `%tiles` (16-token flash2 tiles, `tiles[0]` = count), `%list` (the short-run fallback tokens,
`count[0]` = length "**for indirect dispatch**", per the header comment `:17867-17875`; that count is
written at `:18005` by lane 0 after the barrier at `:18001`), and the partial-tile list at
`tiles[tokens/2]`. The program's own comment (`:17969-17970`) states the property W6-B relied on:
"Every token of a run shorter than 9 is the listed fallback's; the blocks of a longer run that flash2
does not take whole are the partial list's **(order does not matter, each is computed on its own)**".
That argument is sound for the *values* - but see H-B in §2 for the part of it that is **not**
covered by value-neutrality, and for why this kernel is the descendant of the fix that the 2026-12-03
APU lane shipped.

**The lineage, which W6-B did not connect.** `23-EQUIVALENCE-METRICS.md:125-166` (2026-12-03, APU,
`inkling-apu-pool64`) measured the same defect two weeks earlier and named a mechanism:

| context | replicates | pairwise |
|---|---|---|
| 1,996 | 4 | all bit-identical |
| 4,991 | 3 | all bit-identical, incl. fresh vs cached |
| 8,183 | 3 | **all 3 pairs diverge**, reasoning chars 243-246 |
| 15,990 | 3 | **all 3 pairs diverge**, chars 126-247 |
| 31,996 | 5 | **9/10 pairs diverge**, chars 126-367 |
| 179,996 | fresh vs cached=176,128 | byte-identical (the same window's 180k A-vs-A control *does* diverge @ char 126) |

> "Boundary: clean at 4,991 (4,991+256 decode still under 8,192), dirty at 8,183 (8,183+256 past 8,192) →
> the split-span attention path activates somewhere in context (5,247, 8,439], **which lands on 2× the
> 4,096 prefill chunk**; the span constant is inside the compiled program, which the kernel team should
> confirm the exact value. **Decode growth counts.** Mechanism: per-run non-deterministic cross-span
> combination in the span-split attention kernel — **the L1 oracle passes because the Rocjitsu emulator
> executes the kernel in a fixed order.**"

**[observed]** The exact value they asked the kernel team to confirm is `8192`:
`index.assume %tokens_arg [range(%tokens_arg, 1, 8192)]` (§1.4), and it is confirmed by their own table —
the boundary is where one step stops holding the whole context, i.e. where the *epoch partition* appears
at all. It is also consistent with W6-B's casper numbers (4,096 pure; 33,390 varies) and with the
12-03 cure now visible in the source: the header at `:17867-17875` states the invariant that fixed it —
*"A token's path depends only on its own run (a run of one row's consecutive positions), **never on where
the epoch packs it or where the scheduler cut the prefill**"*. W6-B's "atomics are value-neutral" is the
*second* audit of that fix, not of the original defect.

---

## 2. Mechanism hypothesis

**H-A (primary). The state a step reads is addressed by runtime-supplied values that the program cannot
validate, and for a row that has ever forked the address resolves to a slot nobody filled.**
`reader = (start == fork) ? read : write` (`:18025-18026`) is a *name*, not a *proof*: it is correct only
in the two cases the compiler can see — `start == 0` (zeros) and `read == write` (in-place continuation) —
and the transfer kernel that would make the third case correct is gated off for every 4,096-token epoch
(`:21112`, `length < 1024`). If `read != write` and `start != fork` — which is exactly what a prefix-cache
fork plus a continuation epoch produces, and which `docs/CARD-DEPLOY-CONFIG.md`'s
`continuation_epochs`/`prefix_cache_capacity` pair (casper deck: 1 and 2) makes reachable — then the reader
reads a writer slot whose contents are whatever that slot last held. The result is a legal, plausible,
**stale** state, differing from the correct one by a bounded amount (a 3-position short-conv history and a
1,040-position SWA ring out of 33,390 positions).

Why this shape of variation, and why only 3-4 texts:

1. **The state space is tiny.** The candidate stale states for a session are its own earlier epochs'
   committed states plus the handful of slots the allocator cycles through (`rows = 4`,
   `prefix_cache_capacity = 2`). A small set of possible states ⇒ a small set of possible logit vectors ⇒
   a small set of possible continuations. That is exactly W6-B's observation — 3-4 full 256-token texts per
   session, and *"four different programs have never produced a 33k text outside these per-session pools"*.
2. **Program-invariance is explained, not assumed.** All four programs share this addressing code and share
   the runtime's records; the varying input is not the program, so the repertoire cannot depend on which
   attention variants the program contains. W6-B reached the same conclusion empirically; H-A derives it
   from the fact that `%origins` is a *program-independent* input to `@g_gdn_slots`/`@g_kv_offset8`.
3. **fp8 is the amplifier, not the source.** The `min(...,1.0)` threshold clip and the single
   `0.08838834764831843` dequant constant (`:23452`) turn a small state perturbation into a bf16 logit
   near-tie flip; after the flip, greedy decoding re-converges onto one of the same few attractors. That is
   W6-B's `[hypothesis]` sentence, and it is compatible with H-A (they are not rival accounts).
4. **First-token diffs and mid-stream diffs** both follow: a stale state changes the logits of the last row
   of the prefill (diff at char 10 = first token) or of a mid-decode position once a *decode-step* record
   changes (diff at char 250/285/1056).
5. **The 8,192 boundary** (`:17879`, and 12-03's table) is where multi-epoch assembly starts to exist at
   all: below it there is one epoch, `start` values are only ever 0 or the row's own, and the record's
   values cannot disagree with reality.

*Falsifiable by*: (i) the 4,090/4,096/4,097/4,100 scan FINDINGS already specifies (a step whose `length`
crosses the `1024` and `4096` boundaries is where the gate flips — W6-B measured 4,096 as the first stable
depth and 33,390 as varying; the scan fills the interior); (ii) reading back the row's record for each step
of a 9-epoch prefill and checking `start == fork` per step — **if the runtime ever advances `write` or
leaves `fork` behind, H-A is confirmed and the receipt is the record dump itself**; (iii) H-A predicts the
repertoire *does not* shrink when attention variants are swapped (observed ✓) but *does* collapse when the
row is served with `read == write` for every step (untested — that is the fix).

**H-B (secondary, and it is the one the program can actually fix by itself). Indirect dispatch makes a
*launch size* a memory read, and the value read is produced by relaxed atomics.**
`count[0]` is written from the atomic counter (`:18005`) and is then used as the **grid size** of
`@g16_ink_attn_split_listed[%fallback_count]` (the kernel is `:31573`; the launch sites are `:52516`,
`:54074`, `:55627`, ...`, `kernel.def export(...) @g16_ink_attn_split_listed(%count_buffer: buffer)`).
Value-neutrality of the list contents (W6-B, and the program's own comment) does **not** cover the case
where the count itself is stale or the entries it counts are not yet visible: a short count silently
launches fewer workgroups, and the tokens whose partials are never written leave **stale `%po`/`%pm`/`%pl`
partials** that the combine kernel then consumes without any way to tell "not computed" from "computed".
Note the program already contains the mitigation for the *other* half (the run-based list at `:17867-17875`
fixed the cross-span combination order, per 12-03) but keeps the RMW-based builder. Falsifier: capture
`%tiles[0]`/`count[0]` on two runs of the same step and compare against the computed expectation; or
replace the RMWs with the deterministic prefix-sum form (§3.1c) and see whether the repertoire shrinks
without touching the fork gate.

**H-C (largely retired).** The 2026-12-03 mechanism (nondeterministic cross-span combination in the
span-split attention kernel) — fixed in this program by the run-derived work lists; W6-B re-audited it and
agreed. Kept on the list only because the fix's own equivalence claim ("a token's path depends only on its
own run") is asserted in a comment and has no test attached to it, and because L1 cannot see it (the
emulator executes in a fixed order — `23-EQUIVALENCE-METRICS.md:153`).

What I am **not** claiming: that the multiset of K/V bytes per position varies. The byte values are a
function of (program, prompt) plus the map; W6-B's measurement plus FINDINGS §7 rule that out, and I
agree with it. I am claiming the *address book* varies.

---

## 3. Fix design

### 3.1 Program-only changes (all four are local; (a)+(b) are the fix for M2)

**(a) Make the reader selection verifiable instead of nominal** — `@g_gdn_slots :18016-18035`:

```
-  %at_fork  = scalar.cmpi eq, %start64, %fork64 : i64
-  %reader64 = scf.select %at_fork, %read64, %write64 : i64
+  // `records[2]` - the field nobody reads today - is the position the record's state covers.
+  %covers64   = view.load %records[2] : view<5xi64> -> i64
+  %covers     = scalar.cmpi eq, %start64, %covers64 : i64
+  %has_parent = scalar.cmpi ne, %read64,  %write64 : i64
+  %use_parent = scalar.andi %has_parent, %covers : i1
+  %reader64   = scf.select %use_parent, %read64, %write64 : i64
```

i.e. read the parent **whenever the row has a distinct parent slot and that parent provably covers
`start`**; read the writer only in place. This deletes the dependency on `fork` as a *name* and replaces it
with a value the runtime must maintain to be correct. Cost: one extra `view.load` in an `inline` func.
Constraint: this needs the contract for field `[2]` to be published (§3.2); the program-only fallback if
the contract cannot be moved is (b) alone.

**(b) Un-gate the transfer** — `g_ink_swa_fork_copy_all :21110-21112`: build
`%need = nz_start ∧ diff_slot` (drop `at_fork`; keep `short_span` only as the cheap case, since a span of
`length ≥ 1024` legitimately refreshes the whole window from its own activations — the fix is then
`%need = and(nz_start, and(diff_slot, or(short_span, not(gemm_supplied))))`, i.e. copy whenever the
step's own span cannot supply the window it is about to read). Cost when it fires: one 40-ring ×
1,040-position copy = **170 MB read + 170 MB written per step**, ≈7 ms at 50 GB/s, ≤63 ms for a 9-epoch
33k prefill — i.e. ~1 % of a 33k prefill's wall time, and 0 in the `read == write` steady state.
Correctness argument: the copy is idempotent and its source is the slot the row's state is *named* by
`read`, so the worst case moves from "undefined" to "the parent's window".

**(c) Kill the atomic class *and* the buffer-derived grid size (H-B) together** -
`g_attention_fallback_list :17876-18007`: the two `view.atomic.rmw<addi>` slot-stealings (`:17979`,
`:17991`) exist only to compact a list whose natural index *is* the token. Make the list dense instead:
`list[t] = t` if token `t` qualifies else `0` - the "entries past the count are token 0, so a workgroup
without a tile can read its entry" trick the kernel already documents at `:17957` - keep `count[0]`
(`:18005`) written by lane 0 after the existing barrier at `:18001`, and change
`@g16_ink_attn_split_listed`'s launch dimension from the buffer-derived `[%fallback_count]` (`:52516`,
`:54074`, `:55627`, ...) to `[%t]` with an early exit on empty entries (the pattern `g_ink_attn_split`
already uses via `%sp_active` `:23490`). Then `list[]` and `count[0]` are **functions of the packets
alone**: no schedule dependence and no memory-read launch size, so the comment's claim becomes provable
instead of argued. (A scan-based integer compaction is not available in this IR - `kernel.subgroup.reduce`
exists only as `addf`/`maxnumf`/`minsi`, 87/8/8 occurrences, no integer `add`.) Cost: idle workgroups
instead of an indirect dispatch; if that costs more than the atomics saved, keep the RMWs and ship the
witness in (d) instead - the point is that a launch size must not be a schedule-dependent value.

**(d) Give the paged path a witness (optional, and the only L1-visible one)** — `@g_kv_offset8` cannot test
`map` injectivity, so make the store leave evidence: `g_ink_sconvt_dyn_kv_prep_store` `:21818` writes
`(row, position)` into a parallel 8 B/page stamp array, and the attention path's existing
`g_ink_attn_split_span` `:23987` compares it. A collision or an unwritten page then becomes a *countable*
number instead of an invisible wrong value. Cost: one extra 48 KB buffer per row + 1 compare per page in
the kernel under test; it is a diagnostic build, not a shipping change (this is how you *measure* the
answer to M1 instead of arguing about it).

### 3.2 The part that is **not** a program edit (say it plainly)

Half of H-A is a contract question, and no amount of program editing invents information the program was
never given:

1. **Field `[2]` of the 40-byte record must be defined** (`lean-kernel/docs/09-LOOM-READER-SPEC.md` has no
   `origins` section; `23-EQUIVALENCE-METRICS.md` and `25-KERNEL-TECHNIQUES.md:95` mention paged KV via
   origins/blocks but not the record layout). Define it as `covers` (the highest position the record's
   state covers) and require the runtime to maintain it. **This is the minimal dispatch-side change the fix
   needs**, and it is 1 field + 1 write in loom-serve's row bookkeeping.
2. **Make the page map deterministic**: derive it arithmetically for contiguous rows (`map[page] = row_base
   + page`) instead of an allocator permutation, for the single-row/deck case. That makes relabelling
   identity by construction and closes M1-collision and M1-staleness in one move, and it costs nothing.
3. **`continuation_epochs`** (`docs/CARD-DEPLOY-CONFIG.md:44,:100`: epochs=2 crashes the server at depth
   ≥ 60K; casper deck runs 1) is the knob whose interaction with the fork gate is the live unknown. The
   fix in (a)+(b) is designed so that epochs=1 and epochs≥2 both take the same, verified path.

If the controller prefers no dispatch change at all, ship (b)+(c) only: they convert every "undefined" read
into a defined one and remove the atomic-order class, at ≈1 % prefill cost, and the answer to §2's
falsifier (iii) then comes from the field trial instead of from a receipt.

---

## 4. Verification plan (and the one thing W6-B's method cannot do)

**The blocker to fix first.** `23-EQUIVALENCE-METRICS.md:157-160` sets a pre-registered rule: for context
≥ 8,192 on this service, *"run an A-vs-A control at the same depth first; if the control diverges, the
depth's verdict is UNINTERPRETABLE"*. W6-B's evidence **is** such a control and it diverges on 200 of 210
pairs — so every free-running-text verdict at 33,390 is UNINTERPRETABLE by our own rule, and text-hash
equality can never demonstrate a fix there (a fix that halves the repertoire from 4 to 2 changes the hash
set without a testable pass/fail). Also: W6-B cites the doc as `docs/23-EQUIV-METRICS.md`; the file is
`lean-kernel/docs/23-EQUIVALENCE-METRICS.md` (no such file as `23-EQUIV-METRICS.md`).

| rung | instrument | what it proves here | cost |
|---|---|---|---|
| **L1** | `bridge` oracle gates, `check_swa_diff.py`, arena compare, `xq compare` (`:87-95`) | required for (a)/(c)/(d): the changed kernels must be byte-identical on their own outputs to the unmodified ones in the `read == write` steady state. **Caveat that must be stated in the record: L1 cannot see the atomic-order defect** ("the L1 oracle passes because the Rocjitsu emulator executes the kernel in a fixed order", `:153`) — so for (c) the evidence is *by construction* (no atomic ⇒ no schedule dependence) plus a two-schedule emulator run, not an L1 pass alone. | seconds, no card |
| **L2** | capture-patched **sequence** package: `inkling:bin/kl-patch-seq.py`, two-arm build `.../scripts/kl_build.sh` (fails closed on instrument identity: identical hunk counts, byte-identical support files, `llm.loom` diff size equal to the source diff), scorer `inkling:tools/kl-stats.py`; corpus `loom-optimized:tools/c2/kl-capture-corpus/kl-entropy.txt` sha `030644e77e5e5a2d1358c72e05f019897b2ee0dc3856f565e4df174081cbc4c3` (verify the sha, stop on mismatch) | **the only instrument that measures at depth**: teacher-forced, so the corpus pins the positions and the fix's effect on the 33k state is scored as full-vocab KL instead of as a text hash. Reference scale: 0.00304 (fp8-vs-f16 KV), floor KL 0.0 for A-vs-A of the same arm (`:107-123`). A fix must keep `113c95b7`-with-fix vs `113c95b7` inside the accepted scale at 32k **and** report the tail (mean, p99, max, top-1, top-5, RMS Δp, non-finite). | ~10 card-min per arm pair |
| **fingerprint** | W6-B's variant-set fingerprint, now with the pinned corpus as the prompt set (this answers W6-B's gap #4 — his matrix names only a 4,096-token prompt): assert the *set* of session texts shrinks from 3-4 → 1 at 33,390 and from k → 1 at 15,990 / 8,183 | cheap secondary signal, must be labelled *not a gate* (see the UNINTERPRETABLE rule) | minutes |
| **scan** | FINDINGS' M1 scan, unchanged: 4,090 / 4,096 / **4,097** / 4,100, plus 8,183 and 15,990 from the 12-03 table | locates the defect by *where the repertoire first stops being a singleton*. 4,090 and 4,096 are one epoch; 4,097 forces a second one. The page table (M1) is exercised at all four depths, the multi-epoch handoff (H-A) only from 4,097 - so a non-singleton at 4,090 indicts the map, a singleton at 4,090/4,096 plus a non-singleton at 4,097 indicts the handoff | minutes |
| **record dump** | dump `records[0..4]` for the row before and after each of the 9 epochs of one 33k prefill (server-side print of the origins buffer it hands the command) | the direct test of the contract: is `start == fork` per step? does `read != write` ever occur mid-prefill? is `[2]` populated at all? | minutes, no card |

Sequencing I recommend: (1) record dump + scan (no card, decides between H-A and M1 with receipts);
(2) L1 on (a)+(b)+(c) against `113c95b7`; (3) L2 one arm pair at 32k with the identity-checked builder;
(4) the fingerprint on the deployed drop-in if L2 passes.

## 5. Not determinable from the program alone

Which values loom-serve writes into `records[0..4]` (and thus whether `read != write` ever occurs during a
multi-epoch prefill of a single row, and whether `fork` tracks `write`) — the program only reads them. That
is a 1-buffer readback (§4, "record dump") and it is the highest-information-per-minute experiment
available on this lane. Everything else in §1 is settled from source.

## Friction

1. **W6-B cites `docs/23-EQUIV-METRICS.md`; the file is `lean-kernel/docs/23-EQUIVALENCE-METRICS.md`.** The
   wrong path hides the single most relevant prior document on this exact defect (the 2026-12-03 measured
   floor table + mechanism + the 8,192 rule). Two lanes worked from the same task text and neither read it.
2. **The task's document list ("docs/50 rows 146-159, lean-kernel:docs/23-EQUIV-METRICS.md,
   attnvar-window-20261213, casper-prod-4stream-20261213") omitted
   `tools/c2/apu-determinism-defect-20261206/FINDINGS.md`** — the only document that *defines* M1/M2/M3.
   W6-B found it by digging; I found it and the 12-03 window the same way. The named-list-for-a-lane should
   be derived from `docs/50` + `gate/derive.py`, not hand-written.
3. **The 8,192 constant was never named by anyone** despite being on the critical path of three lanes'
   claims (12-03 asked "the kernel team should confirm the exact value"; W6-B's boundary was implicit).
   It is `index.assume %tokens_arg [range(%tokens_arg, 1, 8192)]` and it is in `evidence/sites.txt` now.
4. **A field of a shipped contract that nothing reads and nobody names** (`records[2]`) is a documentation
   bug: the record layout exists only as generated accessor offsets inside a 5.85 MB program. Nothing in
   `lean-kernel/docs` documents the 40-byte record; the loom skill and `09-LOOM-READER-SPEC.md` don't cover
   it either.
5. **No gate exists for invariants that are only assertable by test, not by oracle** — e.g. "a token's path
   depends only on its own run" (`:17867-17875`) and the injectivity of `map` (`:54`). Both are asserted in
   comments/`assume`s; L1 cannot see either. Worth a category in the gate vocabulary
   (`contract-invariant` vs `kernel-oracle`) rather than recurring as prose.
6. Not applicable: no gated document under `gate/` was touched (new files under
   `tools/c2/refbase-20261215/w7d-det-fix/`), so `gate/derive.py --check` is unaffected; and per task
   instruction nothing was committed.
