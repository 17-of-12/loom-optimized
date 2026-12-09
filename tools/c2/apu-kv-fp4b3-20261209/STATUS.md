# apu-kv-fp4b3-20261209 — recovered lane record

**Written by the orchestrator, 2026-12-09**, after the lane's session was killed mid-report (its last
action was reading this directory's `REPORT.md`, which is still the copied fp4q predecessor). Every
number below is read back from a file committed in this directory; nothing is retyped from a
transcript. `REPORT.md` is the inherited fp4q report, kept for §§1-3 provenance, and is **not** this
lane's report.

## What the lane was dispatched to settle

The fp4q lane ended with a stated residual and a stated hypothesis:

> the eight `view<8xf8E4M3>` prologue reads in `g_ink_attention_flash2_far` still address as fp8 while
> the patched sites address as fp4 pair-records, so `arena_views()['carrier']` vs `['fp4_record']` is
> the scorer's open question.

Deliverable: establish what those sites address, decide whether one view can carry both planes, and
either re-run the chain green or write the minimal structural change and stop.

## What it produced

| artifact | what it is |
|---|---|
| `records/sites.md`, `records/sites.json` | the four addresses (eight loads) in far, the addresser they use, and the byte arithmetic that decides the view question |
| `work/far_two_view.py` | the structural change: K and V get their own `buffer.view`, the select moves from the offset to the value |
| `work/out/llm.fp4b3-far2v.loom` | the changed program, sha256 `565b74dee4640d227a2b279c7b84ab27dde6261bc30d7517f8ec50194f451a85` |
| `records/far2v-compile.md` | compile evidence, gfx1151: far `2,285 -> 2,666` instructions, SGPR 62 -> 58, VGPR 238 -> 232, OK |
| `work/l1/runs/chain3/fp4b3-{own,own-r2,far2v}-L7-identity/` | three chain runs: the control twice and the changed program once |

## The measured result

All three fp4 arms, same writer object (`50a5267756374b84`), same inputs (`k_in` `12c99ef6`,
`v_in` `74eb4ee6`, `origins` `1a2169d2`, `info` `021b7080`):

| arm | program | writer exact / n | diffs | slots | arena sha | far out exact | far NaNs | ts2 NaNs |
|---|---|---:|---:|---:|---|---:|---:|---:|
| fp4q2 (inherited) | `dc22eaf78f55` | 11,258,587 / 11,305,408 | 46,821 | 107/256 | — | 240,020 | 49,152 | 49,152 |
| own r1 | `dc22eaf78f55` | 11,258,600 | 46,808 | 107/256 | `63e0eb41` | 240,020 | 49,152 | 49,152 |
| own r2 | `dc22eaf78f55` | 11,261,547 | 43,861 | 100/256 | `c0b67346` | 240,020 | 49,152 | 49,152 |
| far2v | `565b74dee464` | 11,255,043 | 50,365 | 115/256 | `5a9c1ebc` | 240,020 | 49,152 | 49,152 |

Reference arm (unchanged fp8 program through this harness): writer `20,971,520/20,971,520` exact,
far `24,762` exact, `max_abs 0.01466`.

## What that settles, and what it does not — checked, not assumed

1. **The far2v arm is a null control, not a refutation.** The change replaces
   `ld_base0 = select(is_k, k_plane_off, v_plane_off) + select(is_k, k_bo0, v_bo0)` with the two
   arms written out and the select moved to the loaded value. For `is_k` true it is
   `k_plane_off + k_bo0 + psel`; false, `v_plane_off + v_bo0 + psel`. Byte-for-byte the same
   addresses, and the second load is `+c128_o` / `+pos_bytes` in both. So the identical far and ts2
   scores are **by construction**, and they neither confirm nor refute the both-plane hypothesis.
   What it does establish: a record with two encodings is expressible (two views + a value select,
   +381 instructions on far), if a reader ever needs both.
2. **The residual's cause is the intra-record arithmetic, not the eight sites.** The retyped writer
   stores `vector<4 x i8>` into `view<8x32x4xi8>` = **1,024 B per plane** at pair offsets `+0` (K)
   and `+528` (V) inside a **1,104 B** record, so 1,024 + 1,024 − 1,104 = **944 B of every record
   (85.5 %) is written twice**, by different workgroups, in no fixed order. `apu-kv-fp4b-patch-20261208/REPORT.md`
   §6.1 predicted exactly this and named the fix (retype to `f4e2m1`, halve the intra-record steps
   `%kv_off = %kv*128`, `%kc_off = %l_d4*8`, `%c128_o = 64`, add the quantizer and the dequant);
   the retype lanes changed only the view carriers, so the steps are still e4m3-sized.
3. **The writer's score is not repeatable, and the records show it.** `own r1` and `own r2` are the
   same program, the same HSACO and the same inputs, and the device's arena differs by sha256
   (`63e0eb41` vs `c0b67346`), 46,808 vs 43,861 diffs. That is a race over the 944 overlapping bytes,
   which is consistent with (2) and means the writer's `n_exact` cannot adjudicate any fp4 arm until
   the overlap is gone.
4. **The 49,152 NaNs are steady at one eighth of the far output (49,152 of 393,216)** across all four
   arms and both programs, so they track the *data* the writers leave, not the code path the far2v
   change touched.

## Next step, precisely

The value path from `apu-kv-fp4b-patch-20261208/REPORT.md` §6.1 — the half of the fp4 track that does
not exist yet: retype the 21 K + 25 V sites to `f4e2m1`, apply the e8m0 scales, halve the three
intra-record step constants, and re-run this chain. Until then every fp4 L1 arm is red by
construction, and the 46 % byte claim stays a geometry claim.

## Reproducing

```bash
cd tools/c2/apu-kv-fp4b3-20261209
python3 work/far_two_view.py            # -> work/out/llm.fp4b3-far2v.loom + records/sites.{json,md}
python3 work/compile_counts.py --retyped work/out/llm.fp4b3-far2v.loom \
    --outdir work/compile-far2v --json records/far2v-compile-counts.json \
    --markdown records/far2v-compile.md --only g_ink_attention_flash2_far
cd work/l1 && python3 chain3.py --mode program --kernel-map kernel-map.fp4b3-far2v.json \
    --layer 7 --page-map identity
```
