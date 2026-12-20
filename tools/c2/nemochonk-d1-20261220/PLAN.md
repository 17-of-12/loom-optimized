# PLAN — nemochonk-d1-20261220: Bundle A / TODO 8d90ed3f A4 — D1 CPU candidate (stage 1)

Task: build the D1 decode-side MXFP4-requantization CPU candidate from the d7abdb56 package, per
`nemochonk-0f0e1e17-bucket-20261219/PLAN-ARCHITECT-v2.md` § Design 1. CPU only: no card, no strix,
no service, no emulator run. Stage 1 = kernels + policy + view regeneration + static evidence;
stage 2 = decode variants + root wiring (gaps listed in §6).

## 1. Base identity (fail-closed chain, `tools/stage_tree.sh`)

- base tree: published 0f0e1e17 program tree (79 .loom), programs_sha256
  `95ec268597e2466174024b4f1230ff37ba0afa537856e63ebfefcd52f9f8671b` (verified by the script).
- 6 d7abdb56-changed program files (materialized_in_package=true) overlaid from the committed
  snapshot `nemochonk-d7abdb56-rebase-20261219/upstream/gguf-loom-d7abdb56`, each sha-checked
  against `records/identity.json`.
- staged tree programs_sha256 = published d7abdb56
  `09779afaed38dacfdfcae49a3e0d0cc873075b643a9616206900961e25b640d1` (verified).
- result copied to `candidate/program`; base and snapshot never modified.

## 2. What was built

### 2.1 New kernels — `candidate/program/kernel/nc_glue_mxfp4_prep.loom` (sha 59c1e911…)

Five roots, one file; the ONLY new program file:

- `@nc_glue_copy_kern` — verbatim prefix copy of the original Q8_0 bytes into the binding prefix
  (grid 3,264 wg × 256 th × 16 B = 13,369,344 B max coverage; both IN sizes are multiples of 16).
- `@nc_glue_quant_{su,sd,lu,ld}_kern` — one workgroup per output row n, one thread per 32-elem
  block b (NB = K/32); two passes over the fetched Q8_0 block: pass 1 max |f32(d)·f32(q)| by
  bit-pattern maxui; pass 2 e = floor(log2 m) + 125, inv = 2^(3−f) from exponent bits, e2m1 codes
  by exact unsigned-int threshold chain on |t| bits ({0.5,1.5,2.5,3.5,5,7,10}, ties to the smaller
  index), sign adds 8 iff t < 0 and |t| > 0.5. Zero block → e = 0, codes 0.

Dual-format residency contract (binding = extended parameter view):

```
binding layout = [ original Q8_0 bytes, IN | MXFP4 replica, OUT−IN ]
  replica data plane at IN:        N rows × K/2  bytes, split16 (byte j = code[j] | code[j+16]<<4)
  replica scale plane at IN+DP:    N rows × K/32 bytes, 1 B E8M0 per 32-elem block
```

| kind | tensor | K | N | IN | DP | SC | OUT=view | row_in | NB |
|---|---|---|---|---|---|---|---|---|---|
| su | ffn_up_shexp | 3072 | 4096 | 13,369,344 | 6,291,456 | 393,216 | 20,054,016 | 3264 | 96 |
| sd | ffn_down_shexp | 4096 | 3072 | 13,369,344 | 6,291,456 | 393,216 | 20,054,016 | 4352 | 128 |
| lu | ffn_latent_up | 768 | 3072 | 2,506,752 | 1,179,648 | 73,728 | 3,760,128 | 816 | 24 |
| ld | ffn_latent_down | 3072 | 768 | 2,506,752 | 1,179,648 | 73,728 | 3,760,128 | 3264 | 96 |

Delta per MoE block = 2×(20,054,016−13,369,344) + 2×(3,760,128−2,506,752) = 15,876,096 B;
× 28 blocks = **+444,530,688 B/step** (plan's "+444 MB"), matching the plan's per-tensor figures
(shared 13,369,344 → 6,684,672 replica; lat 2,506,752 → 1,179,648 + 73,728 replica).

Format note: GGML MXFP4 (gguf type 39) is a 17 B block = [E8M0][16 B nibbles] per **32** elements
(16 B = 32 nibbles) — exactly the plan's "1 B per 32 elements" and the routed-up decode layout
(`dec.loom` o_sc_off 1,572,864 / cexp_off 1,671,168: data plane first, then scale plane). The glue
replica stores the same quantization decisions in separated planes (data plane, then scale plane)
instead of interleaved 17 B blocks, matching the routed decode addressing.

### 2.2 Policy patch — `candidate/program/nc_weights.loom` (`tools/patch_d1.py`, committed patcher)

- `@nc_glue_eligible(%key)`: key must start with `blk.` (bytes 0..3 = 'b','l','k','.'), digits at
  [4..6] forming N < 38, and table byte N ≠ 0. Table `@nc_w_gtbl` = 38 bytes, 1 iff N ∈ the 28-block
  MoE set {3,4,5,7,8,9,10,12,13,14,15,17,18,19,20,22,23,24,25,27,28,29,30,32,33,34,36,37}.
  blk.40 (MTP) is unrepresentable (table covers 0..37) and the helper bounds n < 38; dense blocks
  are table-0. Fail-closed: anything else keeps the untouched raw-load path.
- `@nc_glue_stage(%key, %root, %inl, %outl)`: stages the original Q8 bytes via the router-precedent
  `@input`/`@stage` pair, publishes the staged offset under config key `nc.glue_prep_input`, returns
  the enlarged binding length (su/sd: 13,369,344 → 20,054,016; lu/ld: 2,506,752 → 3,760,128).
- 10 rodata defs added (config key, table, 4 suffixes, 4 root-command names
  `nc_prep_glue_{su,sd,lu,ld}_mxfp4`); 2 helper funcs. Pre-existing `@nc_w_blk40` rodata (d7abdb56
  MTP router handling) untouched.

### 2.3 View regeneration — `nc_verify.loom` / `nc_epoch.loom` (same patcher, positional)

SSA-position-based rewrite (view sizes are shared with attention tensors — size-based replacement is
forbidden): 112 glue decls per file (28 blocks × 4 kinds), launch positions rewritten 504 (nc_verify)
/ 224 (nc_epoch), cross-checked by independent grep counts (su 112/28, sd 112/56, lu 112/56,
ld 168/84 per file). Router decls (`ffn_gate_inp`, view<3145728xi8>) untouched: 28 per file.
Patcher is idempotence-refusing (re-run on a patched tree refuses, nothing written).

## 3. Findings and fixes during the build (with the number that killed each)

1. **Plane addressing bug (real, fixed).** The first kernel draft anchored BOTH replica planes at
   `in_org + %dp` — the scale plane [in_org+DP, in_org+DP+SC) overlapped the head of the data plane
   [in_org+DP, in_org+DP+DP), and neither was anchored at the replica region start (IN). No caller
   convention fixes this: reads need base 0 (Q8 region), writes need base IN (replica), one `in_off`
   cannot serve both under any binding order (checked [Q8|replica] and [replica|Q8]: no in_off makes
   both regions correct). Fixed by `%rep_off = IN` per kind, `%in_dp = in_org + %rep_off`, and
   `%in_sc = in_dp + %dp` (scale plane after data plane). The bug was invisible to compile (types
   fine) and to the algorithm self-test (block-level only); the static address-space proof in
   `tools/check_d1_layout.py` is what now kills it.
2. **Eligibility prefix gap (fixed).** The helper's comment claimed `key == "blk.<N>.<suffix>"` but
   the code never checked bytes 0..3 — a key like `xyz.3.ffn_up_shexp.weight` would have staged.
   Added the 'b','l','k','.' compare chain; regenerated the tree deterministically (restored the 3
   patched files from the base tree — sha256_before matched bbacc395/6c244e9a/6c6b4c99 — re-applied).
3. **lint constant names (fixed).** `loom-lint` flagged `%one`/`%eight` (English numeric literals);
   renamed to `%c1v`/`%c8v` in `@nc_glue_quant_code`. lint now clean on the kernel file.
4. **loom-lint has no semantic checking power over command programs (recorded, not fixable here).**
   Negative control: a copy of nc_verify.loom with an undefined launch SSA (`%b99_su`) still lints
   rc=0 with zero output. lint is NOT evidence for the view rewrite; the patcher report +
   check_d1_layout.py are.
5. **loom-compile 0.3.0 refuses command-program roots (recorded verbatim).** `--root=@nc_verify` /
   `--root=@nc_epoch` fail with `error [COMPILE/REQUEST]: command-program roots require
   loomc_cmd_program_product_build` under every format (amdgpu-hsaco, vm, no-root). The patched
   command programs therefore cannot be compile-proved by the CLI in this SDK; the LoomC
   command-program transaction is runtime-side. A5 card window is the verdict.

## 4. Evidence chain (all commands CPU-only, venus)

| step | command | result |
|---|---|---|
| stage | `bash tools/stage_tree.sh` | STAGE_OK: 95ec2685… → 09779afa… (both program_sha verified) |
| algorithm | `python3 tools/selftest_quant_algo.py` | **201,527 blocks, 0 mismatches** vs `gguf.quants.MXFP4.quantize_blocks` (installed gguf); corpora: 200k random glue-domain, all tie thresholds ±nextafter (248), specials (7), cross-product (520), every E8M0 class e∈[101,147] (752) → `records/algo-equivalence.json` |
| patch | `python3 tools/patch_d1.py --apply` | PATCH_OK → `records/patch-report.json` (before/after sha256 per file; dry-run refused cleanly on the patched tree) |
| compile | `bash tools/static_d1.sh` | **11/11 roots rc=0** (5 new prep kernels + 6 d2p regression roots) → `records/d1-static.json` |
| layout | `python3 tools/check_d1_layout.py` | **LAYOUT_CHECK_OK** (geometry identities, address-space proof, policy table, tree provenance vs base+snapshot, decl/launch counts, algo record) |

New-kernel resource facts (0.3.0, amdgpu:gfx1151): gcopy 8 VGPR/12 SGPR; gsu/gsd/glu/gld 60 VGPR/
100 SGPR, 0 LDS, 100% occupancy (max_waves-limited), ~993 instructions — ample register headroom
for the stage-2 decode variants.

Regression: the six d2p roots recompile **byte-identical in resource facts** to the committed
`nemochonk-0f0e1e17-bucket-20261219/records/d2p-static.json` (checked field-by-field: status,
workgroup_flat, vgpr, sgpr, vgpr_peak_live, lds_bytes, private_bytes, spill_count,
instruction_count, occupancy_percent, limiting_resource → `D2P_REGRESSION_IDENTICAL`). Their source
files are byte-identical to the pinned tree (check_d1_layout.py proves per-file provenance: 80 files
= 79 base/snapshot + 1 new; the 6 d7abdb56 overlay files still carry their identity.json shas).

## 5. Claim status (vocabulary per AGENTS.md)

- Quantization algorithm: **proved_symbolic** — Python reference byte-identical to the GGML oracle
  on 201,527 blocks (artifact: records/algo-equivalence.json, selftest sha 2f31220e…). Scope: the
  block algorithm (e, codes, split16 packing); NOT the kernel's plane addressing.
- Kernel addressing/layout: **tested** statically only — range arithmetic + disjointness + coverage
  per kind in check_d1_layout.py (artifact: LAYOUT_CHECK_OK). **Not executed**: no emulator, no card.
- Kernel compilation: **tested** — 11/11 rc=0 under loom-compile 0.3.0 (artifact: records/d1-static.json,
  per-report sha256).
- View rewrite in nc_verify/nc_epoch: **tested** structurally (positional patcher + decl/launch
  counts + provenance); **unsupported** as compile-proved (SDK refuses command-program roots);
  **not_attempted** at runtime.
- End-to-end D1 behavior (prep → decode read → output equivalence): **not_attempted** — stage 2.
- Card performance: **not_attempted** — CPU-only task; A5 window is the verdict.

## 6. Stage-2 gaps (explicitly not solved here)

1. **Decode variants**: MXFP4 decode forms of `nc_t8e_moe_in_t4/t8`, `nc_t8d_shdn_latup_t8`, and the
   split lin_mt-path glue for s_dec1/s_dec4/s_dec4_nd — 500+ line fused kernels each; not written.
2. **Root commands + launch wiring**: `@nc_prep_glue_{su,sd,lu,ld}_mxfp4` command roots and the
   prep-kernel launch (config key `nc.glue_prep_input` is published by the policy but nothing
   consumes it yet); the copy-kernel launch likewise unwired.
3. **Decode LUT window**: the routed-expert decode LUT covers e ∈ [105,134] (nc_moe_mxfp4_dec.loom
   header); glue e range is [101,147] (m ∈ [2^-24, 8,319,008] from the Q8_0 domain). Stage-2 decode
   must use an exact f32-scale decode (like the q8_0 path) or widen the window. Recorded in the
   kernel header; not solved.
4. **G1 kernel tests** (ab_kernel.py vs f32/numpy reference at real shapes) need an execution
   environment — emulator or card; not attempted here.
5. **Binding/staging load semantics**: how the runtime materializes the enlarged view + staged
   input at load (LoomC transaction) is runtime-side; the policy mirrors the router precedent
   exactly, but only a card window can show the served binding.

## 7. Reproduce

```sh
cd tools/c2/nemochonk-d1-20261220
bash tools/stage_tree.sh                      # STAGE_OK (needs base + snapshot trees)
python3 tools/patch_d1.py --apply             # PATCH_OK (idempotence-refusing)
python3 tools/selftest_quant_algo.py          # 201,527 blocks, 0 mismatches
bash tools/static_d1.sh                       # 11/11 rc=0 -> records/d1-static.json
python3 tools/check_d1_layout.py              # LAYOUT_CHECK_OK
```