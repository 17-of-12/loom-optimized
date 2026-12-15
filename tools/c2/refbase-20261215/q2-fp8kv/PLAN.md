# Lane Q2 — port design: decode attention + fp8 KV cache onto the reference package

Date: 2026-12-15. Work dir: `/home/user/projects/loom-optimized/tools/c2/refbase-20261215/q2-fp8kv/`.
Reference package: `/home/user/projects/loom-optimized/tmp/ref-r9700/program/` (74 .loom, 7,680 lines,
HF loom-fun-staging/unsloth-Inkling-2-Mini-loom-r9700 @ 7158e348, local copy).
Our deployed program: `/home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom`
(5,849,037 B; fp8 e4m3 KV, 16 planes x 1024 B = 16,384 B/position, 16-token pages, SWA 1024).

## 0. Verdict

Two candidate ports were scoped: **(A)** our fp8 e4m3 KV cache format onto the reference package,
**(B)** our decode attention kernels onto the reference package.

**Port A first; port B deferred.** A is a ~20-site constant + element-type change set across 5 files
with no ABI change, no new allocations, and a shrunken arena; its skeleton compile passed today on
venus (L0 receipt: `records/skeleton-compile-20261215.json`, claim `tested`). B is a structural
rewrite with an unproven split/merge correctness surface, and its benefit claim comes from a
different program (section 5). A is capacity-first (halves the global KV footprint: 4x131072 fits
where f16 does not); B is latency-first and only worth its risk after A lands and decode is still
the measured target.

## 1. What the reference KV path is (measured, with line cites)

Geometry — `program/storage.loom`:
- `block_tokens = 64` (:28), `kv_token_bytes = 32768` (:31), `page_bytes = 262144` (:32),
  `planes = 8` (:33), `plane_token_bytes = 4096` (:34), `recurrent_bytes = 171606016` (:37).
- Per position: 8 global visits x 4096 B (8 KV heads x 2 kinds x 128 dim x 2 B) = 32,768 B.
- Per row: ring of 40 local visits x 4 MiB (16 pages x 64 tok x 4096 B) = 160 MiB, then conv state
  48 visits x 79,872 B = 3,833,856 B (:12 comment, :37). 160 MiB + 3.66 MiB + 256 + 2048 + 256
  = 171,606,016 B/row. Conv state is **not** KV — untouched by this port.

Writers — `program/kernel/attn/attn_kv_append.loom`:
- `@inkling_attn_append_wg` (:6-): pure pass-through of f16 activations, store
  `view<8xf16>` at :90-91. Strides: page/ring `c262144` (:18, used :52/:57), head `c32768` (:19, :83),
  kind K->V `c16384` (:20, :85), token-within-page `c256_o` (:21, :62), dim chunk `c16_o` (:16, :86).
- Launched per token from `@inkling_attn_post` (:134) and as standalone `@inkling_attn_kv_append` (:98).

Readers — `program/kernel/attn/attn_tile.loom`:
- `@inkling_attn_stage_block` (:31-): `cache_view = view<8192xf16>` (:43), loads at :72/:89;
  strides at :231-234, addressing at :418-437 (head_off `kvh*32768` :418, page/ring `c262144` :426/:431,
  V = K + `c16384` :437). LDS stage `64x136xf16` and the wmma/softmax/bias paths are downstream of
  the cache read only.

Pool/ring/conv wiring — `program/dispatch/hooks_attn.loom` (both hooks identical):
- global pool: `kvg = gv * pool * 4096` (:55-56, :88-89); local ring: `kvl = lv * 4194304`
  (:57-58, :90-91; 4,194,304 = 16 pages x 262,144); `kv_origin = select(g, kvg, kvl)` (:59, :92).
- conv: `conv_origin = visit * 79872 + 167772160` (:60-63, :93-96).

Fork/prefix-cache — `program/dispatch/spans.loom`:
- `@inkling_fork_state` (:101) copies the whole recurrent region read->write slot:
  grid 1024 chunks (:104/:106), `chunk_bytes = 167584`, `words = 41896` (:113-114, views :150-151);
  1024 x 41896 x 4 = 171,606,016 exactly. Launched from `dispatch/model.loom:93`.

Page map:
- i32 per 64-token block, per row, at origins record[4]; **no program-side writer**. The runtime
  fills physical page ids; page geometry is a program-supplied operand: casper SDK
  `/opt/loom/venv03/lib/python3.14/site-packages/loom/dialect/pool/defs.py:51`
  (`page_bytes`, "Page stride in bytes") and `pool/__init__.py:28` ("byte_offset = page_id *
  page_bytes. No indirection, no page table."). Precedent: our deployed fp8 package (16-token
  pages, 1,024 B/plane) is admitted and served by the same loom-serve 0.3.0 -> the runtime follows
  program-declared page geometry.

## 2. Port A change set (minimal, layout-preserving)

Keep the reference layout exactly (64-token pages, head-major within page, 16-page local ring,
64-token page map); halve only the element size. 5 files, ~20 sites:

`storage.loom`
| line | old | new |
|---|---|---|
| :31 | kv_token_bytes 32768 | 16384 |
| :32 | page_bytes 262144 | 131072 |
| :34 | plane_token_bytes 4096 | 2048 |
| :37 | recurrent_bytes 171606016 | 87719936 |
| :12 | comment "4096 B per entry" | "2048 B per entry" |
(:28 block_tokens 64 and :33 planes 8 unchanged; allocation ids 0-5 unchanged — no new buffers.)

`dispatch/hooks_attn.loom` (both hooks: :55-63 and :88-96)
| line | old | new |
|---|---|---|
| :55/:88 | o4096 = 4096 | 2048 |
| :57/:90 | o4194304 = 4194304 | 2097152 |
| :62/:95 | o167772160 = 167772160 | 83886080 |

`kernel/attn/attn_kv_append.loom` (writer)
| line | old | new |
|---|---|---|
| :16 | c16_o = 16 | 8 |
| :18 | c262144 = 262144 | 131072 |
| :19 | c32768 = 32768 | 16384 |
| :20 | c16384 = 16384 | 8192 |
| :21 | c256_o = 256 | 128 |
| :90-91 | `view<8xf16>` store | `vector.extf %value : vector<8xf16> to vector<8xf32>` then `vector.fptrunc ... to vector<8xf8E4M3>` then `view<8xf8E4M3>` store (two-hop; direct f16->e4m3 untested) |

`kernel/attn/attn_tile.loom` (reader)
| line | old | new |
|---|---|---|
| :234 | c262144 = 262144 | 131072 |
| :231 | c32768 = 32768 | 16384 |
| :232 | c16384 = 16384 | 8192 |
| :43 | `view<8192xf16>` | `view<8192xf8E4M3>` |
| :72/:89 | `vector.load -> vector<8xf16>` | load `vector<8xf8E4M3>` + `vector.extf ... to vector<8xf16>` |

`dispatch/spans.loom` (fork path — **must ship with the same change set**; a stale 41,896-word
chunk over-copies into the shrunken region)
| line | old | new |
|---|---|---|
| :113 | chunk_bytes 167584 | 85664 |
| :114 | words 41896 | 21416 |
(grid 1024 unchanged: 1024 x 21416 x 4 = 87,719,936 exact.)

`config.loom`
| line | old | new |
|---|---|---|
| :33 | @inkling.kv_token_bytes 4096 | 2048 |

Declarative only: no consumer of `kv_token_bytes` exists anywhere in the venus SDK 0.3.0 tree
(`grep -rn kv_token_bytes /home/austinsr/loom-0.3.0/` -> empty). Reading is per-visit-plane
(8 x 4096 = 32768 total, matching storage.loom); the port keeps that reading (8 x 2048 = 16384).

Unchanged: attn_prep, attn_merge, attn_conv_commit, attn_targets/matrix, all dense/experts/mix
hooks, conv state (79,872 B/visit), the page-map granularity (still 64-token blocks).

## 3. Byte arithmetic (context 131072, 4 rows) — assertions passed, script in records

- fp8 page = 64 x 8 x 2 x 128 x 1 B = 131,072 ✓; f16 page = 262,144 ✓.
- recurrent fp8 = 40 x 16 x 131,072 + 48 x 79,872 = 83,886,080 + 3,833,856 = 87,719,936 ✓.
- pool: 8 visits x 2048 B/pos = 16,384 B/pos (vs 32,768 f16).
- arena: f16 = 524,288 x 32,768 + 4 x (256 + 171,606,016 + 2048 + 256) = **16.64 GiB**;
  fp8 = 524,288 x 16,384 + 4 x (256 + 87,719,936 + 2048 + 256) = **8.33 GiB**.
- With weights ~16.4-17.6 GB (FP8-RESULTS.md), f16 at 4x131072 does not fit the R9700 (matches the
  measured 4x33K ceiling and "could not hold 4 rows past ~56K each"); fp8 leaves ~8 GiB headroom.
- Local ring fp8: 40 x 2 MiB = 80 MiB/row. Page map: 4 x 2048 blocks x 4 B = 32 KiB (unchanged).

## 4. Verification ladder

**L0 — skeleton compile (DONE 2026-12-15, venus, no card).** Receipt:
`records/skeleton-compile-20261215.json`. loom-compile 0.3.0, `--target=amdgpu:gfx1201
--format=amdgpu-hsaco --compile-report=details`. Four roots, all rc=0, zero spills:

| root | instr | conv | VGPR peak-live | occ% | limit | notes |
|---|---|---|---|---|---|---|
| skel_f16_attn_tile (control) | 2665 | 24 | 314 | 25 | lds | hsaco sha256 c4ba2cfc... == Q1's linked_attn_tile.hsaco (deterministic) |
| skel_fp8_attn_tile | 3514 (+31.9%) | 408 | 314 | 25 | lds | wmma 16 unchanged; global_load_bytes 1384->1128 |
| skel_f16_kv_write (control) | kv_append 194 / post 517 | 0/2 | 39/46 | — | — | merge 202, conv_commit 118 |
| skel_fp8_kv_write | kv_append 245 (+26.3%) / post 568 | 12/14 | 39/46 | — | — | store bytes halved; merge/conv_commit identical |

e4m3 ops proven to compile on SDK 0.3.0/gfx1201: `vector.load` from `view<...xf8E4M3>`,
`vector.extf` e4m3->f16 and f16->f32, `vector.fptrunc` f32->e4m3, `vector.store` to
`view<...xf8E4M3>`. (All four also appear in the deployed monolith, measured on gfx1151 —
casper-deployed.loom:20855, 25367, 26417-26422.)

**L1 — shape + oracle (venus emulator / loom-test; next step).**
- L1.1 writer/reader round-trip: deterministic f16 K/V set through a synthetic span; assert cache
  bytes == numpy e4m3 RTN of the f16 activations; stage-read back and assert exact e4m3 decode
  (e4m3 subset of f16, so the read path must be bit-exact).
- L1.2 numeric equivalence vs an f16 oracle run of the same package: attention-output diff bounded
  by e4m3 input perturbation only. Precedent (our program, FP8-RESULTS.md): matched-preconditioned
  relative L2 3.93e-2; 184K hard corpus mean KL 0.003043, top-1 99.72%.
- L1.3 geometry: storage launch at rows=4, context=131072; assert arena_bytes == section 3 value
  and page-map addressability; if the emulator caps allocation, test the formula at scaled pool and
  assert the full-size formula separately.

**L2 — card window (later; needs window grant; R9700 runner).**
- Quality parity batteries: determinate answers + coding 12-spec + needle-at-depth. Precedent:
  fp8 13/14 determinate (= f16), coding 11/12 (= f16), needle exact-code recovery at 10%/90% depth
  (both arms). Token-identity acceptance is invalid: FP8-RESULTS measured 0/8 identical at
  temperature sampling, and temp 0 is banned on this model (lesson 6).
- KL optional: the reference package has no logits-export mechanism and loom-serve 0.3.0 exposes no
  logprobs; KL would require porting our `g_logits_export` first. Mark optional, not a gate.
- Perf: c4_steady + 4x33K on the R9700 runner. Expectation: decode ~within noise of f16 (this is a
  capacity port); possible small 4x33K decode gain (halved read bytes). Capacity gate: 4x131072
  admitted (f16 package: rejected).

## 5. Port B (our decode attention) — scoped, not recommended first

- The benefit is measured in a different program. Our decode family (g_ink_attn_split_span_l1:
  8 calls/step, 652 us each, 5.22 ms of a 21.43 ms step; split_swa_span 1.99 ms; combine 0.34 ms —
  casper-profwin-20261214/REPORT.md:54-83) was profiled end-to-end in our monolith. The task-given
  head-to-head ("~20x fewer instructions, ~3.8 ms in our favour" vs reference attn_tile) is
  attributed to the task statement; its artifact was not re-verified in this lane.
- Structural mismatch: reference kernels consume q f32 [cap]x3072, r f32 [cap]x384, rel_bias
  1024x16 f32, sink/gate/out [cap]x24/3072, and a partial-split protocol with max_splits; our
  kernels consume our own span-table format (g_gdn_span), qr_prep layout, pm/pl/po/info buffers.
  A port means either rewriting `inkling_attn_tile` mode-1 + `inkling_attn_merge` internals behind
  the reference ABI, or an adapter layer — both carry unproven correctness surface in the
  split/merge protocol that the L1 emulator may not exercise at depth.
- The reference decode is already MMA-fused (wmma 16 in the skeleton; 64x136xf16 LDS stage); part
  of our end-to-end advantage may be program-level (dispatch count, span layout), not transferable
  kernel-level.
- If B is ever pursued: cheapest subset = replace the mode-1 (decode) path of attn_tile with our
  split_span_l1 algorithm behind the reference ABI, keeping prep/merge/post; L1 before any window.

## 6. Open items (fail-closed list)

1. **Runtime capacity admission.** No `kv_token_bytes` consumer in the venus SDK 0.3.0 tree; the
   serve-side derivation is inside the native loom-serve binary. Read-only check on casper
   (grep /opt/loom/venv03 for the admission path; no restart, no reconfigure) before the first
   card window. Precedent says program-declared geometry wins (our 16-token fp8 package admitted
   and served on the same SDK), but it is precedent, not proof, for 131,072 B pages.
2. **Store rounding path.** The two-hop f16->f32->e4m3 fptrunc compiles (today) but its RTN
   rounding is unverified until L1.1.
3. **Reader instruction delta.** +849 static instructions (+31.9%) vs our flash2 spike's +3.9%
   (FP8-RESULTS.md) — different kernel shape (8-wide loads, per-iteration conversion vs our 16-wide
   batched conversion). Registers/occupancy unchanged (peak-live 314, occ 25%, LDS-limited), so the
   cost is issue-rate only; if L1 shows a latency cost, widen cache loads to `vector<16xf8E4M3>`
   (16 B) to halve the conversion rate.
4. **Fork path.** The spans.loom edit is mandatory if the reference ever runs with prefix cache;
   without it a fork over-copies into the shrunken region. Alternative: forbid fork (fresh serves
   only) — weaker, not recommended.
5. **Whole-package compile.** Blocked on Q1's SYMBOL/005 `@inkling.packet_capacity`
   func/config collision (q1-build/assemble.py header). My skeletons sidestep it with
   single-kernel roots; the full fp8 package compile waits for Q1's loom-link resolution.
6. **config/storage kv_token_bytes divergence** (4096 vs 32768) is real in the reference and
   benign only under the per-visit reading; the port keeps that reading. If any runtime component
   ever reads the config value as a per-position total, the f16 package would already be
   mispriced — evidence it does not (the reference serves at 32,768 B/pos).