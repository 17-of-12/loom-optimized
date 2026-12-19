# A4 design review (qwen-reviewer, 2026-12-19)

Verdict: **NEEDS-FIX**. Review of `PLAN-ARCHITECT.md` against TODO_CAMPAIGN.md Bundle A, AGENTS.md §8b/§8c, OPTIMIZATION-PLAYBOOK.md and the committed A1-A3 records.

## Critical (must fix)
1. **D2 is a model change, not an optimization lever.** Fitting a rank-768 shared expert replaces model weights with an approximation (R² 0.98 is a deliberate ~2% loss); golden/near-tie gates compare against the original model and cannot detect a controlled quality regression. Under `loom-kb/method/decisions.md` §8 this needs an owner decision and a capability reference; the playbook authorizes trunk requantization with gates (D1), not weight reparameterization. D2 must not proceed without owner approval and a task/perplexity quality gate.
2. **ab3 wrong distribution/subspace.** Shared input is the per-layer hidden state `x_shortcut`, not embeddings; fit must be against the fixed `lat_dn`/`lat_up` basis (`lat_up ∘ f ∘ lat_dn ≈ shared`), not a free rank-768, on recorded production hidden states. As written ab3 could pass while the real fit is dead.
3. **Roofline input identity not bound.** `bench/roofline-nemochonk.json` named a sparse 64 MiB local GGUF stub whose sha256 differs from the lock (`acaa1922…`/`c874ab8b…`). Must re-hash the strix-play shards, reconcile, and correct the record before A5. (Parent later verified remote shards match the lock on 2026-12-19.)

## Warnings
- D1 pricing contradicts its own rate: 445-509 MB/step at 200-219 GB/s is 2.03-2.55 ms/step (-0.67..-0.84 ms/tok), not -2.78 ms/step (-0.91 ms/tok).
- "61% of ffn bucket" is wrong: t8e+t8d 4.66 ms/step / 9.06 ms/step = **51.4%** (32k same 51.4%).
- A5 gate list missing `ab_kernel.py` kernel tests, `LEVEL=dev gates.sh`, served-context re-check, tokens/step kept-token check.
- D1 prefill-path coverage missing: prefill also reads the same softmax/glue tensors (`nc_lin_mt_q8_0_relu2_p2p`, `nc_linear_q8_0_wmma_128x256_f16x_shdn_latup_panelA_k64_f16out`, `nc_linear_bf16_q8_router_latdn[_panelA_k64]`); requantizing breaks them unless converted or dual-format.
- ab2 shape K=768/N=768 matches no glue tensor (glue: su 3072x4096, sd 4096x3072, lat_dn 3072x768, lat_up 768x3072, router 3072x512).
- up_act bandwidth population wrong: 235us/71GB/s is mid-to-p90; 2k mean 196us (~85 GB/s), 32k mean 168us (~100 GB/s); dn_km 2k 56.4us (~296 GB/s >228, so byte model/per-step reuse caveat); direction stands, 3.0-3.2x not 3.5x.

## Suggestions
- MTP glue branch (`mtp_shdn_latup_t1`, `mtp_su_ld_rg_t1`, ~365us/step) could be included or explicitly out of scope.
- After D1, dense FFN blk 0/1/38/39 Q8_0 is next in-bucket lever (~82ms of 190ms ffn).
- ab1 router check needs top-10 selection agreement, not just rel_rms.
- ab1/ab3 are CPU-only; could run before design approval.
- Incidental #1 false: short capture also runs drafted t8de path (28 t8e+28 t8d per step, 7 steps, ~3 tok/step); no `nc_lin_mt_*` in any capture. #2 direction right, inflated. #3 mislabeled: router kernel 106us sits in t<64 prefill pass, not undrafted decode. #4 and #5 confirmed.

## Plan adherence
Dataflow verified (per-layer bytes/kernels/4.66 ms/step); two structurally different designs present; ablations present but ab3 flawed and ab2 shape wrong; A5 skeleton present but gate list thin; pin and mandatory reads correct. Not approval-ready.

## Reviewer pass 2 (operator review of PLAN-ARCHITECT-v2, 2026-12-19)

Verdict: **proceeds with corrections** — all fixes applied in place in PLAN-ARCHITECT-v2.md and the A3 record (gen_buckets.py + regenerated records/buckets.json). Items:

1. D1 = the first A5/A6 card window; D2' a separately leased block. Two card candidates named in the A5/A6 section; A5 preflight is `window-lease.py` plus `opt-preflight.sh --package nemochonk --card --owner <lane> --deck-sha <sha>`.
2. MXFP4 scale bytes corrected in Design 1: scale is 24 B/row at K=768 (1 B per 32 elements), 96 B/row at K=3072, 128 B/row at K=4096 — never the 8 B/row of v1. Sidecar totals unchanged (shared 6,684,672 = 6,291,456 + 393,216; lat 1,179,648 + 73,728 each; router 786,432 + 49,152).
3. D1 @32k price band corrected to -0.76..-0.96 ms/tok (2.03/2.55 ms/step at 2.667 tps); G6 band made per-capture: @2k -0.67..-0.84 (3.048 tps), @32k -0.76..-0.96 (2.667 tps).
4. t8e_t8 per-step figures corrected: ~284 us/step at 2k (27.4 launches/step x 10.36 us), ~18 us/step at 32k; t8e_t4 is the dominant one (~2,177 us/step at 2k, ~2,298 us/step at 32k).
5. D2' arm (ii) LDS arithmetic recorded: UP 20,480 + 32,768 = 53,248 B -> occupancy 3 -> 1 WG/CU at the 64 KB/CU boundary; DN 34,816 + 32,768 = 67,584 B > 64 KB/CU -> 64-row slice (58,368 B) or arm (iii). The static pre-check was EXECUTED (ab4/ reports): pf_up 189 VGPR peak-live (final 192) / 0 spill / 50 % / 20,480 B LDS, VGPR-limited; pf_dn 141 peak-live (final 160) / 0 / 56 % / 34,816 B, VGPR-limited; up_act 70 (final 70) / 0 / 100 % / 0 B; dn_km 57 peak-live (final 64) / 0 / 100 % / 8,192 B — peak-live vs final labels per `records/d2p-static.json` (`vgpr_peak_live` vs `vgpr`). Expectations for the arm (ii) WG/CU step are to be read from the arm compile reports (the 64 KB/CU boundary is a pinned expectation, not yet read back).
6. Coverage wording fixed everywhere: 32k = 98.5 % decode-window coverage (186.271/189.083 ms) vs 8.8 % record-level drop; 2k = 80.1 % vs 24.8 %; short never published (busy 240.24 ms > window 169.83 ms = phase segmentation leak).
7. MTP inference: documented, not moved — the ~0.39 ms/tok (2k) inferred draft-block traffic stays a caveat on the experts bucket; the measured sum is untouched.
8. ab1 proceeds without a calibration reference: no NemoChonk x_shortcut hidden-state capture or calibrated KL reference exists yet; core D1 (no router) is CPU RMS/GEMV only, router an optional later extension, G2-G4 the current gate set.
9. Dual-format residency: the retained q8_0 view also keeps the dual-format lin1 set (nc_lin_mt_q8_0 / nc_lin_mt_q8_0_add / nc_lin_mt_f32) working — noted in Design 1.
10. D2' impact corrected: 1.6916e14 flops / 36-38e12 = 4.45-4.70 s; saving 0.55-0.80 s = -3.1..-4.5 % of 17,727 ms 32k prefill (the v1 "4.48-4.93" / "-1.8..-4.3%" numbers were typos).
11. A3 record corrections applied (gen_buckets.py, records/buckets.json schema nemochonk-buckets/2): t4_k1536 moved ffn -> attn; kv rows added (2k 0.0719 ms/step = 0.0262 ms/tok @0.9; 32k full-f16-KV 1.7252 ms/step = 0.7188 ms/tok @0.9, measured null, full-KV vs DSA-sparse undecidable); divisor 0.9 per playbook §2.2 with 1.0 reference (top bucket ffn under both: +0.500 @2k / +0.354 @32k); 32k primary / 2k lower bound; prefill pair 29.62 % / 32.22 TFLOP/s (5,249.96 ms); qkvg 40.43 TFLOP/s with pinned flop formulas. Post-move: attn @2k +0.084 (3.8096 vs 3.7259), attn @32k -0.079 (4.1794 vs 4.2582); t8e+t8d = 52.8 % of ffn @2k, 56.6 % @32k.
12. Roofline GGUF identity: the record's gguf.source now names the real remote shards (re-hashed on host 2026-12-19, matching model.json.lock: acaa1922… / c874ab8b…); the local sparse stub (metadata-only, load() never touches tensor bytes) is named as the artifact the tool ran on.
13. v1 flop-constant discrepancy noted: the v1 buckets.json constants (1.6916102e14, 1.7397659e14) were 0.006 % / 0.016 % off the task-pinned formulas (1.69171e14, 1.74004e14); no published number changes at printed precision. gen_buckets.py uses the exact formulas.

Static pre-work state: `ab4/static_d2p.sh` (committed, 0.3.0 loom-compile, all six roots rc=0) with
`ab4/compile/*.report.json` and summary `records/d2p-static.json`; `ab4/ab1_quant_error.py` (layout
PASS rc=0, quant-error `not_attempted` locally by design — shards pinned to strix-play); `ab4/PLAN.md`;
`records/ab4-cpu-status.json`. ab2/ab2p are GPU microbench/A-B arms (card-facing only). A4 CPU ablation
prep is now complete; the first card window is D1.
