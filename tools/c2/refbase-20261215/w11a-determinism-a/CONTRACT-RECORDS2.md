# CONTRACT-RECORDS2.md — the `records[2]` coverage contract (W11-A fix (a))

Lane W11-A, 2026-12-15. Program-side artifact: `casper-deployed.w11a-det.loom`, sha256
`ff1433eae82e466405e04db4754087bdd841a72b1bc710b2b58052d7010d9a9b` (84,788 lines), built by
`mkw11a.py` on the DEPLOYED base `534f6e73…` (w8a combined). This document is the interface
specification; `VERIFY-PLAN.md` pre-registers how it gets tested on a card window.

## 0. The defect the contract closes

Root cause H-A (w7d-determinism-rc, confirmed by w8b): the program selects the GDN reader slot by

```
reader = (start == records[3]) ? records[0] : records[1]      // fork-name rule
```

and the SWA ring transfer (`g_ink_swa_fork_copy_all`) fires only on
`nz_start & (start == fork) & (read != write) & (length < 1024)`.

`records[2]` — the third field of the 40-byte per-row record — is **read by nothing and written by
nothing** in the whole program (census on the base: 0 stores, 0 loads; re-asserted on the patched
file: still 0 stores — the patch adds the two readers below). There is no witness anywhere that
says *which slot holds valid state covering `[0, start)` at this step*. When the host rotates a
row's write slot (1024-position ring wrap) or invalidates it, a step with `start != fork` reads a
slot nobody filled — a stale slot — and the session lands in one of a fixed repertoire of 3–4
texts (measured: ~95% of sessions disagree across fresh restarts at 33k, w7d/w6b).

The program cannot know the host's slot bookkeeping on its own. The contract gives it a
**verifiable witness** in the field that was dead.

## 1. The field

| item | value |
|---|---|
| location | `records[2]` of each row in the `origins` buffer |
| row layout | `view<5xi64>`, 40-byte stride: `[0]` read-slot offset, `[1]` write-slot offset, **`[2]` cov (this contract)**, `[3]` fork name (start at fork), `[4]` paged-KV map origin (unchanged) |
| row space | host row index, `0 .. 2^31-1` (`index.assume %row [range(%row, 0, 2147483646)]`) |
| type | i64, same domain as `start` (`extui(start32)`) |
| default | **0** (zero-init; the host MUST guarantee this — obligation H1) |

## 2. Who writes it — the host (loom-serve row bookkeeping), and when

**Value encoded: `cov := S`, the start position of the first step whose write slot must be seeded
from the parent (read slot).** Positions are far below 2^31 (deck cap 192k; in-program assumes cap
at 2^31), i64.

The host writes `records[2]` at exactly these moments, in the same row-bookkeeping phase that
already maintains `records[0]/[1]/[3]` today (CPU-side, before the step's dispatches):

| host event | host action |
|---|---|
| **SWA ring rotation** for this row (the 1024-position ring wraps; the old writer becomes history, a new buffer becomes the writer) | `cov := S` for the step starting at S |
| **Row reassignment / invalidation** (row reused, state discarded, the read slot becomes authoritative again) | `cov := S` for the step starting at S |
| a step with no rotation and no invalidation | leave `cov` unchanged (the previous marker value can never equal a later `start`: starts increase strictly within a session, and H1 resets the row at session start) |
| row creation / session reset | `cov := 0` (whole row zero-filled) |

Ordering: the `cov` write must be visible to the GPU before the dispatch that consumes it — same
phase as today's `records[0]/[1]/[3]` updates.

**Re-execution note:** if a step is re-run from the same start S after a rotation, `cov` still
equals S and the program fires again — reading the parent. That is correct: a re-run step must not
trust the writer slot's partial contents from the failed attempt.

## 3. Who reads it — the program, two sites, one predicate

Both sites implement the same predicate (the two copies of the rule agree — w7d §1.2):

```
covers     = (cov == start) & (start != 0)
use_parent = (read != write) & (at_fork | covers)
```

1. **`@g_gdn_slots`** (inline; 34 call sites — every attention/GDN kernel including the drafter's
   fallback path): `reader = use_parent ? read : write`. The reader slot feeds history reads; the
   writer slot feeds the current step's ring write. On a marker step the reader is the parent —
   the only state guaranteed to cover `[0, start)` — and the stale writer slot is never read.
2. **`g_ink_swa_fork_copy_all`**: the transfer gate fires on `(at_fork | covers)` (still
   `& nz_start & diff_slot & short_span`), so the parent's ring is copied into the (now fresh)
   writer slot exactly once per rotation, before the step's own ring writes land. This is fix
   **(b')**: a monotone superset of the shipped gate — every span the old gate seeded still
   seeds; the marker steps are the additions. (W8-B's un-gated (b) was rejected: W8-B's own
   SOUNDNESS §3 showed an ungated transfer re-copies the parent ring over the writer's
   accumulated positions on every step whose slots differ — a regression under any host model
   where `diff_slot` stays true while the writer accumulates.)

`start == 0` (first step of a session) is excluded from marker semantics by `start != 0`; the
existing `%fresh` flag handles it, unchanged.

## 4. What happens on mismatch — fail-safe, and why there is no in-program mismatch branch

The program **cannot detect** a host violation: garbage in `records[2]` is indistinguishable from
a genuine marker. The contract therefore places the whole burden on the host, and the program's
fail-safe is structural:

- **Unmaintained buffer (the deployed host today):** `cov = 0` forever ⇒ `covers` never fires ⇒
  the program runs the **legacy fork-name rule bit-for-bit**. Fail-closed toward the shipped
  behavior: the defect persists, but the fix is a **no-op, never a regression**. This is why the
  patched program is safe to stage before the host change.
- **Contract-maintaining host:** the marker fires exactly at rotations ⇒ reader selection at
  marker steps is the parent ⇒ the stale-slot read class (H-A) is eliminated **by construction**.
  No recompute and no fallback path exists or is needed: the marker redirects to the one state
  that is guaranteed valid. (A recompute fallback would mean re-running prefill — out of scope
  and unnecessary once the witness exists.)
- **Host obligations** (violations are receipts, not program branches):
  - **H1** zero-fill `records[2]` at row creation/reset (receipt R1);
  - **H2** write `cov := S` at every rotation/invalidation step, never skip (receipt R2);
  - **H3** never write `cov` for a step that does not rotate — a spurious marker on a *forked*
    row redirects its read to the parent and loses the row's own history (receipt R2 checks the
    one-to-one correspondence cov-writes ↔ rotations);
  - **H4** `cov` values are positions in `[1, 2^31)`; never negative, never uninitialized.
- **Residual, stated plainly:** a host that violates H3 can degrade a forked row. The contract
  cannot defend against it in-program; R2 (log correspondence) is the detector, and the
  fingerprint gate (VERIFY-PLAN) is the outcome-level check.

## 5. What the contract does NOT cover

- `records[4]` (paged-KV map origin): unchanged. The paged path's witness is W7-D diagnostic (d),
  a separate build — `records[2]` does not govern the paged-KV path (w7d §1.3: there the map IS
  the state).
- The two workgroup-local relaxed atomics (moe scatter, base :43462/:43525): out of scope,
  untouched (value-neutral per W6-B C2; noted, not analyzed).
- The host-side implementation itself: a loom-serve change, **not** in this lane. This artifact
  is the program side; it becomes effective only when the host maintains H1–H4.

## 6. Exact program-side edit sites (mkw11a.py, fail-closed anchors)

| site | base line (534f6e73) | patched line | change |
|---|---|---|---|
| `@g_gdn_slots` reader block | def :18016; block :18021–18026 | def :18066; block :18071–18090 | +`%cov64` load (:18079), `covers` predicate (:18086), `use_parent` select (:18090; replaces `scf.select %at_fork, %read64, %write64` @ :18026) |
| `g_ink_swa_fork_copy_all` gate | def :21688; gate block :21714–21724 | def :21752; gate block :21779–21800 | +`%cov64` load (:21790), `%cw11a_fork_or_cov = scalar.ori %at_fork, %cw11a_cov_eq` (:21798), gate `a0` now `nz_start & (at_fork | covers)` (:21799) |

Census after patch (asserted by the generator): `view.load %records[2]` ×1, `view.load %recs[2]` ×1,
`scalar.ori %at_fork, %covers` ×1, `scalar.ori %at_fork, %cw11a_cov_eq` ×1, legacy selects gone,
stores to `records[2]` still 0 (the host writes it from the CPU side).