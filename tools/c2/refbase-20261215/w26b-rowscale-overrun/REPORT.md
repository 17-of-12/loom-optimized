# REPORT — Lane W26-B (implement-halogen): the overrun-epoch mechanics and the `@g_row_scale_f16_tiles` contract violation

Date 2026-12-17. No card, no service window (read-only): everything here is offline IR/tool work plus
reads of committed sibling records. **No git commit** (the lane instruction says "Report; no git commit";
`git status` shows `w26a-armd/` and `w26d-rowscale-factfix/` untracked too, so the lanes are consistent).
Repo verification at the end: `bash gate/check.sh` → `derive: registries and rendering match the records`,
`no blocking defect`.

Lane directory: `tools/c2/refbase-20261215/w26b-rowscale-overrun/`
(`work/` = tools + the 7 compiled variants, `records/` = 4 machine records).

| input | sha256 | note |
|---|---|---|
| `tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom` (the program, "534f6e73") | `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` | re-hashed; byte-identical to `/tmp/w25b_llm.loom`, copied to `work/base.loom` |
| `w25b-c1-contract/audit.py` | `02086ed5c1eb30663c5362ba1e04262cba5d7cf24fdf788a5017c2741a49f1a4` | W25-B's parser + `@level/@row_begin/@capacity/@packet`; **one bug found and fixed here** (§1.5) |
| `w25b-c1-contract/check_contract.py`, `llm.json`, `patch_assume.py`, `records/*` | — | re-run and reproduced line-for-line (§1.4) |
| `w26a-armd/records/w26a-pairing.json`, `w26a-verdict-summary.json`, `w26a-armd/REPORT.md` | — | arm D/D2 fresh-overrun capture, read as a sibling lane's measurement (cited, not re-derived) |
| `w26d-rowscale-factfix/patch/*`, `records/*` | patched loom `590f8834f647ca2835325da8376a71db8d71f80eeddec50967182bd802a284d0` | the parallel lane that owns the *fix*; cross-checked (§4.1) |
| `w23a-rows-geometry/records/w23a-verdict-20261217.json` | — | the rows×nsess matrix and the joint rule |
| SDK | `/home/austinsr/loom-0.3.0/.venv/bin/loom-compile` (0.3.0) | all compiles below |

Claim class: **tested** for §1 (compiles, reproduced audits) and §2 (recomputed `@packet` table);
**reasoned** for §3 (ranking, on cited measurements), with each candidate carrying a falsifiable prediction.

---

## 0. Erratum (2026-12-18, lane W27-A) — corrected k-multiplicity

Lane W27-A (`tools/c2/refbase-20261215/w27a-packing-order/`, commit
`662467ffb9fc408c999f03e9267700716e0d984a`) ran the real `loom_serve_pack_spans` — the pinned
`packing.c`, sha256 `75f0f1dd65d809b945f5ec5221789bd7ad26c1564511a4a301b7a099b4de525b` (verified
identical to `w25c-abi-v1-surface/sources/packing.c`) — over **all cursor values** × 28 geometries
(`work/packprobe.c`; raw output `records/packprobe-all-cursors.txt`; machine table
`records/k-table.json`). `k` — the number of distinct *order-free* `row → granted-tokens` assignments the
packer can emit — is the packer's cursor image, **not the deck's row count**:

* `k = 1` whenever the active rows' token sum fits `token_capacity` (4096 deployed) — the unique plan is
  "give every active row its request";
* otherwise `k =` the number of **active** rows (any one of them can be the shorted row); a
  `chunk_size`/`prefill_capacity` cap can lower it further (probe: 4×1025 at `chunk=1024` → k=1).

`k = row_count` therefore holds only in the special case "every row active **and** the sum overflows".
The row-count reading applied to the cells this lane listed overpredicts in 5 of the 6 unmeasured cells:
corrected probe values are `4×2048 rows4 → 4` (was predicted 4 — confirmed), `1×2049 rows1 → 1`
(predicted 4), `2×2048 rows4 → 1` (predicted 4), `3×1025 rows4 → 1` (predicted 4), `3×1400 rows4 → 3`
(predicted 4), `3×2049 rows4 → 3` (predicted 4). The probe also confirms the measured cells —
`4×1024 → 1`, `4×1025 → 4`, `4×1028 → 4`, `2×2049 rows2 → 2`, `1×4097 → 1`, `2×1025 rows4 → 1` — the
last being the cell mis-cited below as "k=4 by §2"; every k=1 cell measured det and every k>1 cell measured
nondet with family counts ≤ k. The full corrected 23-cell table is
`w27a-packing-order/records/k-table.json`.

Corrections applied to this report by this erratum: the §2 table gains a `k` column (probe values);
§2.2's rule is qualified to its overflow branch; the §3 "one open tension" (`rows=4 nsess=2 d1025`) is
closed — k=1, so det-in-4/4 is the prediction, not a power caveat; the §4.2 E3 prediction is qualified to
overflow cells. All other content of this report stands. Filed as investigation
`d3ad1c2d-bcf8-4f82-8547-0bc06ab26a0c`.

**W28-C supplement (2026-12-17, lane W29-A).** The corrected rule above was scored against all 37
geometries W28-C simulated (`../w28c-fair-share/REPORT.md` §4a; record
`../w28c-fair-share/records/w28c-fairsim-20261217T063248Z.json` sha256
`139d4a597355ddffc0ea7b281fcf641a09249ef6fa1eb43c4fbe1af6a3ce15d5`, field `rule_check`): it
predicts **36/37**. The single exception is a `chunk_size` cell — `rows4 4×1025 cap4096 chunk1024`:
the rule's else-branch says 4, the deployed packer measures k=1, because `chunk_size` == the prompt
length pins every row's grant to the same value and the visit order cannot change the assignment.
The erratum's own "a `chunk_size`/`prefill_capacity` cap can lower it further" already anticipated
this cell; W28-C scores it as the formula's only deviation across 37 cells, machine-readably in
`rule_check.exceptions`. The `active rows` (not `min(rows, span_capacity)`) reading is confirmed by
the rows2/rows8 cells. Consolidated statement: `loom-optimized:docs/DETERMINISM-BOUNDARY-20261217.md`
§2/§4.

---

## 1. The `@g_row_scale_f16_tiles` violation

### 1.1 The contract text (program 534f6e73, exact lines)

```
43540  kernel.def export("g_row_scale_f16_tiles") @g_row_scale_f16_tiles(%rows: index) {
43541    %c1   = index.constant 1   : index
43542    %c256 = index.constant 256 : index
43543    kernel.launch.config workgroups(%rows, %c1, %c1) workgroup_size(%c256, %c1, %c1) : index
43544  } launch(%rows_arg: index, %k_arg: index, %x: buffer, %scales: buffer, %x16: buffer, %tile_info: buffer) {
43545    %rows = index.assume %rows_arg [range(%rows_arg, 1, 2097152)] : index
43546    %k    = index.assume %k_arg [range(%k_arg, 256, 65536), multiple_of(%k_arg, 256)] : index   <-- the fact
43547    %row_id = kernel.workgroup.id<x> : index
43548    %row    = index.assume %row_id [lt(%row_id, %rows)] : index
...
43574    %k4 = index.div %k, %c4 : index                     <-- exact division, no ceil
43575    %x4_view = buffer.view %x[%zero] : buffer -> view<[%rows]x[%k4]x4xf32>
43576    %h4_view = buffer.view %x16[%zero] : buffer -> view<[%rows]x[%k4]x4xf16>
```
(line numbers from `grep`/`sed` on `work/base.loom`; 43574 is quoted verbatim by the compiler itself in §1.3.)

### 1.2 What `k_arg` actually is, and what the kernel does with it

* Every launch passes `%k_arg = %nFE`, and `%nFE = index.constant 1152` — `@llm_advance:51615`,
  `@llm_verify:67876`. `1152 % 256 = 128` → the fact is **false on every launch**, and `range(256, 65536)`
  is true.
* The kernel is the MoE activation row-scaler: one workgroup per row (256 lanes), it reduces `max|x|` over
  the row in `vector<4xf32>` steps, derives an f16 scale from the exponent
  (`bias 127`, `e = clamp(k_max_exp − 13, 0, 100)`), and writes the scaled f16 row plus the row scale.
* **The body's real requirement is `k ≡ 0 (mod 4)`** — `%k4 = index.div %k, %c4` is a truncating division and
  the views are `[%rows]x[%k4]x4xf32` / `…x4xf16`. The in-source comment says exactly that
  ("vector<4> steps (k is a multiple of 256): … 4x fewer steps is ~4x less exposed latency"), i.e. the
  256 in the fact is the **workgroup_size (256 lanes × 4 elements)**, promoted from a scheduling choice
  into a contract predicate. `1152 = 4 × 288` → `%k4 = 288` exactly, no truncation, no OOB, no padding
  error. With `k4 = 288` and a 256-lane stride loop, lanes 0–31 take 2 iterations and lanes 32–255 take 1,
  and `lt(%c, %k4)` on `%bc` holds — the code is exact for k=1152.
* **Launch sites, program-wide: 96, not 48.** `grep -c "kernel.launch @g_row_scale_f16_tiles" = 96`:
  48 in `@llm_advance` (51450–67709; sites 51917 … 67635) and 48 in `@llm_verify` (67710–82742;
  sites 68161 …), all of them `[%max_rows](%max_rows, %nFE, %act_sorted, %s_rows, %act16, %tile_info)`.
  `w25b-c1-contract/llm.json` declares `"command": "llm_advance"` and `check_contract` audits only that
  command, so W25-B's "48" is a per-command figure; the program-wide count is 96. Filed as
  `b01648d4-d787-4dd7-88d6-26d89a3cc5b9`. (The existing investigation `601be3b5-…` text also lists the
  @llm_advance sites as "51917 … 77239"; its own record ends at 67635 — 77239 belongs to the
  @llm_verify set. Same investigation, corrected.)
* `%k_arg` is a compile-time constant in **every** shape, so its value cannot vary between arms; and the
  kernel is reached in every arm (see the table in §1.4), deterministic ones included.

### 1.3 The experiment W25-B could not run, and what it answers

W25-B's parity test could only ever *delete a satisfied `multiple_of` fact* (their patcher refuses anything
else), so "byte-identical `.hsaco`" was equally consistent with "the artefact does not depend on that fact"
and "the backend ignores `index.assume`". `@g_row_scale_f16_tiles` is the one kernel in the program whose
fact is **violated**, so it is the only place where the two hypotheses can be separated. That lane was
blocked by a one-line matcher limitation (`patch_assume.py` only reads the *first* `index.assume` line of a
kernel, which here binds `%rows_arg`); `work/patch_assume_w26b.py` fixes it (collects every assume line,
adds `--assume-var`, `--mode replace-all --facts`, and **regenerates W25-B's committed 8-kernel patch
byte-identically** — `070cc4c76ed85f0f00ae896fa48789e73508a993f3c11904cd0408fc7de3dbb2` — as the
regression proof). Filed as `dc1d2243-423c-4097-ba63-06309cfb7fe8`.

The fact matrix (`records/w26b-rowscale-compile-matrix.json`, `work/compile_matrix.py`; one-line diffs of
`base.loom`, each compiled with
`loom-compile <f> --target=amdgpu:gfxNNNN --format=amdgpu-hsaco --root=@g_row_scale_f16_tiles
--compile-report=details`):

| variant | `index.assume %k_arg …` | gfx1201 (rdna3) hsaco | gfx1200 (rdna4) hsaco | code bytes | instr | sched nodes | scalar_alu |
|---|---|---|---|---|---|---|---|
| `base` | `range(256,65536), multiple_of(256)` (**violated**) | `c7185a2766805a1b` | `b3093b5533d3b4fe` | 856 | 166 | 162 | 38 |
| `rs_nofact` | `range(256,65536)` | `c7185a2766805a1b` | `b3093b5533d3b4fe` | 856 | 166 | 162 | 38 |
| `rs_truefact4` | `range(256,65536), multiple_of(4)` (**the true fact**) | `c7185a2766805a1b` | `b3093b5533d3b4fe` | 856 | 166 | 162 | 38 |
| `rs_truefact128` | `range(256,65536), multiple_of(128)` (also true) | `c7185a2766805a1b` | — | 856 | 166 | 162 | 38 |
| `rs_exact` | `range(1152,1152), multiple_of(1)` | `a2d281498c4fc3a9` | `0df60bc95a8cb640` | **920** | **176** | 154 | **40** |
| `rs_impossible` | `range(2000,2048), multiple_of(256)` | `01f0f4db475f310a` | — | 856 | 166 | **159** | **36** |
| `rs_stripallk` | *(no facts)* | **FAILED_PRECONDITION** | — | — | — | — | — |

```
rs_stripallk.loom:43574:3: error [TARGET/003]: target '__loom_target_context_0_0' export
'g_row_scale_f16_tiles' config '__loom_target_context_0_0' rejected 'index.div' address-width 'u32'
in '@g_row_scale_f16_tiles': constraint 'amdgpu.address.u32' is not satisfied
 43574 |   %k4 = index.div %k, %c4 : index
```

Three conclusions, none of them available before:

1. **`index.assume` is consumed by the backend.** Remove the fact list entirely and the amdgpu target
   refuses the kernel: the width proof for `index.div`'s operand comes from the assumed `range`. Narrow the
   range and the artefact changes on *both* targets (856→920 code bytes, 166→176 instructions — the
   `k4 = k/4` division folds to a constant); change it to a different non-exact range and it changes
   differently (`rs_impossible`: same code size, different schedule node count and scalar-ALU count). So the
   W25-B open question resolves to *"the artefact depends on the `range` predicates and not on the
   `multiple_of` predicates"*.
2. **`multiple_of` is inert.** Base (violated 256), no-fact, true-fact-4 and true-fact-128 are **one byte
   string** on gfx1201 (`c7185a27…`) and another on gfx1200 (`b3093b55…`). This is the general form of
   W25-B's 9/9 result: their test only ever removed `multiple_of`, so identical bytes was the only possible
   outcome, and it could not have detected a fact-ignoring backend. The correct general statement is now:
   *`multiple_of` facts are documentation; `range` facts are inputs to codegen.*
3. **The base hash is independently reproduced** by the parallel lane W26-D
   (`w26d-rowscale-factfix/records/compile-base-gfx1201.hsaco = c7185a2766805a1b…`), and their patched
   kernel compiles to the same `c7185a27…`.

### 1.4 Independent re-run of W25-B's contract audit (and a third tool bug)

`work/values_fix.py` re-implements `audit.value` correctly and re-runs `check_contract` over the 8 committed
shapes. The as-shipped numbers reproduce **exactly** (launches/checked/violated per shape, and the 48
violation triples for `(4096,4)` are set-identical to `records/check-contract-rdna3-20261217.json`), and the
fixed evaluator shows the as-shipped tool checked 6129 facts where 6417 are checkable: **every index value
derived from `index.add/sub/mul/div` resolved to `None` and its facts were silently skipped** (the stored
tuple keeps the operand text where the code reads the operator; `index.rem` is missing from the regex). At
`(4096,4)` the extra 288 checked facts add **zero** violations, so the single-violation conclusion stands —
but it now holds by verification rather than by luck. Filed as `e564c2b3-ddd2-45cd-9fb7-1c50ca456b1a`
(alongside W25-B's two already-fixed tool bugs). `records/w26b-values-fix-rdna3.json`.

| shape | W25-B record | W26-B re-run (as shipped) | match | W26-B fixed evaluator |
|---|---|---|---|---|
| 4096:4 | 2129 L / 6129 C / 48 V | 2129 / 6129 / 48 | ✅ | 2129 / **6417** / 48 |
| 4096:2 | 2129 / 6129 / 48 | 2129 / 6129 / 48 | ✅ | 2129 / 6417 / 48 |
| 2048:1 | 2129 / 6129 / 48 | 2129 / 6129 / 48 | ✅ | 2129 / 6417 / 48 |
| 1024:1 | 2129 / 6129 / 48 | 2129 / 6129 / 48 | ✅ | 2129 / 6417 / 48 |
| 16:1 | 1664 / 4764 / 0 | 1664 / 4764 / 0 | ✅ | 1664 / 4908 / 0 |
| 8:1 | 1664 / 4764 / 0 | (not re-run) | — | — |
| 4:1 | 1540 / 4420 / 0 | 1540 / 4420 / 0 | ✅ | 1540 / 4564 / 0 |
| 2:1 | 1540 / 4420 / 0 | 1540 / 4420 / 0 | ✅ | 1540 / 4564 / 0 |
| 1:1 | 1588 / 4132 / 0 | 1588 / 4132 / 0 | ✅ | 1588 / 4276 / 0 |
| 4100:4 (this lane, beyond the record) | — | 2129 / 6129 / **529** | — | 2129 / 6417 / 529 |

(`rdna3` vs `rdna4` records differ only in `launches` 2129 vs 2169; the fact set and the 48 violations are
identical — the two targets share the row_scale kernel, and after §1.3 nothing about `multiple_of` could
differ anyway.)

### 1.5 Which epochs even execute the violating kernel (`work/executed_kernels.py`, → `records/w26b-executed-kernel-sets.json`)

`@llm_advance` branches only on `%t` (`%single t==1`, `%gemm t>=64` at :51485, `%big`, `%huge`, the t<64
`%le4_p1/%le8_p1…` family), so the shape fixes the executed set. The row_scale launch sits under `scf.if
%gemm`:

| shape | launches | distinct kernels | `@g_row_scale_f16_tiles` launches | the family that runs |
|---|---|---|---|---|
| 4096:4 (and 4096:2, 2048:1, 1024:1) | 2129 | 51 | **48** (`scf.if %gemm`) | large-t: `@g_gemm_q8_0_store_m256` ×288, `@g_ink_rms_norm_plane_f16_lv`, `@g_row_scale_f16_live_lv` ×144, `@g_gemm_f32_store`, `@g_ink_ctrl_apply_pre` … |
| 16:1 | 1664 | 43 | **0** | t≥8 sub-family: `@g_mv_q8_0_k2304_t16_q8`, `@g_mv_f32_k4608_t4_r1`, `@g_ink_rms_norm_q8`, `@g_ink_ctrl_apply`, `@g_quant_q8` … |
| 4:1 **and** 4:4 | 1540 | 42 | **0** | t≤4 family: `@g_mv_f32_k4608_t4_r1`, `@g_ink_attngrp8_t4_q8_r1`, `@g_ink_attn_combine_l1(_merge)` … |
| 1:1 | 1588 | 40 | **0** | single-token family: `@g_mv_q8_0_k2304_q8_r1`, `@g_ink_sconv1_stat_add_c2304` … |

So in the tested cells the violating launch runs in the **4096-record epoch only**, and the continuation
epochs (t = 4 / 16 / 2 / 1) never touch it. It executes identically in the deterministic arms (4×1024,
4×1023, 2×2047, 1×4097) and the nondeterministic arms (4×1025, 4×1028, 2×2049) → **it cannot be the
discriminator**, independently of §1.3.

### 1.6 Verdict on the candidate

The `@g_row_scale_f16_tiles` fact violation is **a wrong contract, not a mechanism**: (i) the produced
binary is bit-identical whether the fact is violated, true, or absent, so nothing the GPU executes changes;
(ii) the kernel is reached in every arm, so it cannot separate the arm families; (iii) the kernel's real
requirement (`k ≡ 0 mod 4`) is satisfied by `k = 1152`. It is a documentation/audit defect with a
zero-risk fix (§4.1) — W25-B's own framing ("silent UB / wrong contract") is confirmed, and the
"identical artefact vs backend ignores index.assume" question that their lane left open is closed.

---

## 2. Overrun epoch mechanics

`work/packet_epochs.py` → `records/w26b-packet-epochs.json`, using W25-B's `@packet`
(`@level` = bit width, `@row_begin(L)` = L(L+1)/2, `@capacity(L, limit)` = min(2^L, limit), limit 4096;
their `audit.py` was validated 24/24 against the `@packet` text the program emits).

| geometry | k | epoch | `@packet(4096, tokens, spans)` | ordinal | records | per-span lengths (deployed) | per-span lengths (reference `packing.c`) | measured |
|---|---|---|---|---|---|---|---|---|
| rows4 nsess4 **d1024** | **1** | 1 | `(4096, 4096, 4)` | **80** | 4096 | 1024,1024,1024,1024 | same | ✅ det (W25-A EXP-2, 72/72 bit-identical) |
| rows4 nsess4 d1024, **append 1** | 1 | 2 | `(4096, 4, 4)` | 5 | 4 | 1,1,1,1 | same | ✅ det |
| rows4 nsess4 **d1025** | **4** | 1 | `(4096, 4100, 4)` | **93** | 4096 | **1025,1025,1025,1021** | 1025,1025,1025 (row 4 deferred) | ✅ W26-A D: 3×1025 + a **1021** span |
| rows4 nsess4 d1025 | 1 | 2 | `(4096, 4, 1)` | 3 | 4 | 4 (in the one shorted span) | 1025 (the deferred row, padded to `t=2048` → ordinal 66) | ✅ W26-A D: the 4-token continuation |
| rows4 nsess4 d1023 | 1 | 1 | `(4096, 4092, 4)` | 80 | 4096 | 1023×4 (+4 pad) | same | ✅ det |
| rows4 nsess4 **d1028** | **4** | 1 | `(4096, 4112, 4)` | **93** | 4096 | 1028,1028,1028,**1012** | 1028,1028,1028 | ✅ W26-A D2: 3×1028 + **1012** |
| rows4 nsess4 d1028 | 1 | 2 | `(4096, 16, 1)` | 10 | 16 | 16 | 1028 → `t=2048`, ordinal 66 | ✅ W25-A measured the 16-token continuation |
| rows2 nsess2 d2047 | 1 | 1 | `(4096, 4094, 2)` | 79 | 4096 | 2047,2047 (+2 pad) | same | ✅ det |
| rows2 nsess2 **d2049** | **2** | 1 / 2 | `(4096,4098,2)` / `(4096,2,1)` | **92** / 1 | 4096 / 2 | 2048,2048 / 2 | 2048,2048? (ref: 2048 + 1-row tail) | ✅ W22-A/W23-A A2: nondet, **2 families in 6 rounds [4,2]** |
| rows1 nsess1 **d4097** | **1** | 1 / 2 | `(4096,4097,1)` / `(4096,1,1)` | 91 / 0 | 4096 / 1 | 4096 / 1 | same shape | ✅ **det** (the cell W25-A had to special-case) |
| rows4 nsess2 d1025 | **1** | 1 | `(4096, 4100, 4)` | 93 | 4096 | 1025,1025,1025,1021 | 3075/3 + 1025/1 | W23-A B2: det in 4/4, texts = the nsess=4 **majority** family |

(The `k` column — added 2026-12-18 per the §0 erratum — is the W27-A probe value: the number of distinct
order-free `row → granted-tokens` assignments `loom_serve_pack_spans` can emit over all cursor values for
that epoch's shape. Probed values: `w27a-packing-order/records/{k-table.json, packprobe-all-cursors.txt}`;
rows not individually probed (d1023, d2047, the continuation epochs) are k=1 from the same rule — the
active rows' token sum fits 4096, so there is a unique plan.)

Three points this table settles:

1. **The record is unique; the distribution is not.** `@packet` is a pure function of
   `(limit, tokens, spans)` — one ordinal, one record count — so *nothing in the ABI chooses which span is
   short*. `t = @capacity(...)` is a power of two (or 1), never the row sum, so a 4100-token submission must
   either pad (4096 + 4) or defer a row (3075 + 1025→2048); the two host implementations differ exactly
   here, and the arithmetic identity `3·1025 + 1021 = 4096` / `3·1028 + 1012 = 4096` is what W26-A actually
   measured. **Authoritative evidence = the deployed program's behaviour** (`control.loom`
   `ebe653e0…` / `prepare.loom` `3a111c8a…`), observed in W26-A's arm D and consistent with W25-B's
   `(93,4096) + (3,4)` / `(93,4096) + (10,16)` predictions; the reference
   `hrx-system/loom/src/loom/serve/service/text/packing.c` (`75f0f1dd…`) describes the *other* rule (whole
   rows only, defer row 4) and is not what runs — the same divergence W25-C recorded from the C mirror
   ("0.3.1 ref defers row 4 at minimum=1025, deployed fills to 4096"). The reference's continuation epoch
   (`t=2048`, ordinal 66) is a different shape with a different kernel set (2129 launches vs 1540) — it was
   not observed, which is itself the discriminator between the two implementations.
2. **The distribution multiplicity explains the rows≥2 caveat without special-casing it.** With one active
   row and 4097 tokens there is exactly one way to fill the epoch (4096, then 1) → deterministic. The
   nondet cells are precisely the cells where the row-sum exceeds the capacity *with ≥2 rows to distribute it
   over*, i.e. where k = (number of admissible distributions) > 1: k=4 for rows=4@1025 and rows=4@1028,
   k=2 for rows=2@2049, k=1 for rows=1@4097. (Per the §0 erratum this is the overflow branch of the rule:
   k=1 whenever the active rows' token sum fits `token_capacity`, and k counts *active* rows — never the
   deck's `rows`.) The measured family counts match: rows=2@2049 gives **2**
   families in 6 rounds ([4,2]) = k; rows=4@1025 gives 2 observed families per cell in 4 reps (3/1 split,
   W26-A) and 4 FP families in 6 rounds (W22-A) under k=4 — consistent with a non-uniform draw over the 4
   admissible plans, not with a uniform one.
3. **The 4096-vs-4100 contrast is the cleanest discriminator available** (the task's
   fresh-vs-append question): both submissions of the *same* texts produce the *same* first-epoch record
   `(…, 4096)` and the *same* 2129-launch kernel set; the only difference is whether the submission admits
   one distribution (4096) or four (4100) — and W26-A measured bit-identical logits when the distribution is
   fixed and different logits when it changes.

---

## 3. Candidates + contrast (ranked)

Ranked on the evidence in §1.3/§1.5 (this lane) and the cited W22-A/W23-A/W25-A/W26-A measurements. Each
row states the prediction that would falsify it.

| # | candidate | status | evidence | falsified if |
|---|---|---|---|---|
| 1 | **(b) unequal span fill — the epoch *plan* varies** (C2) | **RANK 1: the mechanism** | W26-A pairing: the 4 differing cells are *exactly* the cells whose factorisation changed; within a factorisation the row shas are bit-identical across restarts (3/3, 2/2, 4/4). W23-A forensics: "round-level correlated deviation … supporting a shared prefill/epoch-assembly state over per-session sampling noise". §1.5: the kernel set is identical across the clean cells, so nothing *else* in the program differs. §2: the family count tracks k, the number of admissible distributions. | a cell with k=1 (unique distribution) ever measured nondet, **or** two runs with a captured-identical plan producing different logits (E3 below) |
| 2 | **(c) the tiny-t continuation epoch** (t=4/16/2/1 path, cross-span state) | RANK 2, but **not separable from (b)** — it is where (b) becomes visible | §1.5: the t<64 epochs use a different family (`@g_mv_*` move kernels, `@g_quant_q8`, `@g_ink_ctrl_apply` instead of the `_lv`/`_pre` variants) → the continuation logits are a different numeric regime; `t=4:spans=1` and `t=4:spans=4` have the *same* 1540-launch set, so what differs is the *row-table content*, not the kernel choice. W26-A: the first differing captured position is the continuation-epoch output row; `max|Δv|` up to 6.67 with ~99.97 % of columns > 256 ULP — a different regime, not rounding. | a fixed-plan t=4 epoch yielding different logits (that would be genuine state in the t<64 kernels — E3/E4) |
| 3 | **(a) the `@g_row_scale_f16_tiles` violated fact** | **ELIMINATED** (this lane) | §1.3: violated / true / absent `multiple_of` compile to one byte string on both targets; §1.5: the kernel executes identically in the deterministic and nondeterministic arms, and not at all in the continuation epoch. | any artifact-level difference between `base` and `rs_truefact4` (would have been a compile-time effect) — measured: none |
| 4 | **(d) other: record fields, stale buffers** | RANK 3 as a *residual* — mostly folded into (b) | The 5xi32 epoch fields W25-C added to `control.loom` (`first/next requested, granted, signed padding` at `[1680,1700)`, `docs` W25-C commit) are exactly the record that would *name* the shorted row; `%origins`/`%arena` contents for a 4-token epoch are the row contents, so "stale buffers" is (b) seen from the ABI side. No independent evidence of stale state beyond the plan. | the W25-C fingerprint window shows padding/granted fields differing **while** the per-span lengths are identical |

The fresh-vs-append contrast in one line: **the discriminator is not whether the epoch overruns the 4096
budget, it is whether the submission admits more than one distribution over the spans.**
`4×1024 fresh → (80,4096)` k=1 det · `4×1024 then append 1 → (80,4096)+(5,4)` k=1 det ·
`4×1025 fresh → (93,4096)+(3,4)` k=4 nondet · `4×1028 fresh → (93,4096)+(10,16)` k=4 nondet ·
`2×2049 → (92,4096)+(1,2)` k=2 nondet ([4,2] families) · `1×4097 → (91,4096)+(0,1)` k=1 det.
This subsumes W23-A's fitted rule (`nsess==rows ∧ rows≥2 ∧ nsess·depth>4096`) and removes its two
special cases (the `rows≥2` clause and the `rows=1@4097` exception) as consequences of k>1. The one open
tension — `rows=4 nsess=2 d1025` (measured det in 4/4) — is **closed by the §0 erratum (W27-A probe,
2026-12-18)**: the earlier "k=4 by §2" misapplied the deck's `rows` to the multiplicity; this cell's two
active rows hold 2×1025 = 2050 ≤ 4096, so k = 1 and the probe emits a single cursor-independent
assignment (`{0:1025,1:1025}`, t=2050). The det-in-4/4 measurement is exactly the k=1 prediction, and the
B2 texts equal the nsess=4 *majority* family as the unique plan prescribes.

---

## 4. Experiment / fix design

### 4.1 The row_scale contract fix — designed, compiled, and already owned by W26-D

**Fix:** `llm:43546` `multiple_of(%k_arg, 256)` → `multiple_of(%k_arg, 4)` (the true invariant;
`1152 = 4 × 288`). The `range(%k_arg, 256, 65536)` fact is true and load-bearing (the
`amdgpu.address.u32` proof), so it stays. This is one line on the **kernel definition**, so it covers all
96 launch sites (both `@llm_advance` and `@llm_verify`).

**Compile-parity plan — already executed, and it is the strongest possible result:** the patched kernel is
**byte-identical to the base kernel** on both targets (`rs_truefact4.gfx1201 = c7185a27…`,
`rs_truefact4.gfx1200 = b3093b55…`; W26-D's independent patched artefact agrees:
`w26d-rowscale-factfix/records/compile-patched-gfx1201.hsaco = c7185a27…`). A deploy of the fix therefore
cannot change any executed kernel image — the change is verifiable as a no-op *before* any window, which is
the whole point of pairing a fact fix with a compile parity proof. Sibling kernels `g_row_scale_f16` (:17589)
and `g_row_scale_f16_live_lv` (:84115) carry the same fact shape but their launches pass 256-aligned `k`
(W25-B; confirmed by my fixed evaluator: zero violations besides row_scale's 48), so they need no edit and
must not be "fixed" speculatively — `range` edits there *would* change artefacts (§1.3 rule: ranges are
consumed).

**Do:** adopt one patched program (W26-D's `590f8834…` also corrects the stale in-source comment) and land
the tool fixes (`audit.py` value/`patch_assume.py`, investigations `e564c2b3…`, `dc1d2243…`) so the fact
set gets re-validated on every program build — the defect class is "facts authored for another geometry",
and this program has 166 kernels under audit with only one command covered today (`b01648d4…`).

### 4.2 The mechanics fix (program-side), and the arms that would settle it

| option | patch site | change | risk / proof path |
|---|---|---|---|
| **M1 — canonical shorting** (preferred) | `prepare.loom` / `control.loom` stage enumeration (deployed `3a111c8a…` / `ebe653e0…`) | when a submission's row-sum exceeds `@capacity`, always short the **highest-numbered row** (the canonical form of what the deployed packer already emits: 1025,1025,1025,**1021**), instead of a row chosen from mutable state | makes k ≡ 1 for every submission; verifiable offline (regenerate the stage table and diff) + the same fingerprint window W25-C designed; does not change any kernel image |
| **M2 — adopt the reference rule** (`packing.c`: whole rows only, defer row 4 → `(80,4096)+(66,2048)`) | same | bigger behavioural change: the continuation epoch becomes `t=2048` and switches kernel family (1540 → 2129 launches), so it moves the *numerics*, not just the plan | needs a full determinism+quality re-baseline, not just a plan diff; only worth it if M1's arm E3 shows extra state beyond the plan |
| **M3 — never over-commit** | the deck / `control.loom` epoch builder | cap a submission at `@capacity` and put the residual in the next epoch (the deployed behaviour), i.e. forbid the `(4096, 4100, 4)` shape altogether | equivalent to M1 for rows=4; needs the deck-family owners' sign-off |

| experiment | needs | what it measures | prediction |
|---|---|---|---|
| **E1 — the fact matrix** (7 variants × 2 targets) | — (**run by this lane**) | does `index.assume` reach codegen; does `multiple_of` | answered: ranges yes, multiple_of no (§1.3) |
| **E2 — exact-value facts for the 9 W25-B roots** | offline compiles (~6 min) | whether the "identical artefact" result for the twins was also range-driven | each root whose views are dimensioned by the assumed value changes artefact when the fact becomes exact; the roots W25-B tested change too (their strip removed *both* predicates) |
| **E3 — read the plan, don't infer it** | casper GPU-1 window (W26-A protocol + W25-C's `control.loom` 5xi32 fields) | per-row `first/next requested, granted, signed padding` for N restarts of a 4×1025 submission → count **distinct plans** directly | k=4 at rows=4, k=2 at rows=2, k=1 at rows=1 (**overflow cells only** — k=1 whenever the sum fits `token_capacity`, §0) — the first measurement of the plan distribution (so far inferred from logit families) |
| **E4 — arrival order vs cursor** | same window | launch the 4 submissions serially in fixed order, then at a barrier | if serial order fixes the plan → arrival order is the variable; if it still varies → the packer's cursor/history is |
| **E5 — power** | same window | N=18 at rows=4 nsess=4 d1025 | the observed family distribution over k=4 (closes the W23-A B2 tension) |
| **F-window** | deploy of the §4.1 patched program | verify the deployed kernel image hash is unchanged | `c7185a27…` — measurable without any new window, already satisfied |

Pre-registration: E1/E2 are offline (no window). E3–E5 need a casper GPU-1 window and belong to W26-A/W26-C
protocols — pre-register the PLAN before running; the §4.1 program change should ride the next mandatory
deploy rather than get its own window (it is a proven no-op on the artefact).

---

## Pre-existing findings (4 filed + 1 cross-lane note)

| finding | action |
|---|---|
| `w25b-c1-contract/audit.py:value()` loses the opcode for index arithmetic → every derived index value resolves to `None` and its facts are never evaluated (+288 checkable facts at t=4096, 0 new violations; W25-B's numbers reproduce exactly) | filed `e564c2b3-ddd2-45cd-9fb7-1c50ca456b1a`; fix implemented in `work/values_fix.py`, needs folding into `audit.py` |
| `w25b-c1-contract/llm.json` audits only `@llm_advance` → the program-wide row_scale count is 96 sites (48 more in `@llm_verify`, from 68161); `601be3b5-…`'s site list ("… 77239") mixes the two commands while its own record ends at 67635 | filed `b01648d4-d787-4dd7-88d6-26d89a3cc5b9` |
| `patch_assume.py` can only patch a kernel's *first* `index.assume` line (W25-B's recorded blocker); fixed by collecting all assume lines, `--assume-var` and `--mode replace-all`, with a byte-identical regeneration of W25-B's `nofact8.loom` as regression proof | filed `dc1d2243-423c-4097-ba63-06309cfb7fe8`; tool at `work/patch_assume_w26b.py` |
| `w26a-armd/records/w26a-verdict-summary.json` lists 6 `differing_pairs_detail` entries for `cells_differ: 4` (the two D2 cells each appear twice); their REPORT.md table lists each once | filed `06af854d-7bb2-474b-a29f-379c43962e11` |
| `@g_row_scale_f16_tiles` false contract (W25-B's `601be3b5-…`) — now characterised as inert-at-codegen with a proven no-op fix; W26-D holds the patch | no new investigation (would duplicate `601be3b5-…`); report notes the fix and the cross-check |

---

## Friction

**Unclear directions**
1. The lane text says "No card; no service (read-only ssh allowed)" while the standing harness rule mandates
   a git commit after every file change. Resolved to the lane instruction (no commit) and checked against
   the siblings: `git status` shows `w26a-armd/` and `w26d-rowscale-factfix/` untracked as well.
2. The task scopes W26-B to "the row_scale contract violation" while a parallel lane (`w26d-rowscale-factfix`,
   dispatched the same day) owns the *patch*. The overlap is not stated in the task. I did not duplicate the
   patch: I designed the fix, compiled and hashed it independently (agreeing with W26-D byte-for-byte), and
   recommended theirs for landing.
3. The task points at "`w25b-c1-contract/llm.json` (parsed IR?)" with a question mark; the answer (one
   command per audit JSON — `command: "llm_advance"`) is not discoverable from `check_contract.py`'s CLI and
   changes the headline violation count from 48 to 96. Now filed rather than inferred per lane.

**Surprising defaults**
1. `loom-compile` does not accept `--output-dir`; the working form is
   `<file> --target=amdgpu:gfxNNNN --format=amdgpu-hsaco --root=@K --output=… [--compile-report-output=…]`.
   My first three compiles died with `FLAGS ERROR … flag 'output-dir' not recognized` and only cost a cycle
   because the recipe lives in `w8a-combined/bin/compile_all.sh`, not in a shared SDK doc.
2. Python `argparse` aborts on a literal `%` in a help string (`ValueError: badly formed help string`) — cost
   a cycle when documenting the fact list in `--facts`.
3. The `read` tool's reported offset was two lines off `sed -n` on `base.loom`, which matters when a report
   cites IR line numbers; all line numbers here now come from `grep -n`/`sed -n` (and one from the compiler's
   own error caret).
4. `audit.py` silently skips facts it cannot evaluate instead of reporting "unevaluated" — the failure mode
   that hid 288 checkable facts at t=4096.

**Missing tooling**
1. No per-program audit artefact covering all 5 commands — `llm.json` is per-command, so every lane re-derives
   the scope. (`work/values_fix.py`, `work/executed_kernels.py` written here.)
2. No compile-matrix helper: comparing "N fact variants × M targets" is written by hand in each lane
   (`work/compile_matrix.py` here, an ad-hoc one in W26-D, `w8a-combined/bin/compile_all.sh` before that).
3. No way to ask `loom-compile` which value set it derived for each launch parameter — I had to infer the
   `range`-consumption result from a `TARGET/003` rejection. A `--print-assumed-constraints` (or the fact
   list echoed into the compile report) would make W25-B's parity question answerable without compiling
   variants.
4. No tool that emits the epoch plan (per-span lengths) for a deck shape from the program alone; W26-A had to
   infer it from logit row shas (E3 in §4.2).

