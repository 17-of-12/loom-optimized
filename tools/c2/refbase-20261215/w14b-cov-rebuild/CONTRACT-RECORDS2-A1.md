# CONTRACT-RECORDS2-A1.md — the `records[2]` coverage contract, as amended by W14-B

Lane W14-B, 2026-12-16. This is **amendment A1** to
[`../w11a-determinism-a/CONTRACT-RECORDS2.md`](../w11a-determinism-a/CONTRACT-RECORDS2.md)
(`50cbe221adb47d3a9286548dfffe29381462e45b76eb6af102dbcc827c2922c6`). It changes **§1 (provenance of
the field)** and **§2 (who writes it)**; §3 (the predicate), §4 (fail-safe), §5 (deployment) and the
`VERIFY-PLAN.md` obligations are carried forward unchanged except as noted. It applies to the
artifact

```
/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w14b-cov-rebuild/casper-deployed.w14b-cov.loom
sha256 aec0ddcdce860a51e45c1858f469408f8bc5885ad87487f51173aa57b33ccc4d   (84,809 lines)
built by   bin/mkw14b.py (fail-closed, re-run this session → byte-identical)
base       ../w11a-determinism-a/casper-deployed.w11a-det.loom  ff1433eae82e466405e04db4754087bdd841a72b1bc710b2b58052d7010d9a9b
patch      w14b-cov.patch (2985 B, 2 hunks) — applying it to the base reproduces the artifact byte-for-byte
           (checked by bin/compile-all.sh --verify)
```

and its C-side counterpart (authored, not applied, not built):
[`w14b-cov-host.patch`](w14b-cov-host.patch) (`3407496dc004c101…`, 30 lines, verified to apply
cleanly to `hrx-system@54b42d1d`; see [`REBUILD-FEASIBILITY.md`](REBUILD-FEASIBILITY.md) §1).

## 1. The field (amended)

| item | value | where the value comes from (A1) |
|---|---|---|
| location | `records[2]` of each row in the `origins` buffer | unchanged |
| row layout | `view<5xi64>`, 40-byte stride: `[0]` read-slot offset, `[1]` write-slot offset, **`[2]` cov (this contract)**, `[3]` fork name (start at fork), `[4]` paged-KV map origin | unchanged in the program; the host record is 4 words today — see below |
| row space | host row index, `0 .. 2^31-1` (`index.assume %row [range(%row, 0, 2147483646)]`) | unchanged |
| type | i64, same domain as `start` (`extui(start32)`) | unchanged |
| default | **0** (zero-init; host obligation H1) | unchanged |
| **provenance** | **W11-A: "the host writes it". W12-B: "the program writes it at fork". W14-B (A1): `cov := at_fork ? start : records[2]` — the program supplies `start` whenever it can prove the fork, and otherwise reads the host word.** | this line is the amendment |

Provenance of each word, from the source checkout
(`/home/user/projects/inkling/reference/hrx-system`, HEAD `54b42d1d14f23f84986e8f03f27d290c0046ab58`) —
the table W11-A's §1 asserted but never cited, now cited:

| program view | C expression | C declaration |
|---|---|---|
| `%recs[0]` (read slot) | `model.c:1151 iree_unaligned_store_le_u64(record + 8, read_origin);` | `state.h:66 uint32_t anchor;` "Owned reader until the cohort retires, or UINT32_MAX when in-place" |
| `%recs[1]` (write slot) | `model.c:1152 iree_unaligned_store_le_u64(record + 16, origin);` | `state.h:64 uint32_t slot;` "Owned slot, or UINT32_MAX while empty or suspended" |
| `%recs[2]` (**cov**) | *nothing today* → `w14b-cov-host.patch`: `iree_unaligned_store_le_u64(record + 32, row->source_position);` | `state.h:73 uint32_t source_position;` "Source-owned logical position at the consumed frontier." |
| `%recs[3]` (fork) | `model.c:1153 …(record + 24, row->position);` | `state.h:75 uint32_t position;` "Number of inputs actually consumed into KV/recurrent state" |
| row identity | `model.c:1150 …(record, i);` with `model.c:1135 for (i = 0; i < model->row_count; ++i)` | `state.h:57 iree_host_size_t index;` "Stable source-visible identity" |
| region size | `control.c:68 4ull * state->row_count * sizeof(int64_t)` (→ `5ull` with the patch); `model.c:1149 … + count++ * 32` (→ `* 40`) | — |

Reading the C is what answers W14-B's question 1: the record contains **no field that holds
`start`** for a step whose `start != row->position`. The only positional field is `position`, which
the program already reads as `fork`. Hence: `cov` is derivable from the host-written fields **only
for the fork case** — the amendment says so explicitly instead of leaving it implied.

## 2. Who writes it (amended)

W11-A §2 (verbatim, still the normative host contract):

> **Value encoded: `cov := S`, the start position of the first step whose write slot must be seeded
> from the parent (read slot).** …
> | **SWA ring rotation** for this row … | `cov := S` for the step starting at S |
> | **Row reassignment / invalidation** … | `cov := S` for the step starting at S |
> | a step with no rotation and no invalidation | leave `cov` unchanged … |
> | row creation / session reset | `cov := 0` (whole row zero-filled) |
> Ordering: the `cov` write must be visible to the GPU before the dispatch that consumes it — same
> phase as today's `records[0]/[1]/[3]` updates.

A1 adds the program-side rule that applies **until** the host honours that table (and is consistent
with it wherever the host does):

```
cov := at_fork ? start : records[2]
```

* `at_fork` (i.e. `start == records[3]`) is exactly the case the table's rows 1–2 produce: the row was
  just published for this `start`, so the value the host *would* have written is `start`. Writing it
  from the program in that ordering is not a guess — it is the same value, written earlier.
* For every other step the expression reads the host word, preserving W11-A's semantics bit-for-bit
  (`cov == 0` ⇒ `covers` false ⇒ legacy fork-name rule, the §4 fail-safe).
* The store in `@control_commit` is executed only under `%w14b_mark = nz_start & at_fork`, so the
  program never overwrites a host-written value for a step it cannot prove, and the zero-start case
  (excluded by §3's `start != 0`) is not written either.

W12-B's variant, for the record, was the narrower form

```
store records[2] := start   when   nz_start & at_fork & diff_slot & short_span
```

i.e. it additionally required `diff_slot` (read ≠ write) and `short_span` (length < 1024). A1 drops
both from the *write* gate: `diff_slot` and `short_span` describe the *transfer*, not the coverage
fact, and keeping them in the write gate is why W12-B covered only `at_fork` events (the task's own
summary of W12-B says exactly this).

| lane | what it defines | what it covers |
|---|---|---|
| W11-A | host contract only; program reads `records[2]` at 2 sites | nothing (the field is never written: 0 stores in the base and in W11-A's artifact) |
| W12-B (`casper-deployed.w12b-cov.loom`, `73551b49…`) | program writes `start` under `nz_start & at_fork & diff_slot & short_span` | the fork case, and only where the transfer would also have fired |
| **W14-B (A1)** (`casper-deployed.w14b-cov.loom`, `aec0ddcd…`) | `cov := at_fork ? start : records[2]`, plus the store under `nz_start & at_fork` | the fork case everywhere (superset of W12-B), and the host case wherever a host stamps the field (the 4-line C patch) |

## 3. The two read sites (unchanged; the exact lines)

Both quoted from `../w11a-determinism-a/casper-deployed.w11a-det.loom`; the same lines in the
W14-B artifact differ only where marked.

`@g_gdn_slots` (kernel `g_ink_swa_fork_copy_all`, `:18075`; W11-A's lines `:18094-18106`):

```
  %at_fork = scalar.cmpi eq, %start64, %fork64 : i64
  %cw11a_zero32 = scalar.constant 0 : i32
  %cw11a_nz32 = scalar.cmpi ne, %start32, %cw11a_zero32 : i32
+ %w14b_cov64 = scf.select %at_fork, %start64, %cov64 : i64          ; A1
  %cw11a_cov_eq = scalar.cmpi eq, %start64, %w14b_cov64 : i64        ; A1 (was %cov64)
  %covers = scalar.andi %cw11a_cov_eq, %cw11a_nz32 : i1
  %cw11a_diff = scalar.cmpi ne, %read64, %write64 : i64
  %cw11a_parent_or_fork = scalar.ori %at_fork, %covers : i1
  %cw11a_use_writer = scalar.xori %at_fork, %cw11a_parent_or_fork : i1
  %cw11a_use_parent = scalar.xori %cw11a_use_writer, %at_fork : i1
  %cw11a_use_parent_idx = index.cast_slt %cw11a_use_parent : i1 -> index
  %cw11a_reader = index.select %cw11a_use_parent_idx, %read64, %write64 : index
```

and §3's predicate (`covers = (cov == start) & (start != 0)`,
`use_parent = (read != write) & (at_fork | covers)`) is exactly what those lines compute.
`@g_gdn_slots` is an inline `func.def` with 34 call sites, so the change reaches every
attention/GDN kernel including the drafter's fallback path; the `func.def`/`func.specialize` lines
are byte-identical between base and artifact (verified by `bin/mkw14b.py`, which refuses to write
otherwise).

`@control_commit` (kernel `g_ink_swa_commit`, `:21792`) — A1's second hunk adds the store:

```
+    %w14b_mark = scalar.andi %nz_start, %at_fork : i1
+    scf.if %w14b_mark {
+      view.store %w14b_cov64, %recs[2] : i64, view<5xi64>
+    }
```

## 4. Mismatch semantics (unchanged, carried forward)

W11-A §4: the program cannot detect a host violation ("garbage in `records[2]` is indistinguishable
from a genuine marker"), the burden sits on the host, and with an unmaintained buffer (`cov = 0`
forever) the program runs the legacy fork-name rule bit-for-bit — "the fix is a **no-op, never a
regression**". A1 preserves this: the `scf.select` only substitutes `start` in the ordering where
`start == records[3]` proves the value, so `covers` never fires on a step the contract does not
licence, and `g_ink_swa_commit`'s store never clobbers a host-written word.

## 5. Deployment and verification (summary; full protocol in [`VERIFY-PLAN.md`](VERIFY-PLAN.md))

Two-pass protocol, as the campaign runs it:

1. **Executor (this session, done):** artifact + patch + parity artifacts exist and are
   byte-reproducible (`bin/mkw14b.py` re-run → identical hash). **Not** deployed; no service restart.
2. **Executor (card window):** stop the W11-A service instance, install
   `casper-deployed.w14b-cov.loom` (its sha256 in the unit's pin file), start, run gates G-A1.1…G-A1.8
   of `VERIFY-PLAN.md`, then restore the base artifact (`../w8a-combined/build/…`, `534f6e73…`) and
   re-check the pin.
3. **Verification agent:** writes `## Result` into this file and into
   `../w14b-cov-rebuild/REPORT.md`; a pass requires all of G-A1.1…G-A1.8, and a single failed gate
   leaves the lane open (no partial pass). The executor writes nothing into `## Result`.

## Friction

1. **The contract never said what the host fields *are*.** W11-A §1 asserted a 5-word layout; the
   source has a 4-word record (`control.c:68`, `model.c:1150-1153`) and `cov` has no host word at all
   until this amendment's C patch. An amendment (A1) is cheaper than a rewrite, so W11-A's document is
   left in place and this file amends it.
2. **Three lanes now define "cov" three ways** (W11-A host-only, W12-B narrow program write, W14-B
   `scf.select`). The campaign needs one document per field, versioned — not one per lane.
3. **`w12b-cov-programside` has no CONTRACT file** (only `artifacts.sha256`, `mkw12b.py`,
   `w12b-cov.patch`, `casper-deployed.w12b-cov.loom`), so the amendment chain
   W11-A → W12-B → W14-B has a missing link; W12-B's semantics were reconstructed here from its
   patch and artifact.
