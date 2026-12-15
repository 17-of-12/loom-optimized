# Lane W2-B — whole-package build: 26 roots, the 5 ctrl config values, the hook generator

Date: 2026-12-15. Box: venus (build/disasm), casper read-only (staging + bundle evidence).
Package: HF `loom-fun-staging/unsloth-Inkling-2-Mini-loom-r9700` @ `7158e348b8ba2eb85852a246a1fbf39e19f328ee`,
local copy `/home/user/projects/loom-optimized/tmp/ref-r9700/` (same as Q1).
Tools: `/home/austinsr/loom-0.3.0/.venv/bin/{loom-link,loom-compile}` (hrx_loom 0.3.0),
`/home/austinsr/rocjitsu-venus/rocm-prefix/rocm/lib/llvm/bin/llvm-objdump` (AMD LLVM 22.0.0git).
Driver: `census_full.py` (sha256 `d0296163b82dc25bf84933701a206cf40b708106ed83afa445616b40aa8475c9`);
results: `census-full.json` (sha256 `22f3b325e11e0ff53faa07d28ec236b0da803a55c642b644dbea2d020b62e7b6`, 46 rows).

## 1. Ctrl config provenance

**The values are not in the package, not in the card, and not in the serving deck. They are computed and
published at runtime by `program/prepare.loom`.** Full chain, each link verified:

1. **Package declares, no defaults.** `config.decl` at `program/kernel/mix/ctrl.loom:4-6` (and
   `hooks_mix.loom:21`): `@inkling.mix.ctrl_chunk` `[range(64,512), multiple_of(64)]`,
   `@inkling.mix.ctrl_bf16` `[range(0,1)]`, `@inkling.mix.ctrl_tokens` `[range(1,64)]`. The 69-file
   package has 30 `config.def` (22 in `config.loom`, 8 in `card_defaults.loom`) — **none** is a ctrl key.
   `loom-link --print-config-schema` on the ctrl_down closure: `state="decl", required=true` for all three.
2. **Not in the deck.** refwin driver (`casper:/home/austinsr/refwin-20261214/driver.sh`) served
   `--model=/home/austinsr/ref9700-scratch/model.json --preset=chat-r9700`; the only config override in
   that card is `variants.ud-q4-k-xl.services.chat.config = {"inkling.dense_type": 0}`. The staged
   `program/config.loom` + `card_defaults.loom` on casper carry no ctrl keys (same 30 defs as the package).
3. **Source — `prepare.loom` `@config_kernels` (lines 79-93), verbatim:**

```
  %chunk_decode = scalar.constant 256 : i64
  %chunk_prefill = scalar.constant 128 : i64
  %chunk = scf.select %decode, %chunk_decode, %chunk_prefill : i64
  %chunk_key = buffer.constant utf8("inkling.mix.ctrl_chunk") : buffer
  func.call @config_i64(%stage, %chunk_key, %chunk) : (i32, buffer, i64)
  %one = scalar.constant 1 : i64
  %sixteen = scalar.constant 16 : i64
  %ctrl_tokens = scf.select %decode, %one, %sixteen : i64
  %ctrl_tokens_key = buffer.constant utf8("inkling.mix.ctrl_tokens") : buffer
  func.call @config_i64(%stage, %ctrl_tokens_key, %ctrl_tokens) : (i32, buffer, i64)
  %dense = config.get @inkling.dense_type : index
  %dense_i64 = index.cast %dense : index to i64
  %bf16_key = buffer.constant utf8("inkling.mix.ctrl_bf16") : buffer
  func.call @config_i64(%stage, %bf16_key, %dense_i64) : (i32, buffer, i64)
```

   with `%decode = scalar.cmpi ule, %tokens, 8` (stage token count ≤ 8). So per stage:
   **decode: chunk=256, tokens=1; prefill: chunk=128, tokens=16; ctrl_bf16 = dense_type** (0 for the
   Q4_K_XL variant refwin served, 1 for Q8_K_XL).
4. **Dispatch shape agrees** — `hooks_mix.loom:244` `%decode_rows = index.cmp ule, %cap, %i8`;
   `:333-340` and `:408-415`: decode_rows → `ctrl_down_msg` + `ctrl_apply_z` (the chunk=256 shape);
   else → `ctrl_down` + `ctrl_z` + `ctrl_apply` (the chunk=128 shape). `ctrl_apply` is never dispatched
   with the decode shape.
5. **Bundle ISA confirms** (refwin `ref-step.irpf`, sha256 `c8704c5e9db52e06a6da5ed2b8ea1168503833445cfbd30db10508bf2433596e`;
   118 gfx1201 code objects, 22 ctrl variants extracted to `bundle-extract/variants/`):
   - `inkling_ctrl_down` ×6: `s_lshl_b32 sN, ttmp9, 7` (chunk_start = kc·**128**) + `s_mov_b32 sN, 18`
     (chunk_x = 2304/128) → ctrl_chunk=128; 0 bf16 converts, weights loaded `global_load_b128` + `fmaak_f32` → ctrl_bf16=0.
   - `inkling_ctrl_down_msg` ×2: `s_lshl_b32 sN, ttmp9, 8` (kc·**256**) + `s_mov_b32 s21, 9` (2304/256) → ctrl_chunk=256.
   - `inkling_ctrl_apply` ×6 (sizes 13280×3, 17376×3): `v_lshlrev_b32_e32 vN, 4, vN` (first_token = tile·**16**) →
     ctrl_tokens=16; 0 bf16 converts → ctrl_bf16=0.
   - The 6 ctrl_down variants differ from each other only in a stage-shape immediate
     (`s_mov_b32 s6` ∈ {0x12000,0x24000,0x48000,0x90000,0x240000,0x480000} = 2304·{32,64,128,256,1024,2048}):
     the serve-time compiler also specializes the **runtime stage shape (cap)** — see §4.

Provenance statement (acceptance wording): the ctrl config values come from
`program/prepare.loom` `@config_kernels` (file/lines 79-93, values 256/128, 1/16, dense_type), published
per stage via `config_i64` and consumed as kernel specialization at dispatch; they are **not found
anywhere in the package, card, presets or deck** — refwin relied on the runtime prepare path, not on a
file. Quoted evidence: `logs/ctrl_provenance.txt`.

## 2. Full census (corrects/extends Q1 §4)

Command pattern per row (driver `census_full.py`, 46 jobs, no timestamps):

```
loom-link <69 files in model.json order> --root=@ROOT --mode=link --to=text [--config=k=v ...] --output=hsaco/STEM.link.loom
loom-compile hsaco/STEM.link.loom --target=amdgpu:gfx1201 --format=amdgpu-hsaco --output=hsaco/STEM.hsaco \
  --compile-report=details --compile-report-output=reports/STEM.report.json
```

The 20 plain non-ctrl rows reproduce Q1 **byte-identically** (same hsaco sha256 + same metrics;
`logs/crosscheck.txt` A: 20/20). Q1's table is correct as far as it goes; the corrections are:
(a) the 5 ctrl roots now compile with the §1 values supplied; (b) the mix-family summary "5/10 compiled"
becomes **10/10** with config supplied; (c) `inkling_experts_down_w64` remains the only non-compiling root.

| root | shape | rc | wmma | vec | sc | occ% | limiting | LDS B | vs Q1 |
|---|---|---|--:|--:|--:|--:|---|--:|---|
| inkling_attn_prep | plain | 0 | 0 | 28 | 53 | 100 | max_waves | 528 | identical |
| inkling_attn_tile | plain | 0 | 16 | 256 | 95 | 25 | amdgpu.lds | 32000 | identical |
| inkling_attn_merge | plain | 0 | 0 | 12 | 23 | 100 | max_waves | 0 | identical |
| inkling_attn_conv_commit | plain | 0 | 0 | 10 | 20 | 100 | max_waves | 0 | identical |
| inkling_attn_kv_append | plain | 0 | 0 | 12 | 36 | 100 | max_waves | 0 | identical |
| inkling_attn_post | plain | 0 | 0 | 12 | 40 | 100 | max_waves | 0 | identical |
| inkling_router_logits | plain | 0 | 0 | 116 | 26 | 75 | amdgpu.vgpr | 0 | identical |
| inkling_router_select | plain | 0 | 0 | 22 | 22 | 100 | max_waves | 0 | identical |
| inkling_router_decode | plain | 0 | 0 | 55 | 32 | 100 | max_waves | 1040 | identical |
| inkling_experts_routes | plain | 0 | 0 | 24 | 26 | 100 | max_waves | 1040 | identical |
| inkling_experts_gate_up | plain | 0 | 0 | 86 | 30 | 100 | max_waves | 0 | identical |
| inkling_experts_down | plain | 0 | 0 | 40 | 30 | 100 | max_waves | 0 | identical |
| inkling_experts_down_w64 | plain | **1** | — | — | — | — | — | — | TARGET/052 (unchanged) |
| inkling_experts_combine | plain | 0 | 0 | 9 | 14 | 100 | max_waves | 0 | identical |
| inkling_experts_gate_up_wmma | plain | 0 | 64 | 168 | 30 | 25 | amdgpu.lds | 27648 | identical |
| inkling_experts_down_wmma | plain | 0 | 64 | 168 | 48 | 25 | amdgpu.lds | 27648 | identical |
| inkling_mix_states | plain | 0 | 0 | 124 | 56 | 62 | amdgpu.vgpr | 512 | identical |
| inkling_ctrl_down | plain | **1** | — | — | — | — | — | — | SYMBOL/007 (unchanged) |
| inkling_ctrl_z | plain | **1** | — | — | — | — | — | — | SYMBOL/007 (unchanged) |
| inkling_ctrl_apply | plain | **1** | — | — | — | — | — | — | SYMBOL/007 (unchanged) |
| inkling_ctrl_apply_z | plain | **1** | — | — | — | — | — | — | SYMBOL/007 (unchanged) |
| inkling_ctrl_down_msg | plain | **1** | — | — | — | — | — | — | SYMBOL/007 (unchanged) |
| inkling_mix_norm | plain | 0 | 0 | 32 | 20 | 93 | amdgpu.workgroup_slots | 24 | identical |
| inkling_conv_res | plain | 0 | 0 | 36 | 30 | 100 | max_waves | 0 | identical |
| inkling_conv_commit | plain | 0 | 0 | 17 | 20 | 100 | max_waves | 0 | identical |
| inkling_conv_res_combine | plain | 0 | 0 | 30 | 34 | 100 | max_waves | 0 | identical |
| inkling_ctrl_down | decode-q4 (256/1/0) | 0 | 0 | 100 | 28 | 75 | amdgpu.vgpr | 0 | new |
| inkling_ctrl_down | prefill-q4 (128/16/0) | 0 | 0 | 68 | 26 | 100 | max_waves | 0 | new |
| inkling_ctrl_down | decode-q8 (256/1/1) | 0 | 0 | 104 | 24 | 75 | amdgpu.vgpr | 0 | new |
| inkling_ctrl_down | prefill-q8 (128/16/1) | 0 | 0 | 68 | 26 | 100 | max_waves | 0 | new |
| inkling_ctrl_z | decode-q4 | 0 | 0 | 19 | 32 | 100 | max_waves | 0 | new |
| inkling_ctrl_z | prefill-q4 | 0 | 0 | 37 | 38 | 100 | max_waves | 0 | new |
| inkling_ctrl_z | decode-q8 | 0 | 0 | 19 | 32 | 100 | max_waves | 0 | new |
| inkling_ctrl_z | prefill-q8 | 0 | 0 | 37 | 38 | 100 | max_waves | 0 | new |
| inkling_ctrl_apply | decode-q4 | 0 | 0 | 144 | 32 | 62 | amdgpu.vgpr | 16384 | new |
| inkling_ctrl_apply | prefill-q4 | 0 | 0 | 180 | 32 | 50 | amdgpu.vgpr | 16384 | new |
| inkling_ctrl_apply | decode-q8 | 0 | 0 | 152 | 32 | 56 | amdgpu.vgpr | 16384 | new |
| inkling_ctrl_apply | prefill-q8 | 0 | 0 | 180 | 32 | 50 | amdgpu.vgpr | 16384 | new |
| inkling_ctrl_apply_z | decode-q4 | 0 | 0 | 41 | 42 | 100 | max_waves | 256 | new |
| inkling_ctrl_apply_z | prefill-q4 | 0 | 0 | 57 | 48 | 100 | max_waves | 256 | new |
| inkling_ctrl_apply_z | decode-q8 | 0 | 0 | 39 | 42 | 100 | max_waves | 256 | new |
| inkling_ctrl_apply_z | prefill-q8 | 0 | 0 | 57 | 48 | 100 | max_waves | 256 | new |
| inkling_ctrl_down_msg | decode-q4 | 0 | 0 | 168 | 54 | 56 | amdgpu.vgpr | 11520 | new |
| inkling_ctrl_down_msg | prefill-q4 | 0 | 0 | 144 | 58 | 62 | amdgpu.vgpr | 11520 | new |
| inkling_ctrl_down_msg | decode-q8 | 0 | 0 | 168 | 54 | 56 | amdgpu.vgpr | 11520 | new |
| inkling_ctrl_down_msg | prefill-q8 | 0 | 0 | 144 | 58 | 62 | amdgpu.vgpr | 11520 | new |

Shape naming: `decode-q4` = ctrl_chunk=256/ctrl_tokens=1/ctrl_bf16=0 (the shape actually dispatched for
decode stages, Q4 variant); `prefill-q4` = 128/16/0; `*-q8` = bf16=1 (Q8_K_XL card variant; refwin did
not serve Q8 — these rows document the card's full config space, claimed `tested`-compile only).
LDS bytes match the source constants (`ctrl_apply` lds_bytes=16384, `ctrl_down_msg` lds_bytes=11520,
`ctrl_apply_z` z_bytes=256 — `program/kernel/mix/ctrl.loom`). WMMA counted two ways (objdump mnemonic
count = report `static_instruction_mix.wmma_count`) and in agreement for all 40 ok rows; all ctrl kernels
are wmma-free (0/0). Per-root sha256s, linked-module hashes and verbatim errors: `census-full.json`.

Failure classes (verbatim errors in `census-full.json` roots[].error):
- `inkling_experts_down_w64` plain: `error [TARGET/052]: function '@inkling_experts_down_w64' target
  record '@inkling_wave64' is incompatible with specialization target 'gfx1201'` — unchanged from Q1;
  authored gfx11-only, not worked around.
- 5 ctrl roots plain: `error [SYMBOL/007]: config '@inkling.mix.ctrl_*' requires an exact definition for
  final compilation (unresolved count: N)` — N=3 for ctrl_down (all three configs), N=1 for ctrl_z
  (chunk only), N=2 for ctrl_apply/apply_z/down_msg. Same class as Q1; now resolved by §1 values.

## 3. Hook generator

**`scripts/gen_hooks.py` was not found anywhere reachable.** Searched (all read-only):

- HF repo tree (api, revision main = `7158e348`): 102 files, **no `scripts/` directory** — the published
  tree carries only `program/`, `patches/`, `qualification/` and card files. (PORTING.md §8 says so
  itself: "These scripts live in the source repository, not in this tree.")
- `github.com/loom-fun/loom-skills` (tree API, 2333 files, not truncated): `scripts/` contains only
  `install_skills.py`. The starter has ~40 `gen_*.py` (gen_moe.py, gen_gemm.py, …) but **no gen_hooks.py**
  and no file matching `*hook*`.
- All other loom-fun repos (tree API): `loom-port` (1935 files — has `lib/architectures/inkling2_loop/`
  and `lib/kernels/inkling2/*.loom` kernels, but no scripts/ and no gen_hooks.py), `loom-dev` (202),
  `loom-harness` (700), `loom-bench` (1011), `gufo` (2500), `weaver` (65), `loom-gufo-extension` (63):
  no `gen_hooks`, no `publish_build`, no `ARCHITECTURE`/`CHAT_POLICY`/`TUNE_ROUTE` markers.
- The "source repository" PORTING.md refers to (docs/ARCHITECTURE.md, scripts/publish_build.py,
  scripts/gen_hooks.py) is not public.

What the generator emits is nevertheless fully characterized by its outputs in the package
(`program/dispatch/hooks_{dense,attn,mix,experts}.loom`, 17 `command.def` total):

1. Each hook is `command.def public target(@inkling_execution) @inkling_hook_<name>(%layer, %visit, %pass)`
   (the embed hook takes no args; `@inkling_hook_mix_msg` is the one hook **without** the target attr).
2. 15 of 17 share the identical 20-buffer launch signature PORTING.md §4 describes
   (`%parameters, %span_table, %token_map, %metadata, %origins, %arena, %cur, %blocks, %bank, %x, %xn,
   %small, %q, %k, %v, %r, %gate, %ab, %ob, %y`); 1 is the 5-buffer embed hook; 1 adds
   `%outputs, %residual` (22 buffers — the head hook).
3. Hooks read stage config via `config.get`: `@inkling.tokens` ×16, `@inkling.dense_type` ×7,
   `@inkling.spans` ×6, `@inkling.mix.ctrl_chunk` ×2, `@inkling.pool` ×2, `@inkling.context` ×1,
   `@inkling.capture_id` ×1 — i.e. the generator assumes exactly the config surface the package declares
   (the `@inkling.tokens`/`spans`/`context`/`pool` decls with no defaults, published by prepare).
4. Hook bodies compute buffer sizes/offsets from the config values and emit `kernel.launch @<kernel>[...]`
   lines with per-shape `scf.if` branches (e.g. `decode_rows` at hooks_mix.loom:244/333).

So: generator **not found** (stated plainly); its output ABI is the 4 facts above, readable from the
generated files themselves. If the generator is needed, it must come from the private source repo owner.

## 4. Reproducibility verdict

**A full 25/26-root compile is reproducible on venus with the §1 values supplied** — claim level
`tested` (compile-only; no card, no serve, scope: hrx_loom 0.3.0, target amdgpu:gfx1201, this package
@ 7158e348):

- 25/26 roots compile rc=0: the 20 config-free roots (byte-identical to Q1, including all three WMMA
  kernels: 16/64/64 wmma, 25% occupancy, amdgpu.lds-limited) + all 5 ctrl roots under the served
  config shapes (20/20 shape rows rc=0). The 26th, `inkling_experts_down_w64`, is authored
  `target(@inkling_wave64)` = gfx11-generic and is refused by design for gfx1201 (TARGET/052) — no
  config value changes that; it is not a config gap.
- Config-level fidelity to the served artifacts: every config-dependent constant in my ctrl compiles
  matches the refwin bundle HSACOs (ctrl_down/ctrl_z/ctrl_apply = chunk 128 shape; ctrl_down_msg/
  ctrl_apply_z = chunk 256 shape; ctrl_apply tokens ×16; zero bf16 converts for Q4). Sizes: ctrl_down
  9184 B = bundle, ctrl_z 9176 = bundle, apply_z 9192 = bundle, down_msg q4 17384 = bundle,
  ctrl_apply prefill-q4 17376 = one of the bundle's two sizes (`logs/crosscheck.txt` B).
- **Byte-identical reproduction of the served HSACOs is not possible from the package alone**, and the
  reason is now pinned: the serve-time compiler additionally specializes each kernel on the **runtime
  stage shape** (the stage's token count `cap`), baking cap-derived scalars as constants (bundle
  ctrl_down variants differ only in `s_mov_b32 s6` ∈ 2304·{32,…,2048}; serve-time ctrl_apply carries
  16× `s_mul_hi` by cap-derived magic constants my standalone does not). That shape is injected through
  the command-program launch context, not through the package config surface: `--config=inkling.tokens=…`
  at a ctrl kernel root is an unused binding (closure sha256 `d96de5ee…` identical with and without —
  the `@inkling.tokens` decl lives in the hooks files, outside the kernel-root closure). My standalone
  rows keep `%cap` as a kernel argument, hence a generic-cap specialization.
- What this means for the campaign: the per-root link+compile harness (Q1 §3) plus the three
  `--config` values per stage shape is sufficient to build every gfx1201-capable root of this package
  offline; it will not, and cannot, reproduce serve-time cap-specialized binaries bit-for-bit.

## 5. Artifacts (this dir)

| file | what | sha256 / note |
|---|---|---|
| census_full.py | driver (46 jobs, deterministic) | `d0296163b82dc25bf84933701a206cf40b708106ed83afa445616b40aa8475c9` |
| census-full.json | 46 rows: rc, wmma (2 ways), regs, occ, limiting, LDS, sha256s, verbatim errors | `22f3b325e11e0ff53faa07d28ec236b0da803a55c642b644dbea2d020b62e7b6` |
| hsaco/*.link.loom, *.hsaco, reports/*.report.json | per-row artifacts (26 plain + 20 shaped) | per-row sha256 in census-full.json |
| logs/census_full.log | run transcript (46 lines + summary) | — |
| logs/ctrl_provenance.txt | §1 evidence incl. prepare.loom verbatim block | — |
| logs/crosscheck.txt | Q1 identity check + bundle size/constant comparison | — |
| logs/artifact_hashes.txt | driver/json/PORTING.md/extracted bundle HSACO hashes | — |
| bundle-extract/*.hsaco, variants/*.hsaco(+.dis) | 29 gfx1201 code objects extracted from refwin ref-step.irpf (read-only ssh; casper temp files removed after pull) | hashes in logs/artifact_hashes.txt |
| hf-fetch/PORTING.md, README.md, REPORT.md | package docs @ 7158e348 (read-only fetch) | PORTING.md `aadb567d95df31a0…` |

Casper access: read-only ssh (driver.sh, staged model.json/config.loom/card_defaults.loom, drop-ins,
ref-step.irpf, journalctl, /opt/loom listing). No service restart, no card, staging untouched. The
only writes on casper were 22 HSACO temp files under `/tmp/w2b-bundle/` during extraction; pulled to
venus and `rm -rf`'d in the same step (verified: `ls /home/austinsr/*.hsaco` → none; /tmp dir removed).

Method notes: register counts = report `target_resources.{vector,scalar}.final.register_count`;
occupancy = `target_resources.occupancy_percent`; limiting = `target_resources.limiting_resource`;
LDS = `memory.local_bytes`. WMMA = objdump mnemonic count cross-checked against the compile report
(agreement on all 40 ok rows). No `git add`, no commit; q1-build/ untouched.

## Friction

Unclear directions:
- The task brief says "the 5 `inkling_ctrl_*` need config '@inkling.mix.ctrl_bf16' (and sibling ctrl
  configs)" as if they were deck-supplied values; they are neither in the deck nor derivable from the
  card — the real source is runtime `prepare.loom`. Brief wording could have said "values supplied by
  the program's own prepare stage".

Surprising defaults:
- `loom-link --config=k=v` silently ignores bindings whose symbol is outside the root's closure
  (rc=0, no warning) — the `inkling.tokens` binding test only became visible by comparing closure
  sha256s. A one-line "unused binding" note would save an hour.
- The serve-time compiler specializes kernels on runtime stage shape (cap) with no flag or record in
  the package saying so; recovered only from bundle ISA diffs.

Missing tooling:
- `scripts/gen_hooks.py` (and the rest of the private source-repo scripts: publish_build.py,
  make_llm_config.py, roofline_inkling.py) — not on HF, not in any public loom-fun repo.
- No tool prints "which specialization axes a kernel depends on"; had to derive it from ISA diffs.

## Pre-existing findings (max 5)

1. Q1's census stands uncorrected on its 20 ok rows (byte-identical reproduction); its two retractions
   (26 not 25 roots; ref_ok.loom not a valid flat reference) are re-confirmed here.
2. `inkling_experts_down_w64` is permanently out of scope for gfx1201 (authored gfx11 target) — the
   ceiling for this package on R9700 is 25/26 roots, not 26/26.
3. The bundle holds 6 stage-shape specializations of ctrl_down/ctrl_z/ctrl_apply (cap ∈
   {32,64,128,256,1024,2048}-derived) — any future "same HSACO" comparison against served artifacts
   must account for cap specialization or it will always diff.
4. `inkling_hook_mix_msg` lacks `target(@inkling_execution)` (the other 16 hooks have it) — worth a
   look from whoever owns hook generation, though it compiles and served fine.
5. ctrl_bf16 is hard-wired to dense_type in prepare.loom — a Q8 deployment (chat-q8 preset) changes
   ctrl kernel codegen (e.g. down_msg decode: 17384 B Q4 vs 21480 B Q8); any fp8kv/Q8 work on this
   package must re-run the ctrl rows with bf16=1.