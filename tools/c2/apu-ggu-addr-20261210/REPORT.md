# APU L2 — L1: hoist the loop-invariant LDS address; L2: settle row 64's padding prediction

**Lane:** `tools/c2/apu-ggu-addr-20261210` · **Date:** 2026-12-10 · **Card:** none (emulator + compile reports only)
**Program:** `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` (reproduce/apu/llm.loom)
**Toolchain:** loom-compile 0.3.0 venv, `--target amdgpu:gfx1151`; rocjitsu-venus bridge `PRESET=gfx1151`
(harness-gfx1151); llvm-objdump `--mcpu=gfx1151` (venus ROCm tree).
**Evidence:** `records/evidence.json` (every number below is a key in it); raw counters `counter/*.counters.json`;
ISAs and compile reports `work/row64/*.isa`, `work/row64/*.report.json`, `work/compile/*`.

## Verdicts

| item | verdict |
|---|---|
| L1 — hoist the K-loop LDS address (gu) | **CONFIRMED no-op, harmless.** The hoist variant compiles to the **byte-identical HSACO** (`0453f540…`), runs the full 6-stage chain **bit-identically (158/158 output files)**, passes both oracle gates (F1/F2 ACCEPT on the variant arm), and its emulator stream is identical (14,459,072 wave-instructions, 61 mnemonics, 7/7 families). The compiler already CSEs the loop-invariant address arithmetic (instr lane FINDINGS §2–§3); the IR-level hoist has nothing to remove. It is not a lever on any axis. |
| L2 — row 64 padding (gemm + gdn) | **Static prediction, same direction as gu:** the +8-f16 row padding (72-wide rows) is load-bearing in the bank sense. The calibrated model (gu: W=72 → conflict-free; W=64 → 8.00× per-bank concentration, **measured −50.6%**) gives **8.00× worst-case on the dominant access class of both row-64 kernels** at W=64 (all tile loads: 32/iter gemm, 48/iter gdn; ISA-verified), 4.00× on the x-stores. Removing it (addressing-only — **outputs byte-identical in the emulator**) would predict a refutation in the same 45–55% class, with an occupancy gain the model cannot offset (gemm tier 8→10, 50%→62%; gdn tier 6→8, 37%→50%, landing exactly on the 32,768 B cliff). The emulator has no bank-conflict or cycle counter and the compile occupancy model has no bank-conflict term (docs/50 rows 63/65), so this is **not** settled by measurement — the card window settles it. |

## L1 — the hoist, end to end

1. **Compile** (gu kernel, base vs `patch_hoist_wr.py`-style hoist of the 48 `%wr*` definitions, same toolchain):
   - base HSACO `0453f54053981038dbc725bd4f0007daa4c5919e297facc031655a88dc282bfe`
   - hoist HSACO **same sha** — byte-identical; compile reports identical on every target resource
     (VGPR 152, SGPR 40, LDS 36,864 B, 37%, limiting `amdgpu.lds`, tier 6); only source-line metadata differs.
   - This reproduces the instr lane's §4 receipt (`f32bcb63…` program there; the re-run binds the same hash to
     this campaign's program `c8ab834b…`).
2. **Chain** (the lds lane's 6-stage MoE chain, independent oracle, harness copied into this lane so records land here):
   two compile dirs built side by side (base set vs hoist set — the only difference is S2's source, which compiles
   to the same binary).
   - base arm: F1 ACCEPT, F2 ACCEPT · hoist arm: F1 ACCEPT, F2 ACCEPT
   - **158/158** raw stage outputs byte-identical across arms (F1: S0–S5; F2: S0,S1,S3,S5; S2/S4 absent in F2 on both);
     per-file sha256 manifest `work/l1/chain-raws.sha256` (raw blobs dropped from the tree, 2.3 G → 12 M).
   - record: `work/records/chain-record.json` (2026-12-10T20:08:55Z).
3. **Emulator** (staged F1/S2 spec + inputs, hoist-wr HSACO vs base): identical on every device counter —
   14,459,072 wave-instructions, 144 WGs × 8 waves, 61 unique mnemonics, all 7 instruction families,
   VGPR 152 / SGPR 106. Only `wall_seconds_host_sim` (host sim time) differs.

The hoist is a no-op because the address recomputation is dead at the ISA level already: the loop-invariant row
bases exist once, before the K-loop (instr lane §2). Loom IR cannot express removing what the compiler never emits.

## L2 — row 64, the padding window

### Geometry (source-verified)

| kernel | rows | LDS (base) | tiles |
|---|---|---|---|
| `g_gemm_bf16_store_m128_n64` | `llm.loom:779–1031` | 27,648 B | x 128×72 f16 (18,432) + w 64×72 f16 (9,216) |
| `g_moe_gdn_nvfp4_sc_f16o_k1152_m128i` | `llm.loom:3251–3709` | 36,864 B | x 128×72 f16 (18,432) + w 128×72 f16 (18,432) |

Same +8 f16/row as gu. Columns 64–71 are **never accessed**: dequant loads read `fk..fk+15` (fk ∈ {0,16,32,48}),
stores write columns 0–63 only. W=64 is addressing-only — confirmed in the emulator (below), not assumed.

### ISA-verified K-loops (llvm-objdump, both kernels, base and variant)

| | loop range | per iteration | row stride |
|---|---|---|---|
| gemm | `[0x1300,0x17a4)` | 32 `ds_load_b128` + 6 `ds_store_b128` + 16 `v_wmma` + 2 `s_barrier` | imm `0x90` (144 B) @ `0x15D0` |
| gdn | `[0x129c,0x19f8)` | 48 `ds_load_b128` + 8 `ds_store_b128` + 32 `v_wmma` + 2 `s_barrier` | imm `0x90` @ `0x172C` |

Access classes (ISA-decoded, identical structure to the gu model):
- **load16** — 16 lanes × 1 4-word block, one `ds_load_b128`: all tile loads (gemm 16 x-frags + 16 w; gdn 16 x-frags + 32 w).
- **xstore** — 128 rows × blocks {j, j+4}: the output/staging stores (gemm 4/iter; gdn 4 x + 4 w — the gdn w store has this structure).
- **wstore** — 64 rows × blocks {h, h+2, h+4, h+6}: gemm's w staging only (2/iter).

### Bank model (calibrated; `work/row64/bank_model64.py`)

Calibration (from the lds lane's measurements): gu W=72 → 1.00× (conflict-free), W=64 → **8.00× → −50.6% wall**.

| row width | load16 | xstore | wstore | worst (both kernels) |
|---|---|---|---|---|
| 72 (base) | 1.00× | 1.00× | 1.00× | **1.00×** |
| 68 | 1.00× | 1.00× | 1.00× | 1.00× |
| 70 | 1.50× | 1.00× | 1.00× | 1.50× |
| 66 | 2.00× | 1.00× | 1.00× | 2.00× |
| 64 | **8.00×** | **4.00×** | 2.00× | **8.00×** |

Mechanics (32 banks, 4 f16 words/bank-line): at stride 144 words the 16 load lanes hit 16 distinct banks
(`144 = 32×4+16`, coprime-class); at 128 words they collapse to 4 (`128 = 32×4+0` → `row×4 + block` mod 32 is
constant across rows 0–3, 4–7, …: all 16 lanes share `block mod 8` banks).

### Compile (reports, both kernels)

| kernel | | LDS | occ | tier (16=subgroups max) | VGPR | limiting |
|---|---|---|---|---|---|---|
| gemm | base | 27,680 B | 50% (8/16) | 8 | 112 | `amdgpu.lds` |
| gemm | W=64 | 24,608 B | 62% (10/16) | **10** (+2 subgroups) | 104 | `amdgpu.lds` (3,104 B to tier 11) |
| gdn | base | 36,864 B | 37% (6/16) | 6 | 152 | `amdgpu.lds` |
| gdn | W=64 | **32,768 B — exactly the tier-8 cliff** (`next_worse.cliff_units = 32,769`, +1 B) | 50% (8/16) | **8** (+2 subgroups) | 152 | `amdgpu.lds` (7,168 B to tier 9) |

The variant ISAs show the stride change landed as predicted (lds lane receipt, same shape): the `0x90`
`v_mul_u32_u24` row-base multiply is gone; x-row bases are fused `v_lshl_add_u32 …, 7, …` (= ×128 + base).
No VGPR caution increase (gemm 112→104, gdn flat 152).

### Emulator (base vs W=64, same deterministic inputs)

- **Addressing-only, verified:** gemm `y` byte-identical; gdn `ys_sorted` + `s_rowsm` byte-identical.
- **Mix deltas (codegen consequence of the stride change, not semantics):**
  - gemm: 8,904 → 8,728 wave-instructions (**−1.98%**, same direction/magnitude class as gu's −2.3%);
    loop body 197→184 (`v_swap` −4, `v_mad` −2, `v_mul_u32_u24` −1, fused `v_lshl_add` +1).
  - gdn: 6,523,776 → 6,895,872 (**+5.70%**, +17.94/wave-iteration; loop 291→308, **+16 `v_mov_b32_e32`** plus
    +2 `v_lshlrev`/`v_lshl_add`): the address-permutation register cost the compile model has no term for
    (docs/50 row 65). On the card this extra instruction cost *competes with* the predicted contention —
    the opposite of gemm, where the change earns a small bonus.

### What the prediction says, and what it cannot

The model predicts the row-64 padding window **refutes if the padding is removed** (8.00× on the dominant LDS
class → the gu −50.6% class), **despite** the occupancy gain (gemm 8→10, gdn 6→8 resident subgroups): the lds
lane already showed the 8× concentration beats the tier-8 gain on gu (−50.6% net). W=68 stays conflict-free
(1.00×) but saves only 2,048 B — no tier change for either kernel, so it is not a lever either. The only
widths with a tier change are those that hit the 8×/2× wall.

Two honest limits:
1. **Transfer assumption.** The model was fit on one kernel, two measured points. The row-64 access maps are
   ISA-verified, but the 8× → −50.6% magnitude transfer to gemm/gdn is a model assumption, not a measurement.
2. **No measurement exists here.** The emulator has no bank-conflict counter and no meaningful cycles; the
   compile report's occupancy model has no bank-conflict term. Rows 63/65 of `docs/50` stand: the direction is
   settled (same mechanism, same calibration, worse-or-equal access pattern), the magnitude and the net
   (contention vs +2 subgroups vs the ±2–6% instruction deltas) are **card-only**.

### To settle it (the card window)

1. Apply `work/row64/patch_w64.py` (kernel-scoped: gemm 27,648→24,576 / gdn 36,864→32,768; the patch is
   fail-closed on any out-of-range 72/144 match).
2. Rebuild, run the 2K probe (1.5 s) → the 12K cold (9 s) probe tier (`tools/c2/apu-test-tiers-20261206`),
   same harness as the lds lane's gu −50.6% measurement; record the tok/s delta per kernel bucket.
3. Read: refuted-in-class (≈ −45…−55%) → padding load-bearing, drop the window; neutral → the model's
   transfer assumption is wrong, and the occupancy gain is real.

## Artifacts

```
records/evidence.json              all numbers, keyed
work/row64/patch_w64.py            the W=64 kernel-scoped patch (fail-closed)
work/row64/bank_model64.py         calibrated bank model, 5 widths × 3 classes
work/row64/gemm_spec.py            deterministic gemm emulator spec (seed 20261210)
work/row64/run_one.sh              bridge run + counter extraction
work/row64/{base,variant}.{gemm,gdn}.isa / .report.json / .hsaco
work/row64/variant.llm.sha         sha of the patched program (regenerable: patch_w64.py + program c8ab834b…)
work/row64/gemm-input-sha.txt      input hashes (x 03d399e0…, scales 6cdf56c9…, w 69ac8850…)
work/row64/run-raws.sha256         gdn/gu-hoist emulator workdir raws (kept as manifests; blobs dropped)
work/row64/gemm-base/ gemm-w64/    gemm emulator workdirs, complete (incl. byte-identical y pair)
work/smoke-s2-raws.sha256          L1 gu smoke workdir raws (manifest; blobs dropped)
work/compile/{base,hoistwr}.g_moe_ggu…{.hsaco,.report.json}   L1 gu compile pair
work/l1/                           chain harness copy, compile dirs (hsaco+sha), both arms' specs/logs
work/l1/chain-raws.sha256          158-compared-file manifest (chain raw blobs dropped; specs+logs kept)
work/records/chain-record.json     both arms' verdicts (2026-12-10T20:08:55Z)
counter/*.counters.json            all five emulator runs
```

## Friction

- **`moe_chain.py` CLI vs its own docstring** — the docstring says `<workdir> [F1|F2|both]` but the harness
  parses positional `workdir, fixture[, controls]` with no validation of `argv[1]`. Running it with what
  looked like flags made `workdir="--base"` (a relative path) and it **overwrote the lds lane's committed
  `records/chain-record.json`** (the record path is hard-coded to `HERE/../records`). Restored via
  `git checkout`; the lane record was safe only because the worktree was clean before the run. Recommend:
  an env override for the record dir and a fail-on-unrecognized-first-arg guard.
- **`/home/user/tmp` vs `/home/austinsr/tmp`** — the base chain compile dir is
  `/home/austinsr/tmp/moe-chain/compile1151`; a path in the dispatch notes was off by one user. The first
  chain arms REFUSE'd in 3 s (missing dir) before the mismatch was caught.
- **The bridge requires rw output files to pre-exist** (`error=input_file_missing file=y.raw`, rc=4) —
  the spec's rw buffers must be pre-created, not just declared.
- **gfx1151 objdump listings** — 12-digit hex addresses, and the space before `//` drops out when operands
  reach column 80; a strict line parser silently loses `v_wmma` sites (a first loop scan reported 0). The
  instr lane's `tools/isa-decode.py` repair is the right long-term fix.
- **Compile report schema drift** — the brief described `vgpr_count/sgpr_count` dicts and an occupancy block;
  the current schema (version 0) has `target_resources.{scalar,vector}.final.register_count` (ints) and
  `target_resources.residency.unique_limiting_resource.{reduction_units_to_next_better_tier,next_worse}`.
  The gu-lane extraction snippet is from an older schema.
