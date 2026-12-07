# REPORT — apu-ref-d0-decode-20261207 · reference at `draft_depth 0` vs the deployed program, decode only, strix-play
| | |
|---|---|
| question · protocol | with drafting held equal at `draft_depth 0`, is our program faster/slower/neutral on decode at 32K/132K — the one cell `apu-ref-vs-fp8kv-20261207` left unmeasured (its decode half was confounded: reference d3 vs arm B d0, its own §2 said "not attributable"). `PROTOCOL.md` + `analyze.py` + `window.py` + the new deck committed **before measurement** at `1f99dcde09ed890a27f75f34faceee401c41a4f4` (= `window.json.protocol_commit`); legs, MDE (7.0 %/depth, 3.5 % composite) and the four-rule verdict carried over unchanged. Prefill not re-measured (already `IND`: P12 1.0263, P78 0.9928) |
| window · arms · verdict · restore | run `20261207T162853Z`, 16:28:53Z→16:33:19Z (266 s), 4/4 blocks, **8/8 records, 0 voids**, executed `1=B 2=A 3=A 4=B`. A = `Inkling-2-Mini-Swift-loom` llm.loom `a0c2d09a…` from the **new** deck `inkling-2-mini-swift-loom-d0.json` sha `74003b06…` (**d0**); B = `Inkling-attnv2-pool64` llm.loom `c8ab834b…`, deck `890fbb84…`, d0 — four shas verified on the box in `preflight.json`. **D32 `IND` (r 1.0154), D132 `WIN` (r 1.0985), composite 1.0561 → SHIP.** Arm B restored and verified (§4); only `loom-serve-apu`/`loom-pool-guard-apu` touched. Git: `1f99dcd` (pre-registration) → this report |

## 1. The deck the previous window's Friction asked for (and the render proof)
`deck-inkling-2-mini-swift-loom-d0.json` (sha `74003b0638a50e95f7ee277506c7424e2518fc0c392fc3790c7b34674b689e74`), staged to `/home/austinsr/loom-decks/` and re-hashed on the box; `deck-vs-reference.diff` is the `diff -u` vs the reference's own deck (`6859f225…`, unchanged): **one executed field differs — `definition.draft_depth: 3 → 0`**; `name` → `inkling-2-mini-swift-loom-d0` (the deck name *is* the served model id — precedent `inkling-apu-pool64-d3.json`), `options.notes` = the original text verbatim plus this render's provenance; `rows 4`, `context_capacity 262144`, `prefill_capacity 4096`, `max_tokens 8192`, `continuation_epochs 1`, `prefix_cache_capacity 8`, `admission_overtakes 0`, `max_sessions 4`, `model.path/preset/programs` byte-identical. Render validated with `serve_deck.sh`'s own render block (extracted from the pinned file, sha `4203a510…`) against the live unit files → `RENDER OK`, both `ExecStart=` lines rewritten, everything else preserved. Serving it answered the "if the reference refuses d0" question: **no refusal** — `deploy-arm-a.json` attempt `refd0-1` rc 0 in 11.7 s, `ready t=9s registration=ready`, `ctx/commands/kernels/errors/pool_limit 262144 93 2823 0 68719476736`, `17 x 23 -> '391'`.

## 2. Analyzer output (`analyze.py` @ `1f99dcd` over `results/20261207T162853Z/runs.jsonl`) + raw values
```
depth metric          A(b2)    A(b3)    B(b1)    B(b4)  r(B1,A2)  r(B4,A3)   median verdict
-------------------------------------------------------------------------------------------
D32   decode_tps      34.65    35.33    35.96    35.08    1.0378    0.9929   1.0154 IND
D132  decode_tps      23.55    23.57    25.92    25.84    1.1006    1.0963   1.0985 WIN
per-pair spread (raw repeatability, %): D32=4.520, D132=0.395
composite (geometric mean over depths): 1.0561   [MDE depth 0.070 / composite 0.035]
VERDICT: SHIP  (rule 2: composite 1.0561 >= 1.035 and no depth LOSS)
ts2_signal: not measurable in this window (decode-only; the flash2_* family incl. ts2 is prefill-only: scf.if %gemm, t>=64). Prefill evidence imported from apu-ref-vs-fp8kv-20261207: P12 1.0263 IND, P78 0.9928 IND -> "no prefill regression visible"
same ratio with drafting UNEQUAL (apu-ref-vs-fp8kv-20261207 20261207T155547Z): D32=0.8365 D132=0.8517 composite 0.9230 REGRESS -> D32 +21.38%, D132 +28.97% from equalising draft_depth
our program's own drafter record (apu-test-tiers-20261206/records/d2_fixed.json): d0 29.45, d2 26.79, restored 30.05
```
| block | D32 (pt 38,450, cached 36,864) | D132 (pt 132,050, cached 131,072) |
|---|---|---|
| B b1 | 35.96 / 123 tok / 1.21→4.63 s | 25.92 / 120 tok / 1.52→6.15 s |
| A b2 | 34.65 / 105 tok / 1.22→4.25 s | 23.55 / 110 tok / 1.43→6.10 s |
| A b3 | 35.33 / 106 tok / 1.18→4.18 s | 23.57 / 140 tok / 1.44→7.38 s |
| B b4 | 35.08 / 127 tok / 1.26→4.88 s | 25.84 /  85 tok / 1.53→4.82 s |

## 3. Answer — with drafting equal at 0, our program is neutral at 32K and faster at 132K; the fp8-KV conversion has no decode cost
* **D32 `IND` (1.0154, spread 4.5 %)** — the delta is smaller than the arm's own noise, so the honest word is *indeterminate-equal*, not "faster". **D132 `WIN` (1.0985, spread 0.4 %** — both A blocks agree to 0.02 tps), far outside the 7 % MDE. Composite 1.0561 → `SHIP` by rule 2.
* **The shape is what a bandwidth-bound decode path predicts**: the gain grows with KV footprint (16,384 vs 32,768 B/token; at D132 arm A holds 4.33 GiB of KV, arm B 2.16 GiB) — +1.5 % at 38K prompt, +9.9 % at 132K. With prefill `IND` at both depths on the same arms, the conversion costs nothing at prefill and **buys** decode at long context.
* **The confound is now quantified, not just declared**: the reference decoded 44.37/41.55 (D32), 30.86/29.19 (D132) at d3 vs 34.65/35.33 and 23.55/23.57 at d0 — its drafter buys it ≈ +27 %, while `d2_fixed.json` says drafting our program *costs* 9 % (findings 1). The 16 % "gap" was the drafter, not the KV width.
* **Arm B replicates across windows**: D32 35.96/35.08 here vs 35.84/35.95 there (+0.3 %), D132 25.92/25.84 vs 25.09/25.99 (+2.4 %); only the arm-A side moved. Caveat carried from the prior window: the arms return different `completion_tokens` for the identical prompt (105/106 vs 123/127), so the formula is not arm-work-normalised — with both arms at d0 the two legs at least mean one operation.

## 4. Restore proof — fresh read-back after the window (`restore.json` rc 0, 11.8 s; backups `loom-serve-apu/guard.service.pre-refd0.20261207T163124Z` + `shas.pre-refd0.…`)
```
ssh austinsr@192.168.6.143 sha256sum …/Inkling-attnv2-pool64/program/llm.loom      -> c8ab834bde52a74f… (pin)   …/program/storage.loom -> 5133094f7abd220a…
                                     /home/austinsr/loom-decks/inkling-apu-pool64.json -> 890fbb841b699166… (pin)
                                     …/Inkling-2-Mini-Swift-loom/program/llm.loom  -> a0c2d09a893c3bb5…   …/loom-decks/inkling-2-mini-swift-loom.json -> 6859f225… (d3 deck untouched)
systemctl is-active loom-serve-apu loom-pool-guard-apu                              -> active / active
pgrep -af "[l]oom-serve --device"  -> 599107 … --model=/home/austinsr/loom-decks/inkling-apu-pool64.json … (exactly 1)
curl -s http://192.168.6.143:8402/v1/models  -> ['inkling-apu-pool64']     ·     POST /v1/chat/completions (17 x 23, temp 0) -> '391'
```
`verify-live.json`: `registration=ready`, `compile_errors 0`, `context_length 196608`, `arm_B_draft_depth_is_0: true`, `dmesg_gpu_events_after: 0`. `ss -tn state established '( sport = :8402 )'` at all six captures (before / 4 blocks / after) is header-only — zero peers, so no depth was affected by a co-tenant; `serve_deck.sh`'s `flock` was held by both serves. The deployed deck and program are byte-identical to their pre-window pins; the reference's d3 deck is untouched.

## Friction
**Unclear directions:** *"arms (reference-d0 vs deployed c8ab834b) … blocks A B B A starting with the live arm"* — the live arm is the deployed one, so a literal `A B B A` with A = reference would put the reference in block 1 (forcing a serve before it) and end the window on the reference, contradicting step 5 "restore arm B and verify". Registered A = reference-d0 (the denominator, so the ratios stay directly comparable with the window being un-confused), B = deployed, executed **`B A A B`** — live arm first, two arm switches, block 4 doubling as the post-restore arm-B measurement (the sibling window's shape).
**Surprising defaults:** `serve_deck.sh` validates a deck only as `[ -f "$DECK" ]` and then regex-renders the unit files — nothing inspects the deck's content, so a broken deck surfaces only as a failed production serve; the sha compare is what caught my first staging attempt (`ssh host "cat > deck"` with no `< file`, a 0-byte file). No `--dry-run` mode exists, which is why the render had to be validated by extracting the script's python block and running it in a temp dir.
**Missing tooling:** the reference's d3 deck lives in `apu-reference-diff-20261203`, not in the window that serves it, and `stage.sh` exists per-window rather than as a shared tool — so "the deck file committed with its diff" had to be produced by hand (`diff -u` committed alongside).

## Pre-existing findings
1. Two answers to one question on the same family — the reference's drafter buys ≈ +27 % decode (44.37/41.55 at d3 vs 34.65/35.33 at d0, D32) while `apu-test-tiers-20261206/records/d2_fixed.json` says drafting our program *costs* 9 %; unexplained, and now the biggest open item on decode.
2. `usage.completion_tokens` differs per program for the same prompt (105/106 vs 123/127 here; 63/91 vs 119 in the prior window), so `(ct256−ct8)/(wall256−wall8)` is not arm-work-normalised and no protocol checks it — confirmed on a second window (prior finding 3).
3. `tools/c2/apu-rebase-l2-20261207/serve_deck.sh:34` validates a deck with `[ -f "$DECK" ]` only — no JSON parse, no schema check, no `--dry-run`; every deck defect surfaces as a failed production serve.
4. `apu-test-tiers-20261206/records/d2_fixed.json` still puts arm B's D32 at 29.45 tps against 35.84/35.95 and now 35.96/35.08 in two independent windows (+21 %); the record is the outlier and carries no explanation (prior finding 4).
5. `apu-determinism-defect-20261206/DAB-PREREG-20261207.md:127` recorded the reference d0 deck as "not rendered … the task forbids deck changes", and `apu-ref-vs-fp8kv-20261207` repeated it as a refusal — it was a scope choice, not a technical limit: the d0 serve succeeded in 9 s here.
