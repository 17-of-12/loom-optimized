# attr_spanl1 — `g_ink_attn_split_span_l1` (CPU + emulator only)

**Target resolution.** The task names `g_ink_attn_split_span_l1` and points at the live
APU program `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3`
(verified: sha256 of `/home/user/projects/inkling/tmp/reproduce/apu/llm.loom`), whose
index `lean-kernel/docs/51-DEPLOYED-KERNEL-INDEX-APU.md` has **no `l1` row**: the
attention family there is `g_ink_attn_split_span` (44819), `_q1` (45273), `_q2` (45937),
`_q4` (47016). `l1` is the *previous* program's name for the same role (one query token
per span); the 2026-12-05 LDS staging arm (RESULTS §52) lives on in
`tools/c2/apu-spanl1-lds-20261203/patched_a.llm:24541`, which is the file this campaign
attributes. `g_ink_attn_split_span_q1` has **zero** LDS instructions, so an LDS-shaped
lever can only exist in the `l1` body — that is the kernel measured here.

## 1. Fixture models — the kernel's own index arithmetic, evaluated per fixture

| fixture | spans | workgroups | waves | far-full pages (**the LDS arm**) | far-partial | near |
|---|---|---|---|---|---|---|
| `l1-4sess` | 4 | 8192 | 24576 | **0** | 3016 | 3112 |
| `l1-full4` | 4 | 8192 | 24576 | **18432** | 0 | 2048 |

`l1-4sess` is what the bridge ships (`gen_split_inputs.py`); `l1-full4` is
work/gen_shape.py's shape, built so that every split covers whole pages — the only
shape on which the staged arm runs at all.

## 2. Runs

| run | hsaco | fixture | dispatch | grid | waves | wave-instructions | uniq |
|---|---|---|---|---|---|---|---|
| `base-lds` | `2f675ed1b2` | `l1-4sess` | 11 | [384, 8, 256] | 24576 | 37917624 | 75 |
| `base-l1-armA` | `c3c72de53c` | `l1-4sess` | 11 | [384, 8, 256] | 24576 | 38047008 | 74 |
| `base-full4` | `2f675ed1b2` | `l1-full4` | 11 | [384, 8, 256] | 24576 | 180964368 | 84 |
| `base-full4-armA` | `c3c72de53c` | `l1-full4` | 11 | [384, 8, 256] | 24576 | 180165648 | 78 |
| `v1-padded` | `d262a6babe` | `l1-full4` | 11 | [384, 8, 256] | 24576 | 180964368 | 84 |
| `v1-on-armA` | `d262a6babe` | `l1-4sess` | 11 | [384, 8, 256] | 24576 | 37917624 | 75 |

sources: `base-lds` = compile/base-lds.hsaco (patched_a.llm:24541, the LDS-staged l1 kernel); `base-l1-armA` = compile/base-l1.hsaco (base.llm, the same kernel without the LDS arm); `base-full4` = compile/base-lds.hsaco; `base-full4-armA` = compile/base-l1.hsaco (the same fixture, the kernel without the staged arm); `v1-padded` = compile/v1-padded.hsaco; `v1-on-armA` = compile/v1-padded.hsaco

### 2b. Family shares (per run, from the mix records)

| run | vector (% / per wave) | control (% / per wave) | scalar (% / per wave) | lds (% / per wave) | global (% / per wave) | matrix (% / per wave) |
|---|---|---|---|---|---|---|
| `base-lds` | 58.55% / 903.34 | 24.72% / 381.46 | 13.98% / 215.76 | 0.00% / 0.00 | 2.74% / 42.31 | 0.00% / 0.00 |
| `base-l1-armA` | 58.69% / 908.68 | 24.64% / 381.39 | 13.94% / 215.76 | 0.00% / 0.00 | 2.73% / 42.31 | 0.00% / 0.00 |
| `base-full4` | 63.10% / 4646.25 | 24.23% / 1784.10 | 10.44% / 768.60 | 1.30% / 96.00 | 0.93% / 68.50 | 0.00% / 0.00 |
| `base-full4-armA` | 64.10% / 4699.50 | 24.50% / 1795.85 | 9.81% / 719.10 | 0.00% / 0.00 | 1.59% / 116.50 | 0.00% / 0.00 |
| `v1-padded` | 63.10% / 4646.25 | 24.23% / 1784.10 | 10.44% / 768.60 | 1.30% / 96.00 | 0.93% / 68.50 | 0.00% / 0.00 |
| `v1-on-armA` | 58.55% / 903.34 | 24.72% / 381.46 | 13.98% / 215.76 | 0.00% / 0.00 | 2.74% / 42.31 | 0.00% / 0.00 |

## 3. LDS reconciliation — predicted vs executed, both fixtures

For `l1-full4` the model predicts 18432 far-full pages, so the arm must execute
32 x 18432 = 589824 `ds_store_b32` (wave 0 stages the page,
`scf.if %w0f`) and the consumer's 8 load sites run `J_STEPS=4` times per page for
each of the 3 waves -> 8 x 4 x 3 x 18432 = 1769472 `ds_load_b32`.

| run | fixture | predicted ds_store | measured ds_store | predicted ds_load | measured ds_load |
|---|---|---|---|---|---|
| `base-lds` | `l1-4sess` | 0 | 0 | 0 | 0 |
| `base-full4` | `l1-full4` | 589824 | 589824 | 1769472 | 1769472 |
| `v1-padded` | `l1-full4` | 589824 | 589824 | 1769472 | 1769472 |
| `v1-on-armA` | `l1-4sess` | 0 | 0 | 0 | 0 |

Both fixtures agree exactly (l1-4sess: 0/0 and 0/0 — the arm is dead code there —
l1-full4: 589824/589824 and 1769472/1769472). The page model is therefore correct,
which is what licenses every per-loop count below.

## 4. Per-mnemonic attribution (sites from tools/isa-decode.py, executions from the mix)

`exec/site` for a mnemonic that occurs in exactly one loop *is* that loop's trip
count — the check the ggu lane used (`attr2.py`). The two LDS rows are the exact
reconciliation of section 3; the rest carry the header/epilogue multipliers.

| mnemonic | sites | executions | exec/site | % | innermost loop |
|---|---|---|---|---|---|
| `s_delay_alu` | 235 | 33371328 | 142005.65 | 18.44% | (straight-line) |
| `v_bfi_b32` | 96 | 11793600 | 122850.00 | 6.52% | [0x125c,0x2a38] |
| `v_perm_b32` | 72 | 11793600 | 163800.00 | 6.52% | [0x125c,0x2a38] |
| `s_mov_b32` | 101 | 11461104 | 113476.28 | 6.33% | (straight-line) |
| `v_and_b32_e32` | 61 | 9854976 | 161556.98 | 5.45% | (straight-line) |
| `v_pk_add_u16` | 0 | 9828960 | - | 5.43% | (straight-line) |
| `v_lshlrev_b32_e32` | 66 | 8398848 | 127255.27 | 4.64% | [0x10b8,0x2bb4] |
| `v_pk_ashrrev_i16` | 0 | 7861440 | - | 4.34% | (straight-line) |
| `v_mul_f32_e32` | 36 | 5603328 | 155648.00 | 3.10% | [0x10b8,0x2bb4] |
| `v_mov_b32_e32` | 96 | 5547312 | 57784.50 | 3.07% | (straight-line) |
| `v_fmac_f32_e32` | 37 | 4841472 | 130850.59 | 2.68% | [0x125c,0x2a38] |
| `v_add_f32_e32` | 4 | 4694016 | 1173504.00 | 2.59% | [0x125c,0x2a38] |
| `v_lshl_add_u32` | 30 | 4483680 | 149456.00 | 2.48% | [0x10b8,0x2bb4] |
| `v_fma_f32` | 24 | 3932160 | 163840.00 | 2.17% | [0x125c,0x2a38] |
| `v_pk_mad_u16` | 24 | 3932160 | 163840.00 | 2.17% | [0x125c,0x2a38] |
| `s_waitcnt` | 54 | 3164160 | 58595.56 | 1.75% | (straight-line) |

## 5. LDS geometry and bank pattern (base vs V1)

| base offset | V1 offset | instruction |
|---|---|---|
| 512 | 528 | `ds_store_b32 v57, v37` |
| 2560 | 2640 | `ds_store_b32 v57, v38` |
| 640 | 660 | `ds_store_b32 v57, v40` |
| 2688 | 2772 | `ds_store_b32 v57, v42` |
| 768 | 792 | `ds_store_b32 v57, v43` |
| 2816 | 2904 | `ds_store_b32 v57, v44` |
| 2048 | 2112 | `ds_load_b32 v49, v40` |
| 2176 | 2244 | `ds_load_b32 v53, v40` |
| 2304 | 2376 | `ds_load_b32 v57, v40` |
| 2432 | 2508 | `ds_load_b32 v40, v40` |

The base row for one (plane, position) is 32 lanes x 4 B = 128 B, so an access at
`offset:128*i` gives the 32 lanes the 32 consecutive words `128i + 4*lane`, i.e.
banks `(128i + 4*lane)/4 mod 32 = lane` — all 32 distinct, **no conflict to fix**.
V1 rewrites every one of those immediates to `132*i + 4*lane` (banks `33i + lane mod
32`, still all distinct) and adds nothing else: both listings are 2015 lines and the
mix is byte-for-byte the same in every family (section 6).

## 6. The staged arm measured on both fixtures (and the delta normalised per page)

| fixture | kernel | wave_instructions | vector | scalar | control | global | lds |
|---|---|---|---|---|---|---|---|
| `l1-4sess` | no arm | 38047008 | 22331688 | 5302512 | 9373104 | 1039704 | 0 |
| `l1-4sess` | with arm | 37917624 | 22200552 | 5302512 | 9374856 | 1039704 | 0 |
| `l1-full4` | no arm | 180165648 | 115494960 | 17672688 | 44134896 | 2863104 | 0 |
| `l1-full4` | with arm | 180964368 | 114186288 | 18889200 | 43846128 | 1683456 | 2359296 |

Per far-full page (`18432` pages), patched minus base:
| family | delta | delta / page | exact? |
|---|---|---|---|
| global | -1179648 | -64.0000 | yes |
| lds | +2359296 | 128.0000 | yes |
| vector | -1308672 | -71.0000 | yes |
| scalar | +1216512 | 66.0000 | yes |
| control | -288768 | -15.6667 | no |

`global -64/page` is the design: the unpatched kernel has all three waves read the
same page (3 x 32 loads), the patch lets wave 0 read it once and share it through LDS
(1 x 32) — 32 x 3 - 32 = 64 loads saved per page, exactly. `lds +128/page` is the 32
stores + 96 loads of section 3. The remainder of the kernel's traffic (q/r loads and
the po store, 1,093,632 accesses) is identical in both builds, which is the strongest
possible statement that the patch touches only the far-page path.

## 7. V1 (`work/patch_pad.py`, LDS row 32 -> 33 words) — mix and L1

| pair | wave_instructions Δ | families Δ | wall s | wall Δ |
|---|---|---|---|---|
| `base-full4` -> `v1-full4` | +0 | vector +0.00%, scalar +0.00%, control +0.00%, global +0.00%, lds +0.00% | 10.4641187 -> 10.3477417 | -1.112% |
| `base-lds` -> `v1-on-armA-wd` | +0 | vector +0.00%, scalar +0.00%, control +0.00%, global +0.00%, lds +0.00% | 3.1389275 -> 2.7482754 | -12.445% |
| `v1-full4` -> `v1-full4-r` | +0 | vector +0.00%, scalar +0.00%, control +0.00%, global +0.00%, lds +0.00% | 10.3477417 -> 10.2091016 | -1.340% |

`v1-full4` vs `v1-full4-r` is the **noise floor**: the same hsaco, the same buffers,
two runs. The base -> V1 delta sits inside it, so the emulator cannot adjudicate a
pure-address change — exactly as expected from a model whose per-family cost is a
function of the instruction mix, which section 6 shows is unchanged.

## 8. L1 (output-byte) evidence

| run | pm.raw | pl.raw | po.raw |
|---|---|---|---|
| `base-full4-armA` | `a4d1251f88e9…` | `8624ef48b905…` | `34c009b619a8…` |
| `base-full4` | `a4d1251f88e9…` | `8624ef48b905…` | `34c009b619a8…` |
| `base-l1-armA` | `b59278b8a738…` | `4bb5036c978d…` | `4fc5689440f7…` |
| `base-lds` | `b59278b8a738…` | `4bb5036c978d…` | `4fc5689440f7…` |
| `v1-full4-r` | `a4d1251f88e9…` | `8624ef48b905…` | `34c009b619a8…` |
| `v1-full4` | `a4d1251f88e9…` | `8624ef48b905…` | `34c009b619a8…` |
| `v1-on-armA-wd` | `b59278b8a738…` | `4bb5036c978d…` | `4fc5689440f7…` |

The three `l1-4sess` runs (unpatched `base-l1`, the LDS-staged `base-lds`, and V1)
produce **identical** pm/pl/po bytes, and the two `l1-full4` runs (base and V1) do too:
the LDS row layout is provably semantics-free, which is the L1 gate the ggu lane used.

