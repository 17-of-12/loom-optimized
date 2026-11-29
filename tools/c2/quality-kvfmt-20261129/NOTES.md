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
