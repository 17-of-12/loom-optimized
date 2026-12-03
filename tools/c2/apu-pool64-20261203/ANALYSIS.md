# Why the pool ceiling is 2^21 — the complete census of pool-size dependencies

2026-12-03. Question from `docs/APU-CAPACITY-CEILING-20261203.md`: is the
`range(%pool_arg, 16, 2097152)` in "four kernels" (a) a conservative number inherited from the
32 GiB R9700 card, (b) a real constraint implied by 32-bit offset arithmetic, or (c) mirrored by
a constant in `prepare.loom` / a compiled field?

Files read (all hashes verified with `sha256sum`, not copied from docs):

| file | sha256 | role |
|---|---|---|
| `$HOME/models/Inkling-attnv2/program/llm.loom` | `9f9f0426a1bd3ea4db69a9206e006b8e2fe399bf7199bb5a9948170bf3102343` | the APU production library (what the v2 deck serves) |
| `$HOME/models/Inkling-2-Mini-fp8kv/program/llm.loom` | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` | the stock library the finding quotes line numbers from — **verified byte-identical to casper's `/opt/loom/.../llm.loom` pin** |
| `$HOME/models/Inkling-attnv2/program/prepare.loom` | `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54` | the prepare program (registration-time `@require`) |
| `$HOME/models/Inkling-attnv2/program/storage.loom` | `5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f` | the arena geometry |

All line numbers below are `Inkling-attnv2` unless a second column gives the `Inkling-2-Mini-fp8kv`
line for the same statement (the two files are identical up to 23,355, the attnv2 file is 4 lines
longer by 23,432 and 100 lines longer by 83,429 — hence the shifted numbers).

## Answer, in one line

**(a), with a documented exception.** 2,097,152 is a *declared* ceiling — exactly
`32 GiB / 16,384 B per position`, the R9700 card's arena — written into five kernels, not a
consequence of their arithmetic; the arithmetic itself stays valid to 2^27 positions (2 TiB), and
the program's own registry declaration already allows 2^31−64. The reason it behaves like a hard
limit is that `loom-compile` **verifies each kernel's assumption against the materialised config
value** and refuses the build (TARGET/059) when the assumption excludes it.

## A. Where `pool` is defined and consumed (the chain, in order)

1. **`prepare.loom:79` `func.def public @prepare(%prefill, %context, %pool, %rows, ...)`** —
   `pool` arrives as an i64 argument from the server (derived from `--memory_bytes`).
   * `prepare.loom:88` `%pooled = scalar.cmpi ne, %pool, %c0_i64` — the **only** condition on
     pool anywhere in prepare: it must be non-zero.
   * `prepare.loom:90` `%few_shapes` — shapes ≤ 128; `:91` `%short_context` — context ≤ 1,048,576;
     `:97` `%depth_ok` — draft_depth ≤ 7; `:101` `func.call @require(%supported32, %error)` —
     the registration gate. The refusal string it prints (`prepare.loom:71-72`) is *"llm requires
     pooled epochs without MTP, at most 128 shapes and a context of at most 1048576"* — **no pool
     bound is checked or even mentioned.** → answers question (c): there is **no** pool constant in
     `prepare.loom`.
   * `prepare.loom:35` `global.rodata.def @pool_key = bytes("6c6c6d2e706f6f6c")` = the string
     `llm.pool`; `:159`, `:203`, `:231`, `:240`, `:262` `func.call @config_i64(<stage>, %pool_key,
     %pool)` write the value into every stage's config, and `:288` `view.store %pool, %layout[3]`
     writes it into the layout record. Those writes are what the kernels later read back as
     `%pool_arg`.
2. **`llm.loom:50935` `config.decl @llm.pool : %value: index where [range(%value, 16, 2147483584)]`**
   — the program-level **declaration** of the config key: `16 … 2,147,483,584` positions
   (= 2^31−64, i.e. 32 TiB at 16 KiB/position). This is the range a deck may legitimately set, and
   **it already admits 48 GiB (3,145,728)**. Siblings: `:50929 @llm.context (16, 1048576)`,
   `:50931 @llm.spans (1, 8192)`, `:50933 @llm.tokens (1, 8192)`, `:42245 @llm.prep_blocks`,
   `:66695 @llm.width (2, 8)`, `:66697 @llm.gated (0, 1)`, `:81718/:81720 @llm.epoch_*`.
3. **`llm.loom:37` `func.def inline @g_kv_offset8(%origins, %row, %position, %blocks, %plane,
   %pool) -> (offset)`** — the shared address computer, and the only place pool is *used*:
   * `:41` `%position_bytes = index.constant 1024 : offset` (bytes per position per plane),
   * `:42` `%bounded_row = index.assume %row [range(%row, 0, 2147483646)]` — 2^31−2, a row bound,
   * `:43` `%bounded_position [range(%position, 0, 1048575)]` — 2^20−1, exactly `@llm.context`'s max,
   * `:54` `%bounded_physical = scalar.assume %physical32 [range(%physical32, 0, 134217727)] : i32`
     — the physical page from the page map, 2^27−1 (this is the genuine width constraint: 16 slots
     per page × (2^27−1) ≈ 2^31 slots),
   * `:56-58` `%page_base = index.mul %physical, %c16`, `%within = index.rem %bounded_position, %c16`,
     `%slot = index.add %page_base, %within`,
   * `:59` `%plane_slot = index.madd %plane, %pool, %slot` ← **the only arithmetic on pool**, and
   * `:60` `%bytes = index.scale %plane_slot, %position_bytes : index, offset -> offset`.
   Requires: `pool ≥ max slot + 1` (otherwise the K half aliases the V half — AGENTS.md §4 records
   an agent losing a session to exactly this), and nothing else. With 16 planes, `plane_slot ≤
   16·pool`, so 32-bit index space caps pool at 2^31/16 = 2^27 = 134,217,728 positions, **not**
   2^21.
4. **`storage.loom:20` `func.def public @llm_storage(... %pool ...)`** — the arena sizing, in i64:
   `:51 %kv_position_bytes = 1024`, `:52 %plane_count = 16`, `:53 %plane_bytes = scalar.muli %pool,
   %kv_position_bytes : i64`, `:54 %pool_bytes = scalar.muli %plane_bytes, %plane_count : i64`
   (→ `pool × 16,384 B`, the identity that turns `--memory_bytes=32gib` into 2,097,152 positions),
   `:55-56` rounding to 256 B slots, `:190 view.store %plane_bytes, %geometry_view[11]`,
   `:191 %block_bytes = 16384` → `:192 geometry_view[12]`; `:34 scalar.assume %rows [range(1,
   2147483647)]`. With drafting on, `:115-116` add a second cache (`%draft_plane_bytes = %pool ×
   %draft_pos_bytes`, `:198 %draft_block_bytes = 32768`). **All i64 — no ceiling at 2^21 here
   either.**

## B. Every kernel that assumes a pool size, and what each one says

`pool_arg` assumes in `Inkling-attnv2/program/llm.loom` (14 in total; the finding named four):

| llm.loom (attnv2) | llm.loom (fp8kv) | kernel | assumed range | vs 48 GiB (3,145,728) |
|---|---|---|---|---|
| `:20752` | `:20752` | `g_ink_sconv1_dyn_kv_prep_store` | `16 … 2,097,152` | **excludes it** |
| `:21826` | `:21826` | `g_ink_sconvt_dyn_kv_prep_store` | `16 … 2,097,152` | **excludes it** |
| `:23355` | `:23355` | `g_ink_kv_prep_store` | `16 … 2,097,152` | **excludes it** |
| `:23432` | `:23428` | `g_ink_attn_split` | `16 … 2,097,152` | **excludes it** |
| `:83429` | `:83329` | `g_ink_kv_prep_store_lv` | `16 … 2,097,152` | **excludes it — the fifth site, not in the finding** |
| `:24097` | `:23997` | `g_ink_attn_split_span` | `1 … 2,147,483,584` | admits it |
| `:24551` | `:24451` | `g_ink_attn_split_span_l1` | `1 … 2,147,483,584` | admits it |
| `:25220` | `:25120` | `g_ink_attention_flash2_ts2` (`target(@rdna3)`) | `16 … 2,147,483,584` | admits it |
| `:26263` | `:26163` | `g_ink_attention_flash2_ts2_rdna4` (`target(@rdna4)`) | `16 … 2,147,483,584` | admits it |
| `:27279` | `:27179` | `g_ink_attention_flash2_partial` (`target(@rdna3)`) | `16 … 2,147,483,584` | admits it |
| `:29516` | `:29416` | `g_ink_attention_flash2_partial_rdna4` (`target(@rdna4)`) | `16 … 2,147,483,584` | admits it |
| `:31688` | `:31588` | `g16_ink_attn_split_listed` | `16 … 2,147,483,584` | admits it |
| `:40815` | `:40715` | `g_dsp_kv_store_paged` (drafter) | `1 … 2,147,483,584` | admits it |
| `:41683` | `:41583` | `g_dsp_attn_split_full` (drafter) | `1 … 2,147,483,584` | admits it |

Two corrections to the finding this replaces:

* the production file's fourth site is `llm.loom:23432`, not `:23428` (`:23428` is the line in the
  stock `113c95b7` file; the two files diverge after 23,428 by 4 lines), and
* there are **five** kernels at 2^21, not four — `g_ink_kv_prep_store_lv` (`:83429` attnv2 /
  `:83329` fp8kv) also carries `range(%pool_arg, 16, 2097152)` and would have refused the build on
  its own after the other four were patched.

The `2,147,483,584 = 2^31 − 64` bound in the other nine is the one an **index width** implies
(it is what `g_kv_offset8:42` also uses for `%row`), while `2,097,152` is exactly
`32 GiB / 16 KiB` — an arena size, not a type width. That contrast is the evidence that the four
(live five) are authored conservatism, and the nine are honest type bounds.

## C. Other `2097152` constants that are NOT the pool (checked so they are not patched by mistake)

| llm.loom (attnv2) | kernel | what the 2,097,152 bounds |
|---|---|---|
| `:17594` | `g_row_scale_f16` | `%rows` (a row count) |
| `:23486` | `g_ink_attn_split` | `%n_keys` (keys in scope for one query) |
| `:23516`, `:23518` | `g_ink_attn_split` | `%st_pos`, `%en_pos` (positions) |
| `:23774` | `g_ink_attn_combine` | `%nk` |
| `:23907` | `g_ink_attn_combine_l1` | `%nk` |
| `:40971` | `g_dsp_kv_store_swa` | `%plane_sz = index.constant 2097152 : offset` — a 2 MiB drafter SWA plane, a byte size |
| `:41492` | `g_dsp_attn_split_swa` | same constant |
| `:42966` | `g_moe_bucket` | `%count_bound` (i32 token count) |
| `:43032` | `g_row_scale_f16_tiles` | `%rows` |
| `:83101` | `g_row_scale_f16_live_lv` | `%rows` |

Rows and positions are already bounded by `@llm.context ≤ 1,048,576`; a bigger pool does not
require touching any of them. `patch_pool_bound.py` therefore rewrites only the five
`index.assume %pool_arg` sites and refuses to write the file if the count it rewrote is not the
count the operator expected.

## D. What the compiler does with an `index.assume`, and why 48 GiB failed

`index.assume` is not a runtime check and not free information: the compiler cross-checks the
assumption against the facts it already has for that value (here the materialised `@llm.pool`
config value) and rejects the kernel when the assumption cannot hold. The verbatim diagnostic from
the 48 GiB attempt (`tools/c2/apu-concurrency-20261203/REPORT.md:186`):

```
$HOME/models/Inkling-attnv2/program/llm.loom:20752:3: TARGET/059: target 'amdgpu-rdna3-5' export
'g_ink_sconv1_dyn_kv_prep_store' config 'amdgpu.rdna3_5.core' rejected 'index.assume' in
'@g_ink_sconv1_dyn_kv_prep_store': predicate 'range' on 'pool_arg' requires range [16, 2097152]
but known facts prove range [3145728, 3145728]
```

Two facts fall out of that single message:

1. `--memory_bytes` → pool is exactly `bytes / 16,384` (48 GiB → 3,145,728), confirming
   `storage.loom:53-54`; and
2. the build is refused **per export**, so one stale kernel is enough — hence "92 compile errors"
   (the deck's 92 commands) for five offending sources.

The same gate had already been observed for a different knob (`docs/PREFIX-CACHE-1151-MEASURE.md:56`):
`prefill_capacity=8192` produced pool 2,359,296 and the identical TARGET/059 at `:20752`.

## E. Does widening the assumption change the machine code? No — measured

`compile_all_compare.sh` compiled **every** kernel of both the production program and the patched
one with the SDK the server itself uses (`/home/austinsr/loom03/bin/loom-compile`,
`--target=amdgpu:gfx1151 --format=amdgpu-hsaco`) and compared the code objects:

```
roots compared: 135   excluded (both sides): 14
combined hsaco: base  730264 sha 3259a4828d02402da83a30d50531cf8359963d461fe98b41d8d830c7baf8f776
                  patch 730264 sha 3259a4828d02402da83a30d50531cf8359963d461fe98b41d8d830c7baf8f776
RESULT: IDENTICAL — the patch changes no machine code in any compared kernel
```

(per-kernel hashes for the five patched kernels plus three unpatched controls:
`hsaco-compare.txt`.) The 14 exclusions are the kernels that only compile inside the full program
(`AGENTS.md` trap 15) — they are excluded identically on both sides, and they are not pool
kernels. This is a stronger equivalence statement for this class of change than a sampled
emulator run would be: the emulator on this box emulates `gfx1201` (R9700), not the `gfx1151`
code the APU runs, whereas this compares the exact target the server executes.
