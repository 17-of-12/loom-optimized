# Lane W2-D (halogen) — Port A implementation: fp8 e4m3 KV onto the reference modular tree (compile-ready)

- **Date:** 2026-12-15
- **Work dir:** `/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w2d-porta-impl/`
- **Design of record:** `tools/c2/refbase-20261215/q2-fp8kv/PLAN.md` section 2 (Option A) + its
  `skeleton/` (two compile-checked roots) + `records/`
- **Source of truth (never edited):** `/home/user/projects/loom-optimized/tmp/ref-r9700`
  (69 `.loom` under `program/`, 14,209 lines; 74 `.loom` in the whole package)
- **Delivered:** `tmp_ref/` (patched tree), `tmp_ref_ref/` (pristine copy), `port-a.diff`,
  `CHANGES.md`, `BUILD.md`, `L0.md`, `records/hashes.json`, `records/hunks.json`,
  `records/l0.json`, `apply_option_a.py`, `build.py`, `l0.py`, `mkdocs.py`
- **Nothing was committed** (task says no git commit); no card, no service, no casper write, and
  `tmp/ref-r9700` is untouched.

## Change set (table)

35 hunks / 35 sites in 6 files — **36 lines removed, 40 lines added**. Full before/after text per
site is in `CHANGES.md`; the machine record is `records/hunks.json`.

> **Addendum 2026-12-15 (lane W5-C).** W2-D shipped 32 sites / 33 removed / 37 added; W5-C added
> the 3 `program/config.loom` U1 sites (`:39/:41/:43`) and regenerated `port-a.diff`,
> `CHANGES.md`, `BUILD.md`, `L0.md`, `records/hashes.json` and `records/hunks.json` from the
> generator, so the figures above and the `config.loom` row now read 35 / 36 / 40 and
> `9c9c0aacc780…`. The W2-D figures (and `config.loom` patched sha `6e2fde44…`) are preserved at
> `../w5c-porta-l1b/records/w2d-before/`; the change itself is `../w5c-porta-l1b/U1-FIX.md`.

| file | sites | origin breakdown | sha256 pristine | sha256 patched |
|---|---:|---|---|---|
| `program/storage.loom` | 5 | plan 5 | `78575909…` | `d64f31af…` |
| `program/config.loom` | 4 | plan 1 + forced 3 (W5-C U1) | `b7bbd0ef…` | `9c9c0aacc780…` |
| `program/dispatch/hooks_attn.loom` | 6 | plan 6 | `a2c0949a…` | `3b615f51…` |
| `program/dispatch/spans.loom` | 8 | plan 3 + forced 5 | `ccf2f977…` | `3f1ce36a…` |
| `program/kernel/attn/attn_kv_append.loom` | 6 | plan 6 | `b66e77eb…` | `c953df42…` |
| `program/kernel/attn/attn_tile.loom` | 6 | plan 6 | `a320c25b…` | `d8ac0888…` |

The 63 other `program/` files are byte-identical to the reference (contract rule F5, verified by
`l0.py` D5 and by `diff -r`). The 5 site classes: KV element type `f16 → f8E4M3` with the
`extf/fptrunc` pair from the Q2 skeletons, `kv_token_bytes 32768 → 16384`,
`plane_token_bytes 4096 → 2048`, `page_bytes 262144 → 131072`, the global-pool / local-ring
offsets (`4194304 → 2097152`, `167772160 → 83886080`), `recurrent_bytes 171606016 → 87719936`,
the `@inkling.kv_token_bytes` config (4096 → 2048, per-plane), and the mandatory
`spans.loom` fork-copy companion (`41896 → 21416` words per chunk, incl. the 5 forced
`view<…xi32>` / `index.assume` sites).

**Acceptance — diff applies cleanly:** `patch -p1 --dry-run -i port-a.diff` on a fresh copy of
`tmp_ref_ref` → rc 0, all 6 files checked; `patch -p1 -i port-a.diff` → rc 0; `diff -r` between the
re-patched copy and `tmp_ref` → rc 0 (identical). Re-verified by `mkdocs.py` and recorded in
`records/hashes.json → diff` (sha256 `6cf01545da383225…`).

## Build table

Toolchain `/home/austinsr/loom-0.3.0/.venv/bin/loom-link` + `loom-compile`,
`--target=amdgpu:gfx1201 --format=amdgpu-hsaco`, Q1's per-root-closure recipe (`build.py`).
Full table + verbatim refusals in `BUILD.md`.

| root | tree | rc | hsaco B | wmma | vreg/sreg | spills | occ % | limiting | LDS B | instr | conv |
|---|---|---:|---:|---:|---|---:|---:|---|---:|---:|---:|
| `inkling_attn_tile` | patched | 0 | 29664 | 16 | 256/95 | 0 | 25 | `amdgpu.lds` | 32000 | 3514 | 408 |
| `inkling_attn_tile` | pristine | 0 | 25568 | 16 | 256/95 | 0 | 25 | `amdgpu.lds` | 32000 | 2665 | 24 |
| `inkling_attn_kv_append` | patched | 0 | 9192 | 0 | 23/36 | 0 | 100 | `max_waves` | 0 | 245 | 12 |
| `inkling_attn_kv_append` | pristine | 0 | 9192 | 0 | 12/36 | 0 | 100 | `max_waves` | 0 | 194 | 0 |
| `inkling_attn_prep` | patched | 0 | 9184 | 0 | 28/53 | 0 | 100 | `max_waves` | 528 | 546 | 2 |
| `inkling_attn_prep` | pristine | 0 | 9184 | 0 | 28/53 | 0 | 100 | `max_waves` | 528 | 546 | 2 |
| `inkling_attn_merge` | patched | 0 | 9184 | 0 | 12/23 | 0 | 100 | `max_waves` | 0 | 202 | 2 |
| `inkling_attn_merge` | pristine | 0 | 9184 | 0 | 12/23 | 0 | 100 | `max_waves` | 0 | 202 | 2 |
| `inkling_attn_conv_commit` | patched | 0 | 9200 | 0 | 10/20 | 0 | 100 | `max_waves` | 0 | 119 | 0 |
| `inkling_attn_conv_commit` | pristine | 0 | 9200 | 0 | 10/20 | 0 | 100 | `max_waves` | 0 | 119 | 0 |
| `inkling_attn_post` | patched | 0 | 9184 | 0 | 23/40 | 0 | 100 | `max_waves` | 0 | 568 | 14 |
| `inkling_attn_post` | pristine | 0 | 9184 | 0 | 12/40 | 0 | 100 | `max_waves` | 0 | 517 | 2 |
| `inkling_fork_state` | both | link 0 / compile 1 | — | — | — | — | — | — | — | — | — |
| `inkling_prep_spans` | both | link 0 / compile 1 | — | — | — | — | — | — | — | — | — |
| `inkling_capture_rows` | both | link 0 / compile 1 | — | — | — | — | — | — | — | — | — |

**Reproduces the claimed compile results (hash-level):**

- Pristine tree: all six compiled roots are **byte-identical** to `q1-build/census.json`
  (e.g. `inkling_attn_tile` hsaco `c4ba2cfc4c8b928a…` == Q1's recorded hsaco). So the harness
  reproduces Q1's build exactly before any claim about the port is made.
- Patched reader: `build/tmp_ref/inkling_attn_tile.hsaco` sha256
  `2ea93217b681481bb6e52a741bb82ddfbeabb16af688254f610c5137ad8bda14` **==**
  `q2-fp8kv/reports/skel_fp8_attn_tile.hsaco` (recorded in
  `q2-fp8kv/records/artifact-hashes.txt`), with instr 3514 / conv 408 / wmma 16 / vreg 256 /
  sreg 95 / occ 25 % / `amdgpu.lds` / spills 0 all equal to the Q2 record.
- Patched writer: instr 245 / conv 12 / peak-live 23 (v) 39 (s) / spills 0 /
  `global_store_byte_count` 8 == Q2's `skel_fp8_kv_write` entry for
  `inkling_attn_kv_append` (`{"instr": 245, "conv": 12, "vgpr_peak_live": 39, "spills": 0,
  "global_store_byte_count": "16->8"}`). Its hsaco differs from Q2's skeleton hsaco because the
  package's linked root is not the skeleton file.
- No invented SDK APIs: every `loom-link` / `loom-compile` flag used is copied from
  `q1-build/assemble.py`; every `.loom` op used in the patched sources (`vector.extf`,
  `vector.fptrunc`, `f8E4M3`, `buffer.view`, `vector.store`, `index.assume`, `buffer.alloc` …)
  already exists in the reference tree or in the two Q2 skeletons.

## L0 checks

`l0.py` → `records/l0.json`: **35/35 PASS** (exit 0). Grouped by the task's three requirements:

- **(a) byte arithmetic** — `A1` `plane_token_bytes == kv_heads × 2 kinds × head_dim × element_size`;
  `A2` `page_bytes == block_tokens × plane_token_bytes`; `A3` `kv_token_bytes == planes ×
  plane_token_bytes`; `A4` all 13 KV size constants in **both** trees equal the architecture
  derivation (one exact halving, no double-scaling); `A5`/`A5b` hooks KV addressing matches D1's
  port map (global `(visit/6)*pool*plane`, local `(visit-visit/6)*ring_visit`) and the 40-visit
  ring total; `A6` `recurrent_bytes == local ring + conv state` in both trees; `A6b` row/arena
  arithmetic chain; `A6c` arena rows=4 ctx=131072 == **87,719,936 B** — Q2's number to the byte
  (plus four informational rows/ctx combos); `A7` conv state untouched (79872 B/visit × 48);
  `A7b` fork-copy chunk arithmetic exact in both trees (grid 1024 unchanged); `A8` storage
  constants outside the change set untouched; `A5c` `config.loom` differs from the reference only
  at `@inkling.kv_token_bytes`.
- **(b) every allocation id the edited program references is declared** (AGENTS trap 52) — `B1`
  every indexed view access addresses a view declared in the same file and stays in range; `B2`
  every buffer the six edited files view is a declared parameter or alloca in its own file; `B3`
  the allocation table (ids + byte operands) is unchanged vs the reference — nothing added or
  removed.
- **(c) view byte sizes match (no 2× element-size error)** — `C1` writer: every `f8E4M3` store view
  is exactly 8 bytes == the chunk stride constant; `C2` reader: `view<8192xf8E4M3>` == 8192 B ==
  the K→V stride constant (the reference's view matched its stride too → the 2× class is closed);
  `C3` no stale `f16` KV view left in either kernel; `C4` f16 *activation* views kept and are
  2048 B/token == storage `%token_bytes` (activations are not the cache); `C5` `f8E4M3` occurs only
  in the two KV kernels plus pre-existing unchanged uses; `C6` writer and reader share identical KV
  strides and match `storage.loom`; `C7` `spans.loom` fork-copy views are `view<21416xi32>` ==
  `chunk_bytes` and the old 41896-word view is gone; `C8` the reader's full view set equals the
  reference's with only the KV view type swapped (LDS `view<64x136xf16>` untouched); `C9` every fp8
  value the reader produces is extended back to f16 — no fp8 operand reaches the mma path.
- **plan conformance** — `D1` PLAN.md change tables parsed; `D2` every plan row realised in the
  port tree; `D3` every plan row's OLD value present in the pristine reference tree; `D4` the
  edited file set == the file set the plan names; `D5` the two trees hold the same file set and
  differ only in the edited files.
- **Where a check disagrees with the plan, the check reports it instead of hiding it** — `A3`
  states that the plan's `:34` says `1024` while `@inkling.kv_token_bytes` (config) and
  `%plane_token_bytes` (storage) both land on 2048, and shows the arithmetic that decides it
  (8 planes × 2048 = 16384 = the plan's own `kv_token_bytes`).

## Unresolved sites

(U1–U5, full text in `CHANGES.md`.)

1. **U1** `@inkling.ring_bytes` (167772160) / `@inkling.slot_bytes` (171606016) in
  `program/config.loom` still carry f16 sizes; the plan changes only `:33`. No consumer exists
  (proved in `l0.py` A5c), so it cannot break at runtime, but the manifest is internally
  inconsistent — a design call, left to the architect.
2. **U2** `program/dispatch/hooks_attn.loom` — source or generated? `scripts/gen_hooks.py` is not
  in the package (W2-B is looking for it). Treated as source, pristine sha recorded. If the
  generator appears, the same constants belong in the template.
3. **U3** fp8 for the 40 local (SWA) visits: the task says global-only, the reference has one
  `%kv_token_bytes` for pool + ring and one writer kernel, so per-visit element types are not
  expressible; the plan's single-layout reading was applied.
4. **U4** `inkling_fork_state` / `inkling_prep_spans` / `inkling_capture_rows` compile in neither
  tree (`config.decl @inkling.spans` / `@inkling.packet_capacity` / `@inkling.tokens` with no
  `config.def`, `SYMBOL/007`) → the fork path's *compilation* could not be exercised; verified
  statically instead (`A7b`, `C7`) and linked rc 0.
5. **U5** runtime page/pool admission for 64-token fp8 pages (131072 B) is a runtime property;
  nothing on this host can prove it without a device/service test.

## What remains before L1 (the L1 oracle was not run here)

1. **Re-assemble the package for serving.** The package's generated top-level assemblies
   (`ref_full.loom`, `ref_dedup.loom`, `ref_ok.loom`, `combined_gu.loom`) still embed the **f16**
   program (`grep` in `ref_full.loom`: `kv_token_bytes = 4096 : index`,
   `kv_token_bytes = scalar.constant 32768 : i64`) — the plan's change set covers `program/` only.
   An L1 run must be built from the patched `program/` tree (or regenerate those assemblies),
   otherwise it exercises the f16 program.
2. **Exact config values for the configdecl-only roots** (`@inkling.spans`,
   `@inkling.packet_capacity`, `@inkling.tokens`) so `model+prepare` compiles as a whole package —
   today only per-root closures compile.
3. **Serve smoke test on the R9700 card** (`loom-serve` with the patched package): page/pool
   admission for 131072 B pages × 4 rows, then a greedy generate call, before any token-level
   oracle.
4. **L1 oracle: correctness vs the reference.** Token-by-token / logprob comparison of the patched
   fp8-KV program against the f16 reference on the same prompts, plus the tool-calling and
   long-context gates from the benchmark methodology, and an agreed tolerance for e4m3 KV
   rounding (the port changes numerics by construction; every fp8 value is `extf`-ed back to f16
   before the mma path, so the only numeric delta is storage rounding).
5. **Kernel timing** for the reader/writer pair (the fp8 reader is 3514 instr vs 2665 f16, +31.9 %,
   LDS-bound at 25 % occupancy) — the L1 stage is where the cost of the `extf`/`fptrunc` pair is
   actually measured.
6. **Architect decisions** on U1–U3 before this becomes a card: ring/slot byte keys, hooks
   provenance, and whether the 40 SWA visits may share the fp8 layout.
7. **Card + service work** (explicitly out of scope here: no card, no service, no casper write).

## Friction

**Unclear directions**
1. Task facts vs PLAN.md on the fp8 plane decomposition: facts say `16,384 B/token (planes 16 ×
   1024)`, the plan/reference say 8 planes × 2048 (ref is 8 × 4096 and only the element size
   halves). `l0.py` A3 records both readings and the arithmetic that decides it.
2. Task facts say fp8 covers *global visits only*; the reference layout cannot express per-visit
   element types (one `%kv_token_bytes`, one writer). Which wins was not stated — the plan
   (design of record) was followed.
3. Task says "5 reference files + `program/config.loom`"; the plan's tables name 6 files. Also
   "69 `.loom` files, 14,208 lines": `program/` is 69 files / 14,209 lines and the package root
   holds 5 more generated `.loom` files (74 total) — which one is "the tree" changes what "the
   diff" should contain.
4. "the dispatch/model+prepare (whole-package if it compiles)" — as documented since Q1 the
   package has no compilable single unit; no guidance on what to report in that case (per-root
   link rc + the verbatim refusal was reported).

**Surprising defaults**
1. `loom-compile` refuses any root whose closure contains a `config.decl` without `config.def`
   (`SYMBOL/007 … requires an exact definition for final compilation`) instead of compiling with
   the declared range — this is the whole reason three named roots cannot be built.
2. `@inkling.packet_capacity` is declared as both a func and a config symbol; the unified symbol
   table makes the flat assembly unbuildable (Q1's finding, still true on hrx-loom 0.3.0).
3. Report/tooling drift between records: `q1-build/reports/*.report.json` expose
   `instruction_count` **and** `body_instruction_count`, and `q2-fp8kv` records a `conv_commit`
   count of 118 where the actual reference file compiles to 119 (both my trees and Q1's report say
   119).
4. The package ships generated flat assemblies (`ref_full.loom` etc.) with no staleness marker:
   after patching `program/` they silently disagree with it.
5. `build.py --baseline` (Q1 census) works only for roots Q1 recorded as `ok`; failed roots carry
   no register/instr fields, so a baseline comparison for them is impossible by construction.

**Missing tooling**
1. No `scripts/gen_hooks.py` anywhere on venus (W2-B locating it) → `hooks_attn.loom` must be
   hand-patched, with provenance recorded (U2).
2. No reusable per-root build harness for an arbitrary *copy* of a tree: `q1-build/assemble.py`
   hardcodes its own REF path and root list → `build.py` (`--tree/--out/--baseline`) was written.
3. No L0 checker for a ported tree (nothing re-derives sizes from `config.loom` and compares them
   to the constants in the program) → `l0.py` was written (35 checks).
4. No reference for the fp8 element-type spelling / conversion op pair in hrx-loom 0.3.0 outside
   the two Q2 skeleton files; `f8E4M3` + `vector.extf`/`vector.fptrunc` had to be lifted from
   those files.
5. No document-vs-artifact tool that proves "this patched tree still reproduces the recorded
   baseline artifacts" — `records/hashes.json` + `mkdocs.py` now fill that role for this lane.

## Pre-existing findings (max 5)

1. **Three roots of the reference package cannot be compiled** (`inkling_fork_state`,
   `inkling_prep_spans`, `inkling_capture_rows`): `config.decl @inkling.spans`,
   `@inkling.packet_capacity`, `@inkling.tokens` have no `config.def`; `loom-compile` returns
   `SYMBOL/007`. They are absent from `q1-build/census.json`'s 26 recorded roots, so this is not
   port-caused (verbatim refusals in `BUILD.md`).
2. **Six more roots are recorded `compile_failed` in `q1-build/census.json`**:
   `inkling_experts_down_w64`, `inkling_ctrl_down`, `inkling_ctrl_z`, `inkling_ctrl_apply`,
   `inkling_ctrl_apply_z`, `inkling_ctrl_down_msg` (Q1's "unresolved compile-time config" class).
3. **The package's generated top-level assemblies are stale by design**: `ref_full.loom` embeds
   `kv_token_bytes = 4096 : index` and `scalar.constant 32768 : i64`. Patching `program/` (any
   port, not just this one) leaves them describing the f16 layout — L1 must not be run against
   them.
4. **`q2-fp8kv` record vs the reference file, `attn_conv_commit`**: the Q2 f16 skeleton record says
   118 instructions; the reference file's linked root compiles to 119 (agrees with
   `q1-build/reports/inkling_attn_conv_commit.report.json` and with this lane's pristine build).
5. **Working-tree count drift**: the task's "69 `.loom` files, 14,208 lines" vs the measured 69
   files / **14,209** lines under `program/` (74 files including the 5 root-level generated
   assemblies).
