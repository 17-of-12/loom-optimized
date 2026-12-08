# KV address-path gates — the minimal construct set, and what each construct costs

Lane: analysis (2026-12-07). Program: `/home/user/projects/inkling/tmp/reproduce/apu/llm.loom`,
sha256 `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` (verified before and
after; 248 `kernel.def`, 9,093 launch sites). Verifier: `/home/user/projects/lean-kernel/tmp/lark`
(our 45 commits on base `0911ad6`). Nothing in this lane lands a reader acceptance; the census
gained exactly one mode (`--all-constructs`, `scripts/refusal-census.py`, selftest 28/28) and the
rest is measurement and plan.

## 0. TL;DR

1. **The union is 13 kernels / 168 launch sites.** The 9 `@g_kv_offset8` callers (88 sites) are a
   strict subset of the 13 fp8-KV-surface kernels (`apu-kv-fp4-20261207/NOTES.md` §7); the extra 4
   (`attn_split_span_q1/q2/q4`, `flash2_far`) carry the stride inline. Recomputed from the program,
   fail-closed (`work/union_analysis.py`).
2. **No construct in the programme unblocks any union kernel alone** (62 distinct refused
   constructs, 0 single-construct kernels), and **no set of accepted constructs binds any of the 13
   kernels at all**: every one of the 13 refuses at least one construct that needs an extension the
   bounded machine does not have — cross-lane ops (`kernel.subgroup.*`, `vector.mma/fragment`) in
   all 13, a loaded-value grid in `g16_ink_attn_split_listed`, the i64 record sidecar in 4. The
   first-gate census hid this: per-kernel refusal stacks are 14–46 constructs deep.
3. **The KV address path itself (`@g_kv_offset8`, llm.loom:37-62): the existing reader cannot
   accept its body inlined** — not because of the plane/slot arithmetic (all of it is existing
   `Index` algebra; peel P6 is ACCEPTED with the two loaded values replaced by constants) but
   because the body is an *addresser*: it loads a pointer and a page-table entry and uses them as
   addresses. The model's `Index` has no load constructor (Model.lean:57-68), and the reader
   refuses data-dependent indices by name (`loom-symbolic`). **The programme's own answer already
   exists and does not need reader acceptance: `Lark.Indirect`** — the page table as a parameter of
   the statement, addressing facts proved at the `Nat` level; builds clean, consumed by
   `certificate.py` when the task declares `indirect_addresses`.
4. Therefore the plan (§6) is: (a) wire the store-side addressing obligation through
   `Lark.Indirect` (proof work, no reader change); (b) do **not** chase union acceptance through
   reader landings — the cross-lane gap binds every kernel first; (c) the reader-only-pending
   landings that are cheap and real are listed, with the explicit note that they unlock 0 of 13.

## 1. The union, recomputed (fail-closed)

`work/union_analysis.py` re-derives both halves from the program and asserts against the recorded
sets: every `func.call @g_kv_offset8` line (15 sites) mapped to its enclosing `kernel.def` by the
census's own block matcher → exactly 9 kernels; every `kernel.def` body carrying a
`view<…xf8E4M3…>` → exactly the 13 of `apu-kv-fp4-20261207` §7. Union = 13 kernels, 168 sites.

| kernel | def@ | sites | first gate (census) | \|R\| |
|---|---:|---:|---|---:|
| `g_ink_attn_split_span_q1` | 45273 | 32 | loom-yz/kernel.workgroup.id\<z\> † | 25 |
| `g_ink_attention_flash2_ts2` | 1622 | 16 | loom-op/kernel.subgroup.broadcast | 46 |
| `g_ink_attention_flash2_partial` | 52785 | 16 | loom-op/kernel.subgroup.broadcast | 43 |
| `g_ink_attention_flash2_far` | 1031 | 16 | loom-op/kernel.subgroup.broadcast | 38 |
| `g16_ink_attn_split_listed` | 55115 | 16 | loom-field/buffer.view (def body) | 24 |
| `g_ink_attn_split_span_q2` | 45937 | 16 | loom-yz/kernel.workgroup.id\<z\> † | 25 |
| `g_ink_attn_split_span_q4` | 47016 | 16 | loom-yz/kernel.workgroup.id\<z\> † | 25 |
| `g_ink_attn_direct` | 44703 | 0 | loom-op/vector.splat | 21 |
| `g_ink_kv_prep_store` | 44294 | 16 | loom-op/scalar.cmpi | 14 |
| `g_ink_kv_prep_store_lv` | 107136 | 8 | loom-op/scalar.cmpi | 14 |
| `g_ink_sconv1_dyn_kv_prep_store` | 42289 | 16 | loom-op/scalar.cmpi | 20 |
| `g_ink_attn_split` | 44365 | 0 | loom-yz/kernel.workgroup.id\<z\> † | 20 |
| `g_ink_attn_split_span` | 44819 | 0 | loom-yz/kernel.workgroup.id\<z\> † | 19 |

† **Census artefact, not a reader refusal.** Reader commit `25061c0` landed the z workgroup axis
(`workgroup_axis`; `kernel_id` accepts x/y/z — loom.py), but the census's hardcoded axis check
still gates `kernel.workgroup.id<z>` as `loom-yz`. Reported, not fixed here (lane boundary). The
frontier is computed both ways (§5). `kernel.workitem.id<y|z>` gates are NOT stale — the reader
refuses workitem y/z (`loom-yz`, kernel_id); no union kernel carries that gate.

The 9 callers' 88 sites: ts2 16 + sconv1 16 + kv_prep_store 16 + partial 16 + g16_listed 16 +
kv_prep_store_lv 8 + attn_split/attn_direct/attn_split_span 0 (defined, never launched in this
program text — docs/51's `launches` column).

Full per-kernel construct lists: `work/union-analysis.txt` §1 (every construct, source order,
first gate marked) and `work/compact-table.txt` (one line per kernel, refused constructs carrying
`[MM]`/`[RO]`/`[UN]` = machine-model / reader-only / unclassified per the census's sets, `*` =
first gate; `×n` counts all occurrences — an op refused at ANY position is marked refused, which
matters for `scf.if`, whose statement form is accepted and assignment/value form is not).

## 2. Inverted: construct → union kernels, and the alone-question

62 distinct refused constructs across the union. Full table: `work/union-analysis.txt` §2. The
answer to "how many union kernels become bindable if this construct alone were accepted" is
**0 for all 62** — computed per kernel (a kernel binds iff its ENTIRE refused set is that one
construct), not by summing. The leaders by carrier count:

| construct | union kernels blocked (any position) | class |
|---|---:|---|
| `scalar.assume` | 13 | machine-model (census) |
| `vector.splat` | 13 | reader-only |
| `vector.mulf` / `scalar.addf` / `scalar.mulf` / `func.call` | 13 | reader-only |
| `scf.if` (assignment form) | 11 | unknown — neither table |
| `scf.yield` | 11 | unknown — neither table |
| `scf.if-else` | 11 | reader-only |
| `scf.for` | 10 | reader-only |
| `vector.extf` / `vector.dotf` | 10 | machine-model (neither table / census MM) |
| `scalar.maxnumf` / `scalar.subf` | 10 | reader-only |
| `scf.select` | 9 | unknown — census says reader-only, no model site (divergence) |
| `scalar.cmpi` | 8 | machine-model |
| `kernel.subgroup.reduce` | 7 | **impossible (cross-lane)** |
| `kernel.workgroup.id<z>` | 6 | census artefact (reader accepts) |
| `kernel.subgroup.shuffle` | 6 | **impossible (cross-lane)** |
| `view-dtype:i64` | 4 | **impossible (loaded-address family)** |
| `kernel.subgroup.vote.any` | 4 | **impossible (cross-lane)**; census: neither table |
| `vector.mma` / `vector.fragment` (+load/store) | 3 | **impossible (cross-lane)** |
| `buffer.view` / `view.load` / `index.cast` (def-body gates) | 1 | **impossible** (loaded-value grid, g16_listed) |

## 3. Classification — honest, with the model facts it rests on

Model facts read off the verifier tree, not guessed: `Index` = const/tid/bid/bdim/ivar/add/sub/
mul/div/mod/min/max, **no load constructor** (Model.lean:57-68); `Binary` = add/sub/mul/max
(Model.lean:77-81, `applyBinary` :209) — no div, no min, no bitwise, no transcendental;
`DTYPES` = f32/f16/i32/f8E4M3 (loom.py:66); `buffer.view` offset "must be the pinned constant 0
in v0" (loom.py `buffer_view`); `index.cast` refuses data-dependent sources with `loom-symbolic`
(loom.py:1004-1048); the machine is per-thread, straight-line, no lane communication and no
branch-value construct (machine.py, Model.lean `Instr`). Full per-construct table with these
citations: `work/union-analysis.txt` §4 (62 constructs, fail-closed — the script exits on any
construct it has not classified).

**Cost model.** The only measured machine-model precedent in this lane's brief is the
`index.min`/`index.max` landing (`2cef4ec`): new `Index` constructors moved the elaboration
heartbeat budget 610000 → 612000, **+0.3 %**. Reader-only desugars measured **zero** twice (z
axis `25061c0`, `lane.id` `2867838`; also `scale`/`madd` `b07577b`, splat/defarg
`3ef1727`/`c72c960`). Everything else is **not measured**, and the classes differ in kind:
Value-level ops need every `Ops` instance to grow a method; dtypes need the value semantics;
cross-lane needs execution semantics the bounded machine does not have.

| class | constructs (union) | cost |
|---|---|---|
| reader-only (expressible in the existing algebra) | `func.call`, `scalar.addf/mulf/subf/maxnumf/addi/subi`, `vector.mulf/addf/subf/fmaf/splat/extract/from_elements/reduce`, `scf.for`, `scf.if-else`, `buffer.alloca`, `kernel.barrier`, `kernel.workgroup.id<z>` (artefact) | ~0 model cost; reader table + emitter each. Precedent: the six landings above |
| machine-model (new constructor/type/semantics) | `scalar.cmpi/cmpf`, `scalar.andi/xori/ori`, `scalar.divf/minnumf` (**census divergence**: READER_ONLY_OPS lists divf/minnumf but `Binary` has neither), `scalar.expf/exp2f/rsqrtf/sqrtf/logisticf`, `vector.fptrunc/extf` (neither table in census), `vector.bitcast`, `scalar.assume`, `vector.dotf`, `vector.addi/cmpi/andi/ori` (neither table), `vector.iota/interleave/logisticf/expf/exp2f` | not measured; ≥ the min/max class (Value-level, not Index-level) |
| unknown (named, not guessed) | `scf.if` assignment form, `scf.yield`, `scf.select`/`vector.select` (census says reader-only; no select site in machine.py/ir.py/Model.lean — sites exist only in the other verifier developments), `encoding.layout.strided`, `vector.addi/cmpi/andi/ori` | would need a reader probe to classify; excluded from the plan |
| **impossible without an extension we do not have** | **cross-lane**: `kernel.subgroup.reduce/shuffle/broadcast/vote.any`, `vector.mma/fragment/fragment.load/fragment.store`. **loaded addresses as indices**: `view-dtype:i64`, the loaded-source `index.cast`, non-zero/loaded `buffer.view` bases, `scalar.assume` on loaded values (inert without the former). **loaded-value grid**: `buffer.view`/`view.load`/`index.cast` as g16_listed's def-body gates | excluded from the plan (§6), named per kernel in §5 |

Divergences from the census's own tables found while classifying (reported, not fixed):
`scalar.divf`/`scalar.minnumf` are READER_ONLY_OPS but `Binary` has no div/min; `scf.select`/
`vector.select` likewise; `kernel.workgroup.id<z>` is a stale census gate (§1 †); the census's
tie-ordering in `print_first_gate_table` is nondeterministic across `PYTHONHASHSEED` (set
iteration) — verified by running the pre-change script under two seeds.

## 4. The theorem's question: can the reader accept `@g_kv_offset8`'s body inlined?

**No — and the programme already has the answer that does not require it.**

The body (llm.loom:37-62) is plane/slot arithmetic plus two memory loads. Construct list, in
source order, with the reader's verdict at each step (peel: each variant answers the previous
variant's first refusal; scaffold edits marked; `work/probes/peel_probe.py`, results
`work/probes/peel-results.txt`, run against the real Reader):

| # | line | construct | verdict |
|---:|---:|---|---|
| 1 | 38-41 | `index.constant` ×4 (c1, c16; record_stride 40, position_bytes 1024 `: offset`) | accepted |
| 2 | 42 | `index.assume %row [range(0, 2147483646)]` | accepted (launch arg; task pin or degenerate range required) |
| 3 | 43 | `index.assume %position [range(0, 1048575)]` | accepted |
| 4 | 44 | `index.scale %bounded_row, 40` | accepted (`b07577b` desugar) |
| 5 | 45 | `buffer.view %origins[%record_offset] : view<5xi64>` | **P0 `loom-symbolic-launch`: "the view offset must be the pinned constant 0 in v0"**; with offset 0: **P1 `loom-dtype`: "view dtype 'i64' is outside the task-declared dtypes"** |
| 6 | 46 | `view.load %records[4] : … -> i64` | **P1 `loom-dtype`** (i64; with i32 the load itself is accepted as an abstract value) |
| 7 | 47 | `scalar.assume %map64 [range]` | **P2 `loom-op`: unknown operation** |
| 8 | 48 | `index.cast %map_bound : i64 to offset` | **P3 `loom-dtype`: "only i32 -> index and index -> offset are modeled"** |
| 9 | 49 | `index.div %bounded_position, 16` | accepted |
| 10 | 50 | `index.sub %blocks, 1` | accepted given `%blocks` specialised (a bare task pin does NOT bind — only `index.assume` does; the caller's assume carries over) |
| 11 | 51 | `index.assume %page_value [range(…, %last), lt(…, %blocks)]` | accepted given 10 (coverage check on the computed interval) |
| 12 | 52 | `buffer.view %origins[%map_origin] : view<[%blocks]xi32>` | **P0-class**: offset not 0 — and `%map_origin` is a LOADED value; symbolic dim `%blocks` needs specialisation |
| 13 | 53 | `view.load %map[%page] : … -> i32` | accepted given 12 (`%page` is structural) |
| 14 | 54 | `scalar.assume %physical32 [range]` | **P4 `loom-op`: unknown operation** |
| 15 | 55 | `index.cast %bounded_physical : i32 to index` | **P5 `loom-symbolic`: "source … is a data-dependent i32 value; v0 indices are structural (constants, geometry, pinned launch arguments) and cannot carry a loaded or launched value"** ← the wall |
| 16-20 | 56-60 | `index.mul/rem/add/madd/scale` (the plane/slot arithmetic) | accepted (given 15) |
| 21 | 61 | `func.return` | inlining artefact — the launch body has no `func.return`; a real inliner drops it |

**P6** replaces the loaded physical page with a pinned constant (scaffold) and is **ACCEPTED** by
the real Reader: the arithmetic `(physical*16 + pos%16)`, `(plane*pool + slot)*1024` is entirely
existing `Index` algebra. What the model lacks is exactly the addresser part:

1. **loaded addresses as indices** — `Index` has no load constructor (Model.lean:57-68);
   `machine.ix` evaluates structural terms only; the reader refuses by name (P5). This is the gap
   `lean/Lark/Indirect.lean:3-7` states in as many words: "The machine model cannot express the
   deployed KV store … it has no load constructor … the Loom reader refuses the data-dependent
   index."
2. **i64 dtype** — the origins record (`view<5xi64>`, field 4 = the map pointer) and the 2^31 int
   profile (machine.py `ix`); the deployed arena offsets exceed it.
3. **non-zero view offsets** — a *structural* non-zero offset would be a reader-only desugar (fold
   the base into the flat view index); a *loaded* base is (1).
4. **`scalar.assume` on loaded values** — inert without (1).

**The bridge that already exists.** `Lark.Indirect` states the addressing facts at the `Nat` level
with the page table as a *parameter of the statement*: `pageAddr_inj`, `pageAddr_pair_inj`,
`pageSlot_inj`, `UniqueWriter_of_pageTable`, `pageStore_covers` — it names this exact function
("the two inline offset helpers of the deployed program … `bytes = (plane * pool + slot) * B`
with B = 1024 in `@g_kv_offset8`"). `lake build Lark.Indirect` completes; axioms
`propext, Quot.sound` (`UniqueWriter_of_pageTable`) and `propext, Classical.choice, Quot.sound`
(`pageStore_covers`) — pasted from the build's `#print axioms` output. `certificate.py:242,358-375`
consumes the task's `indirect_addresses` declaration (hypothesis name, numPages, pageSize, stride,
off, pages) and renders the bridge citation + `indirect_unique_writer` /
`indirect_preserves_outside` obligations. What the bridge does NOT model (its own docstring):
i32/offset widths (unbounded `Nat`), buffer/view loads, the origins record, page-table contents,
fp8 conversion — and it is **store-centric** (UniqueWriter + coverage): the read side (the flash2
readers addressing through loaded offsets) is not covered by it. That read-side gap is named here,
not solved.

**Verdict (claim vocabulary): `refuted`** — "the existing reader can be made to accept
`@g_kv_offset8`'s body once inlined" is refuted by P0-P5 against the real Reader on the deployed
body's own text; **`unsupported`** — any claim that the address path is certified by a machine
trace today. The store-side addressing obligation is `proved_symbolic` at the `Nat` level by
`Lark.Indirect` (scope: the deployed page/slot geometry, page table as parameter; artifact:
`lean/Lark/Indirect.lean`, builds under the tree's 4.19).

## 5. Minimal set — exact search, and the exclusion that decides it

Exact over all 2^13 kernel subsets (S unlocks K iff refused-set(K) ⊆ S; an optimal S is a union of
refused sets, so the enumeration covers the frontier). `work/union-analysis.txt` §3.

Pareto frontier (as the census measures it; z-artefact-removed variant shifts each |S| by −1 and
changes nothing else):

| kernels unlocked | \|S\| |
|---:|---:|
| 2 (`kv_prep_store`, `kv_prep_store_lv` — identical 14-construct sets) | 14 |
| 3 (+ sconv1) | 20 |
| 4 | 26 |
| 5 | 27 |
| 6 | 29 |
| 7 | 33 |
| 8 | 35 |
| 9 | 36 |
| 10 | 39 |
| 11 | 53 |
| 12 | 59 |
| 13 (whole union) | 62 |

**But the frontier is gate arithmetic only.** The exclusion view (§3b of the analysis output) names
the impossible-without-extension items per kernel: **all 13 carry at least one** —
`kernel.subgroup.reduce` (7 kernels), `kernel.subgroup.shuffle`/`vote.any` (q1/q2/q4, far,
partial, ts2), `vector.mma`/`fragment*` (far, partial, ts2), the loaded-value grid (g16_listed),
`view-dtype:i64` (far, q1/q2/q4). Excluding them, the reachable count is **0 of 13**. The smallest
reader-acceptance set that moves the wall at all is 14 constructs for 2 kernels — and even those 2
stay unbound because `kernel.subgroup.reduce` is in their set.

## 6. The plan (for the next lane)

**Path A — the theorem's actual need (recommended first).** Wire the fp8 KV store kernels'
certificates through `Lark.Indirect`: declare `indirect_addresses` per task (hypothesis name the
package owes — page-table injectivity, docs/37; numPages/pageSize 16/stride 16*1024/off/pages from
the origins record), render, and let the certificate cite `LarkIndirect.UniqueWriter_of_pageTable`
/ `pageStore_covers`. No reader change; the addressing facts are `proved_symbolic` at the `Nat`
level with the page table as parameter. Open edge, named: the READ side of the fp8 surface is not
covered by the bridge (store-centric) — a read-side statement is new proof work in the same style.

**Path B — cross-lane semantics (the only way the 13 bind).** `kernel.subgroup.*` /
`vector.mma`/`fragment` need lane communication the bounded machine does not have. The verifier
tree carries the developments (`Collective.lean`, `CollectiveGather.lean`, `DownReduction.lean`,
`MFMA.lean`, `MFMATile.lean`) for the Native*/Ptx* family — porting any of them into the loom
reader's machine is a machine-model project with no measured cost precedent; it is the binding
constraint for 13/13 kernels, so it decides whether "the union binds" is ever a reachable claim.

**Path C — reader-only-pending landings (cheap, real, unlocks 0 of 13).** `scalar.addf/mulf/subf/
maxnumf` (Expr.bin exists), the lane-wise `vector.*` forms, `vector.splat/extract/from_elements/
reduce`, `scf.for`, `scf.if-else`, `buffer.alloca` (shared space exists), `kernel.barrier` (Cut
exists), `func.call` inlining. ~0 model cost each by the six-landing precedent; they shorten no
union kernel (each kernel's stack is 14-46 deep and cross-lane-bound). Do them as hygiene, not as
union progress.

**Excluded, named, not pretended:** loaded addresses as indices (Index load constructor — would
change what a trace *means*, not just what the reader accepts); i64 dtype; the loaded-value grid
(g16_listed — alternative is task retargeting, authoring); cross-lane ops (Path B).

## 7. Pre-registered acceptance criterion for the next lane

A lane may claim progress on this surface only with one of:

1. **Tooling baseline**: `python3 /home/user/projects/lean-kernel/scripts/refusal-census.py
   --selftest` ≥ 28/28 (this lane's baseline), output pasted; any census change keeps it green.
2. **A reader landing**: re-run the census on program sha `c8ab834b…` and paste the new first-gate
   leaders AND the `--all-constructs --json` rows for the 13 union kernels; a landing whose union
   rows do not change must say so explicitly (it is wall-moving, not wall-clearing, work — §0.2).
3. **A "KV address path certified" claim**: must name its evidence level — (a) store-side via
   `Lark.Indirect`: `lake build Lark.Indirect` + a rendered certificate citing
   `LarkIndirect.UniqueWriter_of_pageTable` for a task declaring `indirect_addresses` (this is
   Path A, and it is the only level currently reachable); or (b) a machine trace of an addresser
   kernel — **`refuted` as of this lane** (peel P5); a lane claiming (b) must first land an
   `Index` load constructor and show the certificate's semantics change, not just the reader's.
4. **A union-binding claim**: `refuted` for all 13 as of this lane (§5 exclusion view); a lane
   claiming any of the 13 binds must first clear that kernel's listed impossible items, per
   `work/union-analysis.txt` §3b.

## Artifacts

| file | sha256 (16) | what |
|---|---|---|
| `/home/user/projects/inkling/tmp/reproduce/apu/llm.loom` | `c8ab834bde52a74f` | the program (verified before and after) |
| `/home/user/projects/lean-kernel/scripts/refusal-census.py` | `f57f15f3bcf0c5f3` | `--all-constructs` mode + multi-construct selftest (28/28); refactor verified behaviour-preserving (JSON rows byte-identical, text identical under matched `PYTHONHASHSEED`) |
| `work/union_analysis.py` | `ab456c27769be64d` | fail-closed union recomputation + frontier + classification |
| `work/union-analysis.txt` | `5155a98a6d85cc28` | full output (§1 union table, §2 inverted, §3/3b frontier + exclusion, §4 classification) |
| `work/compact-table.txt` | `0b7211793001ad63` | per-kernel one-line construct lists |
| `work/probes/peel_probe.py` / `peel-results.txt` | `2316998667035bb0` / `9d4ae9ff802d9140` | the `@g_kv_offset8` peel, real Reader, P0-P6 |
| `lean/Lark/Indirect.lean` (verifier tree) | builds; axioms propext/Quot.sound (+Classical.choice) | the store-side bridge, §4 |

## Friction

Unclear directions: the brief's "88 launch sites" for the 9 callers matches docs/51 exactly
(verified); the brief's union description ("9 callers + 13 fp8 surface") reads as if they might
disjoint — they do not (callers ⊆ surface), and the doc says so rather than presenting a 22-kernel
union.

Surprising defaults: a bare task `pins` entry does NOT bind a launch argument to an index value —
only an `index.assume` does (`index_value` refuses `launch_index` members with "not pinned to the
geometry"); the peel's P4/P5 scaffolds exist because of this. Also `Task.parse` requires ≥1 output
buffer even for read-only probes.

Missing tooling: no tool answers "what does the reader say about THIS function body" — the peel
had to be hand-built (probe + driver, `work/probes/`). The census's `--all-constructs` closes the
kernel-level gap but not the func.def-level one; `func.def` bodies are not reader input at all, so
there is nothing to hang it on.

## Pre-existing findings

1. Census axis table stale: `kernel.workgroup.id<z>` gated `loom-yz` although reader `25061c0`
   accepts it — `scripts/refusal-census.py` census() axis check vs `tmp/lark/lark_kernels/loom.py`
   `workgroup_axis`; 6 union kernels' first gate is this artefact. Left as-is (lane boundary).
2. Census READER_ONLY_OPS lists `scalar.divf`/`scalar.minnumf`/`scf.select`/`vector.select` but the
   model has no div/min/select in `Binary`/machine — `tmp/lark/lean/Lark/Model.lean:77-81`;
   classification divergence, left as-is.
3. `print_first_gate_table` tie-ordering nondeterministic across `PYTHONHASHSEED` (set union
   iteration) — `scripts/refusal-census.py`; reproduced on the pre-change script under two seeds.
4. `vector.dotf`/`vector.extf`/`vector.addi`/`vector.cmpi`/`vector.ori`/`vector.andi`/`scalar.addi`/
   `scalar.subi`/`scalar.exp2f`/`kernel.subgroup.vote.any`/`scf.yield`/`encoding.layout.strided`
   are in neither census table (unclassified) yet occur in the deployed program's KV surface.
5. `Lark.Indirect` covers the store side only; the fp8 surface's read side (loaded-offset reads in
   flash2_partial/ts2/far) has no statement-level bridge — `tmp/lark/lean/Lark/Indirect.lean`
   docstring scope; open proof work, named in §6 Path A.
