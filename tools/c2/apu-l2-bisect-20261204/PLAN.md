# PLAN — L2 2k-arithmetic bisect: budget artefact vs content break (arms A, B, D, BD)

Window: **2026-12-04**, host **strix-play** (`ssh austinsr@192.168.6.143`), service
`loom-serve-apu.service` + `loom-pool-guard-apu.service`, port 8402,
`--memory_bytes=64gib`, rows 4, context 196,608, `--pool_backing=elastic`,
device `amdgpu://id/000000e200000080ae8bb2b429a187f4`. Production deck
`$HOME/loom-decks/inkling-apu-pool64.json` (model id `inkling-apu-pool64`),
production program `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`.

**Everything below is pre-registered.** This file, `plan.json`, `driver.py`,
`gate.py` and `probe/arith2k.txt` are committed **before the first graded
request is sent**. The driver stamps the pre-registration commit
(`PRECOMMIT.json`, marker commit) into `data/plan_commit.json` at `init`, and the
gate verifies that every graded record postdates it. No graded data may be
modified afterwards; corrections after this commit are addenda with timestamps
and state exactly what they touch.

## 0. The question

The BD composite window (`tools/c2/apu-bd-deploy-20261204`) stopped at its L2
content gate, window 2: at 2k context, temperature 0.0, **`max_tokens 256`**,
arm A (production) answered the arithmetic probe with content `391` in 3/3 reps
(231 completion tokens, `finish_reason stop`) while arm BD returned **empty
content in 3/3 reps (256 completion tokens, `finish_reason length`)** — records
`l2/data/l2-{A,B}.jsonl`, key `a`. That STOP blocks every deploy, including
arm B's standalone −24.26 % decode win.

**Benign hypothesis to exclude first:** at temperature 0 the model emits a
reasoning channel before `content`. If BD's reasoning trajectory is longer, it
can exhaust `max_tokens 256` and return empty `content` with
`finish_reason: "length"` — indistinguishable from a content divergence in a
content-only diff, but a budget interaction, not a numerical break.

**This window measures what the four artifacts do** at the failed probe with
two larger budgets. It does not fix, tune or select anything.

**The failing probe's parameters, from the BD window's own records
(`l2/plan.json`, `l2/data/records.jsonl`, `attr-2k-attribution.json`):**
`max_tokens = 256`, `temperature 0.0`, `top_p 1.0`, `top_k 20`, `min_p 0.0`,
streaming, 3 interleaved reps; prompt = `probe/arith2k.txt` (sha256
`2b913043304eb4539e9e9d61c010c567f54d371918a660476f17f740a6407a6e`, 5,402
chars, 1,990 tokens per `POST /tokenize`, 2,005 prompt tokens server-side
including the 15 chat-template tokens).

## 1. The arm set (four arms, one kernel difference each)

| arm | program (sha256 of `program/llm.loom`) | how it is built | box package / deck / model id |
|---|---|---|---|
| A | `4632583b…fb315ef` (production) | deployed program | `~/models/Inkling-attnv2-pool64` / `~/loom-decks/inkling-apu-pool64.json` / `inkling-apu-pool64` |
| B | `bbd1589a…e59d426` | A + `g_ink_attn_split_span_l1` (span-L1 LDS decode staging), `patch_spanl1_lds.py` | `~/models/Inkling-attnv2-pool64-spanl1lds` / `~/loom-decks/inkling-apu-pool64-spanl1lds.json` / `inkling-apu-pool64-spanl1lds` |
| D | **`36d1798c…b897480`** | A + `g_ink_attention_flash2_ts2` (ts2 prefill port) only, `patch_arm_d.py --target rdna3 --adapt all`; re-derived this window from the repo's `A.llm` (`4632583b…`) with the fail-closed patcher (source sha, ref sha `a0c2d09a…`, ts2-region sha `76d8e009…` all verified), byte-identical to `apu-prefill-port-20261203/work/d_rdna3.llm`; its ts2 hsaco `5b9df44f…` is byte-identical to the ts2 ELF inside BD (BD window `work-shas.txt`) | **new** `~/models/Inkling-attnv2-pool64-dts2` (byte-copy of the production package with only `program/llm.loom` replaced — the BD window's assembly method) / **new** `~/loom-decks/inkling-apu-pool64-dts2.json` (production deck, only `name` + `model.path` changed, absolute path) / `inkling-apu-pool64-dts2` |
| BD | `13b916c9…f0f1cd5` | B + ts2 (disjoint kernel regions) | `~/models/Inkling-attnv2-pool64-bd` / `~/loom-decks/inkling-apu-pool64-bd.json` / `inkling-apu-pool64-bd` |

Package identity is verified in preflight: program sha per the table, and
`tokenizer.json` / `model.json` / `llm_config.json` byte-identical to the
production package's on all four (shas recorded). No arm is modified by this
window.

## 2. The probe set (step 2 — the bisect)

One prompt: `probe/arith2k.txt`, the exact 2k arithmetic probe of the L2
window (sha pinned above; the driver re-verifies it against the file on every
send). Same text, same tokenizer for all four arms. No refit — the text is
byte-identical to what was graded in the L2 window, so the fitted token count
(1,990) and the server prompt count (2,005) carry over; the driver records
`usage.prompt_tokens` per request and preflight/records flag any drift from
2,005 (the L2 window's measured overhead was a constant +15 template tokens at
2k).

**Budgets: `max_tokens` 1024 and 4096** — the second run is what separates
"truncated" from "wrong". Parameters otherwise identical to the L2 window's
greedy recipe: `temperature 0.0`, `top_p 1.0`, `top_k 20`, `min_p 0.0`,
`stream true` with `stream_options.include_usage`, 10 s gap between requests,
hard per-request timeout 1800 s, distinct `X-Loom-Session` per request.

**Reps: 3 per (arm, budget)**, sent in order, per arm:
`1024 r1, 1024 r2, 1024 r3, 4096 r1, 4096 r2, 4096 r3` — 6 graded requests per
arm, 24 total. The L2 window's within-arm rep stability (G-L2) makes 3 reps the
established instrument; determinism at temperature 0 is checked, not assumed.

**Serving order (one server per device; the unit is swapped, never a second
process):** preflight on production → serve A → run A → serve B → run B →
serve D → run D → serve BD → run BD → (step 5, if triggered) → restore A.
Each serve is `serve_deck.sh <deck> <model> 64gib <label>` (the BD window's
script, unchanged): backs up both units (never overwriting a backup),
daemon-reload, restart, polls `/v1/status` until `registration: ready`
(refusing any non-zero compile-error count in the compile block), runs one
non-graded `17 x 23 → 391` completion probe (the established warm), and
**restores the backed-up units on any failure**. The 391 probe is non-graded;
it is part of the serve, not a measurement.

**Per-request identity check (fail-closed):** before every graded request the
driver re-reads the live serve unit (`commonbd.readback()`) and refuses to
send if the live `program/llm.loom` sha256 is not the arm's expected sha (the
refusal is recorded). Prompt sha is re-verified against the pinned text.

## 3. Per-response records

For every graded request (JSON line in `data/records.jsonl`):

- `ok`, `session`, `utc`, `ttft_ms`, `wall_ms`
- `finish_reason` (from the stream; the server's final `choices[0].finish_reason`)
- `usage_raw` — the final usage object verbatim (prompt/completion/cached and
  **any `reasoning_tokens`-style detail the API exposes**, so "reasoning
  tokens if exposed" is recorded as exposed, or null)
- `prompt_tokens`, `cached_tokens`, `completion_tokens`
- `reasoning_chars` = `len(reasoning_content)` (verbatim channel capture)
- `reasoning_tokens` = `POST /tokenize` count of the reasoning text (secondary
  token-count channel; labelled as tokenize-based)
- `content` verbatim, `content_sha256` (sha256 of the verbatim content string)
- `has_391_content` = "391" in content; `has_391_reasoning` = "391" in
  reasoning_content (the G-L4 content-or-reasoning channel, recorded for the
  report — not a discriminator here)
- `reasoning` verbatim, `full_sha256` (content+reasoning, the L2 window's
  full-channel hash)
- `live_sha256` — the program sha read back from the live unit before the send

## 4. Metric and decision rule

**Primary discriminator, in this order: `finish_reason` + reasoning length +
content.** `finish_reason` says *why* the channel is empty (budget vs natural
end); reasoning length says *how far* the trajectory got; content says *what
was emitted*.

**Cell classes** (one class per (arm, budget) cell, from the 3 reps):

- **ANSWERED** — all 3 reps: `finish_reason = stop` and content contains `391`.
- **TRUNCATED** — all 3 reps: `finish_reason = length` and content is empty
  (reasoning-only, the cap hit before content started). `has_391_reasoning`
  is recorded but does not change the class.
- **EMPTY** — all 3 reps: content empty and `finish_reason = stop`.
- **WRONG** — all 3 reps: `finish_reason = stop`, content non-empty, no `391`.
- **MIXED / NOT RUN** — reps disagree, or a rep is `ok=false` after one retry
  (transport errors only; the retry is recorded too). A MIXED cell is
  reported as such and the verdict must name it; it is never silently
  classified.

**Decision rules (pre-registered):**

- **R1 — pure budget artefact:** all 12 cells ANSWERED → the L2 G-L3 2k
  divergence was a budget artefact of the 256 cap: every arm emits `391` when
  given 1024/4096; the composite's longer reasoning path simply overran 256.
- **R2 — budget artefact with a longer path:** an arm is TRUNCATED at 1024
  but ANSWERED at 4096 → **the gate was a budget artefact** (plainly stated,
  with the measured path-length interval (1024, 4096] tokens for that arm);
  no content break is shown at 4096.
- **R3 — genuine break:** any arm TRUNCATED or EMPTY at 4096, or WRONG
  (stop, non-`391` content) at 4096 → a genuine content/behavior break,
  attributed by the four-arm comparison:
  - only B affected → the break is introduced by arm B (span-L1);
  - only D affected → by arm D (flash2-ts2);
  - B and D clean, only BD affected → **composition-specific**;
  - multiple/single other patterns → reported as measured.
- **R4 — step 5 trigger:** all four arms ANSWERED at 4096 (3/3 each) → re-run
  the L2 content comparison, BD vs A, per §5. (R1 and R2 both satisfy R4;
  the trigger is the 4096 column, as specified.)

The verdict is computed by `gate.py` from the records; it is deterministic and
this is the only interpretation the window produces.

## 5. Step 5 (conditional on R4) — L2 content comparison at the larger budget

If R4 triggers: re-run the L2 content comparison of **BD vs A** at 2k / 32k /
180k with **`max_tokens 4096`** (all other parameters identical to the L2
window: same 15 keys per depth — 12 main (seeds 211–222 / 231–242 / 251–262),
control, needle, arithmetic — same fitted texts, shas carried in
`l2prompts.json` from the L2 window's `prompts-A.json`, 3 interleaved reps per
depth per arm, cap8 decks, 64gib, 10 s gaps, 1800 s timeout, distinct
sessions). Order: depth 2k → 32k → 180k (the in-regime depth first, so a
deadline cannot leave the interpretable depth missing); within the step,
all of arm A (135 requests) then all of arm BD (135) — the L2 window's
order — with the A serve first. 270 graded requests.

Per request the §3 record plus `depth`, `key`, `fitted_tokens`,
`band_ok` (the L2 window's band per depth: 2k [1900,2100], 32k
[32668,32900], 180k [179900,181000]).

**Record (not a re-gate):** at each depth, cross-arm content equality
(G-L3-style: all 3 A reps' `content_sha` == all 3 BD reps' `content_sha` per
key, with `content_sha` the content-only hash of §records) and the
391/needle presence checks (G-L4-style) — and state, per depth and overall,
**whether BD now passes content equality at 4096 where the 256-cap run
failed**. The 32k and 180k depths were already at the cap-overflow regime for
both arms at 256 (and 180k is inside the known above-boundary noise floor,
where the L2 window's own A-vs-A controls mismatched) — the report must say
so, not dress the depths up as equally interpretable.

## 6. Restore

After the last graded request (whatever step was reached), production is
restored: `serve_deck.sh` on the production deck (label `l2bisect-restore`)
and a restore-check record: live program sha256 `4632583b80b36cfe…`,
`registration: ready`, `readyz` 200, 0 compile errors, both units active,
device `/dev/kfd` held only by the serve unit's MainPID, and the 391
completion (the script's probe). A failed restore is the first line of the
report.

## 7. Budgets, deadlines, failure paths

- Per-request hard timeout 1800 s (transport); per-serve 900 s (script).
- **Bisect deadline: 2026-12-05T02:00:00Z.** The driver checks the clock
  before every graded request; past the deadline it stops, records
  `not-run: deadline` for the remainder and proceeds straight to restore.
- **Step-5 deadline: 2026-12-05T16:00:00Z**, same mechanism.

  **Deadline correction (2026-12-04, pre-first-graded-request, commit after the
  protocol commit `e2a4502…`):** the protocol commit's bisect deadline
  (`2026-12-04T16:00:00Z`) was computed against the wrong local clock; both hosts
  are NTP-synchronized on UTC and the correction was made at 15:59Z, before any
  graded request existed. Only the two deadline constants in PLAN.md §7 and
  `plan.json.deadlines_utc` change; the ordering anchor (`e2a4502…`) predates all
  graded records as required by G-B0.
- A driver crash or an SSH drop leaves the box on the last-served arm; the
  orchestration script runs the final restore in a `trap`, and any resume
  starts with a preflight that states what is live. A restore failure is the
  first line of the report.
- Cost estimate: bisect ≤ ~3 h worst case (24 requests, 4 serves; the long
  tail is BD/D decodes up to 4096 tokens at 2k). Step 5 ≈ 9–12 h (270
  requests; dominated by the 180k prefills, same as the original window, plus
  the extra 4096-token overflow decodes).

## 8. Boundaries

- Only the two loom units are touched (serves/restores via `serve_deck.sh`);
  no other service, no second server on the device.
- No builds on the box. The D program is derived on the control machine by the
  fail-closed patcher (sha-pinned in §1) and staged as a file; the D package is
  a byte-copy of the production package with one program file swapped
  (the BD window's assembly method); the only compilation is the server's own
  startup compile, which `serve_deck.sh` gates on 0 errors.
- No writes on the box outside `$HOME`, except the two unit files swapped by
  `serve_deck.sh` (the documented serve/restore procedure; every swap
  backed up and reversible).
- No arm is fixed, retuned or adapted to make it pass. This window measures
  what the artifacts do.
