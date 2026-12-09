# apu-kv-fp4-parameter-space-20261209 — fp4 pair layout: legal parameter space + physical32 honesty

CPU-only lane (lean-kernel worktree `/home/austinsr/wt/fpx`). Decides the fp4 pair
layout's legal parameter space and closes the physical32 over-promise for the pair
program. Decision record: `lean-kernel:decisions/2026-12-09-fp4-parameter-space.json`.

## Inputs (pinned)

| artifact | sha256 | path |
|---|---|---|
| pair program (unpatched) | `565b74dee4640d227a2b279c7b84ab27dde6261bc30d7517f8ec50194f451a85` | `loom-optimized:tools/c2/apu-kv-fp4b3-20261209/work/out/llm.fp4b3-far2v.loom` |
| pair storage | `697d1256462277e3168c04eb46e214070fe129d43b206b21f2b3b36bbfb899aa` | `loom-optimized:tools/c2/apu-kv-fp4b-patch-20261208/work/storage.f4e2m1-pair.loom` |
| patched program (this lane) | `85b7313cf324b430f1276554eedacbc3cea342519c5364cf9d3404dbc2c141a4` | `out/llm.fp4b3-far2v.assume-honest.loom` |

Deck (staged, both pools explicit): rows 4, context 196,608, memory 68,719,476,736 B,
pool kv 4,194,304, pool draft 16,777,216. memory_bytes alone derives pool 7,780,737,
which the program's pool assume `[16, 4,194,304]` refuses (`POOL_NOT_ADMITTED`,
measured: `records/gate-pair-derived-pool.json`).

## What was measured

1. **Pre-patch sweep** (`lean-kernel:scripts/parameter-space.py sweep`, record
   `records/sweep-pair-prepatch.json`): 11 arena-addressing kernels; 9 legal boxes
   refused points (36 disagreements: 9 physical32 deck-basis, 9 position top, 7 plane
   top, 7 pool kv top, 2 pool draft top, 2 BOUNDS_UNBOUNDED). The physical32 assumes
   (`range(%physical32, 0, 134217727)`, two sites: `@g_kv_offset8` line 62,
   `@g_kv_offset` line 27) admit 2^27−1 while the arenas refuse at:
   - kv region (1,104 B × 8 planes, arena 37,044,092,928 B): deck-basis threshold
     2,097,152; TOP-basis threshold **262,143** — the honest bound is 262,142, not
     262,143, because the e4m3 readers still move 1,024 B spans and at the last
     record the V access sits at record_base + 528 with width 1,024, overrunning the
     arena end by 447 B at slot = pool−1 (measured last byte arena+975 at physical32
     262,143, plane 15).
   - draft region (2,048 B × 2 planes, arena 68,719,476,736 B): top-basis threshold
     1,048,576 at both bases → bound 1,048,575.
2. **The patch** (`lean-kernel:scripts/fp4-pair-assume-honest.py`, selftest PASS with
   5 negative controls): two literals, 134,217,727 → 262,142 (kv) and → 1,048,575
   (draft). Chosen over "make the arena the refusing side" because the assume is the
   over-promising side and the storage geometry is the pair contract; the arena
   refusing earlier would move the pair's own geometry.
3. **Post-patch sweep** (`records/sweep-pair-postpatch.json`): 9/9 legal boxes,
   **0 refused points**, 18/18 points legal, disagreements 36 → 2 (both
   BOUNDS_UNBOUNDED — the two `scf.for` kernels whose arena-address leaves carry no
   `index.assume`; a pre-existing class, unchanged by the patch). Box sup corners:
   kv physical32 262,142 → last byte 37,044,076,239 (arena−16,689, in bounds);
   draft physical32 1,048,575 → last byte 68,719,476,735 (arena−1, in bounds).
   Production's 12,288 stays admitted (deck points in_bounds, both regions).
4. **Arena gate** (`records/gate-pair.json`, `gate-postpatch.json`): unpatched pair
   PASS, patched pair PASS (stride `[1104, 2048]` vs storage `[1104, 2048]`, bounds at
   the stated pools). The deployed program (c8ab834b) against this storage refuses
   STRIDE_MISMATCH (`records/gate-deployed-vs-pairstorage.json`).

## What the pair layout changes vs the deployed layout (measured)

- Newly illegal: physical32 ∈ [2,097,152, 3,932,159] at the deck basis (deployed
  refused only ≥ 3,932,160); physical32 = 262,143 at the top basis (deployed refused
  ≥ 262,144); the 1,024 B stride itself (undeclared by the pair storage).
- Newly legal: the 1,104 B record stride (declared, matched); nothing else at the
  fixed deck — the pair arena (37.0 GB) is smaller than the deployed arena (68.7 GB),
  so every admitted point set is a subset; the density gain (8,832 vs 16,384 B/token)
  is unbanked unless the pool assume ceiling rises (separate decision; the deck's
  explicit pool is the program's own ceiling).
- Launch shapes: 3 store kernels (`g_ink_kv_prep_store`, `g_ink_kv_prep_store_lv`,
  `g_ink_sconv1_dyn_kv_prep_store`) move `legal_in_model` → `outside_proved_model`
  (the 1,104 B row is not divisible by lane 256; the device still launches them — the
  proved KV model does not cover them). legal_in_model 5 → 2 of 248 shapes.
- The stride record itself: `WaveTheorem.Campaign.fp4_pair_stride_consistent`
  (proved_symbolic, zero axioms) — pair region (planes 8, pool 4,194,304), pair
  (1104, 1104) coherent.

## Reproduce

```bash
cd /home/user/projects/lean-kernel   # worktree /home/austinsr/wt/fpx
python3 scripts/parameter-space.py sweep \
  --program  <pair program> --storage <pair storage> \
  --json records/sweep-pair-prepatch.json
python3 scripts/fp4-pair-assume-honest.py --output out/llm.fp4b3-far2v.assume-honest.loom
python3 scripts/parameter-space.py sweep \
  --program  out/llm.fp4b3-far2v.assume-honest.loom --storage <pair storage> \
  --registry <registry with the assume-honest entry> \
  --json records/sweep-pair-postpatch.json
python3 scripts/arena-geometry-check.py out/llm.fp4b3-far2v.assume-honest.loom \
  <pair storage> --rows 4 --context 196608 --memory-bytes 68719476736 \
  --pool kv=4194304 --pool draft=16777216 --json records/gate-postpatch.json
```

The records directory and `out/` follow the campaign work/-dir convention (host-local,
pinned by sha256 in the registry entry and the decision record); they are not commits
of this repository.