# SPEC-CORRECTION — apu-f16-arena-20261206 (the "22 call sites" wording)

Filed as investigation 06ccbc87-6b69-49a4-a1a5-93191d089695 (pi-dispatch, category docs,
2026-12-06). This file is the permanent, unambiguous statement of what the f16-arena task
actually retargets. **Do not build a next variant from the original task wording** — it names
a site that does not exist.

## The wording the task used (as received)

> the f16 arena switches the global KV planes to f16 and retargets
> `@g_kv_offset8 … 22 call sites` in `flash2_far` and `flash2_ts2`
> … the per-position bytes (16,384)

Two things in that sentence are wrong as a build instruction:

1. **The "22 call sites" figure is a program-wide count, not far's or ts2's.**
2. **16,384 B/position is the pool figure (16 planes × 1,024 B), not an addresser constant.**
   The per-plane addresser constants are `%position_bytes 2048` (f16, `base.llm:10`) and
   `%pos_bytes 1024` (fp8, `base.llm:37`); the pool figure comes from
   `work/ref/storage.loom:51-54` (`%kv_position_bytes 1024`, `%plane_count 16`).

## The measured scope (deployed program, sha256 `854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360`)

Verified 2026-12-06 against `work/base.llm` (sha matches the deployed program; the same scan
on the built `work/ours_f16.llm` gives the "after" column):

| kernel (`kernel.def` region) | `func.call @g_kv_offset8(` sites — deployed / built |
|---|---|
| `g_ink_attention_flash2_far` (L25210-25799) | **0 / 0** |
| `g_ink_attention_flash2_ts2` target @rdna3 (L25825-26916) | **2 / 0** (L26127 `%k_off_p0`, L26151 `%k_off_p1`) |
| `g_ink_attention_flash2_ts2_rdna4` | 2 / 2 |
| `g_ink_attention_flash2_partial` | 6 / 6 |
| `g_ink_attention_flash2_partial_rdna4` | 6 / 6 |
| `g_ink_kv_prep_store` | 1 / 1 |
| `g_ink_kv_prep_store_lv` | 1 / 1 |
| `g_ink_sconv1_dyn_kv_prep_store` | 1 / 1 |
| `g_ink_sconvt_dyn_kv_prep_store` | 1 / 1 |
| `g_ink_attn_split` | 1 / 1 |
| `g_ink_attn_split_span` | 1 / 1 |
| `g_ink_attn_split_span_l1` | 1 / 1 |
| `g16_ink_attn_split_listed` | 1 / 1 |
| **total** | **24 / 22** |

- `g_ink_attention_flash2_far` has **zero** `@g_kv_offset8` call sites. The ported far hoists
  the page map (`%page_base0/1` + `%c256_o`/`%c16_o` + `%c128_o` arithmetic read from the launch
  signature), so "retarget far to `@g_kv_offset`" has no site to retarget. The f16-arena change
  in far is exactly the five constants (`%pos_bytes` L25323, `%page_bytes` L25324, `%c256_o`
  L25361, `%c16_o` L25362, `%c128_o` L25363) plus the element type of the two fp8 read blocks
  (L25480-25485 prologue, L25608-25613 loop) — exactly what `apu-far-port-20261205` halved.
- `g_ink_attention_flash2_ts2` has **exactly 2** call sites (L26127, L26151); each fans out to a
  K view+load and a V view+load, so retargeting ts2 is **2 addresser calls + 4 read blocks**
  (L26129-26134, L26153-26158), not "22 call sites".
- The 22 remaining sites (11 kernels, table above) stay fp8. This variant deliberately leaves
  them untouched — converting all of them is the programme `apu-fp8-mma-20261206/FINDINGS.md`
  §4 explicitly declines to propose as a patch.

## Where the "22" came from

The number is real but belongs to a different helper in a different program:
`tools/c2/kvint8-sidecar-20261201/SPEC-SIDECAR.md` §3 documents `@g_kv_offset8s` (the
side-arena scale helper, a verbatim clone of `@g_kv_offset8` with `%position_bytes = 64`) as
having **22 call sites** in the sidecar variant program (verified: 22 `func.call
@g_kv_offset8s(` in `tools/c2/kvint8-sidecar-20261201/work/llm-sc17.loom`). It is not
`@g_kv_offset8`, not in the deployed program, and none of its 22 are in `flash2_far` or
`flash2_ts2`. A clarification note was added to that spec the same day.

## Guard for the next variant

Before writing any patch, measure the site counts from the program you are actually patching:

```bash
P=work/base.llm   # must sha256-match the deployed program first
grep -c "func.call @g_kv_offset8(" $P          # 24 in the deployed program
awk '/^kernel.def/{k=$0} /func.call @g_kv_offset8\(/{print k}' $P | sort | uniq -c
```

and pin the per-kernel table above in the patch generator's fail-closed assertions
(`work/patch_f16_arena.py` already does this: 24 in → 22 out, ts2 exactly 2, far byte-identical
to the donor). If the numbers move, stop — the program changed under you.
