# NOTES — apu-draft-recheck-20261203: does DSpark drafting help NOW?

**Host:** `strix-play` (192.168.6.143, AMD gfx1151 Strix Halo APU), units
`loom-serve-apu.service` + `loom-pool-guard-apu.service`, port 8402,
package `$HOME/models/Inkling-attnv2-pool64`, program `llm.loom`
sha256 `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`,
`--memory_bytes=64gib`, deck `$HOME/loom-decks/inkling-apu-pool64.json`
(rows 4, context 196,608, prefill 4096, max_tokens 16384, prefix_cache 8).

**Question.** In November (window `$HOME/dspark20261202`) drafting measured
**-42 %** and was turned off. That run predates today's attention work (the
LDS-staged-KV patch cut the 4-row 192K decode step from 189.3 to 143.4
ms/token — `tools/c2/apu-spanl1-lds-20261203/REPORT.md`; the 64gib pool
arrived with `apu-pool64-20261203`). The published reference package on the
same silicon runs adaptive DSpark d1<->d3 and reports **89.9 tok/s warm
decode** with **37.6–51.8 % draft acceptance**. Does drafting help on OUR
package (attnv2 program, Q4_K_XL base + Q8_0 dspark drafter), at two shapes?

## 1. Preflight (drafter presence) — CAN ARM A DRAFT?

Our package carries the drafter. Files (sizes from `ls -la` on the box,
2026-12-03):

| path | size |
|---|---|
| `$HOME/models/Inkling-2-Mini-fp8kv/parameter/Inkling-2-Mini-UD-Q4_K_XL.gguf` | 17,629,759,456 B |
| `$HOME/models/Inkling-2-Mini-fp8kv/parameter/dspark-Inkling-2-Mini-Q8_0.gguf` | **402,278,560 B** |
| `$HOME/models/Inkling-attnv2-pool64/parameter` | symlink → `$HOME/models/Inkling-2-Mini-fp8kv/parameter` |
| `$HOME/models/Inkling-attnv2-pool64/model.json` | 2,950 B |

`model.json` declares the drafter under `variants.gguf.services.chat.parameters.draft.files`
as `parameter/dspark-Inkling-2-Mini-Q8_0.gguf` (format gguf) — the same shape the
reference package uses for its `weights/dspark-Inkling-2-Mini-Swift-q8.gguf`
(390,348,672 B, a different drafter matched to its own NVFP4 base; **not borrowed**).
`prepare.loom` accepts `draft_depth` 0..7 (`@require draft_depth <= 7`, code 3 above that).

**Statement: arm A (our package) CAN draft.** Both decks run the same program
(4632583b…) and the same package; only the deck-level `draft_depth` differs
(0 vs 3), so the drafter is always our own Q8_0 file.

## 2. Arms and decks

| | arm A (control) | arm B (treatment) |
|---|---|---|
| deck | `$HOME/loom-decks/inkling-apu-pool64.json` | `$HOME/loom-decks/inkling-apu-pool64-d3.json` (created by `mkdecks.py`, byte-identical except name + `draft_depth` 3) |
| model id | `inkling-apu-pool64` | `inkling-apu-pool64-d3` |
| draft_depth | 0 | 3 |
| program | `4632583b…` (read back per deploy via model id + `/v1/status`) | same |

Every deploy goes through `~/pool64-20261203/serve_deck.sh <deck> <model> 64gib <label>`
(unit backup → restart → registration=ready → compile-error check → 17x23→391 completion
probe → auto-revert on failure). `PROBE_TIMEOUT=2400` (the first d3 registration compiles
draft kernels).

## 3. Shapes and pairing (pre-registered)

Sampling: the project block `{temperature 1.0, top_p 1.0, top_k 20, min_p 0.0, seed 1234}`
(BENCHMARK-METHOD.md; never temperature 0). Prompts from
`$HOME/apuprof/driver.py::prompt_for`, sized by the server's own `POST /tokenize`
(exact measured string, sha256 recorded), identical across arms and pairs.

- **short**: 1 request, ~2,900-token prompt (seed 31), `max_tokens 192`.
  4 pairs, strictly alternating arm order:
  p1=(A,B) p2=(B,A) p3=(A,B) p4=(B,A) → 8 deploys, one scored run each.
- **long**: 4 concurrent rows × ~191,996-token prompts (seeds 11..14, the pool64 prompt
  set), `max_tokens 256` per row, one round each. The prefix cache is per-process, so every
  deck switch kills it and a fresh 4-row cold round (~20 min prefill) re-warms it. Each
  deploy therefore runs ONE uncounted warm round (max_tokens 8) then TWO counted rounds on
  the same four byte-identical prompts (new session ids); deploys A1,B1,A2,B2 give pairs
  p1=(A1r1,B1r1) p2=(A1r2,B1r2) p3=(A2r1,B2r1) p4=(A2r2,B2r2). Pair-level alternation is
  what the per-deploy warm cost affords (8 deploys × ~22 min warmups per shape would cost
  ~7.5 h); pairs 1,3 are A-first, pairs 2,4 B-first.
  A counted long round is **valid** iff every row: ok, finish in {stop,length},
  `cached_tokens ≥ 180,000`, `ttft ≤ 120 s` (the spanl1-lds decode-only bounds).

Per scored run, recorded: pool `retained` committed/cached/reserved/peak before & after
(+ params/storage/workspace component classes), all seven
`loom_serve_model_observation_total` fields before & after (deltas), per-request
ttft / gen_s / chunks / usage / finish_reason / decode tok/s (= completion/gen_s) /
ms-per-token (= 1000·gen_s/completion), and any non-200 error body verbatim
(code 3 prepare refusals surface at registration, in `serve-*.log`; code 8 pool refusals
surface as HTTP error bodies on the requests).

## 4. The acceptance counter (task step 3)

Found on the production (d0) service BEFORE any d3 data, in `GET /metrics`:

    # HELP loom_serve_model_observation_total Source-defined cumulative work within this incarnation; unit identifies the value scale.
    loom_serve_model_observation_total{model="inkling-apu-pool64",kind="text",incarnation="1",topic="text",schema="1",field="draft_proposed_tokens",unit="tokens"} 0
    loom_serve_model_observation_total{model="inkling-apu-pool64",kind="text",incarnation="1",topic="text",schema="1",field="draft_accepted_inputs",unit="tokens"} 0

Fields present: `completed_epochs, decode_tokens, draft_accepted_inputs,
draft_proposed_tokens, model_duration, prefill_tokens, traversals`. The reference agent's
"/v1/status and 72 /metrics families" hunt missed these because the pair lives in ONE
family (`loom_serve_model_observation_total`) whose HELP line contains no word "draft" —
the fields are label values, not family names. **Acceptance per run =
Δdraft_accepted_inputs / Δdraft_proposed_tokens** (counters are per-incarnation, so the
driver deltas within each run; the 391 probe each serve_deck run does sits OUTSIDE the
delta window). Additional probes recorded per d3 round (and once on d0):
`/v1/observe` (WebSocket handshake attempt), `/v1/models/variants` (POST),
`/logz/stream` captured for the life of every round, and
`journalctl -u loom-serve-apu --since <run start>` grepped for draft/accept/reject lines.

## 5. Verdict bar (pre-registered, from the spanl1-lds gate convention)

Per shape, paired deltas over the 4 pairs (long shape: per-deploy median ms/token;
short shape: per-run ms/token):

- **GAIN** if median(d3 ms/tok − d0 ms/tok) is negative with magnitude ≥ 5 % of the d0
  value, and ≥ 3 of 4 pairs negative.
- **LOSS** if ≥ +5 % and ≥ 3 of 4 pairs positive.
- **NEUTRAL** otherwise (or mixed signs).
- If d3 is refused (code 3/8), produces wrong output (391 probe fails → deploy auto-reverts),
  or degenerate text, that shape is **LOSS (infeasible/wrong)** — a fast wrong answer is a
  loss, not a gain (task boundary).

Context bars: November d2 measurement −42 % (task-given; window `$HOME/dspark20261202`);
reference package 89.9 tok/s warm decode with 37.6–51.8 % acceptance (different base model
and quantization — reference only, not a pass bar).

## 6. Safety

Hard timeouts: serve 3600 s (serve_deck registration poll 2400 s), requests 3600 s (short) /
1800 s (long rounds). Restore is a `finally` trap: any exception or signal runs
`serve_deck.sh` for the production deck, verifies registration + model listing + 391, and
records `/dev/kfd` holders (`sudo fuser -v /dev/kfd` — expected: only the unit's
`loom-serve`). A failed restore is printed as the first line and lands in `restore.json`.
No writes outside `$HOME` on the box; no builds; reference package untouched; only the two
loom units restarted.
