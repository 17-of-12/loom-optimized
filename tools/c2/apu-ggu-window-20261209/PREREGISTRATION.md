# PREREGISTRATION — N=128 + inlined dequant (−18.07% kernel instructions vs base): does it reach prefill wall time?

**Executed** 2026-12-10 00:21→01:26Z on strix-play; 96/96 rounds, 0 aborts, final verify
ok. Verdicts (analyzer, by script): **INCONCLUSIVE on all five metrics** including pooled
prefill — see `RESULT.md`. This file was corrected once post-launch (pre-correction sha
`4379e9f3…` pinned in `results/pins.json`; corrected sha `b846e4f8…`) — the two corrections
(descriptive numbers only, protocol untouched) are itemized in `RESULT.md` §Friction.

Fixed 2026-12-09 before any APU window time. Any deviation made after this file exists is a
deviation and gets a `friction:` line in RESULT.md, not a silent edit. The window script is
`window.py`; the decision is `analyze.py`; the variant is `work/variant-inline.loom`
(copied onto the APU as `llm.variant-gguinl.loom`).

## 0. The question

The tile2 lane (2026-12-09, `apu-ggu-tile2-20261209/RESULT.md`) closed the N axis at N=128:
144→72 wave-groups per 128×1152 output tile, 67.2% fewer wave dispatches, **5.74% fewer
instructions** per m128i tile (emulator counters: 14,459,072 → 13,622,614, base
`c8ab834b` vs N=128 variant `83cbbdbe`) — and it REFUTED the predicted prefill win (median
delta −1.06%, bar 2.5%). The lds lane (`apu-ggu-lds-20261209/`) then showed the same
instruction reduction does not reach decode wall time either (all four shapes
INCONCLUSIVE within ±0.63%), and its §3 "what would change the verdict" pointed at this arm:

> test the N=128 variant with the dequant inlined (the tile2 variant keeps the out-of-line
> call to `g_nvfp4_deq16_low`, which is why 72 wave-groups still pay the per-tile call
> overhead); the inlined kernel removes the call boundary entirely.

This window tests exactly that: **N=128 tiling with the four dequant call sites rewritten to
an explicit `inline` policy**, i.e. the 8 slots/iteration of the dequant helper are executed
in the caller's register file instead of through the out-of-line call boundary.

Note the base is not the "OOL baseline": the deployed base has **two** dequant sites and the
compiler already inlines them (0 `s_swappc_b64`, 24 in-kernel `v_perm_b32` — tile2
`RESULT.md`). The OOL call boundary is a cost that the N=128 tiling *introduced* (four sites,
the compiler declines to inline the duplicated body), and this arm removes it again.

## 1. The arms

**Arm A (base).** The live APU serving program, untouched:

| field | value |
|---|---|
| program | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` |
| deck | `inkling-apu-pool64-d3-rebased.json` = `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819b` |
| model id | `inkling-apu-pool64-d3-rebased` (served by the live `loom-serve-apu` unit) |

**Arm B (variant).** The same 46-kernel program with **exactly one kernel section changed**:
`g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i` (the m128i gate/up MoE GEMM, K=2304).

| field | value |
|---|---|
| program | `030655876b5dac26c27fff0deac12249a70ac84ff117b8f0c9efc64dc594755e` (`work/variant-inline.loom`) |
| package | `~/models/Inkling-attnv2-pool64-gguinl` (copy of the live package, program replaced) |
| deck | `~/loom-decks/inkling-apu-pool64-gguinl.json` (rendered from the live deck, name+path only) |
| model id | `inkling-apu-pool64-gguinl` |
| hsaco (local 0.3.0, gfx1151) | `7069602ddc0c6e76b3246af67512459ec0fb552fef564b39b5b0eb38df2d6679` |

Delta, mechanically (verified by diff of the two programs):
- prefix (26 kernels) and suffix (19 kernels + top-level ops) are **byte-identical**;
- inside the m128i section the only change is the `attributes` dict of the four
  `low.invoke` sites: `dict(llvm_cconv = "vgpr")` → `dict(llvm_cconv = "vgpr",
  inline = "inline")` — the Loom-0.3.0 `InlinePolicyAttr` ("require inlining at the current
  IR stage") applied to `g_nvfp4_deq16_low`;
- nothing else in the section changes (no tile geometry, no addressing, no math).

Compiled artifacts (local, `loom-0.3.0/.venv/bin/loom-compile`, target `amdgpu:gfx1151`;
register counts are driver-reported runtime values from the rocprof counter records, base
from tile2 `records/base-arm.json`, OOL/inline from this lane's `counter/*.counters.json`):

| arm | VGPR | SGPR | LDS | static instr (compile report) | OOL calls |
|---|---|---|---|---|---|
| base (N=64) | 152 | 106 | 36,864 B | 1,559 | 0 (2 sites, compiler-inlined; 24 in-kernel `v_perm_b32`) |
| N=128 OOL (`83cbbdbe`, tile2) | 232 | 106 | 55,296 B | 2,796 | 4 (82,944 `s_swappc_b64` + 82,944 `s_setpc_b64` per counter launch) |
| **N=128 inline (this arm)** | **232** | **106** | **55,296 B** | **2,903** (+107) | **0** (48 in-kernel `v_perm_b32` = 4 call copies × 12) |

Inlining is **register-neutral and LDS-neutral with respect to the OOL arm** (232/106/
55,296 B identical; occupancy unchanged — 55,296 B is under the 65,536 B ceiling, same as
OOL; the N=128 tiling itself costs +80 VGPR vs base, under the gfx1151 limit of 255 —
tile2 `RESULT.md`). The inlined body adds 107 static instructions per wave; what it removes
dynamically is the call boundary. Measured on the emulator counter launch
(`counter/plugin-out-*/instruction-mix.log`, 144 base / 72 variant workgroups):

| arm | dispatched instructions | /wave | vs base |
|---|---|---|---|
| base | 14,459,072 | 12,551.3 | — |
| N=128 OOL | 13,629,280 | 23,661.9 | **−5.739 %** (the tile2 number) |
| **N=128 inline** | **11,845,696** | 20,565.4 | **−18.074 %** (−13.086 % vs OOL) |

Per wave-iteration, inline vs OOL (20,736 iterations; net **−86.014**), all 15 differing
mnemonics, from the counter records:

| component | per iteration |
|---|---|
| staging/scheduling: `v_mov_b32_e32` −39.778, `s_delay_alu` −23.750, `s_nop` −3.056, `s_mov_b32` −1.000, `v_mul_f32_e32` −0.583, `v_sub_f32_e32` −0.139, `s_waitcnt` −0.069 | −68.375 |
| call machinery: `s_add_u32`, `s_addc_u32`, `s_getpc_b64`, `s_setpc_b64`, `s_swappc_b64` (4 each) | −20.000 |
| re-pairing / inlined body: `v_swap_b32_e32` +2.000, dual-issue re-pairing +0.361 | +2.361 |
| **total** | **−86.014** |

## 2. Correctness gates (passing, receipts below) — per docs/23-EQUIVALENCE-METRICS.md

**L1 — kernel oracle (byte identity, strongest form).** rocjitsu-venus emulator, gfx1151,
the F1 MoE fixture (deterministic inputs; S2 = the m128i gate/up stage, grid `[9, cnt128, 1]`
= `[9, 8, 1]`, 1152/128 column groups × 8 row tiles):

| run | `act16.raw` (40,108,032 B) | `s_rows.raw` |
|---|---|---|
| base kernel, grid `[18,8,1]` (tile2/lds chain, F1) | `d04665fe86d78bc3d4a8204cb1c4210ef2dda262d398fda5e1fd1ae013ff8430` | `a2916beeb248…` |
| W=68 lds variant, grid `[18,8,1]` (lds chain-B, F1) | `d04665fe…` (identical) | identical |
| N=128 OOL variant, grid `[9,8,1]` (tile2 S2 runs) | `d04665fe…` (identical) | identical |
| **N=128 inline (this arm), grid `[9,8,1]`** | **`d04665fe…` (identical)** | **identical** |

Inputs to all four runs are sha-identical (`tile_info a442ecfd238f`, `rowmap 6ef7cf891010`,
`h16 1c9fad2ab2e9`, `s_h b5c11b9acb62`, `dns e1d72749ebbe`, `m_gu b53a51038238`). Receipts:
`work/s2-run-inline/` (spec + run.log + outputs).

**Chain gate — 6 kernels, device vs oracle.** `moe_chain.py` (the lds lane's tool, copied to
`work/moe_chain.py` with one documented patch: the S2 grid x-dimension 18→9, because 18 =
1152/64 is the N=64 kernel's column-group count and 9 = 1152/128 is this arm's; the tool
hardcodes the N=64 value), `--controls`, fixtures F1+F2:

- **F1: ACCEPT, F2: ACCEPT** (`records/chain-record.json`, sha `047bf7dd1bfc6715…`);
- S2 oracle band: `out=13/1149696` (the 13 cancelling-sum/softcap-transition elements the
  N=64 arms also produce — identical statistics), `bound=0`, `max_abs=0.75`;
- **9/9 negative controls REFUSE** as pre-registered (sensitivity of the oracle check);
- determinism re-runs pass at every stage;
- **130/130 `.raw` stage outputs byte-identical** to the lds chain run (which was itself
  byte-identical to the committed base outputs, lds PREREG §2, 96/96 there).

**L2 — full-vocab KL: satisfied by construction, not measured.** docs/23 requires L2 for
candidates proposed into a bundle; this window proposes no bundle change. Independently, L2
is the one gate a byte-identical kernel cannot fail: the single changed kernel writes
byte-identical activations at the dispatch level (L1 + chain), the other 45 kernels are
byte-identical text, so every downstream logit is bit-for-bit the base value and the only
possible KL against base is exactly 0.

**One non-receipt, disclosed.** The first chain attempt used the unpatched tool (N=64 grid
`[18,8,1]` against the N=128 kernel) and REFUSED F1 with 740,376/1,149,696 elements out of
band: an artifact of launching the N=128 kernel with 18 column groups when it needs 9 (groups
9–17 alias out-of-range and corrupt the output region). Same hsaco + same inputs + correct
grid reproduces `d04665fe…` exactly. Not part of the gate receipts; recorded here because a
raw REFUSE in the logs without this note would read as a kernel failure.

## 3. Pre-registered decision

**Shapes** (same four as the lds window — the decision compares against those pairs):

| id | max_tokens | tokens | what it is |
|---|---|---|---|
| `pf12` | 1 | 11,877 | short prefill (fits one 16K page) |
| `pf78` | 1 | 78,689 | long prefill (4.9 pages) |
| `dec32` | 256 | 32,872 + 256 | mid decode |
| `dec132` | 256 | 132,767 + 256 | long decode (8.3 pages) |

`total = prefill + decode`; one request per round per shape.

**Blocks.** `A1 B1 B2 A2`, 6 rounds of 4 shapes per block = 24 requests. 12 pairs per shape
(A1/B1, B1/A2, A2/B2). Pooled prefill = 24 pairs (pf12+pf78).

**Decision** (`analyze.py`, same as the lds window):
- unit: percent difference of `total`, variant relative to base, within a round
  (`delta = (v−b)/b*100`, B−A order);
- per-shape bar = `max(0.025, 5 × MAD_A1)`, capped at 0.10 (the A1-only MAD rule and the
  0.10 cap exist so one unlucky block can't manufacture a bar, and so a bar can't grow
  unbounded);
- `delta_pass` = `median ≥ bar` and `sign ≥ 9/12` (pooled: `≥ 18/24`, `p ≤ 0.0161`);
- `delta_refuted` = its mirror (median ≤ −bar, sign ≥ 9/12);
- otherwise `INCONCLUSIVE`; pooled `PASS/REFUTED` if ≥2 of 3 verdicts that way and no
  opposite verdict among the three.

**Step 1 — variance budget** (from the 24 A/B/A/A pairs on the *identical* four shapes,
lds window, committed `rounds.jsonl` — both arms were the same base program, so the pairs
measure the unit's own repeatability):

| shape | MAD % | MDE (12 pairs) | MDE (24 pairs) |
|---|---|---|---|
| pf12 | 0.0146 | 0.124 | 0.093 |
| pf78 | 0.0260 | 0.224 | 0.168 |
| dec32 | 0.0315 | 0.272 | 0.204 |
| dec132 | 0.0524 | 0.455 | 0.341 |
| **pooled prefill** | **0.0412** | **0.263 (12)** | **0.262 (24)** |

MDE = `2.29 × MAD / √n` (≈95% power at α=0.05 on paired percent differences). Every per-
shape MAD is below the 2.5% house repeatability threshold (trap-21), so the bar stays at
its a-priori 0.025% and the MAD rule does not fire. Against that bar the window can resolve
≥0.09% (pooled, 24 pairs) to ≥0.46% (dec132, 12 pairs) — i.e. a prefill wall effect of even
~1/25th of the bar is resolvable on pooled prefill, and the whole "does 13.1% of instructions
reach wall time" question is answerable at this sample size if the effect is ≥0.1%.

## 4. Protocol and guards (window.py, identical structure to the lds window)

- serve directly (`--listen 127.0.0.1:8853`, `--serve-device 0`, `--disable-sdpa`,
  `--max-pages 128`, `--page-size 16384`), live program `--serve-allow-program`;
- unit stop is trap-armed (SIGINT/SIGTERM/`atexit`) and runs before any serve;
- preflight pins: unit active, base program sha `c8ab834b…`, live deck sha `6db07d0a…`,
  model id in listing, live pool 45–64 GiB, probe391 (10,381 tokens) completes;
- variant staging: copy of the live package with the program replaced (sha
  `03065587…`), tokenizer sha verified equal to live, deck rendered from the live deck
  (name/path only), live deck sha re-verified after staging;
- per block: `serve ready` (≤900 s), `/v1/status` recorded (pool, cache, compile errors),
  warmup request, 6×4 requests, pool sampled per request;
- guards: pool > 60 GiB aborts the block; cache > 1,024 cached tokens on a request is
  flagged and the round discarded; per-request timeout 1,800 s; `dmesg -T` before/after,
  `GPU reset|amdgpu.*error|Page.*fault` scanned; overall deadline 200 min;
- restore: kill serve (trap covers a hung kill), unit start (≤180 s), live-model listing
  check, live deck + program sha re-check, probe391 on the restored unit, `dmesg` diff.

## 5. Expected reading (hypothesis, not a commitment)

The kernel's dispatched-instruction reduction vs base grows from 5.739 % (OOL) to 18.074 %
(inline); the extra 13.086 % points are the call-boundary removal (−85.8 instr per wave-
iteration). The m128i kernel is 83 % of prefill dispatch instructions (tile2 `RESULT.md`),
so this is ~15 % of prefill dispatch instructions if the kernel share holds at these shapes.

The one measured instruction→wall conversion in this family: tile2's −5.739 % kernel
reduction produced a **−1.06 % prefill wall median** (≈0.185× conversion, refuted at the
2.5 % bar); the lds lane saw the same non-transfer on decode (all four shapes within
±0.63 %). If that single conversion point extrapolates, −18.074 % of kernel instructions
predicts roughly **−3.3 % prefill wall** — above the 2.5 % bar. Two cautions keep this a
hypothesis: the conversion was measured at one point (−5.739 %), and both predecessor
closures refuted 1:1 pricing, i.e. instruction savings under-translated into wall. The
window's job is to measure which way −18 % lands; the variance budget (§3) can resolve it
either way (pooled prefill MDE 0.26 % vs a 3 %+ effect). If it passes, the down GEMM (still
N=64) is the next lever on the same axis; if it refutes, the m128i instruction axis is
closed at the N=128+inline ceiling.

## 6. Pins (all sha256, first 16 hex shown)

| artifact | sha256 |
|---|---|
| base program | `c8ab834bde52a74f…` |
| variant program (`llm.variant-gguinl.loom` on APU) | `030655876b5dac26…` |
| variant hsaco (local gfx1151) | `7069602ddc0c6e76…` |
| live deck | `6db07d0a50da0eb1…` |
| chain record | `047bf7dd1bfc6715…` |
| S2 `act16.raw` (all four arms, byte-identical) | `d04665fe86d78bc3…` |
| chain F1 input `rlogits.raw` | `8459deb63f7e0154…` |
| lds window pairs (variance budget source) | committed `apu-ggu-lds-20261209/results/rounds.jsonl` |
