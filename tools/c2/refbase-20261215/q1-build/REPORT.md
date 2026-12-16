# Lane Q1 — modular reference build harness + gfx1201 kernel census

Date: 2026-12-15. Box: venus. Package: HF `loom-fun-staging/unsloth-Inkling-2-Mini-loom-r9700`
@ `7158e348b8ba2eb85852a246a1fbf39e19f328ee`, local copy `/home/user/projects/loom-optimized/tmp/ref-r9700/`.
Compiler: `/home/austinsr/loom-0.3.0/.venv/bin/loom-compile` (hrx_loom 0.3.0), target `amdgpu:gfx1201`.
Toolchain disassembler: `/home/austinsr/rocjitsu-venus/rocm-prefix/rocm/lib/llvm/bin/llvm-objdump`.

## 1. What the package declares

`model.json` `programs.source`:

- `inputs`: **2** entries — `program/prepare.loom` (with `data`: `weights.loom`, `llm_config.json`)
  and `program/control/chat.loom`.
- `libraries`: **66** entries (`order.txt` is byte-equal to this list).
- Local `program/` tree: **69** `.loom` files, **14,208** lines (brief said 74 files / 7,680 lines —
  **retracted**: measured 69 / 14,208; the 69 = 2 inputs + 1 input-data (`weights.loom`) + 66 libraries).
- `weights.loom` is 121 B of Loom source (`func.def public @prepare_weight` returning 0), not a weight blob.
  `llm_config.json` is not Loom source; fetched from the pinned HF revision for inspection only
  (sha256 `39e55b11…`, see §6), it carries model geometry + chat template, **no** loom compile configs.

## 2. Assembler rule and result

`assemble.py` (this dir) — deterministic, runs from a clean shell, prints sha256:

```
$ python3 assemble.py
assembled 69 files -> /home/user/projects/loom-optimized/tools/c2/refbase-20261215/q1-build/assembled.loom
sha256 7e22189ea9e87e11638a3ec27a7f96785567e7afba50ab382d1ed7278b69df54
bytes  828221
lines  13995
R1 dropped 225, R2 dropped 61, kept 76 decl symbols
skipped non-loom data inputs: ['llm_config.json']
```

**Rule**: verbatim concatenation in `model.json` order — `prepare.loom`, `weights.loom` (the input's
`.loom` data file), `chat.loom`, then the 66 libraries in declared order — each file preceded by a
`// == file: <path> (<role>)` banner. A flat module cannot hold the modular program's cross-module
`.decl` lines, so two declared drop rules apply to top-level declaration lines only (no body text is
ever touched):

- **R1** (225 lines): a `.decl` (func/template/config/kernel/command/target) whose symbol is
  `.def`'d **of the same kind** elsewhere in the set.
- **R2** (61 lines): a later duplicate declaration of a symbol already declared (first kept); every
  merge is checked type-identical (parameter names aside) or the run aborts.

Full per-file sha256 accounting and every dropped line: `assemble.manifest.json`.
Re-run determinism: second run reproduced sha256 `7e22189e…` exactly.

## 3. The single flat file does not compile — the package is name-overloaded

`@inkling.packet_capacity` is used as a **function** (`func.def` vendor/storage.loom:43, called from
prepare.loom:138) and as a **config** (`config.decl` in head.loom:11, chat_sampler.loom:8,
spans.loom:5; `config.get` at 7 sites) — simultaneously. loom-compile's symbol table is unified
across namespaces, so no faithful flat assembly of this package exists. Verbatim (full files in
`logs/`):

`loom-compile assembled.loom --root=@inkling_attn_tile` (`logs/flat_assembled_compile.txt`):

```
assembled.loom:3406:17: error [SYMBOL/005]: symbol '@inkling.packet_capacity' is already defined
 3406 | func.def public @inkling.packet_capacity(%shapes: buffer, %shape_count: i64, %prefill: i64) {
      |                 ^^^^^^^^^^^^^^^^^^^^^^^^
  = note[first definition here]: assembled.loom:2201:13
 2201 | config.decl @inkling.packet_capacity : %value: index where [range(%value, 2, 2147483646)]
      |             ^^^^^^^^^^^^^^^^^^^^^^^^
exit=1
```

(An earlier unified-R1 variant that dropped the config decls instead fails at the use sites with
`error [SYMBOL/003]: symbol '@inkling.packet_capacity' has kind function, expected config`; the
failed run's report is kept as `logs/flat_assembled_symbol003_report.json`, status
`FAILED_PRECONDITION`.)

The SDK's own linker also refuses the whole-program merge (`logs/loomlink_merge_failure.txt`):

```
program/control/chat_sampler.loom:8:1: error [SYMBOL/013]: symbol '@inkling.packet_capacity' has incompatible contract field 'symbol interfaces'
  = note[conflicting declaration or definition]: program/prepare.loom:15:1
exit=1
```

**Working path (used for the census)**: `loom-link <69 files in model.json order> --root=@ROOT
--mode=link --to=text` materializes each root's dependency closure as one module (the overloaded
names live outside kernel closures), then `loom-compile <closure> --target=amdgpu:gfx1201
--format=amdgpu-hsaco`. Byte-deterministic: re-running link+compile for `inkling_attn_tile`
reproduced both sha256s (`sha256sum -c` OK).

## 4. Census summary — 26 exported kernel roots (brief said 25 — retracted)

`grep -c 'export("'` over `kernel.def` lines = **26**; the brief's 25 missed
`inkling_experts_down_w64` (`kernel.def target(@inkling_wave64) export("…")` — the `target(…)`
attribute precedes `export`). 20 compiled, 6 refused (§5). Full rows incl. per-root sha256s:
`census.json`. WMMA counted two ways and in agreement for all 20: `llvm-objdump -d` mnemonic count
of `v_wmma_f32_16x16x16_f16` (the only matrix mnemonic emitted for gfx1201 here) vs the compile
report's `static_instruction_mix.wmma_count`.

| root | status | wmma (objdump=report) | vec regs | scalar regs | occ % | limiting resource | LDS bytes |
|---|---|--:|--:|--:|--:|---|--:|
| inkling_attn_prep | ok | 0 | 28 | 53 | 100 | max_waves | 528 |
| inkling_attn_tile | ok | 16 | 256 | 95 | 25 | amdgpu.lds | 32000 |
| inkling_attn_merge | ok | 0 | 12 | 23 | 100 | max_waves | 0 |
| inkling_attn_conv_commit | ok | 0 | 10 | 20 | 100 | max_waves | 0 |
| inkling_attn_kv_append | ok | 0 | 12 | 36 | 100 | max_waves | 0 |
| inkling_attn_post | ok | 0 | 12 | 40 | 100 | max_waves | 0 |
| inkling_router_logits | ok | 0 | 116 | 26 | 75 | amdgpu.vgpr | 0 |
| inkling_router_select | ok | 0 | 22 | 22 | 100 | max_waves | 0 |
| inkling_router_decode | ok | 0 | 55 | 32 | 100 | max_waves | 1040 |
| inkling_experts_routes | ok | 0 | 24 | 26 | 100 | max_waves | 1040 |
| inkling_experts_gate_up | ok | 0 | 86 | 30 | 100 | max_waves | 0 |
| inkling_experts_down | ok | 0 | 40 | 30 | 100 | max_waves | 0 |
| inkling_experts_down_w64 | **refused TARGET/052** | — | — | — | — | — | — |
| inkling_experts_combine | ok | 0 | 9 | 14 | 100 | max_waves | 0 |
| inkling_experts_gate_up_wmma | ok | 64 | 168 | 30 | 25 | amdgpu.lds | 27648 |
| inkling_experts_down_wmma | ok | 64 | 168 | 48 | 25 | amdgpu.lds | 27648 |
| inkling_mix_states | ok | 0 | 124 | 56 | 62 | amdgpu.vgpr | 512 |
| inkling_ctrl_down | **refused SYMBOL/007** | — | — | — | — | — | — |
| inkling_ctrl_z | **refused SYMBOL/007** | — | — | — | — | — | — |
| inkling_ctrl_apply | **refused SYMBOL/007** | — | — | — | — | — | — |
| inkling_ctrl_apply_z | **refused SYMBOL/007** | — | — | — | — | — | — |
| inkling_ctrl_down_msg | **refused SYMBOL/007** | — | — | — | — | — | — |
| inkling_mix_norm | ok | 0 | 32 | 20 | 93 | amdgpu.workgroup_slots | 24 |
| inkling_conv_res | ok | 0 | 36 | 30 | 100 | max_waves | 0 |
| inkling_conv_commit | ok | 0 | 17 | 20 | 100 | max_waves | 0 |
| inkling_conv_res_combine | ok | 0 | 30 | 34 | 100 | max_waves | 0 |

Def census (`census.json`, `defs`): **127** rows — 53 `kernel.def` (26 exported, 27 not) +
74 `template.def`, each with name/kind/file/line (+ interface for template.def, export name where present).

### Family summary

| family | roots | compiled ok | WMMA total | occupancy % range | max vec regs | limiting resources seen |
|---|--:|--:|--:|---|--:|---|
| attn | 6 | 6 | 16 | 25–100 | 256 | amdgpu.lds, max_waves |
| experts | 10 | 9 | 128 | 25–100 | 168 | amdgpu.lds, amdgpu.vgpr, max_waves |
| mix | 10 | 5 | 0 | 62–100 | 124 | amdgpu.vgpr, amdgpu.workgroup_slots, max_waves |

The three WMMA kernels (attn_tile, experts gate_up/down wmma) are the LDS-bound ones: 25 % occupancy,
`limiting_resource = amdgpu.lds`, 27,648–32,000 B shared memory. Everything else is wave-limit or
VGPR-pressure bound.

## 5. Failures, verbatim

**Class 1 — authored target refusal (1 root).** `inkling_experts_down_w64` is authored
`target(@inkling_wave64)` = `amdgpu.target<gfx11-generic> {subgroup_size = 64}`
(program/lib/inkling/targets_w64.loom:1); gfx1201 specialization is refused:

```
hsaco/inkling_experts_down_w64.link.loom:181:1: error [TARGET/052]: function '@inkling_experts_down_w64' target record '@inkling_wave64' is incompatible with specialization target 'gfx1201'
 181 | kernel.def retain target(@inkling_wave64) export("inkling_experts_down_w64") @inkling_experts_down_w64(%n: index) {
     = help: Specialize this function to a compatible target or revise its authored target requirement.
```

Not worked around: re-targeting would change the kernel's authored semantics. The wave32
`inkling_experts_down` is the gfx1201-path kernel and compiled (40 vec regs, 100 % occ).

**Class 2 — unresolved compile-time config (5 roots).** `inkling_ctrl_down`, `inkling_ctrl_z`,
`inkling_ctrl_apply`, `inkling_ctrl_apply_z`, `inkling_ctrl_down_msg` read
`@inkling.mix.ctrl_chunk` / `@inkling.mix.ctrl_bf16` / (`ctrl_down_msg` also `ctrl_tokens`) via
`config.get`. The package declares these configs **without defaults** (no `config.def` anywhere in
the 69 files), and the values are not recorded in the package: `llm_config.json` @ 7158e348 (fetched,
sha256 `39e55b11…`) has no such keys and `resolved.choices` is `{}`; `info.json`,
`qualification-status.json`, `uplift.json`, `qualification/radeon-r9700-absolute.json` contain no
`ctrl` keys; no match in `/home/user/projects/inkling` or this tree. The values live in the serving
deck, which is outside the package (and on casper, out of scope here). Not supplied by invention —
fail closed. Verbatim (one of five, `census.json` roots[].error has all):

```
hsaco/inkling_ctrl_down.link.loom:3:1: error [SYMBOL/007]: config '@inkling.mix.ctrl_bf16' requires an exact definition for final compilation (unresolved count: 3)
    3 | config.decl @inkling.mix.ctrl_bf16 : %value: index where [range(%value, 0, 1)]
      | ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    = help: Supply an exact config value before final compilation
```

(`inkling_ctrl_z` fails on `@inkling.mix.ctrl_chunk` `[range(%value, 64, 512), multiple_of(%value, 64)]`
instead; same error class.)

## 6. ref_ok.loom check (task 4)

- **Same roots?** Yes on count, no on the brief's number: ref_ok.loom carries **26** exported
  `kernel.def export("…")` roots (same symbol set as the source tree), not 25.
- **Same sha?** No — and it cannot be: ref_ok.loom (sha256 `73dab7cab160a8fdaedd949f89a0235dd42ebe96144a7d1e378025366235f998`,
  718,810 B, 11,975 lines) is a hand-edited derivative of `ref_full.loom` (sha256
  `663732bb14028f39dcbe3ea75fd124073b034e12eabf5084b944ac034be68d32`, 764,055 B — which I verified
  is byte-exact `cat` of the 66 `order.txt` libraries), with 360 lines deleted and **no inputs**
  (no prepare.loom/chat.loom). My assembler output is `7e22189e…` (828,221 B) — different by
  construction (inputs included, banners, R1/R2 rule instead of hand edits).
- **Do the same roots compile?** **No — ref_ok.loom does not parse at all.** `loom-compile
  ref_ok.loom --root=@inkling_attn_tile` fails with PARSE/001 undefined-SSA errors (full transcript
  `logs/ref_ok_compile.txt`); e.g. line 699 `scalar.assume %packet_capacity_arg …` has no surviving
  function header — the earlier agent deleted 73 `func.def` and 72 `template.def` header lines
  (ref_ok def counts: kernel.def 51, template.def 2, func.def 176, command.def 21, config.def 1,
  vs source 53/74/249/21/30), orphaning bodies. Its def census also drops 2 kernel.def and all but
  2 template.def providers, so it is not equivalent to the reference program even where it parses.
  **Retraction**: ref_ok.loom must not be used as a "known-good" flat reference; the only verified
  flat-build path is §3's per-root `loom-link`.
- `ref_full.loom` (clean libraries-only concat) also fails to compile: SYMBOL/005 decl/def
  collisions, transcript `logs/ref_full_compile.txt`
  (`ref_full.loom:728:13: error [SYMBOL/005]: symbol '@inkling.capture_width' is already defined`,
  stopping at PARSE/012 after 20 errors, exit=1).
- `ref_dedup.loom` sha256 `c30d8a7c51e919c6db2de0f8b840c22f9f40c512e0e41e106e15abfe6cb83eed`
  (71 lines removed from ref_full: duplicate config.def/config.decl) fails the same way — measured,
  transcript `logs/ref_dedup_compile.txt` (first error `ref_dedup.loom:848:11: error [SYMBOL/005]:
  symbol '@inkling_packet_policy_origin' is already defined`, exit=1): removing duplicate configs
  does not remove the decl/def collisions.

## 7. Artifacts (this dir)

| file | what | sha256 / size |
|---|---|---|
| assemble.py | deterministic assembler (§2) | — |
| assembled.loom | flat assembly, 69 files | `7e22189ea9e87e11638a3ec27a7f96785567e7afba50ab382d1ed7278b69df54`, 828,221 B |
| assemble.manifest.json | order, per-file sha256, every dropped decl line | — |
| census.py | census + per-root link/compile driver | — |
| census.json | 127 def rows + 26 root rows | — |
| hsaco/*.link.loom, hsaco/*.hsaco | per-root closure + HSACO (26 links, 20 hsaco) | per-root sha256 in census.json |
| reports/*.report.json | compile reports (details mode) | per-root sha256 in census.json |
| logs/flat_assembled_compile.txt | SYMBOL/005 verbatim | — |
| logs/ref_full_compile.txt, logs/ref_dedup_compile.txt | earlier recon artifacts' failures, verbatim | — |
| logs/loomlink_merge_failure.txt | SYMBOL/013 verbatim | — |
| logs/ref_ok_compile.txt, logs/ref_ok_analysis.txt | ref_ok parse failure + def counts | — |
| logs/artifact_hashes.txt | ref_dedup/combined_gu/llm_config/info/assembled hashes | — |
| hf-fetch/ | llm_config.json, info.json, qualification* @ 7158e348 (read-only fetch) | llm_config `39e55b11…` |

Method notes: register counts = report `target_resources.{vector,scalar}.final.register_count`;
occupancy = `target_resources.occupancy_percent`; limiting resource = `target_resources.limiting_resource`;
shared memory = `memory.local_bytes` (residency rounds to 1024 B granularity, e.g. 32,000 → 32,768).
Workgroup size for attn_tile: 128×1×1. No card, no service, no casper access used; only venus-local
compile/link/disassemble plus two read-only HF fetches of the package's own metadata.

## Friction

Retroactive addition (2026-12-16, per AGENTS.md section 4): the original run recorded no friction
lines in this report, so each list is written `none` explicitly instead of omitting the section.
Original text above untouched.

Unclear directions: none
Surprising defaults: none
Missing tooling: none
