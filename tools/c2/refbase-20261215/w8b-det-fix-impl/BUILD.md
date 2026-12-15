# W8-B build record

Lane W8-B, 2026-12-15. All paths under
`/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8b-det-fix-impl/`.
Input (READ ONLY): `/home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom`
sha256 `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`.

## Build chain

```bash
cd /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8b-det-fix-impl
timeout 120 python3 mkw8b.py                     # generator; pin + anchor + count + census asserts
mkdir -p build
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
for f in casper-deployed.w8b-det.loom <pristine>; do
  for k in g_attention_fallback_list g_ink_swa_fork_copy_all g16_ink_attn_split_listed \
           g16_ink_attn_split_listed_swa g16_ink_attn_combine_listed; do
    timeout 900 $LC $f --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root=@$k \
      --output=build/<tag>_$k.hsaco --compile-report=details \
      --compile-report-output=build/<tag>_$k.report.json
  done
done
timeout 300 $LC casper-deployed.w8b-det.loom ... --root=@g_token_info ...   # canary, untouched kernel
```

All 11 compiles exit 0, 0 parse/type errors (5 changed roots on patched + same 5 on pristine +
canary). Whole patched file parse+typecheck is implied by every root compile (the compiler parses
the whole file before specializing the root).

## Generator (mkw8b.py, sha256 c801ebbc...)

Pin sha256+md5; every anchor exact-once inside its brace-matched kernel range; substitutions
count-asserted; new SSA names asserted unused before insertion; post-rewrite census:
`[%fallback_count]` 192->0, ` : [buffer](` 192->0, `view.atomic.rmw` 4->2 (the 2 remaining are
pristine :42849/:42912, workgroup-local scatter kernel, out of scope), `workgroups(%count,` 3->0,
kernel.def export 134->134, kernel.launch count unchanged, `view<260xi32>` 13->0 / `view<520xi32>`
0->20. Output: 1,404-line patch, 110 hunks, hunk range [17890, 81461].

## What did not work (with the number that killed it)

1. **mkw8b v1 post-assert `view.atomic.rmw == 0` file-wide** — failed closed: the file has 4
   atomics, not 2. The extra two (pristine :42849, :42912) are a workgroup-local scatter/compaction
   kernel outside this lane. Assert relaxed to == 2 with the two builder slots named explicitly.
2. **Compile v1, TYPE/001 at :31643/:31781** — `scalar.cmpi` result annotation written `: i1`;
   the file's idiom annotates the *operand* type (`: i32`). Fixed in PREAMBLE_NEW/LIVE_NEW_COMBINE.
3. **Compile v1, PARSE/009 at :18023** — "op 'scf.for' expects 1 results, got 0": a value-producing
   `scf.for ... -> (i32)` whose result is **not captured** fails to parse. Isolated reproduction
   `/tmp/t3.loom` (same shape, uncaptured) reproduces the exact error; `/tmp/t5.loom` (captured,
   value unused) compiles exit 0. Phase-5 loop now captures `%cw8b_nend` (unused). Note the
   in-file census had 0 precedents for this shape — that is why it was not caught by idiom-matching.
4. **Canary `@g_ink_attention_flash2_ts2` on gfx1201** — TARGET/052 (function authored
   `target(@rdna3)`); identical error on pristine and patched (1 error each), i.e. pre-existing
   target selection, not patch-induced. Canary switched to target-neutral untouched `@g_token_info`
   (exit 0). The gfx1201 model path uses the `_rdna4` variants anyway.

## Metrics (gfx1201, loom-compile 0.3.0; reports under build/, table = metrics_out.txt)

| kernel | tag | VGPR | SGPR | occ | limit | LDS | spill | sbytes | wmma | dot | s_alu | v_alu | icount | bytes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| g_attention_fallback_list | base | 13 | 32 | 100 | max_waves | 1040 | 0 | 0 | 0 | 0 | 100 | 142 | 526 | 2776 |
| g_attention_fallback_list | w8b  | 16 | 34 | 100 | max_waves | 2080 | 0 | 0 | 0 | 0 | 144 | 226 | 803 | 4264 |
| g_ink_swa_fork_copy_all  | base |  4 | 20 | 100 | max_waves |    0 | 0 | 0 | 0 | 0 |  63 |   6 | 109 |  540 |
| g_ink_swa_fork_copy_all  | w8b  |  4 | 20 | 100 | max_waves |    0 | 0 | 0 | 0 | 0 |  48 |   6 |  89 |  452 |
| g16_ink_attn_split_listed | base | 56 | 34 | 100 | max_waves |    0 | 0 | 0 | 0 | 0 |  98 | 104 | 324 | 1672 |
| g16_ink_attn_split_listed | w8b  | 56 | 34 | 100 | max_waves |    0 | 0 | 0 | 0 | 0 | 107 | 104 | 338 | 1728 |
| g16_ink_attn_split_listed_swa | base | 56 | 44 | 100 | max_waves |    0 | 0 | 0 | 0 | 0 | 119 |  80 | 305 | 1596 |
| g16_ink_attn_split_listed_swa | w8b  | 56 | 44 | 100 | max_waves |    0 | 0 | 0 | 0 | 0 | 129 |  80 | 317 | 1644 |
| g16_ink_attn_combine_listed | base | 16 | 20 | 100 | max_waves |    0 | 0 | 0 | 0 | 0 |  63 |  61 | 203 | 1048 |
| g16_ink_attn_combine_listed | w8b  | 16 | 24 | 100 | max_waves |    0 | 0 | 0 | 0 | 0 |  77 |  61 | 223 | 1128 |

Reading: occupancy 100% and zero spills everywhere, before and after. The builder grows as
designed (VGPR +3, SGPR +2, LDS 1040->2080 B from the doubled scratch, icount +53% from the two
extra 256-lane prefix loops and the dense writes replacing the atomic loop) — it launches once per
step. fork_copy *shrinks* (icount -18%: the gate lost three predicates). The three consumers grow
+4..10% icount (dense-list decode + combine's deadl gating); combine SGPR +4, all still occ 100,
no spills.