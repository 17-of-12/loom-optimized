# FINDINGS — apu-ggu-instr-20261209, second pass: where the gu kernel's instructions go

CPU only. No card, no window, no service touch, no layout change. Kernel
`g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i`, base source `llm.loom` sha256 `c8ab834bde52a74f…`,
base hsaco sha256 `0453f54053981038…` (17,424 B), mix = rocjitsu dispatch 9
(`work/base-instr-mix.json`, `wave_instructions` 14,459,072, 61 mnemonics).

## 0. The instrument was still broken; two defects fixed before any number was taken

`tools/isa-decode.py --selftest` passed, but the repaired listing it produced was missing
**176 of 1,766 lines (10.0 %)** — including **all 32 `v_wmma` sites**, 49 `v_dual_mul_f32`,
32 `v_mov_b32_dpp`, 52 `s_delay_alu`, 11 `v_dual_sub_f32`. Cause: `LINE` required `\s+` before
`//`, and objdump drops the padding space when the operand text reaches column 80. A second
defect: an 8 B VOP3/VOP3P that objdump splits across two lines had its src-field word ignored,
so all 42 such repairs came out as bare mnemonics with no operands. A third, found while
tracing: the tool applied the mix's `encoding_bytes` as a fixed size, so a `v_mul_lo_u32`
**without** a `0xFF` literal marker was read as 12 B and ate the following instruction — at
`0x163C`/`0x1DE8`/`0x1E24` the "literal" it consumed was the encoding of the next instruction
(`DB7C6C00` = a `ds_store_b128`, `3600009F` = a `v_and_b32_e32`, `BF870193` = an `s_delay_alu`).
All three fixed; selftest PASS with 4 new controls (no-space `//`, split 8 B operands,
no-marker-is-8-B, plus the originals).

```
# isa-decode: {"lines": 1766, "words": 1766, "unparsed": 0, "repaired": 46, "repaired_12": 1,
#              "undecoded": 33, "classes": {"VOPD…": 16, "unknown class 0x06": 16}, "emitted": 1719}
```

**Corrections to the facts this task was given** (all were derived from the lossy 1,542-line output):

| stated | measured | how |
|---|---|---|
| 1,520 real instructions | **1,719 instruction slots** | 1,766 lines − 45 lines absorbed by 8 B repairs − 2 by the one 12 B repair |
| 45 repairable words | **46** (45 at 8 B, **1** at 12 B) | `--stats` above |
| three 12-byte `v_mul_lo_u32` sites | **one** — `0x18A0` | the other three have no `0xFF` marker; see §0 |
| — | 1 further VOP3+literal correctly refused | `0x10DC`, its literal word is merged into objdump's next line |

The one 12 B site is the one that matters here and it is the one the task named:
`v_mul_lo_u32 v20, v6, Lit=0x00001200` at `0x18A0`, i.e. **`v20 = v6 × 4608`**.

## 1. Where the 14,459,072 executed wave-instructions go

Normaliser: 144 workgroups × 8 waves = **1,152 waves** (`s_endpgm` executes 1,152×) ×
**36 K-loop iterations** = **41,472 wave-iterations**.

Family split, per wave-iteration (whole dispatch, in- and out-of-loop):

| family | executions | % | instr/wave-iter |
|---|---|---|---|
| vector | 7,383,328 | 51.06 % | 178.03 |
| lds | 2,343,168 | 16.21 % | 56.50 |
| control | 1,853,632 | 12.82 % | 44.70 |
| matrix | 1,327,104 | 9.18 % | 32.00 |
| scalar | 1,168,128 | 8.08 % | 28.17 |
| global | 383,712 | 2.65 % | 9.25 |
| **total** | **14,459,072** | 100 % | **348.65** |

Top 10 mnemonics by executions, and the static sites that own them:

| # | mnemonic | executions | /iter | in-loop sites | note |
|---|---|---|---|---|---|
| 1 | `ds_load_b128` | 1,990,656 | 48.000 | 48 | exact |
| 2 | `v_wmma_f32_16x16x16_f16` | 1,327,104 | 32.000 | 32 | exact |
| 3 | `v_mov_b32_e32` | 1,146,240 | 27.639 | 25 | +95/wave out-of-loop |
| 4 | `v_perm_b32` | 995,328 | 24.000 | 24 | exact |
| 5 | `s_waitcnt` | 964,256 | 23.251 | 23 | +9.03/wave |
| 6 | `v_and_b32_e32` | 926,208 | 22.333 | 22 | +12/wave |
| 7 | `v_cndmask_b32` | 746,528 | 18.001 | 18 | listing calls it `_e64` |
| 8 | `v_pk_mul_f16` | 663,552 | 16.000 | **0 named** | = the 16 unnamed VOPD pair slots (§1a) |
| 9 | `v_lshlrev_b32_e32` | 551,296 | 13.293 | 13 | |
| 10 | `s_delay_alu` | 510,368 | 12.306 | 10 | +83.03/wave |

Top 10 = 9,821,536 = **67.93 %** of the dispatch = 236.82 of 348.65 instr/iter.

### 1a. The 16 unnamed VOPD slots are `v_pk_mul_f16` — by arithmetic, not by decode

The K-loop holds 32 `.long` words at `0x1574–0x15B4` and `0x162C–0x1684`: 16 × `CC1040xx`
(encoding field `0x33`, VOPD) each followed by `1A021Fxx` (class `0x06`) — **16 dual-issue
pairs**. `v_pk_mul_f16` has 663,552 executions = **exactly 16.000 × 41,472**, and the string
`v_pk_mul_f16` occurs **0 times** in the whole 1,766-line objdump listing. It is the only
mnemonic in the mix with an exact 16/iter count and no named static site. **Claim: `tested` as
a count identity; `unsupported` as a decode** — `ISA-INSTRUMENT.md` rule 1 forbids reading
`0xCC104014`'s opcode field as `v_pk_mul_f16`, and I did not. What is proved is the *slot
accounting*: those 16 pairs are the 16/iter that nothing else in the mix accounts for.

### 1b. Reconciliation against the mix's own total

```
in-loop  312 slots -> 12939264 executions = 312.0000 x 41472  (89.49 %)
out-loop 1519808 executions (10.51 %), executed 0-95x per wave outside the K-loop
sum      14459072   == wave_instructions 14459072   delta 0
```

The K-loop body is `[0x1368, 0x1BA4]` (head `s_cmp_lt_i32 s28,s24` / `s_cbranch_scc0` → `0x1BA8`;
back-branch `s_branch` at `0x1BA4` → `0x1368`), holding **328 listing slots = 312 executing
instructions** (32 of the slots are the 16 VOPD pairs). The two guarded sub-blocks are
A `[0x1764, 0x187C]` (global-address phase) and B `[0x1898, 0x1B84]` (LDS + MMA). Every class
with a named static site closes exactly on 312 × 41,472 except `s_waitcnt`, `s_delay_alu` and
`v_cndmask_b32`, each +32 executions dispatch-wide (4 of the 144 workgroups take one extra
epilogue pass), and `v_lshlrev`/`v_lshrrev`/`v_add_nc_u32`, which are fractional per wave
because guarded paths run a half/odd number of times. Full table: `work/attr2-out.txt`.

## 2. Is the base kernel's LDS address loop-invariant? — **Yes for both vaddr, and it is
recomputed anyway.**

Block B, with the repaired `0x18A0` definition visible:

```
0001898 v_lshlrev_b32_e32   v18, 1, v5                          <== DEF v18   (LDS base)
000189c v_and_b32_e32       v19, 31, v0                         <== DEF v19
00018a0 v_mul_lo_u32        v20, v6, Lit=0x00001200  [12 B]     <== DEF v20   (v6 x 4608)
00018ac ds_load_b128 v[112:115], v18 offset:18432
00018b8 v_and_b32_e32       v19, 15, v19                        <== DEF v19
00018bc ds_load_b128 v[116:119], v18 offset:18448
00018c4 v_mul_u32_u24_e32   v19, 0x90, v19                      <== DEF v19   (x 144 B/row)
00018cc ds_load_b128 v[120:123], v18 offset:20736
00018d8 v_add_nc_u32_e32    v19, v20, v19                       <== DEF v19   (+ tile base)
00018e4 ds_load_b128 v[128:131], v19                            <-- first use
```

**`v0`, `v5` and `v6` have zero definitions anywhere inside `[0x1368, 0x1BA4]`** (verified over
all 1,719 slots; `v5`'s last def is `0x10B4`, `v6`'s `0x107C`, both in the prologue). The loop
body is straight-line apart from the two guards, so nothing in it can change them. The IR agrees:
every index feeding the 24 tile loads (`llm.loom:5189–5310`) is built from `%wave_col`,
`%lane_row`, `%c0`, `%c16` and the constants `%fk0..%fk3` — **`%step` appears in no LDS index
expression**; it feeds only `%k_origin`, the *global* address.

| vaddr | verdict | instructions/iter |
|---|---|---|
| `v18` (x_stage/w_stage/w2_stage base, offsets 18432…30064) | **loop-invariant value, recomputed** | 1 (`0x1898`) |
| `v19` (second LDS vaddr, + tile base `v20`) | **loop-invariant value, recomputed** | 4 (`0x189C`, `0x18B8`, `0x18C4`, `0x18D8`) |
| `v20` (feeds `v19`) | loop-invariant, recomputed | 1 (`0x18A0`, 12 B) |

So the previous trace's "loop-invariant recomputation" reading was right about the *cost* and
wrong about the *mechanism*: objdump had hidden the definition of `v20`, which is why the chain
looked like it depended on something the loop changes. It does not. All 48 `ds_load_b128` hit
the same 48 LDS offsets on all 36 iterations; the K-walk lives in the global addresses
(`v18 = s28` at `0x1764` in block A) and the LDS is a fixed tile re-filled each iteration by
the 8 in-loop `ds_store_b128`.

## 3. Cost and hoistability

**6 instructions per iteration** = 6/312 = **1.92 % of in-loop instructions**, 6/348.65 =
**1.72 % of all executed**; over the kernel 6 × 36 × 1,152 = **248,832 wave-instructions** of
14,459,072.

One of the six is provably dead: between `0x189C` and `0x18B8` the only instructions are
`0x18A0` (`v_mul_lo_u32`), `0x18AC` (`ds_load`) and `0x18B4` (`s_delay_alu`), **none reads
`v19`**, so `(v0 & 31) & 15 ≡ v0 & 15`. (The same pair appears in the prologue at `0x1070`/`0x108C`.)

Hoistability:

* **VGPR budget** — 152/256 used, 104 free; the pair needs ≤2 VGPRs live across the loop, and
  occupancy is set by `amdgpu.lds`, not VGPRs, so +2 VGPR cannot move occupancy. Not the blocker.
* **SGPR headroom** — not available in principle: `v18`/`v19` are lane-dependent (they carry
  `%lane_row`), so they cannot live in SGPRs. 40 SGPRs are used and irrelevant here.
* **Compiler-level fix** — not expressible from the Loom IR. See §4: the IR-level hoist produces
  a **byte-identical** hsaco. This is a backend rematerialisation decision.

## 4. One named change, compile-only

**Named change:** hoist the K-loop's LDS row-index arithmetic out of the loop —
`work/patch_hoist_wr.py`, a fail-closed pure block motion of the 48 `%wr*` definition lines
(16 groups of `constant / + %wave_col / + %lane_row`) from inside the `scf.for` to immediately
above it. No expression, operand or name changes; the 24 tile loads stay put.
Source `c8ab834bde52a74f…` → `f32bcb6338e30248…`.

**Result: the compiler produces the identical binary.**

```
0453f54053981038dbc725bd4f0007daa4c5919e297facc031655a88dc282bfe  compile/control-base.m128i.hsaco
0453f54053981038dbc725bd4f0007daa4c5919e297facc031655a88dc282bfe  compile/hoistwr.m128i.hsaco
```

(`control-base` is the receipt that this toolchain, `loom-compile` 0.3.0,
`--target=amdgpu:gfx1151 --compile-report=details`, reproduces the committed base hsaco from
`c8ab834b…` — so the identity above is a real null, not a stale artifact.)

| arm | source sha | LDS B | occ | tier→next | VGPR | SGPR | spills | limiting |
|---|---|---|---|---|---|---|---|---|
| base | `c8ab834b…` | 36,864 | 37 % | 6→8 | 152 | 40 | 0 | amdgpu.lds |
| hoist-wr | `f32bcb63…` | 36,864 | 37 % | 6→8 | 152 | 40 | 0 | amdgpu.lds |

**Named reason the lever is dead:** the 6 instructions/iter cannot be moved by anything
expressible in the Loom IR — the backend already sees the addresses as loop-invariant and
rematerialises them anyway. And the ceiling is low: 1.72 % of issued instructions on a kernel
whose limiting resource is LDS traffic, which the change does not touch. This lane's own
swizzle window is the calibration point — **+32.7 % wave instructions bought −0.74 % wall**
(`apu-ggu-swz-20261209`), i.e. instruction count in this kernel is worth far less than its
share suggests. **Kill the lever.** No card window was dispatched.

## Claim vocabulary

| claim | status |
|---|---|
| family split, top-10, 312 instr/iter, reconciliation delta 0 | `tested` — `work/attr2-out.txt`, mix sha-pinned |
| `v0`/`v5`/`v6` have no def in the loop; both vaddrs invariant in value | `tested` — 1,719 slots, `work/attr2-out.txt` |
| 6 instr/iter, one provably dead | `tested` — listing + def/use window |
| IR-level hoist is a no-op | `tested` — byte-identical hsaco, control included |
| the 16 VOPD pairs *are* `v_pk_mul_f16` | count identity `tested`; decode `unsupported` |
| `v0` is read at `0x1060` with no definition anywhere earlier in the kernel | `not_attempted` to explain; flagged, does not affect §2 (no def in loop either way) |
| any wall-clock effect of the hoist | `not_attempted` — no card, by instruction |

## Friction

**Unclear directions:** the task's stated static inventory (1,520 instructions / 45 repairable /
three 12-byte sites) was presented as fact and was wrong; nothing in the brief said which listing
those counts came from, so I could not tell whether to trust them or re-derive them.

**Surprising defaults:** `isa-decode.py` passed its own selftest while silently dropping 10 % of
the listing — a selftest that never feeds it a long operand line cannot see the defect. And
`encoding_bytes` in the emulator's mix is the *longest* form of an opcode, not the form at a
given site; using it as a fixed size eats the next instruction.

**Missing tooling:** no disassembly-side loop annotation — the K-loop bounds had to be recovered
by hand from the two backward branches; `loom-compile` reports no per-iteration placement, so
"in-loop vs hoisted" can only be answered by diffing two compiles.