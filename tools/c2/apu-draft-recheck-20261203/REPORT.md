# REPORT — apu-draft-recheck-20261203: does DSpark drafting help NOW?

**Host:** strix-play (192.168.6.143, AMD gfx1151 Strix Halo APU) · **Package:**
`$HOME/models/Inkling-attnv2-pool64` (program `llm.loom`
sha256 `4632583b80b36cfe…`, Q4_K_XL base + Q8_0 dspark drafter) ·
**Pool:** `--memory_bytes=64gib`, 4 rows, context 196,608 ·
**Run window:** 2026-12-04 01:06:27Z → 02:54:14Z (main run, 107.8 min) +
counter subrun 02:59:14Z → 03:24Z · **Driver:** `driver.py` + `countsub.py`
(window commit 85d5be0, fixes 4a5f07e, 2c17409)

## Answer

**Drafting (depth 3, our Q8_0 drafter) now helps a lot at short context and
costs a little at the 4-row 192K production shape — the November −42 % result
is not reproduced at either shape.** The −42 % was a property of the
pathological pre-LDS 4-row step, not of drafting in general:

| shape | arm A (d0) | arm B (d3) | Δ ms/token (median, 4 pairs) | verdict (pre-registered bar) |
|---|---|---|---|---|
| short (2,911 prompt / 192 gen) | 25.15 ms/tok (39.76 tok/s) | 22.07 ms/tok (45.31 tok/s) | **−12.26 % (4/4 pairs)** | **GAIN** |
| long (4 × ~192K, cached, 256 gen/row) | 182.4 ms/tok (21.24 tok/s agg, 5.31/row) | 189.6 ms/tok (20.50 tok/s agg, 5.12/row) | **+4.07 % (4/4 pairs)** | NEUTRAL by the 5 % bar, consistently slower in all 4 pairs |

Production was restored at the end of the main run (02:54:14Z) and again after
the counter subrun: `draft_depth 0`, sha `4632583b…`, `registration: ready`,
model listed, 17×23 → `391` probe passed, `/dev/kfd` held only by
`loom-serve` (pid 447356). **Recommendation: keep `draft_depth 0` for the
4×192K production deck** (d3 loses ~3.9 % tok/s there and holds +7.1 GiB);
d3 is a clear win for short-context serving. The reference package's
adaptive d1↔d3 is the right shape to chase — it would keep the short-context
gain while bounding the long-context cost — but that is a follow-up
experiment, not this task.

## 1. Preflight: does our package carry a drafter? — YES, arm A can draft

- `$HOME/models/Inkling-2-Mini-fp8kv/parameter/dspark-Inkling-2-Mini-Q8_0.gguf`
  — **402,278,560 B** (same dir also holds `Inkling-2-Mini-UD-Q4_K_XL.gguf`,
  17,629,759,456 B).
- `$HOME/models/Inkling-attnv2-pool64/parameter` → symlink to that dir;
  `model.json` (2,950 B) declares it under
  `variants.gguf.services.chat.parameters.draft.files` as
  `parameter/dspark-Inkling-2-Mini-Q8_0.gguf`.
- `prepare.loom` accepts `draft_depth` 0..7 (code 3 above 7); both decks
  (d0 = production `inkling-apu-pool64.json`, d3 =
  `inkling-apu-pool64-d3.json` created by `mkdecks.py`, byte-identical except
  name + `draft_depth 3`) run the **same program** `4632583b…` and the
  **same package**. The reference package's drafter
  (`dspark-…Swift-q8.gguf`, 390,348,672 B, matched to its own NVFP4 base) was
  **not** borrowed.

## 2. Method (pre-registered in NOTES.md before any request went out)

- **Arms:** A = production deck (d0, model id `inkling-apu-pool64`);
  B = d3 deck (model id `inkling-apu-pool64-d3`). Every switch deployed via
  `~/pool64-20261203/serve_deck.sh` (unit backup → restart →
  `registration: ready` → compile-error check → 391 probe → auto-revert on
  failure); 13 deploys, all OK, program sha read back per deploy.
- **Sampling:** project block `{T 1.0, top_p 1.0, top_k 20, min_p 0.0,
  seed 1234}`; prompts `/tokenize`-measured, identical across arms/pairs
  (short 2,911 tokens seed 31; long 191,971–191,996 tokens seeds 11–14).
- **Short:** 4 pairs, strict arm alternation (p1 A,B · p2 B,A · p3 A,B ·
  p4 B,A), one scored run per deploy.
- **Long:** the prefix cache is per-process, so each deploy re-warms it:
  deploys A1,B1,A2,B2, each one **uncounted** warm round (max_tokens 8) then
  **two** scored rounds (256 tokens, 4 rows concurrent, byte-identical
  prompts); pairs across deploys p1=(A1r1,B1r1) p2=(A1r2,B1r2)
  p3=(A2r1,B2r1) p4=(A2r2,B2r2). All 8 scored rounds passed the validity
  bound (every row: ok, finish `length`, cached 188,413–188,416 ≥ 180,000,
  ttft 33–37 s ≤ 120 s).
- **Pool:** committed/cached/peak/reserved at start and end of every round,
  plus the four component classes; **no code 3 prepare refusal and no code 8
  pool refusal occurred in any deploy or request** (13/13 deploys OK,
  0 failed requests, no refusal text in any `serve-*.log`).
- **Verdict bar (pre-registered):** GAIN if median Δms/token ≤ −5 % with ≥3/4
  pairs negative; LOSS if ≥ +5 % with ≥3/4 positive; NEUTRAL otherwise;
  refusal / wrong output = LOSS.

## 3. Results

### Short — 2,911 prompt tokens, 192 completion (fresh process, no cache)

| pair | A tok/s | A ms/tok | A TTFT | B tok/s | B ms/tok | B TTFT | Δ (B−A) |
|---|---|---|---|---|---|---|---|
| p1 | 39.746 | 25.160 | 1.919 s | 45.368 | 22.042 | 1.924 s | **−12.39 %** |
| p2 | 39.754 | 25.155 | 1.918 s | 45.235 | 22.107 | 1.930 s | **−12.12 %** |
| p3 | 39.818 | 25.114 | 1.923 s | 45.247 | 22.101 | 1.932 s | **−12.00 %** |
| p4 | 39.702 | 25.188 | 1.930 s | 45.404 | 22.025 | 1.931 s | **−12.56 %** |
| mean | 39.755 | 25.154 | 1.923 s | 45.314 | 22.069 | 1.929 s | **−12.26 % median** |

`usage` identical both arms: prompt 2,911 / completion 192 / cached 0,
finish `length` (capped at 192). TTFT unchanged by drafting (prefill path
untouched, as expected). Pool: A 18.441 → 21.316 GiB committed per run;
B 19.18 → 22.18 GiB (idle base +0.739 GiB = resident drafter).

### Long — 4 rows × ~192K, cached decode, 256 tokens/row

| pair | A tok/s (agg) | A ms/tok | A TTFT p50 | B tok/s (agg) | B ms/tok | B TTFT p50 | Δ (B−A) |
|---|---|---|---|---|---|---|---|
| p1 | 21.191 | 182.927 | 35.6 s | 20.418 | 190.516 | 33.3 s | **+4.15 %** |
| p2 | 21.201 | 182.788 | 35.6 s | 20.421 | 190.457 | 33.4 s | **+4.20 %** |
| p3 | 21.287 | 182.073 | 35.6 s | 20.589 | 189.266 | 35.7 s | **+3.95 %** |
| p4 | 21.291 | 182.000 | 35.7 s | 20.585 | 189.274 | 36.0 s | **+4.00 %** |
| mean | 21.242 (5.31/row) | 182.45 | 35.6 s | 20.503 (5.12/row) | 189.38 | 35.1 s | **+4.07 % median** |

Per-round `usage`: prompt 191,971–192,011 / completion 256 /
**cached 188,413–188,416** on every row of every scored round, both arms —
the cache state was identical at the start of each scored round. Intra-arm
spread < 0.9 ms/tok; the inter-arm gap is ~7.3 ms/tok — a real, reproducible
4 % slowdown, not noise. Pool steady state: A committed 34.691 GiB (peak
34.691, reserved 89.509 GiB); B committed **41.805 GiB** (peak 41.805,
reserved 93.54 GiB) — the drafter holds **+7.1 GiB** at 4×192K and still
fits with 22 GiB of headroom in the 64 GiB pool. Cold (warm-round) 4×192K
prefill walls: A 1,242.8 / 1,247.6 s, B 1,244.2 / 1,241.4 s — drafting does
not change prefill (TTFT p50 1,204–1,214 s both arms).

## 4. The acceptance counter — found, and it tells the story

**Location:** `GET /metrics`, family `loom_serve_model_observation_total`,
label `field="draft_proposed_tokens"` / `"draft_accepted_inputs"` (unit
`tokens`, per-incarnation counters, sibling fields `completed_epochs,
decode_tokens, model_duration, prefill_tokens, traversals`). The prior
windows ("no draft-acceptance counter exposed by the 0.3.0 API") missed it
because the fields are **label values**, not family names — a
`grep -i draft` on HELP/TYPE lines finds nothing. The WebSocket
`/v1/observe` stream (working, verified: HTTP 101 + `page.type=server` with
server-level counters) does not carry draft fields;
`POST /v1/models/variants` answers `400 "empty number"`; no
draft/accept/reject lines in the systemd journal or `/logz/stream` of any
round (the journal/logz draft greps are empty files — recorded as-is).

**Per-round deltas** (Δaccepted / Δproposed within each round; the subrun
develops arm B once and runs one round per shape so the per-incarnation
counters are diffed inside each round):

| round | shape | Δproposed | Δaccepted | acceptance | Δdecode tokens | speed |
|---|---|---|---|---|---|---|
| (post-deploy 391 probe, T=0) | — | 45 | 34 | 75.6 % | 49 | — |
| c1-short | short 2,911/192 | 261 | 104 | **39.8 %** | 191 (88 target steps → 2.17 tok/step) | 45.234 tok/s |
| c1-warm | long 4×192K, 8 tok/row | 33 | 16 | 48.5 % (n≈32 tok, uncounted) | 28 | — |
| c1-scored | long 4×192K, 256 tok/row | **2,985** | **22** | **0.74 %** | 1,020 | 20.416 tok/s |

The subrun reproduces the main-run rates exactly (short 45.234 vs 45.2–45.4
tok/s; long 189.863 vs 189.3–190.5 ms/tok), so the acceptance numbers are
representative of the main-run arms.

**Arm A baseline:** the live production (d0) incarnation, read after the
final restore (50 epochs / 49 decode tokens from the 391 probe + guard
polling), shows `draft_proposed_tokens = 0` — at depth 0 nothing is ever
proposed, so A's "acceptance" is 0 by construction.

## 5. Interpretation

- **Short context: real, reproducible gain.** 4/4 pairs, −12.0 to −12.6 %
  per-token ms (39.76 → 45.31 tok/s, +14.0 %). This is the regime where the
  reference package's 37.6–51.8 % acceptance makes sense.
- **Long context: acceptance collapses to 0.74 %.** The drafter proposed
  2,985 draft tokens across the 1,020-token 4×192K round and the target
  model confirmed only 22 of them. At ~1/46th of the base model's
  parameters the Q8_0 drafter costs ~4–5 % of a target step per 3-draft
  chain; with acceptance ≈ 0 the net is exactly the predicted ~−4.5 %
  tok/s — measured +4.07 % ms/token (−3.9 % tok/s). The drafter simply
  does not know what the base model will say at 192K context: its draft
  distribution diverges from the target's there, while at ~3K context it
  tracks the target well (39.8 % acceptance — inside the reference
  package's published 37.6–51.8 % band). The 391 probe (deterministic,
  short) accepts 75.6 %, and even the 8-token warm tail at 192K accepted
  48.5 % — the collapse is specific to sustained deep-context decoding.
- **November's −42 % is not reproduced.** On the old 189.3 ms/token step
  the same near-zero-acceptance draft overhead sat on a pathological step
  and dominated it; on the current 182 ms/token (4×192K cached) step it
  costs 4 %, and at short context the same drafter *gains* 12 %. The
  "drafting is −42 %" result was, as suspected, a property of the
  pathological step plus zero acceptance — the step is fixed, the
  acceptance problem at 192K is real and remains.
- **Reference context:** the reference package's 89.9 tok/s warm decode is
  not reproducible on this box even for the reference package itself
  (measured 60.4 in the apu-reference-diff window, same prompts) — it is a
  different base model and quantization; used here only as directional
  evidence that drafting *can* win on this silicon when acceptance is high.

## 6. Production restore — verified

Main run: 02:54:14Z. Counter subrun: 03:24Z. Both via `serve_deck.sh` for
the production deck, then checked: `registration: ready`; model
`inkling-apu-pool64` listed (context 196,608); 17×23 → `391` completion
probe passed; `sudo fuser -v /dev/kfd` → held only by the unit's
`loom-serve` process. `draft_depth 0` in the active deck
`$HOME/loom-decks/inkling-apu-pool64.json`.

## 7. Known issues (driver bugs, both found post-run, both fixed)

1. **`metrics_observations` model filter** compared the `re.Match` object to
   the model string instead of the captured group, so every observation
   line was silently skipped and all `counters_before/after/delta` in the
   main run are empty. The d3 incarnations that produced the main-run data
   are gone (each deploy restarts the process), so the per-round
   acceptance deltas are **unrecoverable from the main run**; the
   counter subrun (one B deploy: 1 short + 1 long warm + 1 long scored
   round) re-measured them with the fixed parser. Fix: commit 4a5f07e.
   Performance numbers of the main run are unaffected by this bug.
2. **Long scored-round session ids:** the `long_prompts` list comprehension
   in `main()` captured the short phase's last loop values
   (`arm="A", label="p4"`), so all 8 scored rounds shared session ids
   `drc-A-p4-s11..14` instead of per-round ids (warm rounds had correct
   ids). **Data validity is not affected:** the server's prefix cache is
   content-keyed, not session-keyed — every scored round on both arms
   started from the same cache state (identical cached-token counts
   188,413–188,416 per row, identical TTFT bands) and the session header is
   an observability tag only. Noted here for anyone reading the jsonl.

## 8. Recommendation

- **Keep production at `draft_depth 0`** for the 4×192K shape (d3: −3.9 %
  tok/s, +7.1 GiB resident, no acceptance benefit at this shape).
- **Depth 3 is a +12 % win for short-context serving** — if the service ever
  gets a short-context role, this is the lever.
- **Follow-up (not this task):** adaptive depth (d1↔d3, as the reference
  package does) — it would capture the short-context gain while bounding
  the 192K cost, provided the runtime can switch depth per request/window.
  Also worth one probe: does the drafter's 4 % step overhead at 192K scale
  with `draft_depth` 1 vs 3?

## Artifacts

- `results/requests.jsonl` — main run, all 191 records (56 requests, 20
  rounds, 13 deploys, pool snapshots, journal/logz probes, restore).
- `results/analysis.json` — paired deltas + verdicts (this report's numbers).
- `results/d0-live-observations.json` — live d0 incarnation observation
  counters (draft = 0).
- `countsub/requests.jsonl` — counter subrun (acceptance deltas:
  short 39.8 %, long 4×192K 0.74 %).
- `countsub-run.log`, `run.log` — driver logs; `serve-*.log` — per-deploy
  serve_deck logs (391 probe lines); `status-*-before/after.json` — raw
  `/v1/status` snapshots.
- Box: `~/apu-draft-recheck-20261203/` (same files), deck
  `~/loom-decks/inkling-apu-pool64-d3.json` (kept; harmless).
