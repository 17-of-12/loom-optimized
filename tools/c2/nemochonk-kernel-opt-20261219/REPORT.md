# NemoChonk C1 prototype: wide-residual streams as f16 (static evaluation, 2026-12-19)

Prototype + static evaluation of candidate **C1** from `nemochonk-kernel-review-20261219` (rank 1): the
`nc_hc_write_read_norm_*_u16` family round-trips 3 wide-residual streams as f32 while the update and
mix/norm paths are already f16 — the streams are the only f32 survivor in the loop. C2/C4 were the
fallbacks; C1 was tractable statically and was taken. **No card, no strix/casper contact, no commits,
no edits outside this dir** (`git status`: 0 modified tracked files).

## 1. What was done
1. Read the review REPORT + `records/{review,compile-sweep}.json`; read the C1 source region
   (`nc_hc_fused.loom:2869-2987`, pad128_u16) and traced the buffer contract: streams = `%residual` rows
   (`nc_prepare.loom:380` `stream_row_bytes = 36864` = 3×3072×4 B; residual alloc = `packet_capacity ×
   36864 + 455,082,240` Q4-head tail, `:381-384`), with the Q4 table sitting *after* the stream rows
   (`nc_head_screen_q4.loom:20-21,41-43,847-849` `flag_off = pkt_cap × 36864`). Other row writers/readers
   — `nc_embed_q8_0`/`_media` (`nc_epoch.loom:21-22`, `:1173-1175`) and `nc_mtp_*` (`nc_mtp.loom:181,
   192,213`) — have **defs outside the 17-source snapshot**. `nc_epoch.loom:941-943` `%o36864` sizes the
   *arena K buffer*: a coincidental constant that must NOT change in a rollout.
2. Copied `kernel/nc_hc_fused.loom` into `sources/` (sha256 verified equal to the review record,
   `8710b272…251a8`). `work/make_variant.py` → `variants/nc_hc_fused.c1-f16streams.loom`, sha256
   `c17af21487077a4713f41c06ca7a792651aa0726f93823605230558cb7cf7189`, 277,715 B. Fail-closed on site
   counts (1 view + 9 loads + 9 stores per kernel, 19 each, 76 total), on `_h_` name collisions, and on
   a line-multiset diff beyond the 76 swaps + 2 header comments.
3. Compile gate `work/compile_c1.py` → `records/compile-c1.json`: the 4 base roots recompiled first and
   **must reproduce the review sweep** on all 10 static fields (status … code_bytes) — PASS ×4 — then
   the 4 variant roots via `loom-compile --target=amdgpu:gfx1151 --format=amdgpu-hsaco --root=@K`.
4. `work/derive_estimates.py` → `records/estimates.json` derives every byte/time figure below from the
   source view types + `nemochonk-profile-20261219/kernels-32k.json`; `records/kernel-opt.json` is
   assembled from those by `work/make_record.py`.

## 2. Source diff (mechanical; full diff `work/c1-f16streams.diff`, 324 lines; ×4 kernels)

```
-  %s_v = buffer.view %streams[%o0] : buffer -> view<[%n_tokens]x3x3072xf32>
+  %s_v = buffer.view %streams[%o0] : buffer -> view<[%n_tokens]x3x3072xf16>
-  %s0_c0 = vector.load %s_v[%tok, %c0, %d0] : view<[%n_tokens]x3x3072xf32> -> vector<4xf32>
+  %s0_h_c0 = vector.load %s_v[%tok, %c0, %d0] : view<[%n_tokens]x3x3072xf16> -> vector<4xf16>
+  %s0_c0 = vector.extf %s0_h_c0 : vector<4xf16> to vector<4xf32>
```

The 9 stores follow symmetrically (`vector.fptrunc` f32→f16, then store into the f16 view). The
extf/fptrunc forms are the ones the base kernel already uses for the update load (`%u_h0`/`%u_c0`) and
the mix output (`%h_a_0`) — no new instruction kinds. Kernel names, launch ABIs, grids, WG sizes and the
update/out buffer types are untouched: the variant is a drop-in replacement for the package file.

## 3. Compile evidence (gfx1151, SDK 0.3.0; full reports `work/reports/`, A/B `records/compile-c1.json`)
| root (`nc_hc_write_read_norm_…`) | VGPR | SGPR | icount | code B | occ % | spills |
|---|---|---|---|---|---|---|
| `f16_pad128_u16` | 73→86 | 48→48 | 518→634 | 3224→4020 | 100→100 | 0→0 |
| `f16_panel_k64_u16` | 70→67 | 30→32 | 572→683 | 3432→4264 | 100→100 | 0→0 |
| `dual_f16_panel_k64_u16` | 80→80 | 40→42 | 773→890 | 4684→5480 | 100→100 | 0→0 |
| `dual_dsa_f16_panel_k64_u16` | 88→80 | 42→44 | 790→906 | 4784→5596 | 100→100 | 0→0 |

All four variants: status OK, rc=0, occupancy 100 % (max_waves-limited), no spills, no occupancy
regression. The icount growth (+111…+117) is the f16↔f32 conversion expansion (`conversion_count` +72,
`vector_alu_count` +125 on pad128_u16) — ALU work added to a kernel running at 207 GB/s, hidden behind
memory latency if the bandwidth premise holds. **The compiler's own static byte counters confirm the
traffic halving** (pad128_u16): `global_load_byte_count` 216→144, `global_store_byte_count` 168→96 —
each −72 B/thread = the 9 stream loads/stores halving (9×16 B → 9×8 B); ×256 threads = 18,432 B/token
saved on load and 18,432 on store, matching the source arithmetic.

## 4. Expected byte / ceiling estimate (derived, `records/estimates.json`; NOT a measurement)
Model stated: bandwidth-bound, t_new/t_old = bytes_new/bytes_old at constant achieved GB/s — an **upper
bound** (non-stream bytes do not scale; the variant adds conversion instructions).

| kernel | 32k profile | B/token base → var | Δ | saved ≤ ms |
|---|---|---|---|---:|
| `f16_pad128_u16` | 384 launches, 654.4 ms | 86,144 → 49,280 | −42.8 % | 280.0 |
| `f16_panel_k64_u16` | 132, 226.7 ms | 86,016 → 49,152 | −42.9 % | 97.1 |
| `dual_f16_panel_k64_u16` | 240, 449.7 ms | 92,160 → 55,296 | −40.0 % | 179.9 |
| `dual_dsa_f16_panel_k64_u16` | 96, 222.2 ms | 104,448 → 67,584 | −35.3 % | 78.4 |
| **family** | **1,553.0 ms** | | | **635.5** |

635.5 ms of the recorded 32k kernel-time sum (18,753.7 ms, a lower bound — the ring dropped 7.3 % of
records) = **≤ 3.39 %** of prefill kernel time. The review's uniform-0.428 ceiling (~665 ms) is higher
because the two dual kernels carry more non-stream out bytes. Real gain ≤ the bound: the scaling premise
is the candidate's own, not proved here.

## 5. Precision / consumer expectations (why this is a model-behaviour change)

- Only numeric delta: the persistent state is stored f16 each visit — one RNE rounding, relative error
  ≤ 2⁻¹¹ = 4.88e-4, on `s ← M·s + w·u` computed in f32; read-back f16→f32 is exact.
- Accumulation over the sublayer visits (review cites retention 0.999; the m matrices are learned
  weights, not statically known): worst-case coherent drift ~72 × 4.88e-4 ≈ 3.4 % relative, random-sign
  ~√72 × 4.88e-4 ≈ 0.41 %. Whether either flips golden tokens is the gate's decision.
- Range: f16 max 65,504, min subnormal 5.96e-8 — state is embedding-scale; overflow/flush are
  data-dependent and unproven either way. Update input and mix/norm output were already f16; in-kernel
  consumers all read f32 after extf.

## 6. Risks
1. **Numerics**: state rounding compounds across visits — the review's own risk row ("model-behaviour
   change, not a kernel detail"). Gate, not argument, decides.
2. **Contract surface**: a kernel-file variant alone does NOT ship — the full site list is
   `contract_surface_for_full_rollout` in `records/kernel-opt.json` (prepare row bytes, Q4 flag offsets,
   17 more hc kernels, embed/mtp defs). A byte-zero init is bit-identical in f16 (0x0000), but the
   zero-init path was not found in snapshot.
3. **Static-only evidence**: no emulator (0.3.0 has none), no L1 fixture for any `nc_*` kernel, no
   counters; the byte estimate inherits the bandwidth-bound assumption untested.

## 7. Next gate (in order)
1. **L1 fixture** (none exists — build cost is this candidate's price of admission): streams [T,3,3072]
   f16 in, expected out vs a scalar f32 reference; the delta is bounded per element, so a tight
   per-element gate is possible.
2. **Package patch** per §6.2 with fail-closed site counts, extended to all 21 kernels.
3. **Card window** on strix-play `loom-serve-apu`, pre-registered: golden token-by-token + KL at 2k and
   32k per `docs/23` **before** any timing (review §5), paired A/B prefill only if the gate holds,
   restore + hash verify after; confirm MTP draft accounting unmoved.

## 8. What could not be determined here
- Runtime gain (`unsupported` — no card/emulator/counters by task design); 635.5 ms is a modelled upper
  bound, not a prediction. Whether the embed/mtp residual defs (outside the 17-source snapshot) switch
  to f16 cleanly cannot be read from the sources at hand; the retention constants (0.999) are the
  review's citation.
- The `panel_k64_u16` variant artifact grew 9,232→13,328 B while the others held; unexplained from
  static data, recorded as-is (`records/compile-c1.json`).

## Friction

Unclear directions: none — the task's C1 preference matched the tractable slice; C2/C4 not needed.
Surprising defaults: compiler `artifact_bytes` moved non-uniformly across roots (one +4,096 B, three
held) with no visible cause in the static reports; recorded as-is rather than chased.
Missing tooling: no L1 fixture harness for `nc_*` kernels (no `check.file.read.npy` under
`tools/c2/nemochonk-*`), so the numeric leg stops at the compile gate; `loom-compile` has no emulator,
so "compiles + byte counters agree" is the strongest static claim available on venus.

## Pre-existing findings

- `nc_embed_q8_0`/`_media` and the `nc_mtp_*` residual kernels have decls/launch sites in the snapshot
  but no defs among the 17 copied sources — the source set is not closed over the contract.
- `nc_epoch.loom:941-943` reuses 36864 for an unrelated K-buffer size; a rollout grep must not change it.
- The review's uniform-0.428 family ceiling overstates the two dual kernels by ~30 ms (665 vs 635.5 ms).