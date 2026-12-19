# apu-ref-vs-int8so-d3-20261219 — deployed int8so vs mainline reference, both with in-model MTP at draft_depth 3

| | |
|---|---|
| question | on strix-play, same session, same prompts, **both arms with the model's in-model MTP head enabled at `draft_depth 3`**, how fast is current production `Inkling-attnv2-pool64` (`7f5aefe6…`, int8-KV scale-out) against the mainline reference package `Inkling-2-Mini-Swift-loom` (`a0c2d09a…`)? |
| window | `20261219T145427Z`, 14:54:27Z → 15:01:21Z, 413.8 s; 4/4 blocks, 8/8 decision records (D32/D132), 0 voids; protocol commit `38d47e41`; amendment 1 (`AMENDMENT-1.md`) removed the exploratory SHORT depth from the verdict after all SHORT records failed the pre-registered cache rule (`cached_tokens=0` at 518 tokens) |
| MTP | reference deck `inkling-2-mini-swift-loom.json` and production deck `inkling-apu-pool64-d3-rebased.json` both declare `draft_depth: 3`; reference `dspark` is the model's converted MTP head, production uses its in-model MTP head — neither is a separate speculative-decoding model. `draft_accepted_inputs` moved on every measured arm/probe (58→167→226 reference block 1; 58→164→226 production block 2; →336→395 block 3; 167→226 reference block 4); `draft_proposed_tokens` is absent from this SDK at d>0, so acceptance rate is not computed |
| restore | production restored through `serve_deck.sh` and verified: units active/active, deck sha `6db07d0a…`, llm `7f5aefe6…`, storage `8d386b65…`, registration ready, context 196608, completion `391`, pool return `post 0.014 GiB vs ceiling 0.264 GiB -> OK`; live read-back after the window confirms pins and `391` |

## Analyzer output (pasted)

```
apu-ref-vs-int8so-d3-20261219 — analyzer output (protocol §5; 2 depth rows, decode only)
A=reference Inkling-2-Mini-Swift-loom @ draft_depth 3 (mainline, f16 KV)  llm.loom a0c2d09a893c3bb5  deck 6859f22595d135b1 (/home/austinsr/loom-decks/inkling-2-mini-swift-loom.json)
B=deployed  Inkling-attnv2-pool64          @ draft_depth 3 (ours, int8so KV, 7f5aefe6)  llm.loom 7f5aefe6f9d12452  deck 6db07d0a50da0eb1 (/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json)
restore target: production Inkling-attnv2-pool64 @ draft_depth 3 (int8so restore target)  deck 6db07d0a50da0eb1 (/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json)
blocks: 1=A 4=A 2=B 3=B  pairs=r(B2,A1),r(B3,A4)  ratio = metric_B / metric_A (r>1 => our program faster)

depth metric          A(b1)    A(b4)    B(b2)    B(b3)  r(B2,A1)  r(B3,A4)   median verdict
-------------------------------------------------------------------------------------------
D32   decode_tps      41.87    41.30    46.36    43.01    1.1072    1.0414   1.0743 WIN   
D132  decode_tps      33.86    33.64    32.70    32.74    0.9657    0.9732   0.9695 IND   

per-pair spread (raw repeatability, %): D32=6.321, D132=0.771
composite (geometric mean over depths): 1.0206   [MDE depth 0.070 / composite 0.035]
VERDICT: HOLD  (rule 4: composite 1.0206 is inside the +/-3.5% floor -> the two programs decode equally at draft depth 3, within the MDE)
ts2_signal: not measurable in this window and not at risk: decode-only. Prefill evidence is imported from apu-ref-vs-fp8kv-20261207 (the only window that measured both programs at prefill): P12 1.0263 IND, P78 0.9928 IND -> 'no prefill regression visible'; the flash2_* family incl. g_ink_attention_flash2_ts2 is prefill-only (scf.if %gemm, t>=64)

raw per-run records (block arm depth value prompt_tokens ct8 ct256 wall8 wall256 finish_reasons acceptance pool_before->after GiB reg)
  b1 A D32  value=   41.87 pt=38450 cached=36864 ct8=8 ct256=129 new=121 w8=1.16 w256=4.05 fr=length,length,length,stop acc=167 accepted, proposed counter absent pool=0.065->0.011 ready
  b1 A D132 value=   33.86 pt=132050 cached=131072 ct8=8 ct256=116 new=108 w8=1.40 w256=4.59 fr=length,length,length,stop acc=226 accepted, proposed counter absent pool=0.011->0.074 ready
  b4 A D32  value=   41.30 pt=38450 cached=36864 ct8=8 ct256=129 new=121 w8=1.19 w256=4.12 fr=length,length,length,stop acc=167 accepted, proposed counter absent pool=0.065->0.011 ready
  b4 A D132 value=   33.64 pt=132050 cached=131072 ct8=8 ct256=116 new=108 w8=1.43 w256=4.64 fr=length,length,length,stop acc=226 accepted, proposed counter absent pool=0.011->0.052 ready
  b2 B D32  value=   46.36 pt=38450 cached=36864 ct8=8 ct256=110 new=102 w8=1.14 w256=3.34 fr=length,length,length,stop acc=164 accepted, proposed counter absent pool=0.036->0.004 ready
  b2 B D132 value=   32.70 pt=132050 cached=131072 ct8=8 ct256=146 new=138 w8=1.38 w256=5.60 fr=length,length,length,stop acc=226 accepted, proposed counter absent pool=0.008->0.058 ready
  b3 B D32  value=   43.01 pt=38450 cached=36864 ct8=8 ct256=125 new=117 w8=1.17 w256=3.89 fr=length,length,length,stop acc=336 accepted, proposed counter absent pool=0.106->0.018 ready
  b3 B D132 value=   32.74 pt=132050 cached=131072 ct8=8 ct256=137 new=129 w8=1.39 w256=5.33 fr=length,length,length,stop acc=395 accepted, proposed counter absent pool=0.021->0.057 ready
pool stop rule (§6.3, 10.0 GiB): max after-probe reading 0.074, breaches 0

registered context (all figures from §5b constants and this run, not typed into the report):
  reference_d3  (apu-ref-vs-fp8kv-20261207 20261207T155547Z (arm A = reference, its own d3 deck)): D32 [44.37, 41.55] D132 [30.86, 29.19] — one of the two numbers this window replaces (window 1 of the cross-window pair)
  deployed_d3   (apu-deployed-d3-decode-20261207 20261207T180901Z (arm B = deployed at d3)): D32 [45.86, 40.34] D132 [34.77, 35.2] — the other number this window replaces (window 2 of the cross-window pair)
  reference_d0  (apu-ref-d0-decode-20261207 20261207T162853Z (arm A = reference at d0)): D32 [34.65, 35.33] D132 [23.55, 23.57] — the reference without a drafter: drafting buys it ~+27 % at D32
  deployed_d0   (apu-ref-vs-fp8kv-20261207 + apu-ref-d0-decode-20261207, four measurements): D32 [35.84, 35.95, 35.96, 35.08] D132 [25.09, 25.99, 25.92, 25.84] — our program without a drafter; apu-deployed-d3-decode measured d3/d0 = 1.1979/1.3542
  cross-window proxy (trap 13: two sessions, NOT evidence): D32 1.0033 (+0.33 %) D132 1.1652 (+16.52 %) composite 1.0812 — median/median of the two prior windows — the number the brief quotes and the reason this window exists; NOT evidence, because the two sides come from different sessions (trap 13)
  depth D32: THIS window r=1.0743 (+7.43 %) paired, vs the cross-window proxy 1.0033
  depth D132: THIS window r=0.9695 (-3.05 %) paired, vs the cross-window proxy 1.1652
void records:
  VOID block=1 arm=A depth=SHORT prompt_tokens=518 (expected 494, 4.858% off)
  VOID block=2 arm=B depth=SHORT prompt_tokens=518 (expected 494, 4.858% off)
  VOID block=3 arm=B depth=SHORT prompt_tokens=518 (expected 494, 4.858% off)
  VOID block=4 arm=A depth=SHORT prompt_tokens=518 (expected 494, 4.858% off)
```

## Reading

- **D32 decode:** our deployed int8so wins **+7.43%** (`r=1.0743`, pairs 1.1072 / 1.0414), at the 7% per-depth MDE boundary; pair spread 6.3%.
- **D132 decode:** `r=0.9695` (**−3.05%**), inside the 7% MDE → IND; pair spread 0.77%.
- **Composite:** `1.0206` → **HOLD** inside the ±3.5% composite floor. This window does not establish an overall win over the reference at equal MTP depth; it does establish parity at 132K and a marginal 32K edge on this session.
- The cross-window proxy is labelled NOT evidence; the paired D132 ratio (0.9695) is materially below the old proxy (1.1652), so the old c8ab-era +9.22% D132 win does not carry to the current int8so program/session. The reference's D132 also ran faster here (33.64–33.86 vs 28.17–28.27 in the old window); the paired measurement is the valid comparison.
- SHORT was outside the decision: at 518 prompt tokens the server returned `cached_tokens=0` and `prompt_tokens=518` vs the registered 494, so all four SHORT records are void and retained only in `runs.jsonl`. No short-context speed claim is made from this window.

## Artifacts

`PROTOCOL.md`, `AMENDMENT-1.md`, `window.py`, `analyze.py`, `results/LATEST/` (window.json, preflight.json, deploy-arm-{a-block1,b,a-block4}.json, restore.json, block-{1-A,2-B,3-B,4-A}.json, runs.jsonl, analysis.txt, metrics-*.txt, ss-*.{json,txt}). Production pins verified after the run; no casper files touched.

## Friction

Unclear directions: none.
Surprising defaults: a 518-token prompt gets `cached_tokens=0` (the server's prefix cache minimum unit is 4 KiB / 4,096 tokens), so a short-context decode probe built on the cache-warm protocol is invalid and must be redesigned or dropped; the SDK still omits `draft_proposed_tokens` at depth >0.
Missing tooling: no SDK acceptance-rate counter and no per-request cache-unit metadata.

## Pre-existing findings

- `/metrics` exports `draft_accepted_inputs` but not `draft_proposed_tokens` at `draft_depth > 0`, so MTP acceptance rate is unobtainable from the live service on both arms.
- The 518-token SHORT probe was void under the existing cache-warm validity rule; a valid short-context comparison needs either a non-cached decode formula or a prompt at/above the cache unit.
- SHORT `prompt_tokens` 518 vs registered 494 (4.9% off) confirms the prompt-token estimate for short filler prompts is not exact; D32/D132 matched within 0.1%.
