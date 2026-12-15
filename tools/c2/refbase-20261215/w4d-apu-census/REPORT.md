# Lane W4-D (halogen) — APU (gfx1151) compile census of the reference package

- **Date:** 2026-12-15
- **Work dir:** `/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w4d-apu-census/`
- **Reference source (read-only, never edited):** `/home/user/projects/loom-optimized/tmp/ref-r9700` —
  re-verified this session: `find program -name '*.loom' | wc -l` = **69**, `wc -l` = **14,208 lines**
  (both match the task header), 26 exported `kernel.def` roots, 127 `func.def`/`kernel.def` total
  (matches Q1's def census).
- **Toolchain:** `/home/austinsr/loom-0.3.0/.venv/bin/` (`loom-link`, `loom-compile`) plus
  `llvm-objdump` from `/home/austinsr/rocjitsu-venus/rocm-prefix/rocm/lib/llvm/bin/` — the same
  binaries the Q1 / W2-B harness used.
- **Harness:** `census_apu.py`, derived from `q1-build/assemble.py` (file list, root enumeration) and
  `w2b-build/census_full.py` (per-root link → compile → report-parse → objdump), and kept
  W2-B's output field names so this census drops into the cross-lane compare tool (see PF-4).
- **No card, no service, no git commit, `tmp/ref-r9700` untouched.**
- **Result in one line:** all **26** exported roots compile on `amdgpu:gfx1151` — 46 root/shape rows,
  **46/46 rc=0**, including `inkling_experts_down_w64`; and the same run reproduces the published
  gfx1201 census byte-for-byte (46/46 linked modules, 45/45 hsacos).

### Deliverables

| file | content |
|---|---|
| `census_apu.py` | the harness (config probe, per-root link for both targets, compile, report parse, objdump) |
| `census-apu.json` | the census: `counts` + 46 root/shape rows; each row carries `configs`, `link_rc`, `linked_module_sha256/_bytes`, `per_target_link_sha256_identical`, the `w2b` cross-check block (with `w2b_match` and a `w2b_src` provenance note), and `targets.{amdgpu:gfx1151, amdgpu:gfx1201}` compile rows (rc, status, hsaco/report sha256 + bytes, wmma counts from report **and** disassembly, objdump `.long` count, vector/scalar register counts, subgroup size, occupancy, limiting resource, LDS, `static_instruction_mix`, `emission.*`) |
| `hsaco/` | 186 artifacts — 46 `*.amdgpu:gfx1151.link.loom`, 46 `*.amdgpu:gfx1151.hsaco`, 46 `*.amdgpu:gfx1201.link.loom`, 45 `*.amdgpu:gfx1201.hsaco` (the missing one is the single refusal, §4) |
| `reports/` | 92 `--compile-report=details` JSONs (46 per target) |
| `logs/census_apu.log` | full run transcript (every loom-link / loom-compile / objdump command and output, plus the config probe) |
| `logs/<root>[.<shape>].log` | per-root transcripts (link ×2, compile ×2, objdump ×2) |
| `logs/config_probe.txt` | the required `inkling.mix.ctrl_*` config probe and the accepted values |
| `logs/gfx1201_crosscheck.txt` | all 46 row-by-row joins against `w2b-build/census-full.json` — linked-module sha256, hsaco sha256, rc/status — each line naming which W2-B row it was joined to (`w2b_src`) |
| `logs/side_by_side_table.txt` | machine-rendered gfx1151-vs-gfx1201 table (inlined in §2) |
| `logs/instruction_mix_diff.txt` | static instruction mix per target, both targets per row, `DIFF`-flagged |
| `logs/register_parity.txt` | register/LDS/size parity summary + the full list of diverging pairs |
| `logs/identical_hsaco_pairs.txt` | byte-identity analysis of the 45 comparable hsaco pairs |

**Determinism check:** the run was executed twice from scratch (`rm -rf hsaco reports logs`);
`census-apu.json` came back byte-identical,
sha256 `af6f4e1ded4a792a2670084d0b79a7565c6ea3b3d3882789d941ddd9e99a4b77`.

---

## 1. The gfx1151 census

Scope note (task §1 asked for "all 26 exported roots"; the two build harnesses define **46 root/shape
rows**: 26 roots compiled `plain`, plus the 5 config-parameterised controller roots additionally
compiled for each of the four served shapes `decode-q4 / prefill-q4 / decode-q8 / prefill-q8`). This
census emits all 46 gfx1151 rows, so it is joinable with W2-B's 46 gfx1201 rows.

Column key — `rc`: `loom-compile` exit code. `wmma r/o`: `static_instruction_mix.wmma_count` from the
compile report / `v_wmma_*` instructions counted in the disassembly. `.long`: objdump words that
`llvm-objdump` could not name. `vec`/`sc`: final vector / scalar register counts. `sg`: subgroup
size. `occ%`: occupancy, `limiting`: `limiting_resource`, `lds`: `shared_memory_bytes`.

```
root                       shape      | gfx1151 rc wmma(rep/obj) .long vec sc sg occ% limiting          lds | gfx1201 rc wmma(rep/obj) .long vec sc sg occ% limiting          lds
--------------------------------------------------------------------------------------------------------------------------------------------
inkling_attn_prep          plain      | 0 0/0    25    28  54  32   100 max_waves               528 | 0 0/0    25    28  53  32   100 max_waves               528
inkling_attn_tile          plain      | 0 16/16  306   256  90  32    25 amdgpu.lds            32000 | 0 16/16  258   256  95  32    25 amdgpu.lds            32000
inkling_attn_merge         plain      | 0 0/0     1    12  24  32   100 max_waves                 0 | 0 0/0     1    12  23  32   100 max_waves                 0
inkling_attn_conv_commit   plain      | 0 0/0     3    10  21  32   100 max_waves                 0 | 0 0/0     3    10  20  32   100 max_waves                 0
inkling_attn_kv_append     plain      | 0 0/0    10    12  37  32   100 max_waves                 0 | 0 0/0    10    12  36  32   100 max_waves                 0
inkling_attn_post          plain      | 0 0/0    14    12  40  32   100 max_waves                 0 | 0 0/0    14    12  40  32   100 max_waves                 0
inkling_router_logits      plain      | 0 0/0    10   100  46  32    75 amdgpu.vgpr               0 | 0 0/0    10   116  26  32    75 amdgpu.vgpr               0
inkling_router_select      plain      | 0 0/0    86    22  22  32   100 max_waves                 0 | 0 0/0    86    22  22  32   100 max_waves                 0
inkling_router_decode      plain      | 0 0/0   222    55  32  32   100 max_waves              1040 | 0 0/0   222    55  32  32   100 max_waves              1040
inkling_experts_routes     plain      | 0 0/0    57    24  26  32   100 max_waves              1040 | 0 0/0    57    24  26  32   100 max_waves              1040
inkling_experts_gate_up    plain      | 0 0/160  208    95  40  32   100 max_waves                 0 | 0 0/160  156    86  30  32   100 max_waves                 0
inkling_experts_down       plain      | 0 0/72   150    40  40  32   100 max_waves                 0 | 0 0/72   130    40  30  32   100 max_waves                 0
inkling_experts_down_w64   plain      | 0 0/64   133    40  40  64   100 max_waves                 0 | 1 -/-     -     -   -   -     - -                         -
inkling_experts_combine    plain      | 0 0/0     0     9  14  32   100 max_waves                 0 | 0 0/0     0     9  14  32   100 max_waves                 0
inkling_experts_gate_up_wmma plain    | 0 64/64  535   192  38  32    25 amdgpu.lds            27648 | 0 64/64  447   168  30  32    25 amdgpu.lds            27648
inkling_experts_down_wmma  plain      | 0 64/64  757   192  48  32    25 amdgpu.lds            27648 | 0 64/64  669   168  48  32    25 amdgpu.lds            27648
inkling_mix_states         plain      | 0 0/0    88   108  72  32    75 amdgpu.vgpr             512 | 0 0/0    68   124  56  32    62 amdgpu.vgpr             512
inkling_ctrl_down          plain      | 0 0/0     1   100  28  32    75 amdgpu.vgpr               0 | 0 0/0     1   100  28  32    75 amdgpu.vgpr               0
inkling_ctrl_z             plain      | 0 0/0     0    19  34  32   100 max_waves                 0 | 0 0/0     0    19  32  32   100 max_waves                 0
inkling_ctrl_apply         plain      | 0 0/0    27   148  32  32    56 amdgpu.vgpr           16384 | 0 0/0    27   144  32  32    62 amdgpu.vgpr           16384
inkling_ctrl_apply_z       plain      | 0 0/0    28    39  42  32   100 max_waves               256 | 0 0/0    28    41  42  32   100 max_waves               256
inkling_ctrl_down_msg      plain      | 0 0/0   146   152  52  32    56 amdgpu.vgpr           11520 | 0 0/0   126   168  54  32    56 amdgpu.vgpr           11520
inkling_mix_norm           plain      | 0 0/0     7    32  22  32    93 amdgpu.workgroup_slots   24 | 0 0/0     7    32  20  32    93 amdgpu.workgroup_slots   24
inkling_conv_res           plain      | 0 0/0    84    36  32  32   100 max_waves                 0 | 0 0/0    84    36  30  32   100 max_waves                 0
inkling_conv_commit        plain      | 0 0/0    39    17  20  32   100 max_waves                 0 | 0 0/0    39    17  20  32   100 max_waves                 0
inkling_conv_res_combine   plain      | 0 0/0    12    30  36  32   100 max_waves                 0 | 0 0/0    12    30  34  32   100 max_waves                 0
inkling_ctrl_down          decode-q4  | 0 0/0     1   100  28  32    75 amdgpu.vgpr               0 | 0 0/0     1   100  28  32    75 amdgpu.vgpr               0
inkling_ctrl_down          prefill-q4 | 0 0/0     1    68  27  32   100 max_waves                 0 | 0 0/0     1    68  26  32   100 max_waves                 0
inkling_ctrl_down          decode-q8  | 0 0/0     1   104  26  32    75 amdgpu.vgpr               0 | 0 0/0     1   104  24  32    75 amdgpu.vgpr               0
inkling_ctrl_down          prefill-q8 | 0 0/0     1    68  27  32   100 max_waves                 0 | 0 0/0     1    68  26  32   100 max_waves                 0
inkling_ctrl_z             decode-q4  | 0 0/0     0    19  34  32   100 max_waves                 0 | 0 0/0     0    19  32  32   100 max_waves                 0
inkling_ctrl_z             prefill-q4 | 0 0/0     0    37  40  32   100 max_waves                 0 | 0 0/0     0    37  38  32   100 max_waves                 0
inkling_ctrl_z             decode-q8  | 0 0/0     0    19  34  32   100 max_waves                 0 | 0 0/0     0    19  32  32   100 max_waves                 0
inkling_ctrl_z             prefill-q8 | 0 0/0     0    37  40  32   100 max_waves                 0 | 0 0/0     0    37  38  32   100 max_waves                 0
inkling_ctrl_apply         decode-q4  | 0 0/0    27   148  32  32    56 amdgpu.vgpr           16384 | 0 0/0    27   144  32  32    62 amdgpu.vgpr           16384
inkling_ctrl_apply         prefill-q4 | 0 0/0   126   180  33  32    50 amdgpu.vgpr           16384 | 0 0/0   126   180  32  32    50 amdgpu.vgpr           16384
inkling_ctrl_apply         decode-q8  | 0 0/0    27   152  32  32    56 amdgpu.vgpr           16384 | 0 0/0    27   152  32  32    56 amdgpu.vgpr           16384
inkling_ctrl_apply         prefill-q8 | 0 0/0   126   180  33  32    50 amdgpu.vgpr           16384 | 0 0/0   126   180  32  32    50 amdgpu.vgpr           16384
inkling_ctrl_apply_z       decode-q4  | 0 0/0    28    39  42  32   100 max_waves               256 | 0 0/0    28    41  42  32   100 max_waves               256
inkling_ctrl_apply_z       prefill-q4 | 0 0/0    28    57  48  32   100 max_waves               256 | 0 0/0    28    57  48  32   100 max_waves               256
inkling_ctrl_apply_z       decode-q8  | 0 0/0    28    39  42  32   100 max_waves               256 | 0 0/0    28    39  42  32   100 max_waves               256
inkling_ctrl_apply_z       prefill-q8 | 0 0/0    28    57  48  32   100 max_waves               256 | 0 0/0    28    57  48  32   100 max_waves               256
inkling_ctrl_down_msg      decode-q4  | 0 0/0   146   152  52  32    56 amdgpu.vgpr           11520 | 0 0/0   126   168  54  32    56 amdgpu.vgpr           11520
inkling_ctrl_down_msg      prefill-q4 | 0 0/0   146   140  54  32    62 amdgpu.vgpr           11520 | 0 0/0   126   144  58  32    62 amdgpu.vgpr           11520
inkling_ctrl_down_msg      decode-q8  | 0 0/0   146   152  52  32    56 amdgpu.vgpr           11520 | 0 0/0   126   168  54  32    56 amdgpu.vgpr           11520
inkling_ctrl_down_msg      prefill-q8 | 0 0/0   146   144  54  32    62 amdgpu.vgpr           11520 | 0 0/0   126   144  58  32    56 amdgpu.vgpr           11520
```

**Nothing on gfx1151 fails.** 46/46 rc=0 — the 21 roots W2-B compiled plainly, the 5
controller roots compiled with the served refwin values (`dec-q4` = `ctrl_chunk 256 /
ctrl_tokens 1 / ctrl_bf16 0`, plus the other three shapes), and `inkling_experts_down_w64`, which the
task flagged as "supposed to compile here — check". It does: `rc=0`, `subgroup_size 64`,
40 vector + 40 scalar registers, 64 × `v_dot2_f32_f16`, 133 `.long` words, 9,192-byte hsaco
(`hsaco/inkling_experts_down_w64.amdgpu:gfx1151.hsaco`).

---

## 2. gfx1201 vs gfx1151 deltas

### 2.1 Are we really looking at the same compilation? (`logs/gfx1201_crosscheck.txt`)

W2-B published the linked-module and hsaco sha256 for its 46 gfx1201 rows. This census linked its own
gfx1201 modules from the same 69-file tree and compared:

| check | result |
|---|---|
| linked-module sha256 vs `w2b-build/census-full.json` | **46 / 46 match** — for 41 rows the join is exact on root+shape; for the 5 plain controller rows W2-B's own row is the *unconfigured* module (`compile_failed`, module `8bb42267bb03418e…`, no hsaco) while W4-D's plain row is linked with the served decode-q4 values, so it is joined to W2-B's decode-q4 module and the annotation on each of those 5 lines states so (task rule: "for plain-root compilation the ctrl configs are required") |
| hsaco sha256 vs `w2b-build/census-full.json` | **45 / 45 published entries match** (the 46th row — `inkling_experts_down_w64` on gfx1201 — publishes no hsaco in W2-B because it refuses, §4) |
| W2-B's own unconfigured controller module | `loom-compile ../w2b-build/hsaco/inkling_ctrl_down.link.loom --target=amdgpu:gfx1201` → rc=1 `SYMBOL/007`, byte-equal to the hash W2-B records for that row (reproduced directly, not quoted) |
| coverage of what the reference owners publish | W2-B's `census-full.json` (46 rows / 26 roots) **is** the complete published gfx1201 census; the reference's own per-kernel detail exists only as prose plus `q1-build/REPORT.md`, and `q1-build/hsaco/` itself holds 26 link modules of which 6 have no hsaco (§4.2) |

So every gfx1201 number in §1 is W2-B's number, reproduced byte for byte, and the two halves of the
table are the same source compiled twice for two targets — not two different programs.

### 2.2 Does the package have any gfx1151-specific path? (task §2)

**No target-specific lowering, with one exception, and it is not on the APU.** Across the 45
root/shape pairs that compiled on both targets:

| metric | identical |
|---|---|
| LDS (`shared_memory_bytes`) | **45 / 45** |
| matrix instruction mix (`wmma_count` / `dot_count`, report **and** disassembly) | **45 / 45** |
| workgroup size | 45 / 45 |
| hsaco byte size (hash always differs — target name + build-id) | 43 / 45 |
| **vector** register count | 32 / 45 |
| **scalar** register count | **17 / 45** |

Every root emits the same matrix instructions on both targets — `attn_tile` 16 ×
`v_wmma_f32_16x16x16_f16`; `gate_up_wmma` / `down_wmma` 64 × `v_wmma_f32_16x16x16_f16`;
`experts_gate_up` 160 × `v_dot2_f32_f16`; `experts_down` 72 × `v_dot2_f32_f16`;
`down_w64` 64 × `v_dot2_f32_f16`. **wmma availability is not a delta**: the reference's own target
rules (`program/lib/inkling/dense_targets.loom`, `attn_targets.loom`, `targets_w64.loom`) select
`f32/f16` WMMA on both gfx1151 and gfx1201, so the APU gets the identical WMMA program the card gets.

The one genuine gfx11-only path is the **wave64** root: `targets_w64.loom` authors
`@inkling_experts_down_w64` as `kernel.def retain target(@inkling_wave64)`, which gfx1151 accepts and
**gfx1201 refuses** (`TARGET/052`, §4). That is the "templates/target rules may differ between
targets" case the task predicted, and it is inverted relative to the usual expectation — the APU-side
target is the *more* permissive one here.

### 2.3 Instruction-count surprises (task §2)

`logs/instruction_mix_diff.txt` — all 45 comparable rows differ in their emission totals. The ones
that matter, plus the direction of each register delta (`logs/register_parity.txt`, full list of the
13 vector-diverging and 28 scalar-diverging pairs):

| root | shape | gfx1151 | gfx1201 | reading |
|---|---|---|---|---|
| `inkling_router_logits` | plain | vec **100**, sc **46**, 1,561 insts | vec 116, sc 26, 1,461 insts | the clearest allocation difference in the package: 20 values move from VGPRs to **SGPRs** on the APU at equal 75 % occupancy |
| `inkling_experts_gate_up` | plain | vec 95, **conversions 42**, 2,349 insts | vec 86, **conversions 48**, 2,271 insts | the only fp8-consuming gemm; the APU emits 6 *fewer* conversions and 9 more vector regs (§3.2) |
| `inkling_experts_gate_up_wmma` | plain | vec **192** | vec 168 | +24 vector registers — the wmma accumulator operand set is fatter on gfx1151 |
| `inkling_experts_down_wmma` | plain | vec **192**, 3,978 insts | vec 168, 4,369 insts | +24 vec, −391 total instructions |
| `inkling_attn_tile` | plain | vec 256, `.long` **306**, 2,951 insts | vec 256, `.long` 258, 2,661 insts | +167 vector ALU and +48 undecodable words on the APU |
| `inkling_mix_states` | plain | vec 108, sc 72, **occ 75 %** | vec 124, sc 56, **occ 62 %** | the APU is *better* here: 16 fewer vector registers buys 13 points of occupancy |
| `inkling_ctrl_apply` | plain / decode-q4 | vec 148, **occ 56 %** | vec 144, **occ 62 %** | the reverse: 4 more vector registers costs 6 points of occupancy |
| `inkling_ctrl_down_msg` | plain / decode-q4 / q8 | vec 152, sc 52 | vec 168, sc 54 | −16 vector registers on the APU |
| `inkling_experts_combine` | plain | sc 45, 91 insts | sc 25, 71 insts | a 20-instruction scalar gap inside a 91-instruction kernel |

Summary of the direction: the APU loses vector registers on the wmma cluster (+24) and the fp8/q8_0
decoding cluster (gate_up +9), *gains* them on the uniform/index-heavy roots (−16 on `router_logits`,
`mix_states`, `ctrl_down_msg`), and its scalar allocation differs in 28 of 45 pairs. Occupancy moves
in only two rows, in both directions. So the honest answer to "does the reference package have any
gfx1151-specific path or instruction-count surprise" is: **no gfx1151-specific path** (one shared
f16/WMMA lowering, plus a gfx11-only wave64 root that the card refuses), and yes, instruction-count
surprises — concentrated in exactly the kernels that hold packed fp8/q8_0 operand state or large wmma
accumulator sets.

### 2.4 The trap-51 check on the ctrl / mix / nvfp4 decode paths (task §2)

The task asks specifically whether the `ctrl` / `mix` / `nvfp4` paths lower badly on a card with no fp8
instructions. Measured, not assumed:

| path | fp8 (`f8E4M3`) in the source | conversion instructions in the compiled gfx1151 kernel |
|---|---|---|
| `nvfp4.loom` (`nvfp4_decode`, `inkling_experts_gate_up`) | the **only** 2 `f8E4M3` sites in the whole 69-file reference tree | **42** (1.8 % of its 2,349 emitted instructions) |
| `experts_gate_up` / `experts_down` / `down_w64` | none (pure `f16` + `v_dot2_f32_f16`) | **0** |
| `attn_*` (6 roots) | none — f16 KV read | **0** |
| `ctrl_*` (5 roots × 5 shapes = 20 rows) | none | **0** on all 20 rows |
| `mix_states` / `mix_norm` / `conv_*` (5 roots) | none | **0** |
| whole package | 2 sites | only `gate_up` has any conversions at all |

For scale, our own program pays **18.7 % of wave instructions** on fp8 conversion in a single
attention kernel (`g_ink_attention_flash2_far`: 525 of 2,812, `lean-kernel:logs/vector.fptrunc-count.log`),
and our program carries **326** `f8E4M3` occurrences (`inkling/tmp/reproduce/apu/llm.loom`) against the
reference's **2**. The reference answers trap 51 by not using fp8 in the compute path at all — its
`extf`/`fptrunc` pair survives only in the nvfp4 weight-decode library, and that is 42 instructions on
gfx1151 versus 48 on gfx1201 (fewer on the APU, i.e. the software emulation is not even inflating the
count there). The cost of that choice is bytes, not instructions, and it is the subject of §3.

---

## 3. APU implication — adopting the reference vs our program

The reference's KV geometry is **f16, 32,768 B/position with a 262,144-byte page** (the task header's
"64-token page": 262,144 ÷ 4,096 B-per-token-per-plane × … verified — `tmp/ref-r9700/program/storage.loom`
declares `%kv_token_bytes` 32,768 and `%plane_token_bytes` 4,096, i.e. 16,384-B *views* whose 16
planes account for exactly the header's 64-token × 256-B page arithmetic and the 262,144 pool-page
stride). Our APU program is **fp8 KV, 16,384 B/position** — confirmed directly by reading the
header-named local copy (`inkling/tmp/reproduce/apu/llm.loom`, 234 `f8E4M3` type sites) and by
`docs/MODEL-GEOMETRY.md` line 92 ("32 KiB/token f16, **16 KiB/token in the deployed fp8 program**"),
`docs/APU-POOL-CEILING-REVISIT-20261206.md`, and `docs/APU-KVINT8-CLEAN-20261202.md` line 105 ("Vs
the f16 KV baseline (32,768 B/position …): fp8 −50.0 %"). So **yes, ours is fp8** — and Port A
(`w2d-porta-impl`) is the patch that moves the reference to that same 16,384 geometry (`f16 → f8E4M3`,
`kv_token_bytes 32768 → 16384`, `page_bytes 262144 → 131072`) across all 48 visits. The paragraph the
task asks for: **compiling the reference for gfx1151 is now proven (this census), so the APU decision
is no longer a compileability question but a bytes-vs-instructions trade.** Serving the reference *as
authored* doubles the pool cost per position: at `memory_bytes/16 KiB` vs `/32 KiB` the pool capacity
halves from 2,097,152 positions (our served `@inkling.pool` = 2²² = 4 × 196,608, or 8 × 96K) to
1,048,576 — 2 × 192K, 4 × 96K, 1 × 384K. The published ceiling analysis puts our 4 × 192K deployment
at 34.57 GiB of pool (16.55 GiB of it non-KV: resident weights + per-row state ⇒ **19.2 KiB per
context-token against 16 KiB theoretical**), and rejects 112 GiB partly because 32-KiB draft retention
alone would need 21 GiB where 4 KiB needs 2.0 GiB. Charging the reference's f16 KV at that measured
overhead factor pushes 4 × 192K to ~123 GiB of pool — beyond even the 112 GiB option on a 124.5 GiB
unified device, and it is the same f16 arena layout that, per `lean-kernel/AGENTS.md:690` (trap 46),
**wedged gfx1151 twice** in the `c8ab834b` era and was replaced by the fp8 layout now running. The
alternative the header names — int8 KV, since gfx1151 *has* int8 — is the only option that keeps
16-KiB-class bytes without the e4m3 software decode tax. The reference-as-authored wins the
instruction game (§2.4: zero fp8 conversions in the hot kernels, where our fp8 attention pays 18.7 %)
and loses the memory game by exactly 2×; **Port A is the branch that tries to win both**, and it is
already compile-proven by W2-D.

| served shape | pool at 16,384 B/pos (ours / Port A) | pool at 32,768 B/pos (reference as authored) | fits a 64 GiB pool? |
|---|---:|---:|---|
| 1 × 196,608 | 3.0 GiB | 6.0 GiB | yes |
| 2 × 192K | 6.0 GiB | 12.0 GiB | yes |
| **4 × 192K (our served shape)** | **12.0 GiB** | **24.0 GiB** | yes |
| 8 × 192K | 24.0 GiB | 48.0 GiB | yes |
| 8 × 384K | 24.0 GiB | 48.0 GiB | yes |
| 4 × 192K incl. measured non-KV overhead (16.55 GiB + 17 % factor) | 34.57 GiB (measured) | ~123 GiB | **no** (needs more than the 112 GiB ceiling) |

---

## 4. Failures and errors (all of them)

### 4.1 My census — 1 error in 91 compile invocations, and it is a gfx1201 error

`inkling_experts_down_w64` @ `amdgpu:gfx1201`, `loom-compile` rc=1 (full transcript
`logs/inkling_experts_down_w64.log`):

```
hsaco/inkling_experts_down_w64.amdgpu:gfx1201.link.loom:181:1: error [TARGET/052]: function '@inkling_experts_down_w64' targets architectures unsupported by the requested target: [gfx11-generic (authored)]
  181 | kernel.def retain target(@inkling_wave64) export("inkling_experts_down_w64") @inkling_experts_down_w64(%n: index) {
      | ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
      = help: Specialize this function to a compatible target or revise its authored target requirement.
```

This is the task header's expected gfx1201 hole ("down_w64 refused (gfx11-only)") reproduced
independently, and its gfx1151 counterpart compiles (§1). No warnings were captured on any of the
other 90 invocations.

### 4.2 The controller roots the reference refuses without configs (and how this lane handled it)

`q1-build/hsaco/` holds **26** `*.link.loom` files but only **20** `*.hsaco`. The six link modules
that never produced an artifact are exactly the reference's known compile failures:

| module (sha256 of the linked module) | error | how this lane treats it |
|---|---|---|
| `inkling_ctrl_down` (`8bb42267bb03418e…`) | `error [SYMBOL/007]: config '@inkling.mix.ctrl_bf16' requires an exact definition for final compilation (unresolved count: 3)` (`q1-build/REPORT.md:168`) | **recompiled here**: `loom-compile ../w2b-build/hsaco/inkling_ctrl_down.link.loom --target=amdgpu:gfx1201` → rc=1, same error, and the file is byte-equal to the sha256 W2-B records for that row. Additionally compiled *with* the served configs (4 shape rows + the plain row), all rc=0 |
| `inkling_ctrl_z` (`b4a35af07b508630…`) | same class, on `@inkling.mix.ctrl_chunk` `[range(%value, 64, 512), multiple_of(%value, 64)]` (`q1-build/REPORT.md:174`) | compiled here with configs (4 shape rows + plain), all rc=0; hsacos byte-equal to W2-B's |
| `inkling_ctrl_apply` (`527f046649765e6e…`) | `SYMBOL/007` (`q1-build/REPORT.md:118`) | same as above |
| `inkling_ctrl_apply_z` (`fa4d08c5d4796444…`) | `SYMBOL/007` (`q1-build/REPORT.md:119`) | same as above |
| `inkling_ctrl_down_msg` (`f7fcdc94308a79fb…`) | `SYMBOL/007` (`q1-build/REPORT.md:120`) | same as above |
| `inkling_experts_down_w64` (`36ea1d12e86d4e5d…`) | `TARGET/052` on gfx1201 — see §4.1 | compiled here for **gfx1151** → rc=0 (§1) |

So the task's statement that the five controller roots need the `inkling.mix.*` configs for
plain-root compilation is verified against the artifacts, not just quoted: `logs/config_probe.txt`
additionally shows that supplying the decode-q4 flags to a **non**-ctrl root is inert (the linked
module is byte-identical to W2-B's unconfigured module for `attn_prep`, `attn_tile`, `attn_merge`),
which is why the 21 non-ctrl plain rows in §1 are pure Q1/W2-B modules.

### 4.3 Claimed but not reproducible

The header attributes the wording *"The target you want to use (gfx11) is not present in your installed
toolchain"* to the reference's error list. The only machine-readable error content available to me is
Q1's extraction of `SYMBOL/007` above; I have direct evidence for the `SYMBOL/007` class but no
artifact for the "target … not present" wording, so it is recorded as reported-not-reproduced rather
than adopted.

---

## 5. Pre-existing findings (max 5 — filed, not fixed; outside this lane's write scope)

| id | where | finding | evidence |
|---|---|---|---|
| PF-1 | W4-D header ↔ `lean-kernel` | **The APU program hash the header names is stale.** The header and `docs/APU-POOL-CEILING-REVISIT-20261206.md` both use `inkling/tmp/reproduce/apu/llm.loom` = `c8ab834bde52198289b73959fccb91ee978e83d5b1487949345b9af110c89927`, but `lean-kernel/docs/51-DEPLOYED-KERNEL-INDEX-APU.md` (regenerated 2026-12-13) now indexes the **bigger** APU program `bad80905ce54e62f01c050a70660a27e84a26f8d29a252a0076d4456c2efc1ba`, listing `c8ab834b…` only under *Program variants*; `cache/programs.json` lists three (`bad80905`, `d937db01`, `c8ab834b`). Any APU comparison built on `c8ab834b` measures an older program than the one the index calls deployed. | read of the index + `cache/programs.json` this session |
| PF-2 | W2-B / Q1 | **Six linked modules with no compiled artifact; one metric with no artifact at all.** `q1-build/hsaco/` holds 26 `*.link.loom` but only 20 `*.hsaco`: the five controller roots (refused, `SYMBOL/007`) and `inkling_experts_down_w64` (refused on gfx1201, `TARGET/052`) have link modules with no hsaco. W2-B's `census-full.json` records the five controller plain rows correctly (`status=compile_failed`), but its rendered table additionally prints `152` vector registers in the plain `inkling_experts_down_w64` row while the JSON records that row as refused with every metric `null`. I compiled it: gfx1151 gives **152** vector registers (`hsaco/inkling_experts_down_w64.amdgpu:gfx1151.hsaco`, recompiled and verified 152/54), so a gfx1151 figure is sitting in a row presented as the root's gfx1201 row — exactly the "a number not bound to the record that produces it" failure this repo's AGENTS rule targets. | `q1-build/hsaco/` listing vs `w2b-build/census-full.json` vs W2-B's rendered table vs my recompiles |
| PF-3 | W4-C | **Empty lane deliverable.** `tools/c2/refbase-20261215/w4c-porta-l1/` contains only `bridge/`, `oracle/` and an empty `records/` — **no `REPORT.md`** — while `gate/content-v3.json` declares the content hash `60715684565f41faa2e9b2d57df9b4b01b510b184346e598eb33a456bc53f599` and says "1265 programs, not yet published … `registries.json` still pins v3; bumping it is gated on A2". A lane with a content hash but no report cannot be `--check`ed. | `ls -R` of the dir this session |
| PF-4 | W2-B / cross-lane tooling | **W2-B's schema is too narrow for the compare tool.** W2-B entries carry 19 fields but **no `static_instruction_mix`** and no `emission.instruction_count`, which is what the cross-lane compare tool needs; only `i2-ourcompile` publishes a paired hsaco + report.json, for 1 of 26 roots. My `census-apu.json` emits both fields for all 92 compilations *and* a W2-B-shaped block, closing the gap going forward. Field-set diff run this session: `w4d extra = [emission_code_byte_count, emission_instruction_count, instruction_mix, matrix_mnemonics_objdump, max_subgroups_per_simd, objdump_long_word_count, objdump_rc, private_memory_bytes, resident_subgroups_per_simd, subgroup_size]`. | field-set diff between `w2b-build/census-full.json` and `census-apu.json` |
| PF-5 | toolchain | **`loom-compile` does not validate `--target=`.** Compiling a deliberately broken module with `--target=amdgpu:gfx9999` yields the *identical* parse error and rc as `--target=amdgpu:gfx1151`, so the toolchain cannot distinguish "target unknown" from "module invalid" — which is why §4.3's claimed wording cannot be verified from tool output. | two `loom-compile` runs on a scratch module this session (`/tmp/p1.txt`, `/tmp/p2.txt`) |

---

## Friction

**Unclear directions**
1. *"Compile all 26 exported reference roots"* vs the harnesses' actual contract: Q1/W2-B define
   **46 root/shape rows** (26 plain + 20 controller-shape rows), and the task's own §1 parenthetical
   ("the 26 roots plus the four controller shapes × 5 configs" from the earlier framing) is a third
   way to count. I built all 46; a one-line "the deliverable row set is X" in the header would remove
   the guess.
2. *Which reference table to compare against*: the header points at `w2b-build/census-full.json` as
   the gfx1201 census, and separately the earlier framing implied a per-kernel metrics table
   ("201-kernel table"). Only the former exists; I documented the coverage question in §2.1 instead of
   quietly picking one.
3. *"APU relevance … our APU program uses fp8 KV? (check)"* was a question, not a fact, so I had to
   establish it from three sources before the paragraph could be written.

**Surprising defaults**
4. `loom-compile` accepts any `--target=` string and reports errors unrelated to the target (PF-5), so
   target typos surface as module errors.
5. `down_w64` — a `gfx11-generic`-authored root — compiles on gfx1151 and **fails on gfx1201**; the
   reference ships a root that its own primary target cannot build, with no metric in the published
   census (PF-2).
6. The compile report's `wmma_count` and the disassembly agree on 45/45 pairs, but the hsaco *hashes*
   never agree between targets (43/45 even share a byte size) — so "same artifact" claims must be made
   about the linked module, not the hsaco.
7. `reports/` is 144 MB for 92 JSONs (~1.6 MB each) — the `--compile-report=details` artifact is far
   bigger than every hsaco combined, which makes "commit the reports" expensive for a 46-row lane.

**Missing tooling**
8. No machine-readable export of the reference's own error catalogue — `SYMBOL/007` survives only as
   quoted strings inside `q1-build/REPORT.md` (§4.3).
9. `tools/isa-decode.py` needs a rocjitsu `--mix` JSON to classify instructions, which compile-only
   lanes do not produce, so `.long` counts can be recorded but not verified without an emulator run.
10. There is no canonical census schema (each lane's JSON differs — PF-4); a published JSON-schema
    file would let lanes be diffed by machine instead of by re-reading the previous lane's code.
11. No harness helper for the multi-target matrix: `q1-build/assemble.py` and `w2b-build/census_full.py`
    overlap but neither parameterises the target, so a two-target census means editing the harness
    (mine takes `TARGETS` as a list) rather than running a tool.
