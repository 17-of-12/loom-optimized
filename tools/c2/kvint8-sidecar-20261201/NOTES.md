# NOTES — int8 KV side-arena variant (2026-12-01)

Stride stays 1024 (the APU code path that already works is untouched); the per-32-element f16
block scales of the 8 K planes move to a side arena at byte `pool × 16384` of the KV arena
buffer. Everything was run, nothing is assumed; the 1088 variant is unchanged and not deployed.

## What is verified

1. **Patcher chain, fail-closed.** `patch_sidecar.py` applies store → read → storage in order with
   exact sha pins at every stage input/output, per-site occurrence-count checks, and named errors
   (`kvint8-sidecar: FAIL: <reason>`). `--selftest` = 6 checks, all PASS (ok-path; wrong-sha
   rejection; two count-mismatch rejections; unit-line drift rejection; anchor-missing rejection).
   Final artifacts pinned: llm-sidecar sha256 `37e60bdc…`, storage-sidecar `41b3c7b9…`
   (full 64-hex in the patcher). Regeneration is byte-identical.
2. **Compile gate (10 patched kernels, real per-target compiles):** 8 kernels on
   `amdgpu:gfx1151` (`g_ink_kv_prep_store`, `…_lv`, `g_ink_attn_split`, `…_span`, `…_span_l1`,
   `g_ink_attention_flash2_ts2`, `g_ink_attention_flash2_partial`, `g16_ink_attn_split_listed`) and
   the two `target(@rdna4)` kernels on `amdgpu:gfx1201` (`g_ink_attention_flash2_ts2_rdna4`,
   `…_partial_rdna4`) — **all rc=0** (sizes 9184–62456 B). Control: compiling the same sidecar
   file with an incompatible target (rdna3-targeted `g_ink_attention_flash2_ts2` for
   `amdgpu:gfx1201`) fails `TARGET/052` — the compiler genuinely specializes each kernel against
   the requested target, so the passes are real per-target compiles, not a cache echo.
3. **Store probe (gfx1151 emulator, bridge exit 0):** the patched store wrote the side arena;
   vs a numpy int8×f16-block-scale reference: K codes **100.0000% exact** (8192/8192), K scales
   **100.0000% bit-exact** `f16(amax/127)` (256/256), V e4m3 100.0000% (8192/8192). Cross-checks:
   K codes byte-identical to the 1088 variant's code region; V plane byte-identical; all unused
   side-plane slots (planes 1–15's scale slots + reserved code planes) kept their `0xA5` fill.
4. **Reader probes (gfx1151 emulator, bridge exit 0):**
   - `g_ink_attn_split` (smallest split reader): pm/pl/po **100.0000% close** (3312/3312,
     3312/3312, 423936/423936); at pos=0 the output is **bit-exact** vs the f16-K reference
     (po == V, l == 1); 1910/1910 inactive splits untouched.
   - `g16_ink_attn_split_listed`: **100.0000% close** (1944/1944, 1944/1944, 248832/248832);
     pos=0 bit-exact; 47/47 inactive untouched.
   - "Close" = within the f16 rounding gate of the numpy reference; exact % is lower only because
     the reference is computed in f32 and the kernel's f16 dot rounds — the pos=0 bit-exact check
     is the strong one (identical inputs → identical results).
5. **Negative controls (both fail as required):** interpreting the K codes with a wrong scale
   block puts 78.6% of po beyond the gate; the e4m3-era interpretation puts 100% of pm beyond it;
   the correct int8 reference puts 0.000000% beyond.
6. **Storage drift is pre-existing and unchanged.** Standalone `loom-compile` of both pristine and
   sidecar `storage.loom` fails with the **identical** 13-error set (`AMDGPU/034`, config-only
   file, root `@g_storage_reserve`); a path-stripped `diff` of the two error sets is empty. The
   sidecar's extra comment lines shift only the reported line numbers. This file compiles in the
   real package build, not standalone (same as pristine).

**Incident — the 1-key probe caught a real bug before sign-off.** The first sidecar build
computed the split-family unit offset as `%sco = %sco_base + %js_off`, omitting the `+ %sc_base`
term that the listed kernel's per-key unit correctly carried (its `%sco0` was a full
g_kv_offset8s result, not a page-relative one). The 1-key probe failed immediately — K-heads 0–3
scored NaN, K-heads 4–7 scored zero (a scale read landing in the middle of the code region) —
bisecting the offset terms isolated the missing base. The patcher's unit and four-way-unroll
templates were fixed to `%sco = %sc_base + %sco0`, the final SHA pin re-baked (code changed), and
the entire compile gate and check suite re-run clean, as recorded above. This is exactly the
failure mode the emulator gate exists to catch.

## What is NOT verified

- **Span / span_l1 / flash2 kernel execution.** All four (plus their rdna4 twins) are patched and
  compile-verified, but only `g_ink_attn_split` and `g16_ink_attn_split_listed` were driven on the
  emulator. The dequant units in the untested kernels are line-identical to the driven ones (same
  `%sco = %sc_base + %sco0` pattern, same `sitofp × mulf` chain; the flash2 twins add the same
  `fptrunc f16` the 1088 variant carried). A full card window should exercise them.
- **Full-size pool.** Probes ran at pool = 1024 positions. The 589,824-position arena arithmetic
  below is checked against the program, but a real commit of 9.5625 GiB of pool (code + side) on
  the APU is the load test's job.
- **Non-identity page maps (eviction/swapping).** Probes use an identity page map. `g_kv_offset8s`
  clones `g_kv_offset8`'s page-map lookup verbatim (same 16-position pages, same row-record `map64`
  read, same assumes), so side slots track code slots page-for-page — but that has not been driven
  under an evicted layout.
- **APU load.** Explicitly out of scope for this task (separate round). No deploy, no card, no
  service restarts were done.
- **Proofs.** No `index.assume` was broken: every assume in the patch either exists in the
  pristine kernel already or is an identical copy of one the 1088 variant shipped and compiled.
  The stop condition ("side-arena cannot be expressed without breaking a proof") never triggered.

## Arena arithmetic (from the program, not the brief)

`storage.loom` (pristine lines 51–56 → sidecar lines 54–67, quoted in the acceptance section):
the pool region is `16 planes × pool × 1024 B = pool × 16384 B`, then the side arena adds
`%sca_bytes = pool × %sca_pos_bytes` with `%sca_pos_bytes = 1024 : i64`, and **only then** does
`%biased_pool = %pool_plus_sca + %alignment_bias` feed the slot arithmetic — so the arena
allocation, slot count, and all downstream origins grow consistently from this one site.

With pool = 589,824 positions (4 × 147,456; `docs/KVINT8-APU-AB.md`):

| region | bytes | size |
|---|---|---|
| code region (16 × pool × 1024, unchanged) | 9,663,676,416 | 9.0 GiB |
| **side arena (pool × 1024, NEW)** | **603,979,776** | **576.0 MiB** |
| total pool region (pool × 17408) | 10,267,656,192 | 9.5625 GiB |
| 1088 variant's whole pool (pool × 17408, for comparison) | 10,267,656,192 | 9.5625 GiB — **identical** |

The side arena's total pool size is **byte-identical to the 1088 variant's**: 16 × (1088 − 1024) B
= 1024 B of side space per position, exactly what the 1088 stride added per position. So the
sidecar moves the same 603,979,776 B of scale storage to a different location (a contiguous tail
region instead of an interleaved per-position pad) at zero total cost. The side layout uses
1024 B/position mirroring the 16-plane geometry (8 K planes × 64 B used + 8 V-plane slots
reserved so `g_kv_offset8s` is a verbatim clone of `g_kv_offset8` with `%position_bytes = 64`);
the brief's bare-minimum layout (128 B/position, K planes only) would be 589,824 × 128 =
75,497,472 B (72.0 MiB) — 8× cheaper, at the cost of a non-symmetric plane→side-slot mapping in
the offset function. Both fit the 28 GiB pool limit with wide margin; which one to ship is a
load-test decision (see risks).

## Risks a load test must settle

Stride is unchanged, so the 1088 commit-scheduling fault (isolated to the stride value) should
not recur by construction. The chief residual risk is **the new buffer's own sizing and alignment**:

1. **Allocation covers the tail.** `%biased_pool` now includes `pool × 1024`; the allocator must
   hand the arena a buffer ≥ pool × 17408 + bias with the package's usual alignment, and the
   service's pool accounting (which reads `storage.loom`'s geometry exports) must report the new
   size. A first-load smoke test on the APU settles this.
2. **Elastic commit of the new region.** The 1088 fault showed loom-serve 0.3.0's elastic
   backing can schedule pool-page commits late. The side arena is a *new* contiguous tail region
   (576 MiB) that the store kernel writes into on every token; the load test must confirm writes
   there commit before readers touch them (the store writes codes and scales in the same kernel
   pass, but they land in two different byte ranges of the pool).
3. **Eviction coherence.** Side slots follow the same page map as code slots by construction;
   under an evicted/swapped layout the load test should confirm a swapped-in position's scale
   lands where `g_kv_offset8s` computes (the probe's identity map never exercised re-mapping).
4. **576 MiB vs 72 MiB choice.** If the tail region's commit behavior or the alignment bias
   interacts badly with a larger contiguous side region, the 128 B/position minimum layout is the
   fallback (requires a new `g_kv_offset8s` mapping; everything else is unchanged).
5. **Untested kernels in production paths.** `span`, `span_l1`, and the flash2 families are
   compile-verified only; the APU load test should route through them (long context → flash2
   partial; the split_span path is the default decode path).

## Acceptance evidence (pasted)

### Patcher selftest

```
$ python3 patch_sidecar.py --selftest
selftest: ok-path full chain (offset8s + store + 3 reader kinds + storage): PASS
kvint8-sidecar: FAIL: stage_storage input (pristine storage.loom): sha mismatch, got 923ed1f6c78a736a902392a1e9c104445b3a0dc0dac41c83db1cb37aeb1f3877 want 5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
selftest: wrong-sha rejection (storage input drift): PASS
kvint8-sidecar: FAIL: fixture/K block: expected 1 occurrences of site, found 2
    %kv = buffer.view %k_in[%zero] : buffer -> view<[%tokens]x8x32x4xf32>
    %k0 = vector.load %kv[%tok, %kh, %lane, %c0] : view<[%tokens]x8x32x4xf32> -> vector<4xf32>
    %ksq = vector.dotf<reassoc|contract> %k0, %k0, %zero_f : vector<4xf32>, vector<4xf32>, f32
    %ktot = kernel.subgroup.reduce<a
selftest: count-mismatch rejection (duplicated K block): PASS
kvint8-sidecar: FAIL: fixture/split/units: expected 2 occurrences of site, found 3
              %j_off = index.scale %j, %pos_bytes : index, offset -> offset
              %ko = index.add %ko_base, %j_off : offset
              %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>
              %kh8 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4
selftest: count-mismatch rejection (extra split unit): PASS
kvint8-sidecar: FAIL: fixture/split/units: expected 2 occurrences of site, found 1
              %j_off = index.scale %j, %pos_bytes : index, offset -> offset
              %ko = index.add %ko_base, %j_off : offset
              %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>
              %kh8 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4
selftest: drift rejection (altered unit line): PASS
kvint8-sidecar: FAIL: selftest/noanchor: expected exactly 1 occurrence of site, found 0
// Q4_K / Q5_K 6-bit scale and minimum of group `group` (0-7) of a superblock,
selftest: site-missing rejection (Q4_K anchor gone): PASS
selftest: 6 checks passed            (rc=0)
```

### grep -n before/after — storage declaration

```
$ grep -n 'kv_position_bytes\|plane_count\|plane_bytes\|pool_bytes\|biased_pool' \
    tools/c2/kvint8-storage-20261201/storage.loom | head -6          # BEFORE (pristine)
51:  %kv_position_bytes = scalar.constant 1024 : i64
52:  %plane_count = scalar.constant 16 : i64
53:  %plane_bytes = scalar.muli %pool, %kv_position_bytes : i64
54:  %pool_bytes = scalar.muli %plane_bytes, %plane_count : i64
55:  %biased_pool = scalar.addi %pool_bytes, %alignment_bias : i64
56:  %pool_slots = scalar.divui %biased_pool, %slot_stride : i64

$ grep -n 'kv_position_bytes\|plane_count\|plane_bytes\|pool_bytes\|sca_pos_bytes\|sca_bytes\|pool_plus_sca\|biased_pool' \
    work/storage-sidecar.loom | head -8                               # AFTER
54:  %kv_position_bytes = scalar.constant 1024 : i64
55:  %plane_count = scalar.constant 16 : i64
56:  %plane_bytes = scalar.muli %pool, %kv_position_bytes : i64
57:  %pool_bytes = scalar.muli %plane_bytes, %plane_count : i64
63:  %sca_pos_bytes = scalar.constant 1024 : i64
64:  %sca_bytes = scalar.muli %pool, %sca_pos_bytes : i64
65:  %pool_plus_sca = scalar.addi %pool_bytes, %sca_bytes : i64
66:  %biased_pool = scalar.addi %pool_plus_sca, %alignment_bias : i64
```

(lines 58–62 between 57 and 63 are the side-arena comment block, S1/S2 in SPEC-SIDECAR.md)

### grep -n before/after — one store site (`g_ink_kv_prep_store`)

```
# BEFORE (evidence/programs/llm.v0.1.2-deployed.loom 23398–23400)
    %k8 = vector.fptrunc %kout : vector<4xf32> to vector<4xf8E4M3>
    %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>
    vector.store %k8, %kc[%kh, %lane, %c0] : vector<4xf8E4M3>, view<8x32x4xf8E4M3>

$ grep -n 'view.store %kd16\|%sco = index.add %sc_base, %sco0' work/llm-sidecar.loom   # AFTER
23447:    %sco = index.add %sc_base, %sco0 : offset
23449:    view.store %kd16, %ksv[%kh, %kblk] : f16, view<8x4xf16>
```

### grep -n before/after — one read site (`g_ink_attn_split`, unit A)

```
# BEFORE (evidence/programs/llm.v0.1.2-deployed.loom 23537–23539)
              %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>
              %kh8 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>
              %k4 = vector.extf %kh8 : vector<4xf8E4M3> to vector<4xf32>

# AFTER (work/llm-sidecar.loom 23594–23602)
              %sco0 = index.add %sco_base, %js_off : offset
              %sco = index.add %sc_base, %sco0 : offset
              %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xi8>
              %kq4 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xi8> -> vector<4xi8>
              %ksv = buffer.view %arena[%sco] : buffer -> view<8x4xf16>
              %ks16 = view.load %ksv[%kh, %kbl] : view<8x4xf16> -> f16
              %ksf = scalar.extf %ks16 : f16 to f32
              %ksv4 = vector.splat %ksf : vector<4xf32>
              %kx4 = vector.sitofp %kq4 : vector<4xi8> to vector<4xf32>
```

### Compile result (work/compile/gate2.log)

```
21:48:42 gate start (re-run after sc_base fix)
21:48:42 rc=0 g_ink_kv_prep_store gfx1151 size=9192
21:48:43 rc=0 g_ink_kv_prep_store_lv gfx1151 size=9192
21:48:43 rc=0 g_ink_attn_split gfx1151 size=9184
21:48:43 rc=0 g_ink_attn_split_span gfx1151 size=13288
21:48:43 rc=0 g_ink_attn_split_span_l1 gfx1151 size=13296
21:48:43 rc=0 g_ink_attention_flash2_ts2 gfx1151 size=41968
21:48:44 rc=0 g_ink_attention_flash2_partial gfx1151 size=62456
21:48:44 rc=0 g16_ink_attn_split_listed gfx1151 size=9200
21:48:44 rc=0 g_ink_attention_flash2_ts2_rdna4 gfx1201 size=33792
21:48:44 rc=0 g_ink_attention_flash2_partial_rdna4 gfx1201 size=50184
21:48:44 gate done

$ # control: same file, incompatible target (work/compile/control.log)
$ loom-compile work/llm-sidecar.loom --root=@g_ink_attention_flash2_ts2 --target=amdgpu:gfx1201
work/llm-sidecar.loom:25259:1: error [TARGET/052]: function '@g_ink_attention_flash2_ts2' target record '@rdna3' is incompatible with specialization target 'gfx1201'
  (rc=1 — target records are enforced, so the rc=0 lines above are real per-target compiles)
```

### Emulator exit code and agreement rates (check-run-2.log tail; `check_sidecar.py` exit 0)

```
== 3. STORE probe g_ink_kv_prep_store (gfx1151 emulator) ==
  run g_ink_kv_prep_store ok
  K codes exact (int8 vs numpy)            : 100.0000%  (8192/8192)
  K codes within +/-1 LSB (tie rounding)   : 100.0000%  (8192/8192)
  K scales bit-exact f16(amax/127)         : 100.0000%  (256/256)
  V e4m3 (device vs numpy model)           : 100.0000%  (8192/8192)
  cross-check: K codes byte-identical to 1088 arena: yes
  cross-check: V plane byte-identical to 1088 arena: yes
  geometry: side planes 1..15 + code planes 2..15 keep 0xA5 fill: yes
== 4a. probe g_ink_attn_split (gfx1151 emulator) ==
  run g_ink_attn_split ok
  pm: exact 42.0592%  close 100.0000%  (3312/3312)
  pl: exact 93.7500%  close 100.0000%  (3312/3312)
  po: exact 93.1777%  close 100.0000%  (423936/423936)
  t0 (pos=0): l==1 exact; po==V bit-exact  ok
  inactive splits untouched: 1910/1910
== 4b. probe g16_ink_attn_split_listed (gfx1151 emulator) ==
  run g16_ink_attn_split_listed ok
  part_ml.m: exact 36.1111%  close 100.0000%  (1944/1944)
  part_ml.l: exact 95.8333%  close 100.0000%  (1944/1944)
  part_acc: exact 95.6292%  close 100.0000%  (248832/248832)
  t0 (pos=0): l==1 exact; acc==V bit-exact  ok
  inactive splits untouched: 47/47
== 5. negative controls (offline) ==
  wrong scale block: po beyond-gate fraction 0.7858 (must be >= 0.5)
  e4m3-era K interpretation: pm beyond-gate fraction 1.0000 (must be >= 0.5)
  correct int8 reference: po beyond-gate fraction 0.000000 (must be ~0)
CHECK_SIDECAR PASS  (10s)          <- exit 0
```

### wc -l per file

```
   1038 patch_sidecar.py
    710 check_sidecar.py
    177 SPEC-SIDECAR.md
    305 NOTES.md
  83932 work/llm-sidecar.loom      (pristine: 83582; +350 patch lines)
    227 work/storage-sidecar.loom  (pristine: 216; +11)
```

### Side-arena byte arithmetic from the program (work/storage-sidecar.loom 54–67)

```
  %kv_position_bytes = scalar.constant 1024 : i64        # unchanged from pristine
  %plane_count = scalar.constant 16 : i64                # unchanged
  %plane_bytes = scalar.muli %pool, %kv_position_bytes   # pool × 1024 per plane
  %pool_bytes  = scalar.muli %plane_bytes, %plane_count  # pool × 16384 (code region)
  %sca_pos_bytes = scalar.constant 1024 : i64            # 16 planes × 64 B per position
  %sca_bytes  = scalar.muli %pool, %sca_pos_bytes        # pool × 1024 (side arena, NEW)
  %pool_plus_sca = scalar.addi %pool_bytes, %sca_bytes   # pool × 17408
  %biased_pool   = scalar.addi %pool_plus_sca, %alignment_bias
```

At pool = 589,824: side arena = 589,824 × 1024 = **603,979,776 B = 576.0 MiB**; total pool
region 10,267,656,192 B (9.5625 GiB, byte-identical to the 1088 variant's pool) vs 28 GiB limit.

## Boundaries honored

Worked on copies in `work/`; `evidence/` untouched; no deploy, no card, no service restart, no
git commit. Every compile used `timeout 120`, every bridge run `timeout 300`, absolute paths.
