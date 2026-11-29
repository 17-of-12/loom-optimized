# KV format quality — offline study (2026-11-29)

**Question.** The 4-bit KV attempt failed the KL gate badly (30/30 cells). Before spending card time
on a new format, what does each candidate cost in score fidelity, and does the Hadamard rotation that
`docs/FP8-RESULTS.md:224` recommends actually buy anything for the cache we run?

**Method.** `study.py`, no card and no model. The deployed store path is modelled from the IR of
`g_ink_kv_prep_store` in `113c95b7`:

```
%qk_thr = scalar.constant 22.627416610717773        (16·√2, read from the program text)
%kf     = min(qk_thr / ||k||, 1)
%k8     = vector.fptrunc (k * kf) : vector<4xf32> to vector<4xf8E4M3>
```

so the only scalar in the path is a norm-based clamp that is inactive below ‖k‖ = 22.63. The e4m3
rounding is implemented bit-exactly in `e4m3.py` and validated against the format's own bound (max
relative error 0.0588 over [0.5, 1), bound 2⁻⁴ = 0.0625; 448 saturates, 464 saturates to 448).

Metric: `|q·k − q·k'| / (‖q‖·‖k‖/√D)`, the natural scale of a score. `study_relative.py` reports the
same runs relative to `|q·k|`; that metric is dominated by cancellation between random vectors and
should not be quoted (it reports 12–19 % for e4m3, which is not an error the softmax ever sees).

K distributions are synthetic: Gaussian, Student-t(3), and three rogue channels at 12× — the outlier
structure reported for LLM KV caches. **No real capture exists**; see Limitations.

**Result** (mean over 4,000 draws; lower is better):

| K distribution | f16 | e4m3 (deployed) | e4m3 + rot | int8 + block | int8 + block + rot |
|---|---:|---:|---:|---:|---:|
| Gaussian | 0.0002 | 0.0214 | 0.0209 | 0.0042 | 0.0043 |
| heavy tail t(3) | 0.0002 | 0.0209 | 0.0211 | 0.0061 | **0.0042** |
| 3 rogue channels | 0.0002 | 0.0200 | 0.0209 | 0.0081 | **0.0038** |

**Conclusions**

1. **Rotation does nothing for e4m3** (−4.9 % to +2.5 % across regimes, i.e. noise). e4m3 carries a
   per-element exponent, so its relative error is uniform by construction; mixing magnitudes with an
   orthogonal transform moves error around without reducing it. This confirms the earlier reasoning in
   `docs/FP8-RESULTS.md:177` — "a per-plane fp32 scale would fix range, not mantissa" — and extends it:
   rotation does not fix mantissa either.
2. **int8 with a per-32 block scale is 2.5–5.1× more accurate than e4m3** at 1.0 byte/element plus
   2 bytes per 32 (6.25 % more KV).
3. **Rotation is worth having, but only on top of int8.** It buys 32 % in the heavy-tail regime and
   53 % with rogue channels, because a block scale is shared by 32 neighbours and one outlier coarsens
   all of them. That is the same mechanism llama.cpp's activation rotation addressed, and the same one
   the Shifter Quantization paper uses (arXiv 2611.33080) — the transferable idea there is the
   rotation, not the format.
4. **A no-op is a result.** The working hypothesis for this lane was "we forgot the rotation, add it and
   re-run the KL gate". The arithmetic says that change would move nothing, so the card window was not
   run. That saved a window and, more importantly, a deployment.

**Cost of the change that is worth making.** Only the 4 global-attention layers hold long-range KV
(20 sliding-window layers use a 1,024 ring and are unaffected). Global KV is 16 KiB/token today; int8
plus block scales is 17 KiB/token, +1 KiB/token = +6.25 %, which is +768 MiB at 4 × 196,608. That is
the whole trade: 2.5–5× score fidelity for 6 % of the KV budget.

**Limitations.** Synthetic K, not captured activations; the gain depends on how heavy the real tail is,
and the 2.5× vs 5× spread above is exactly that dependence. f16 is modelled as exact-to-half rounding
without the store path's clamp. Block scales are assumed f16; a power-of-two scale would cost no bytes
but lose precision. Nothing here measures KL or capability — that needs the card and the L1/L2 gates.

**Next, in order.** (1) capture real K statistics from the deployed model — per-head kurtosis and
max/median — to pick the regime; (2) implement the int8+block store path for the 4 global layers and the
matching QK dot with rotation; (3) L1 bit-exactness of `dot(Rq,RK) = q·K` in the emulator; (4) KL gate
against f16 on the same corpus as the fp8 measurement, with the coding suite alongside, because 12 tasks
at 11/12 both arms cannot resolve the difference this change is meant to produce.

---

## Toolchain check (2026-11-29, same session)

The int8+block quantizer already exists in the deployed program as `g_quant_q8`, so the block-scale
path did not need to be invented — only verified on our own toolchain:

```
loom-compile evidence/programs/llm.v0.1.2-deployed.loom --target=amdgpu:gfx1201 \
    --format=amdgpu-hsaco --root=@g_quant_q8 --output=kernel.hsaco     (13,264 B, 0.1 s)
gen_q8_inputs.py <wd> 64 256 --grid-x 8 --block-x 32                    (lean-kernel bridge)
run_bridge.sh <wd> <wd>/spec.json 90                                    (rocjitsu gfx1201)
verify_q8_on_toolchain.py <wd>
```

`results/toolchain-check.txt`:

| check | result |
|---|---|
| kernel ran on the emulator | rc=0, grid [8,64,1] block [32,1,1] |
| scales == f16(amax/127) | yes, all 512 groups |
| codes agree with numpy | 98.82 % (differences are f32-vs-f64 tie rounding, ±1 LSB) |
| score error, e4m3 scheme | 0.01890 |
| score error, int8 + block | 0.00310 |
| **int8 advantage** | **6.10×** |

That is the same direction as the modelled study, on inputs pushed through the real kernel and read
back from device memory: 2.5–6× depending on the distribution, never less than 2.5×.

**A labelling bug was caught here and is worth recording.** The first version of the verify script
assigned `e8, e4 = score_err(e4m3_deq), score_err(int8_deq)` — the names were swapped, and the
script duly reported that e4m3 was 6× better and that int8 was "0.16× better". The numbers were real;
the labels were not. Fixed in place with a comment, and the failure mode is the same one this
repository has hit twice before: a plausible figure attached to the wrong row.

## What is left

1. Capture real K statistics (per-head kurtosis, max/median) from the deployed model. The 2.5×–6×
   spread is entirely about tail weight, so this decides whether the change is worth 6 % of the KV
   budget.
2. Rewire the store path for the 4 global layers to int8+block, with an 8-byte scale plane per head
   per plane (4 blocks × f16) — this changes the pool layout and `g_kv_offset8`, and with it the
   capacity arithmetic.
3. Rotation, on top of int8 only. It needs a 7-stage butterfly across 32 lanes in the store and the
   same on q in the QK dot; `kernel.subgroup.shuffle` is available (471 uses in the deployed program)
   but this is real kernel work, not a text patch.
4. L1 bit-exactness of `dot(Rq,RK) = q·K` in the emulator, then the KL gate on the card with the
   coding suite beside it.
