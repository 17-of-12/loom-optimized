# apu-swastage-20261211 — L1 lane: the C1 wedge (job 1) and the swa LDS staging (job 2)

Branch `bench5/apu-swastage-20261211`. Nothing was served from this lane; no card was touched.

## Job 1 — the C1 wedge: closed, hypothesis corrected

**Evidence set (the smallest one that decides it).** For each program: every allocation id it
declares (`buffer.alloca*`, `command.parameter`, the `@allocation` rows its paired
`storage.loom` writes) with byte sizes, every id it references, the `launch(...)` ABI of every
definition against the argument lists at every call site, the arena bytes the storage bills and
the maximum offset the program's own constants let it address (the `byte-accounting/bounds.py`
formula: `planes x pool x position_bytes`).

| program | sha256 (12) | result | detail |
|---|---|---|---|
| `c1-relbias-20261210/programs/base.loom` (production) | `c8ab834bde52` | **PASS**, 0 findings | 230 kernels, 6 commands, 326 allocas, 3,093 command params, 9,057 launch sites, 4,739 views |
| `programs/variant.loom` (arm B, the file that wedged) | `bbdd8e01a197` | **FAIL**, 200 findings | all 200 are `ABI_DRIFT` in `command @llm_advance` |
| `programs/variant-l1.loom` | `e47eac5e9a3c` | PASS | the ABI-corrected C1 file |
| `programs/variant_dbg.loom` | `1db994d994b4` | PASS | |
| `programs/variant_x.loom` | `2a175b7f4ccd` | PASS | |

**The defect.** `base.loom:42879` declares
`launch(..., %rel_bias, %arena, %pm, %pl, %po)` (13 params). `variant.loom:42879` declares
`launch(..., %rel_bias, %slab, %arena, %pm, %pl, %po)` (14) — the rel-bias slab was **inserted
into the ABI**, but every launch site of `@g_ink_attn_split_swa` under `@llm_advance` still
supplies the base order, so the bindings shift by one from index 9:

```
index 9:  %slab   <- %arena   (that argument is declared at index 13 of the ABI)
index 10: %arena  <- %pm      (declared at index 9)
index 11: %pm     <- %pl      (declared at index 10)
index 12: %pl     <- %po      (declared at index 11)
index 13: %po     <- %slab    (declared at index 12)
```

The kernel then treats `%pm` (a `view<[%tokens]x24x64xf32>` root) as the KV arena and `%po` as
the slab: out-of-bounds accesses on the first completion, which is the observed
`IREE HAL driver_failure DATA_LOSS(15) gpu.event_wait` → `amdgpu coredump` → `GPU reset(11)`.

**Verdict on the hypothesis.** Its *subject* is right, its *mechanism* is wrong. The new
`%slab` buffer is what broke the arm, but it is **not** an undeclared allocation: the reference
resolves (the command declares it — allocas go 326 → 328), so nothing about the billed arena is
involved. The failure mode is *binding*, not *billing*: the declaration and the call site
disagree on parameter order. `--compare base variant` reports this without a GPU.

**What a compliant variant needs.** (1) the `%slab` parameter **and** its argument in the same
position at all 80 sites (the invariant `allocation-check.py` now enforces); (2) the slab's size
declared wherever the command's roots are materialised — 98,304 B per block as the arm built it;
(3) the pool arithmetic untouched. The pool64 storage's own table sizes the roots it materialises
(`%feedback_bytes` 301,989,888; `%metadata_bytes` 28,816; `%token_bytes` 32,768;
`%span_floor` 3,200 — read back by the checker, `gates/allocation-check-base.json`), and the
program's own KV addressing reaches
`planes x pool x position_bytes`; a +98,304 B slab per block does not move the pool. The
corrected C1 file (`e47eac5e`) is proof the shape compiles. `variant-l1.loom` is that variant.

**The check the tree lacked.** `tools/c2/apu-swastage-20261211/allocation-check.py` — offline,
no GPU, no service. Checks A declarations, B reference resolution, C launch-site ABI
(`ARITY_MISMATCH` / `ABI_DRIFT` / `ROOT_TOO_SMALL`), D root coverage across scopes, E the paired
`storage.loom` (declarative `command.allocation [...]` **and** 0.3 builder/`@allocation`-table
styles) plus `--compare BASE VARIANT [--expect-rename OLD NEW]` and `--root-abi`.
11 built-in controls (`--selftest`): 5 program controls (clean → PASS; dropped alloca →
`UNDECLARED_BUFFER`; param inserted + arg appended → `ABI_DRIFT,ROOT_TOO_SMALL`; oversized view
→ `ROOT_TOO_SMALL`; one argument short → `ARITY_MISMATCH`), the declarative-storage control, and
3 builder-storage controls (row count, slot gap, arena span). Reports in `gates/*.json`.
It **should be wired into the L1/gate path** next to `byte-accounting/verify_program.py`; not
wired unilaterally — the gate owner decides.

## Job 2 — swa LDS staging: designed, not yet built (nothing served, so the card stayed gated)

Target `@g_ink_attn_split_swa` (80 launch sites), `base.loom:42873-42997`, 125 lines, **0
workgroup allocas**. Its three in-loop loads carry **no `%wave` term**:
`kv_ring[%rp, %kh, %lane, %c0]`, `vv_ring[%rp, %kh, %lane, %c0]` (view `1040x8x32x4xf16`) and
`rbv[%db, %c0]` (view `1024x16xf32`), while `%hd = kh*3 + wave` feeds only the q/r loads —
byte-for-byte the pathology `patch_spanl1_lds.py` fixed on the span kernel (S52: decode
189.294 → 143.398 ms/token, −24.2 %, 16/16 pairs, deployed). So the recipe ports exactly:
allocate a workgroup page, wave 0 fills it, `kernel.barrier<workgroup>`, all three waves read
from LDS, consumer math carried over verbatim so L1 stays byte-identical.
Budget: 256 B (K) + 256 B (V) + 64 B (rel-bias row) = **576 B per iteration**; a full 1,024-key
window is 512 KB and cannot be staged whole, so staging is per page exactly as the precedent did
(it used a 4,096 B page) — 8 pages deep inside the 36,864 B ceiling the gdn window set.
`sconv1_swa_kv_prep` is not a kernel in `c8ab834b` (the program has `g_ink_sconv_stat_c1024`,
`g_ink_sconv_add_stat_c1024`, `g_ink_sconv_commit_c1024`) — see Pre-existing findings.

Remaining, in order: build the staged program (patcher + `--expect-sha256`), compile both targets
and paste resources + occupancy, L1 byte-identity at short and long shapes, emulator
wave-instructions/mix before-after, then pre-register and run one 16-pair card window.
**Prediction stated before measuring:** −8 % to −18 % decode, not −24 % — the span kernel's win
came from deleting 2 of 3 identical fetches *and* removing 2 `vmcnt(0)` stalls per iteration on a
kernel that dominated decode; swa is the same mechanism on a kernel with 80 sites but a much
smaller share of the step, so the e2e effect scales with its share, not with the per-kernel one.

## Friction

- The `kernel.def ... launch(...)` form lets a program ship with the body parameters and the ABI
  list disagreeing (arm B compiled, served, and faulted). The error text a variant author gets
  from the compiler is nothing at all. `allocation-check.py` exists now; the gate still has to
  call it.
- `docs/WALL-TIME-MODEL-20261211.md` §5 names `sconv1_swa_kv_prep`, which is not a kernel name in
  the program it is targeting (investigation `db4ceae9`).
- `allocation-check.py`'s `program_arena_span` takes the **max over all definitions** of
  `pool_hi x planes x position_bytes`, so a program with several KV geometries reports the
  largest one (549,755,813,888 B for `c8ab834b`, from a 32-plane/4,096 B geometry, not the swa
  arena). It should become per-root once the gate calls it; today the number is correct as an
  upper bound and pessimistic as a per-kernel figure.

## Pre-existing findings

- `sconv1_swa_kv_prep` (named by the wall-time model as an un-staged sibling) does not exist in
  `c8ab834b`; the shipped swa conv family is `g_ink_sconv_{stat,add_stat,commit}_c1024`. Filed
  with pi-dispatch so the model text can be corrected or the mapping stated.
  **Erratum (2026-12-12, investigation db4ceae9-81c7-4482-b0e8-a79a5e0ac5f5): this finding is
  wrong.** The name is the `AT` §1 census abbreviation of a real, launched kernel:
  `g_ink_sconv1_swa_kv_prep_store` (`kernel.def` `base.loom:42116`, **80 launch sites** in
  `c8ab834b`), the exact sibling of `g_ink_attn_split_swa` (`base.loom:42873`, 80 sites). The
  family enumeration was a grep over the `g_ink_sconv_{stat,add_stat,commit}` names and missed the
  launched `g_ink_sconv1_*` family (`g_ink_sconv1_swa_kv_prep_store`, `g_ink_sconv1_stat_add_c2304`,
  `g_ink_sconv_kv_swa_tiled` — 80 sites each). `docs/WALL-TIME-MODEL-20261211.md` now names the
  full kernel and states the mapping.
- The **deployed** `storage.loom` for `Inkling-attnv2-pool64` (`5133094f…`, copied to
  `evidence/storage.loom.pool64-production`) declares its allocation table as `view<11x3xi64>`
  (11 rows, `index.assume %slot [range(%slot, 0, 10)]`) but contains **13** `@allocation` calls,
  and writes slot `%c5` **twice** — once unconditionally with `%span_floor` (3,200 B) and again
  inside `scf.if %logits_on { … }` with `%logit_total`. With logits on, one declared row is
  double-booked; the checker reports it (`STORAGE_ROW_COUNT`, `STORAGE_SLOT_GAP`). Needs the
  storage owner's adjudication (table arity vs. the conditional branch), so it is filed
  (investigation `1c382c17`) rather than patched from this lane.
- C1's `variant.loom` (`bbdd8e01`) — the file that was served and wedged the iGPU — is still the
  `programs/variant.loom` in the C1 worktree, with the corrected files alongside it
  (`variant-l1/_dbg/_x.loom`) and no note in `programs/` saying which one was deployed. The
  investigation `376de3c1` covers the wedge itself.

## Adjudication: the deployed storage.loom double write (2026-12-12)

Investigation `1c382c17` is closed: the conditional branch is the legal semantics, the
table arity is right, and the checker was modeling the table wrong.

**Runtime contract (verified against hrx-system, tree `54b42d1d` on casper).** The host
materializer for this ABI is `loom_serve_text_storage_initialize` in
`loom/src/loom/serve/service/text/storage.c`, reached from `loom_serve_text_prepare`
(`service/text/source.c`) with the five prepare-result buffers. It maps the
`N * 24`-byte allocations buffer **once** and reads record `i` at offset `i * 24`,
validating each of the 11 final records
(`LOOM_SERVE_TEXT_STORAGE_ALLOCATION_COUNT = 11`, `service/text/storage.h`) and
allocating/validating every region from the *final* records — recurrent slots and cache
regions are checked against `allocations[i].length` as it stands after the program ran.
There is no per-call / append-only path for this contract (the append-only `storage`
preparation export in `runtime/program/preparation.c` is a different ABI that this file
does not call). A conditional re-write of a slot is therefore a last-write-wins *size
override*, not a second row.

**Verdict on `5133094f`.** 13 `@allocation` call sites = 11 distinct slots = the declared
`view<11x3xi64>`. Slot 5 is written unconditionally with `%span_floor` and re-written
inside `scf.if %logits_on` with `%logit_total` — the idiom that lets the 8192-span token
region grow a full-vocab f32 row per slot when logits are exported. The deployed APU
`model.json` (`/home/austinsr/models/Inkling-attnv2-pool64/model.json`) sets
`llm.logits: false`, so the running `loom-serve-apu` executes the single-write path
only; even with logits on the host would materialize slot 5 at the final (larger) size.
The deployed file is correct and was not touched (service running — hands off).

**Fix (this commit).** `allocation-check.py` now models the table as final state:
rows are grouped by slot, wildcard slots (the zero-init `scf.for %i`) cover the table
for gap purposes, `STORAGE_ROW_COUNT` fires only when *distinct* slots exceed the
declared arity, `STORAGE_SLOT_GAP` reports out-of-range or never-written slots, and the
report gains `slot_final` / `overrides` fields so the override is auditable instead of
flagged. New positive control "builder storage, conditional override" locks the idiom
in; `--selftest` is green (12 controls, including the dropped-row negative).
`gates/storage-check-pool64-production.json` regenerated: **PASS, zero findings**.
