# int8 KV: complete, measured, and it wins where it was aimed

2026-12-02. The serving-path store kernels are now int8, the whole program's pool reads and writes agree, and the
result is measured on the APU. Verdict: **SHIP**, for the depth regime it was built for, with the short-context
cost stated below.

## The defect that was actually blocking, and the fix

The readers had been converted to `int8 x f16 block scale` while the writers on the serving path still wrote
`e4m3` with no scale. `@llm_advance` — the dispatch that serves every real request — writes pool K/V through
`g_ink_sconv1_dyn_kv_prep_store` (and its `@rdna4` twin) and `g_ink_sconv_commit_kv_c1024`; none of those were
patched. The only scale writers were `g_ink_kv_prep_store` (launched solely inside `@llm_verify`, which
`draft_depth 0` never runs) and `g_ink_kv_prep_store_lv` (zero launch sites). K was therefore reinterpreted
garbage at all eight full-attention layers while V stayed consistent — coherent local text, dead long-range
attention, no faults, no diagnostic.

Fix (`tools/c2/kvint8-dynfix-20261201/patch_dynstore.py`), chain `stock 113c95b7 -> sidecar 37e60bdc -> dynfix
e5395f7b`:

| site | change |
|---|---|
| `g_ink_sconv1_dyn_kv_prep_store` (+ `_rdna4` twin) | K written as `view<8x32xi8>` with `d = f16(amax/127)`, `q = roundf(k/d)` then `fptosi`, scale stored to the side arena via `g_kv_offset8s` |
| `g_ink_sconv_commit_kv_c1024` | the SWA long-context pool commit converted from f16 to the same int8+scale format, so the SWA fallback read and this write finally agree |
| V | unchanged (e4m3 on both sides, plus the per-head `rsqrt(vm)` normaliser the sidecar already carried) |

## The gate that should have existed from the start

`check_pairing.py` enumerates **every** pool-plane view in the program and refuses when a read and a write of the
same plane disagree in format: **175 sites across 32 kernels, all symmetric, 0 unclassified**. Run against the
previous build it reports exactly 2 FAIL sites — the two kernels that were the bug. That assertion, not the
round-trip test, is the fix for this class of defect: an isolated store→reader check passes happily while the
*dispatch* pairs an old writer with a new reader.

Compile gate: **14/14 roots rc=0 on gfx1151 and gfx1201**, 0 warnings, ~37.7 s. Negative control on the committed
artifact (an `i9` type drift) is rejected `PARSE/007` at both patched kernels, so the gate is real.

Dispatch check (the harness the previous round built, unchanged): 5 store dispatches per arm PASS; 17 store steps
crossing a 16-position page boundary plus one reader, per arm, all PASS — store byte-exact against an independent
oracle, reader agreement with an f64 split-K oracle to f32 rounding (pm <= 9.5e-7 abs, po <= 1.3e-5 rel), and the
cross-arm difference finite and of the expected size.

## Measured on the APU

| measurement | int8 | fp8 baseline | ratio |
|---|---|---|---|
| decode @127K | **11.44 tok/s** | 7.06 | **1.62x faster** |
| prefill @127K | 462 tok/s | 633 | 1.37x slower |
| decode @10K | 17.78 tok/s | 25.80 | 1.45x slower |
| 127K needle (`ZQK-7XN-442-PLM`, 127,402 prompt tokens) | **recovered** | recovered | - |
| sanity prompts | "hello" -> hello; 17x23 -> 391 | - | - |
| registration / faults | ready, no `GCVM_L2` fault | ready | - |

The depth win is the one the diagnosis predicted: at depth the e4m3 read path was dominated by software
conversion, and int8 converts with a plain `cvt` while the block scale costs 6.25 % more bytes. The short-context
regression is also real: at 10K there is little KV traffic to win back, so the per-step dequant cost is pure loss.
**Int8 KV is a depth-regime format, not a universal one** — which is exactly what the APU is for, and it justifies
two deployment docs rather than one.

## What is not verified

Silicon quality has not been graded: no KL, no top-1, no capability suite on either arm. The offline study says
int8+block is 6.10x better than e4m3 on score error, and that is a *model*, not a measurement on this program.
The next run should grade both arms with the instrument at depth — that is the only thing standing between SHIP
here and SHIP for quality.

The APU is restored to fp8 (`pc-p4096-c8`, `program/llm.loom` sha256 `113c95b7adade76d…`, registration ready,
"hello" in 3.0 s), verified after the run rather than asserted.
