# Deep-prefill plan, 2026-12-05

Source: `master-architect` (qwen4-max), given the measured record and asked why a 44 % instruction cut
produced 0.8 % time. Its answer reframes the problem, and the first two steps below are the ones worth
executing. Recorded here because a plan that lives only in a session is a plan nobody can execute next week.

## The reframe

The 1.55x gap is **not** in `flash2_ts2`. The reference does not run deep keys through it at all: it ships a
separate `g_ink_attention_flash2_far` (`ref.llm:1004-1590`, launched at `:69437-69439` before ts2) with

- **768 lanes = 8 subtiles x 16 query rows sharing one staged KV tile** — up to 8x amortisation of the
  load -> `extf` -> `ds_store` -> barrier -> fragment -> MMA chain that ts2 pays per 16 rows;
- dedicated K-loader waves 0-7 and V-loader waves 8-15;
- **no bias, mask or sink in the loop** (far-region bias is zero, so there is nothing to compute);
- 1,864 instructions, 4 loop bodies, 200 VGPR, **43 % occupancy**.

ts2 then handles only the near band and merges `far_m/far_l` in its prologue. At 261k, >99 % of keys are
"far". So our kernel walks every key at 31 % occupancy with a 16-row tile while theirs walks most of them
with 128 rows per staged tile at 43 % — a structural, depth-quadratic difference that no instruction count
in our ts2 can close.

Why the instruction cut did nothing: ts2 is **latency-bound on the per-key-tile staging chain**, not
issue-bound. It has 32 loads outstanding against the reference's 66 and sits at 31 % occupancy because of
VGPR pressure (249 of 255). Removing VALU the waves were not waiting on removes nothing from the critical
path.

Frame correction on the roofline numbers: the earlier 25 / 39 TFLOP/s figures omitted head_dim and the PV
product. With them, both kernels sit at roughly 6.2 / 9.7 TFLOP/s, i.e. 10-17 % of the ~59 TFLOP/s f16 WMMA
peak. The ratio is unchanged; the absolute claim was wrong.

## Steps, ranked by expected gain per unit of risk

1. **Far/near port — expected 1.25-1.45x at depth.** Copy `flash2_far` + `g_ink_far_zero`, adapted to our
   fp8 KV (`pos_bytes 1024`, `@g_kv_offset8`, `view<8x128xf8E4M3>`, `vector.extf`); add `far_m/far_l/far_end`
   allocas and the two launches before ts2 at all eight global slots in both loop passes; ts2 becomes the
   **arm A body** (f32 `dotf` bias kept) plus the donor's merge prologue and `key_low = far_end`.
   **Deciding measurement:** single-row **126k TTFT, A/B, cap0 decks, `max_tokens 4`, 3 position-aligned
   pairs, two warm rounds plus a third** (the third-vs-fourth position artifact is real, ~21-25 ms). Gate at
   >=15 % TTFT cut. It is ~25x cheaper than a 4x192K round and captures driver and merge integration that no
   kernel bench does. Free pre-gate: compile report — far should land near 1,900-2,300 instructions, 43 %
   occupancy, <=6 loop bodies, zero spills.
2. **MoE split-128 — expected 5-8 % of the 192K round.** Port `g_moe_bucket_split128i` (`ref.llm:65571`),
   the m128i bulk kernel (`:4876`) and the s64i remainder (`:5443`) with the concurrent launch pattern
   (`:67963-67964`), keeping our f32 output ABI. Then audit and port the dn sibling. **Deciding measurement:**
   interleaved kernel A/B bench on an identical routing fixture — the mechanism is per-dispatch weight
   traffic, so kernel time decides it and no serve swap is needed. Compile diff first, free.
3. **Ship the decode-only composite — done.** Arm B is production (2026-12-05, `bbd1589a…`), decode
   189.294 -> 143.398 ms/token at 4x192K, 16/16 paired.
4. **VGPR-tier lever — 5-15 % of attention if the latency story holds.** Read
   `reduction_units_to_next_better_tier` in the new compile reports; if <=15 VGPRs separate us from the next
   residency tier, restructure address recomputation to cross 31 -> 37.5 %. Only after step 1 lands.
5. **Price the fp8 tax — diagnostic, never deployable.** Kernel-bench arm D against an f16-read twin on the
   same tile walk. Bounds the conversion share of attention time; feeds the abandon rule.
6. **Confirm and record.** Re-profile the winner with one 4x192K IRPF round and one 261k single row;
   per-family ms before/after into FINDINGS and `docs/RESULTS.md`.

## What not to do

- **No more instruction chasing.** 44 % fewer instructions and 27 % fewer MMAs bought 0.8 % at 4k. The
  remaining 402-instruction gap to the reference is worth about 1 %.
- **Do not import the reference's f16 bias table.** Measured cost: ~2^-11 score shift, a near-tie flip at
  token ~90, +70 % reasoning trajectory, zero speed gain. Import structure, never that numerics. Far-region
  bias is zero anyway, so the far port's only numeric change is softmax m/l merge reassociation — gate that
  with KL at 180k, not with token identity.
- **Do not switch KV to f16** (pool), do not revisit `@rdna3` (byte-identical ELFs), and do not iterate at
  4x192K (21 min/round) when a 126k TTFT pair costs 10.

## Decision rule

**Reachable** if step 1 cuts 126k TTFT by >=20 % and step 2 adds >=5 % — then confirm 1.55x with one 4x192K
round and one 261k run. **Abandon** if the far port is L1/L2 clean but improves 126k TTFT by <10 % *and* step
5 shows the fp8 conversion tax exceeds the residual gap: then 1.55x is unreachable under the fp8 constraint,
and the report states the achieved ratio with a per-bucket stop reason. If the residual sits in the unaudited
`%gemm`/GEMM bucket instead, pivot there before declaring.

## Corrections this produced

- `tools/c2/apu-prefill-gemm-20261203/FINDINGS.md` §4 claimed "far is empty at 2.9k". False:
  `cFAR_MIN = 1056` (`ref.llm:1069`) fires far for any anchor >= 1056.
- The same report's 1.46x instruction-ratio gain model is refuted by the W3 window (0.8 %, not 1.46x).
