# PREREGISTRATION — apu-ggu-lds-20261209 card window (strix-play, gfx1151)

Window: base (arm A) vs the **unpadded gu m128i kernel** (arm B, W=64) on the live Inkling
service. Written and sha-pinned BEFORE the first graded request. The analyzer
(`analyze.py`) computes the decision by script; no means of means, no post-hoc statistic.
Protocol is the decode-interleave window's v1-v3 protocol verbatim (that window's
amendments — salt-leading prompts, `cached_tokens > 1024` abort, 60 GiB pool abort — are
baked in as the base protocol here; docs/50 rows 60-61).

## 1. The technique under test, and the question

`g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i` (`llm.loom:4911-5477` of program `c8ab834b…`)
is LDS-bound: 36,864 B, tier 6, 37 % occupancy, limiting resource LDS; the compile report
says −4,096 B reaches tier 8. The kernel's three stage tiles are 72-f16 wide (+8 f16/row
padding = 4,096 B exactly); the padding columns are never read or written (PREDICTION.md
§1). The lead left by `apu-ggu-decode-interleave-20261209`: drop or reshape the padding,
gain tiers, pay whatever bank conflicts return.

**Pre-card enumeration (PREDICTION.md, committed before any variant existed):** the tier
cliff is exactly 32,768 B (4 WGs/CU × 32,768 = 128 KiB, the tool's residency model; base
report's `reduction_units_to_next_better_tier = 4096` agrees). Bank-balanced strides are
those ≡ 0 or 2 (mod 4) in words: W=72 (base) and W=68 are balanced (2 word-accesses/bank,
ideal); W=66/70 are 2×/1.5×; **W=64 concentrates 16 accesses onto 4 banks (8× the ideal)
on all 48 tile loads and 4× on the x stores** — but W=64 is the only width that reaches
32,768 B. W=68 (34,816 B) stays tier 6. So: **drop (tier 8 + 8× contention) or keep/
reshape (balanced, tier 6); no middle option gains a tier.**

**Arm B is therefore W=64 (unpadded)** — the only tier-changing candidate. W=68 is
pre-card-only (compile + chain + emulator, all done): it is balance-identical to base and
tier-identical, so a card run on it would measure noise, not the trade. Saying so is
cheaper than measuring it, and the compile table proves it.

The card question: **does tier 6→8 (37 %→50 %, +33 % resident waves) outweigh the
predicted 8× per-bank LDS contention?** The emulator cannot answer it (no bank-conflict
counter — established in the decode-interleave pre-registration §1); this window is the
only oracle.

## 2. Pre-card gates (all completed on venus before this document was written)

Compile (SDK 0.3.0, gfx1151, `compile/*.report.json`):

| arm | LDS B | occ | tier→next | VGPR | SGPR | spills | limiting |
|---|---|---|---|---|---|---|---|
| base | 36,864 | 37 % | 6→8 | 152 | 40 | 0 | amdgpu.lds |
| A/B-window (W=64) | **32,768** | **50 %** | **8**→9 | 152 | 40 | 0 | amdgpu.lds |
| W=68 (pre-card only) | 34,816 | 37 % | 6→8 | 152 | 40 | 0 | amdgpu.lds |

ISA receipts: base row-stride immediate `v_mul_u32_u24 0x90` (×144); W=64
`v_lshl_add_u32 …, 7, …` (fused ×128+base); W=68 `v_mul_u32_u24 0x88` (×136).
Instruction counts identical in all three: 32 wmma / 48 ds_load_b128 / 12 ds_store_b128
per kernel (8 stores + 48 loads + 32 wmma inside the K loop).

MoE chain gate (`records/chain-record-A.json`, `chain-record-B.json`; device-vs-oracle,
rocjitsu emulator, six kernels, nine negative controls each):
- W=64: F1+F2 **ACCEPT**, 9/9 controls REFUSE, inputs sha-identical to the committed base
  run, **40/40 output files byte-identical** to the committed base run.
- W=68: F1+F2 **ACCEPT**, 9/9 controls REFUSE, **96/96 output files byte-identical**.
- Numeric deltas: **zero** (byte-identity is the strongest form).

Emulator counters (one F1/S2 dispatch per arm, `counter/*-S2.counters.json`):
lds/matrix/global/scalar families **identical** across arms (2,343,168 / 1,327,104 /
383,712 / 1,168,128); W=64 wave_instructions **14,123,776 vs 14,459,072 (−2.3 %)** —
the ×128 stride fuses mul+add into `v_lshl_add_u32` at the address sites (statically
confirmed; a bonus, not a semantic change — outputs byte-identical). W=68 identical to
base (×136 cannot fuse). No bank-conflict counter exists in the emulator, as stated.

## 3. Arms

| | arm A (base) | arm B (variant, W=64) |
|---|---|---|
| deck | `/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json` sha `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07` (verified at preflight) | rendered from the live deck: `name` → `inkling-apu-pool64-lds64`, `model.path` → the variant package; every other field byte-identical (draft_depth 3, context 196,608, prefix_cache 16) |
| package | `/home/austinsr/models/Inkling-attnv2-pool64` (llm.loom `c8ab834b…`, sha verified at preflight) | `/home/austinsr/models/Inkling-attnv2-pool64-lds64` — full copy (`cp -r` semantics, trap 38), `program/llm.loom` replaced by the variant (`80c25b2f…`, sha verified on the box after copy); tokenizer.json sha must equal the live one |
| model id | `inkling-apu-pool64-d3-rebased` | `inkling-apu-pool64-lds64` |
| serve | direct subprocess with the unit's own ExecStart argv, `--model` replaced; units stopped for the block, guard included | same |

## 4. Blocks, rounds, prompts

Four blocks, forced order **A B B A**, one serve session per block, no swap inside a
block. 6 rounds per shape per block → **12 adjacent pairs per shape** ((A1_r, B1_r) and
(B2_r, A2_r), r = 1..6).

Shapes (served prompt-token targets; identical text to both arms for a given
(block, shape, round); every text distinct — the salt carries block/shape/round and
**leads the prompt**, docs/50 row 60):

| shape | target tokens | max_tokens | metric |
|---|---|---|---|
| pf12 | 12,000 | 1 | wall_s (prefill) |
| pf78 | 78,000 | 1 | wall_s (prefill) |
| dec32 | 32,000 | 256 | ms/tok = 1000·(wall_s − ttft_s)/completion_tokens |
| dec132 | 132,000 | 256 | ms/tok, same formula |

T = 1.0, seed = 1000·block + 100·shape_index + round. Text = salt + FOX×n + tail, fitted
to the served-token target via the arm's own `/tokenize` (±12 served tokens; per-round
served `prompt_tokens` recorded regardless).

**Cache guard**: any scored round with `cached_tokens > 1024` aborts its block
(`cache defect`, fail-closed, same restore path as the pool abort). The salt-leading
design makes the longest common prefix of any two prompts the chat template (~15 tokens)
plus the salt diverging at token 1 — below any cache granularity.

**Pool abort**: after every graded request, `/v1/status` →
`server.resources.pools[0].memory.retained.committed_bytes`; if > **60 GiB** (of 64;
docs/50 row 61: measured cold growth 23-26 KB/token, plateau ~45-48 GiB via slab reuse —
the old 44 GiB threshold would have aborted every block inside round 4), abort the block
(`ABORTED_POOL`), restore units. ≥2 of 4 blocks aborting on pool → window verdict
`INCONCLUSIVE_POOL`.

Per block: stop units → serve → wait registration ready (≤900 s) → read back program sha
+ deck sha + compile errors → 2 uncounted warm-ups → 24 graded requests → per-request
pool + cache checks → stop serve → restart units + guard → verify units active.

## 5. Decision (computed by `analyze.py`, nothing by hand)

- Per shape, 12 pairs; invalid pair if either request failed, `finish_reason` not in
  {stop, length}, or the two served `prompt_tokens` differ by >12.
- `rel_diff_i = (metric_A − metric_B) / metric_A` — positive = variant faster.
- **Bar**: base 0.025 (trap-21 MDE). One-time arm-A-variance check after block A1 only
  (raise-only, cap 0.10): A1 mad_ratio > 0.0125 → bar = min(0.10, 2·mad_ratio). Written
  to `results/bar-decision.json` before the first B round.
- **Verdict per shape and for prefill (pf12+pf78 pooled, 24 pairs)**:
  - `PASS`: median(rel_diff) ≥ bar AND sign count ≥ 9/12 (pooled ≥ 18/24; exact
    one-sided binomial p ≤ 0.0161).
  - `REFUTED`: median(rel_diff) ≤ −bar AND sign count ≤ 3/12 (pooled ≤ 6/24).
  - else `INCONCLUSIVE` (< 12 pairs: `INCONCLUSIVE_SHORT`).
- Cross-check (recorded, not gating): decode completion-text sha equality across arms —
  the variant is byte-identical on the emulator chain gate, so a text mismatch on the card
  is reported as contradicting the pre-card evidence (the decode-interleave window saw
  24/24 mismatches and could not attribute them; same check here, same caveat).
- The decode shapes' role here is a **no-regression check** (the padding is inside the
  gu GEMM, which decode runs too); the technique's thesis is prefill.

## 6. Restore and verify (trap-armed from the first stop-units)

On any exit path: serve stopped, `loom-serve-apu` + `loom-pool-guard-apu` restarted, live
d3 deck active. Final verify (all must pass or the report says so): units active; live
deck sha `6db07d0a…`; live program sha `c8ab834b…`; `/v1/models` non-empty; probe
`17×23 → 391` (http 200); dmesg diff vs the preflight baseline empty (a new GPU fault is
a hard stop, no retry — the reboot-only case).

## 7. Pins (fixed now)

| what | sha256 |
|---|---|
| base program (live, and arm A package) | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` |
| variant program (arm B package, W=64) | `80c25b2f07769a391a18a25040c4ada5f2efbc8e144ef8fb75ec07f320c0d686` |
| live d3 deck | `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07` |
| base HSACO m128i (venus; = committed chain pin) | `0453f54053981038dbc725bd4f0007daa4c5919e297facc031655a88dc282bfe` |
| variant HSACO m128i (venus) | `8396f307aebe5bc47f81f506a3e2c89fc1c99a30d02666293ddc9bc3b33b3d63` |
| window.py / analyze.py / PREREGISTRATION.md | shas recorded in `results/pins.json` at window start |

Deadline: 200 min from window start. Every request bounded (timeout per shape 1800 s);
every subprocess bounded. No `find /`, absolute paths only.