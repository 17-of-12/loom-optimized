# W8-B soundness note — is (b)+(c) alone sufficient to remove the H-A variability?

Lane W8-B, 2026-12-15. Input pin: `tmp/from-tmp-20261210/feat/casper-deployed.loom`
sha256 `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` (pristine line numbers below).

**Short answer: (c) removes H-B unconditionally (IR-provable, done). (b) removes the gate-skip
mechanism of H-A, but its sufficiency for stale-read elimination is conditional on a host-side
slot-rotation invariant that is not observable in this tree; making it provable requires (a), the
records[2] contract field. (b)+(c) alone cannot be certified sufficient for H-A from kernel source
alone — and under one admissible host model (b) is a correctness regression. Details and citations
below.**

## 1. The mechanism, verified in source (not taken from W7-D on trust)

Slot selection — `@g_gdn_slots` :18016-18035:

- records[0] = read slot, records[1] = write slot, records[3] = fork position (:18021-18023).
  **records[2] is read by no kernel in the file** (the only other record loads are records[4], the
  paged-KV map origin, at :18 and :45). W7-D's "records[2] unused" confirmed by census.
- `at_fork = (start == fork)` (:18025); `reader = at_fork ? read : write` (:18026).
- `fresh = (start == 0)` (:18033).

Fork transfer gate — `@g_ink_swa_fork_copy_all` :21106-21112:

```
need = nz_start(start != 0)  &  at_fork(start == fork)  &  diff_slot(read != write)  &  short_span(length < 1024)
```

and when `need`, the kernel copies the ring read->write, 1040 positions x 8 kh x 32 lanes x 4 f16,
K and V planes (:21113-21138; %layer_sz = 4259840 = 4.26 MB per span).

Row's own ring writes: `@g_ink_kv_prep_store_swa_ring` (:21142 ff., "K clip + V norm -> directly
into writer_ring[pos & 1023]") writes the row's K/V into the **write** slot as the row advances.

Launch order in `@llm_advance`: fork_copy (:51048) runs **before** the fallback-list builder
(:51050) and before every layer attention; the ring writers run later in the command (:66983 ff.
in the verify band). So within a step, the transfer precedes the row's own ring writes.

Record maintenance: **no kernel in the file stores into the origins records** (all five
`buffer.view %origins` sites are loads: :18, :25, :45, :52, :18020, :21101). `@g_gdn_publish`
(:18039) — the only in-program "publish" predicate — has **zero callers**. The hrx_loom 0.3.0
Python tree contains no record writer (searched `origins`, `record_stride`, `records[2]`); the
runtime that sets/rotates read/write/fork is compiled and not in this tree. **The record protocol
is host-side and unobservable here.**

## 2. What (b) changes, precisely

`need = nz_start & diff_slot` (patched; at_fork/short_span/a0/a1 dropped). The transfer now fires
on every active span whose row did not start at zero and whose read/write slots differ — which is a
strict superset of the old gate's firings (monotone relaxation: `old_need => new_need`).

## 3. Sufficiency analysis — two admissible host models, opposite verdicts

The correctness of the seeded writer slot reduces to one host-side predicate, P: *at transfer
time, the read slot holds the row's authoritative state* (state of the row's ring as of the step
before the current one).

**Model R (rotating).** The host rotates slots at epoch boundaries (read := old write, write :=
fresh slot). Then read always tracks the row, P holds at every rotation step, and the old gate
failed only because it demanded `at_fork` (false mid-row): the writer slot was left unseeded and
the reader (start != fork => writer slot) resolved to an unseeded/stale slot — exactly H-A's
"every 4096-token epoch skips the transfer; a step with read != write & start != fork reads a
stale slot". Under Model R, (b) re-seeds at every rotation and **(b)+(c) is sufficient**; (a) then
only makes P explicit and checkable. H-A's own observation (stale reads exist) is consistent only
with Model R — under Model F below there are no stale reads.

**Model F (fixed).** read/write are fixed at fork (read = parent slot, write = the row's slot for
the row's lifetime). Then the old gate is *correct* as shipped: transfer once at the fork step
(seeding write with the parent ring), afterwards reader = writer slot = the row's own accumulating
ring. Under Model F, (b) fires the transfer on **every** subsequent step (diff_slot stays true),
and because fork_copy runs before the row's ring writes within the step, each step re-copies the
parent's fork-time ring over the writer slot, destroying the row's intermediate positions: at step
k the reader sees parent-at-fork + current position only, losing positions fork+1 .. k-1 (up to
1023 positions of window context). **(b) would be a correctness regression under Model F.**

## 4. Verdict

- **(c) — IR-provable, shipped.** Both relaxed atomics gone (builder census 2 -> 0; the two file-wide
  atomics that remain, pristine :42849/:42912, are a workgroup-local scatter kernel outside this
  lane). The fallback list is a pure function of the info packet (dense, every position written
  once by its owner lane, partial list in token order by the same prefix-sum machinery the tile
  list already uses); the launch dimension is the index expression `%t` instead of a buffer read.
  H-B's mechanism cannot recur. Whole patched file compiles for gfx1201 (BUILD.md).
- **(b) — mechanism removed, sufficiency conditional.** The gate-skip (the "transfer never runs at
  non-fork steps" half of H-A) is gone. Whether the *result* is now always correct is the predicate
  P above. P is a host-side invariant; records[2] is its natural carrier and is read by nobody;
  the runtime writer is not in this tree. **Therefore (b)+(c) alone cannot be certified sufficient
  for H-A from kernel source. (a) — defining the records[2] contract (which slot is authoritative
  when) — is required to close the proof.**
- **Recommendation.** Treat `casper-deployed.w8b-det.loom` (sha `dd99b0b5...`) as a determinism
  candidate gated on: (1) defining (a); (2) a >1-epoch deep-context A/B (pristine vs patched,
  bit-comparison of outputs + w6b determinism harness) on a card window. Note the one case where
  (b) changes behaviour even within <= 1 epoch: a span with start != 0, read != write and
  length >= 1024 (mid-sequence long fork, e.g. a chunked-prefill continuation) — the old gate
  skipped it via short_span, the new gate transfers. Whether that is a fix or a clobber is again
  predicate P. See EQUIV.md for the full equivalence statement.