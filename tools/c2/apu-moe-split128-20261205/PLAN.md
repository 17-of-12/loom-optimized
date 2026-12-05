# PLAN.md — pre-registered deciding measurement (apu-moe-split128-20261205)

Pre-registered 2026-12-05 on venus, before any window. Nothing below has been run on a card;
this task ran no card window and no serve swap.

## The measurement

**Interleaved kernel A/B bench on an identical routing fixture.**

- **Arm A** — current 64-row `g_moe_ggu_nvfp4_fused_sc_k2304` from `ours.llm`
  (sha256 `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`).
- **Arm B** — the concurrent pair `g_moe_ggu_nvfp4_fused_sc_k2304_m128i[%cnt128]` +
  `…_s64i[%cnt64]` from `patched.llm`
  (sha256 `2c8338842f9f2ca708b5fcf9facc199754538e3f40f246648935ab516a35254d`, 5,974,663 B),
  metadata from `g_moe_bucket_pair128`.
- Same token-slot assignment for both arms; no serve swap; per-launch GPU timestamps.

## Fixture (frozen in `work/`, no RNG at bench time)

- t = 4,096 tokens → ta = 32,768 assignment slots (the measured prefill chunk;
  FINDINGS.md of apu-moe-20261204:67-69).
- **F1 uniform**: `work/fixture_f1_counts.json` — multinomial(32768, 1/128), seed 20261205;
  counts 214…294, Σ = 32,768.
- **F2 adversarial parity**: `work/fixture_f2_counts.json` — experts 0–14 carry counts
  {1, 63, 64, 65, 127, 128, 129, 191, 192, 193, 255, 256, 257, 640, 641}, covering every
  64-tile parity class (worst-case pairing alignment); remainder uniform; Σ = 32,768.
- Identical input buffers both arms: `%h16` activations, `%m_gu_*` weights, `%m_gus_*` scales.
  Each arm's bucket kernel runs on the fixture (A: `g_moe_bucket`, B: `g_moe_bucket_pair128`);
  `%act_sorted` zero-filled before every launch.

## Interleaving

R = 100 alternating (A,B) pairs per fixture; report median, IQR and the paired-difference
distribution per fixture. Pilot = first 10 pairs, used only to estimate σ_d.

## Predicted byte reduction per dispatch (the mechanism)

Per-expert gu block = 2,985,984 B (FINDINGS:179-182). Old traffic = Σ_e tiles_e · block,
tiles_e = ceil(count_e/64). New traffic = Σ_e (floor(tiles_e/2) + tiles_e mod 2) · block.
Identity `floor(t/2) + (t mod 2) = ceil(t/2)` verified for t ∈ [0, 20000]; the per-expert read
count is **identical to the reference split128i for every count**. Simulated 2,000 trials:

| routing | old median | new median | reduction (mean) | p5–p95 |
|---|---|---|---|---|
| F1 uniform multinomial | 1.596 GiB | 0.884 GiB | 44.6 % | 44.2–45.1 % |
| Dirichlet(0.5) skew | 1.616 GiB | 0.923 GiB | 43.2 % | 42.5–44.0 % |
| F2 adversarial parity | 1.727 GiB | 1.032 GiB | 40.3 % | — |
| exact uniform (256/expert) | 1.424 GiB | 0.712 GiB | 50.0 % | — |

## Minimum detectable effect

Paired difference, two-sided, α = 0.05, power 0.8: **MDE ≈ 2.80 · σ_d / √R**, R = 100.
Pre-registered expectation: gu launch 0.5–2 ms with jitter σ_d ≤ 2 % of the mean →
**MDE ≤ 0.56 %**. Predicted gu kernel-time effect: gu is weight-streaming bound (audit:
16 WMMA vs 719 VALU per thread against 4× block re-streams), so ≥ 20 % under F1 — the MDE
is not the binding constraint; fixture representativeness is (hence two vectors).
If the pilot shows σ_d > 5 %, R is raised to 400 before any conclusion.

## Gates (decided at window time, not before)

- **E — equivalence (blocking).** `act_sorted` + row scales A vs B on the fixture.
  Bit-exactness is expected **iff** the donor dequant (`g_nvfp4_deq16_low`) is bit-identical
  to ours (`g_ue4m3_to_f16` + table lookup) over the finite domain (nibble 0–15 × scale
  byte 0–255) — **unresolved on venus**: the donor's LUT pool could not be decoded offline
  (see FINDINGS §Equivalence). If not bit-exact: report max |Δ| and the fraction of elements
  with |Δ| > 1 ulp; promotion then requires max |Δ| ≤ 2 ulp f32 on live elements **and**
  bit-exact row scales.
- **P — performance (deciding).** Median paired difference ≥ **10 %** gu-time improvement
  under F1 **and** ≥ **5 %** under F2 (conservative against the 40–50 % byte-model).
- **S — sibling integrity.** `g_row_scale_f16_tiles`, `g_ink_moe_dn_nvfp4_w1_k1152_r4`,
  `combine_sorted_lv` consume the legacy layout, which is preserved (sibling hsaco
  byte-identity already proved on venus; re-verified via the bench row-scale dump).

**Promotion rule:** E ∧ P ∧ S → arm B is a candidate for the next deploy window.
Otherwise the patched program stays an artifact and arm B is rejected.

## Static pre-gates (decided already, venus — see FINDINGS §Compile table)

- spills: 0 in all four compiled kernels ✓
- occupancy: s64i 50 % = current 50 % ✓; m128i 37 % = the reference donor's own 37 %
  (donor-inherent, not a transplant regression); pair128 100 % ✓
- LDS: s64i 27,648 B = current's tier ✓; m128i 36,864 B = the donor's own footprint ✓ —
  stated explicitly: it crosses the 32,769 B tier cliff named in the current kernel's report;
  that is the reference design's choice, identical in the donor's compile.
- limiting resource: `amdgpu.lds` (gu kernels), `max_waves` (pair128) — nothing new.