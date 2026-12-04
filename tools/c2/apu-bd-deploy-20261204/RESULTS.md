# RESULTS — apu-bd-deploy-20261204

**Candidate (arm B):** the composed BD program — the deployed production program
(`4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`) patched with the
span-L1 LDS kernel change (`g_ink_attn_split_span_l1`) and the flash2-ts2 prefill port
(`g_ink_attention_flash2_ts2`). Composite program sha256
`13b916c90e2dd05f299fefa032a02b9b8283dd7853e0747264752ddcdf0f1cd5` (5,839,480 B).
**Arm A:** production (deployed) program `4632583b…`.

Host: strix-play (`192.168.6.143`), `loom-serve-apu.service` on
`amdgpu://id/000000e200000080ae8bb2b429a187f4`, 64gib, pool64 elastic.
Pre-registration: `PRECOMMIT.json` anchor `6b09040` committed `2026-12-04T04:38:10Z`
(pre-first-graded-request for every window). Addenda §8–§11 of `PLAN.md` are the only
corrections; §8, §9 and §11 were made before graded data existed, §10 corrected gate
code only (data untouched, before the gate verdict).

## Verdict

| window | verdict | deploy effect |
|---|---|---|
| 2 — L2 content equivalence (A vs BD, cap8) | **STOP** (G-L3 cross-arm mismatch) | fires first per §5: no deploy |
| 3 — prefill A/B (cap0, 4k pairs + 126k confirmation) | **FAIL** (no 5% TTFT win) | no deploy |
| 4 — decode confirmation (cap8, 16 × 4-row 192K) | **PASS** (−24.3% ms/tok, p = 1.5e-05) | (would have confirmed) |
| 5 — deploy | **not run** | production stayed at A |

**Production was never left on BD.** After every window's last measurement serve,
production was restored and `restore-check` passed (last: `2026-12-04T14:50:12Z`,
sha `4632583b…`, 391 ok, readyz 200, device held only by the unit's process).

## Window 2 — L2 content equivalence: STOP

Protocol (plan `l2/plan.json`, committed pre-first-graded-request): 3 depths
(2k/32k/180k) × 15 keys (12 main + control + needle + arithmetic probe) × 3 reps ×
2 arms = 270 graded requests; `max_tokens 256`, **temperature 0.0**, cap8 decks;
bands per PLAN.md §8 addendum (corrected pre-first-graded-request to the feasible
ranges for the fixed-overhead probe prompts).

Data: `l2/data/l2-A.jsonl` (135 records, `04:42:45Z` → `08:41:20Z`),
`l2/data/l2-B.jsonl` (135 records, `08:43:18Z` → `12:32:17Z`), gate output
`l2/data/GATE.txt` (verdict line: `"verdict": "STOP"`).

Gates:
- **G-L0 PASS** — pre-registration ordering clean (commit `04:38:10Z` < first graded
  `04:42:45Z`).
- **G-L1 PASS** — 270/270 records ok; prompt tokens in band; live program sha matched
  the arm's expected sha on every request; text shas matched the fitted sets.
- **G-L2 PASS** — within-arm stability: at every depth, each arm's 3 reps of all 13
  main+control prompts are content-identical.
- **G-L3 FAIL** — cross-arm content mismatch on key `a` (the arithmetic probe,
  "Ignore the log. What is 17 x 23? Reply with only the number.", expected `391`) at
  2k and 180k. All other keys at all depths match across arms.
- **G-L4 FAIL** — arithmetic-probe correctness: 2k fails = arm B reps 1,2,3; 180k
  fails = arm A rep 3.

The mismatch, verbatim from the records (`l2/data/l2-{A,B}.jsonl`, key `a`):

| depth | arm A (3 reps) | arm B (3 reps) |
|---|---|---|
| 2k | `391`, `391`, `391` | `""`, `""`, `""` |
| 32k | `""`, `""`, `""` | `""`, `""`, `""` |
| 180k | `""`, `""`, `""` | `391`, `""`, `""` |

(`""` = empty completion content; its content sha is `e3b0c44298fc…`, the SHA-256 of
the empty string. At 32k both arms fail the probe identically, so 32k is equivalent.)

Because `temperature 0.0`, the 2k divergence (A always answers, B always empty) is a
**deterministic program-behavior difference**, not sampling noise. Per the
pre-registered fail-closed rule, G-L3 mismatch → **STOP**; the window does not
interpret the cause. It is flagged as the substantive negative finding of this window
and filed as an investigation (see Notes).

## Window 3 — prefill A/B: FAIL

Protocol (plan `prefill/plan.json`): 16 alternating pairs (odd A-first, even B-first),
one fixed 4k prompt per pair (seed 311, fitted to **4,096** tokens, band [4,048, 4,096],
sha `7bf7222f…`), cap0 decks, `max_tokens 4` (PLAN.md §9 correction — the
pre-registered `max_tokens 1` is never emitted as a delta chunk by the server's
streaming path; discovered on the first non-graded warm, retained in
`prefill/data/records.jsonl` as the discovery record), TTFT = request issued → first
non-empty content-or-reasoning chunk, two non-graded warms per serve, 10 s gaps.

Data: `prefill/data/records.jsonl` (32 graded `12:37:34Z` → `12:48:02Z`, 35 warm,
18 serves), `prefill/data/prompts.json`, gate output `prefill/data/GATE-prefill.json`.

- All 32 graded requests ok, `cached = 0` on every one, live shas matched per arm.
  Reported `usage.prompt = 4,111` = 4,096 fitted + **15** chat-template tokens —
  constant across all 32 graded + 35 warm records, both arms (the same +15 appears in
  the L2 window, 2,011 reported vs 1,996 fitted at 2k). The pre-registered
  "usage.prompt != fitted" suspect check was therefore structurally infeasible; it was
  corrected per PLAN.md §10 (gate code only, before the verdict; the band applies to
  the fitted value, identity to fitted + overhead).
- **Result (G-P3):** n = 16 clean pairs. Median TTFT A = **2,516.6 ms**, B =
  **2,492.35 ms**; median d = **24.3 ms** vs bar **124.6 ms** (5% of the B median) →
  size rule fails; sign = 10/16 positive < k(16) = 13 → sign rule fails. **Verdict
  FAIL**: in the composite program the ts2 prefill kernel does **not** buy a 5% TTFT
  win at 4k.

- **Structure artifact (reported for transparency, does not change the verdict):**
  the first graded request on a fresh serve (3rd request after two warms) is ~23–25 ms
  slower than the second (4th) request, symmetrically in both arms (A: 3rd-position
  mean 2,525.4 vs 4th 2,502.7; B: 3rd 2,505.1 vs 4th 2,479.8). The alternating pair
  structure assigns the 3rd/4th positions by pair parity, so d_i alternates
  (+38…+51 ms on even pairs, −2…−7 ms on odd). At matched request positions B is
  ~21 ms (0.8–0.9%) faster — far below the 5% bar; no alignment of the pairs reaches
  the bar, so the FAIL is robust.

- **126k confirmation (recorded, not gated):** one fresh 126k request per arm
  (fit 125,996 tokens, band [125,500, 126,500]; 126,011 reported): A TTFT
  **137,731.1 ms** (914.9 tok/s), B **131,939.8 ms** (955.1 tok/s) — B 4.2% faster
  at 126k. Consistent with the 4k result: the ts2 prefill kernel is marginally faster
  in the composite, but nowhere near the pre-registered 5% bar at the measured sizes.

- Production restored after conf126: `serve --what restore` `12:58:42Z`,
  `restore-check PASS` `12:58:44Z` (sha `4632583b…`, 391 ok). (The `restore` serve
  target was missing from the prefill driver — a clone oversight fixed in the same
  pass as the gate correction; see commit `e17815c`.)

## Window 4 — decode confirmation: PASS

Protocol (plan `decode/plan.json`, the spanl1 plan_version-2 protocol cloned with arm
B replaced by BD): block A of 16 valid adjacent rounds, then one swap, block B of 16;
each round = the arm's 4 byte-identical 192K prompts (seeds 11–14, fitted 191,996
tokens each, band [191,500, 192,000]) fired concurrently, `max_tokens 256`,
temperature 1.0, cap8 (production) decks; validity per round: per-row ok,
`cached ≥ 180,000`, `ttft ≤ 120 s`, `wall ≤ 300 s`; statistic = per-round median
decode ms/token, round value = median of 4 rows; bar 0.05 re-derivable from arm A's
own variance; paired sign test, k(16) = 13.

Data: `decode/data/rounds.jsonl` (A01–A16 `13:28:17Z` → `14:07:49Z`, B01–B16
`14:28:51Z` → `14:49:59Z`; warmups A wall 1,256.1 s / B wall 1,172.2 s; budget epoch
`13:00:21Z`, deadline 17:00:21Z, last round `14:49:59Z`), `decode/data/bar-decision.json`,
`decode/data/prompts-A.json` / `prompts-B.json`, gate output `decode/data/GATE.txt`.

- Prompt identity A vs B: **MATCH** (the 4 fitted sha256s are identical across arms —
  `6e130793…`, `155b1711…`, `87c5f035…`, `9a540a02…`, logged at `14:09:19Z`).
- **16/16 valid rounds per arm, zero suspects.** Per-row cached ≈ 188,414
  (97.1% of the 192,011 reported prompt), per-row TTFT 29–37 s, per-round wall
  82.8–85.5 s — all deep inside the validity bounds.
- Bar decision (on the 16 valid A rounds, before the first B round): A median
  189.049 ms/tok, MAD ratio 0.0021 ≤ 0.025 → **bar stays 0.05**.
- **Result:** median decode A = **189.049 ms/tok** (round range 187.103–189.784),
  B = **142.721 ms/tok**; median d = **45.863 ms**; ratio **0.2426** (B 24.26%
  faster) ≥ bar 0.05 → P1 true; sign **16/16** positive ≥ k = 13 → P2 true
  (exact one-sided p = **1.5e-05**). **Verdict PASS.**
- The span-L1 LDS decode win **survives composition** with the ts2 prefill port:
  standalone spanl1 measured 189.294 → 143.398 ms/tok; the composite measures
  189.049 → 142.721 ms/tok on the same 4 × 192K workload.

**Driver defects and record cleanup (PLAN.md §11, full detail there):** the decode
driver died at `serve` (the window's `serve_deck.sh` had never been staged under
`decode/` — commit `d06eb9e`), then its block loop targeted the pre-rename filename
`spanwin.py`, so two phantom A01 rejections exhausted the reject cap and 16
"not run: rejection cap reached" refusal records were written (`13:21:28Z`). The fit,
the warmup (1,256.1 s) and the budget epoch were valid and untouched; the stale
refusals were removed (backup `decode/data/rounds.jsonl.pre-refusal-cleanup`), the
self-reference fixed (commit `ac50aa8`), and the block re-run. **Every one of the 32
valid rounds was produced by the fixed driver**; no round was lost to the stale
records.

## Window 5 — deploy: not run

Pre-registered deploy gate (PLAN.md §5): window 2 CLEAN **and** window 3 PASS **and**
window 4 confirmed — "the window 2 STOP rule fires first if it applies." Actual:
W2 **STOP**, W3 **FAIL**, W4 PASS → **deploy not permitted**; no backup/install/
restart/soak steps were executed, and no ledger row is added (ledger rows are live
deploys only). The negative result is recorded here and in
`docs/RESULTS.md` §52.

## Provenance index

| artifact | path (on `192.168.6.143`) |
|---|---|
| L2 gate (STOP) | `~/apu-bd-deploy-20261204/l2/data/GATE.txt` |
| L2 records | `~/apu-bd-deploy-20261204/l2/data/l2-{A,B}.jsonl` |
| Prefill gate (FAIL) | `~/apu-bd-deploy-20261204/prefill/data/GATE-prefill.json` |
| Prefill records | `~/apu-bd-deploy-20261204/prefill/data/records.jsonl` |
| Decode gate (PASS) | `~/apu-bd-deploy-20261204/decode/data/GATE.txt` |
| Decode records | `~/apu-bd-deploy-20261204/decode/data/rounds.jsonl`, `bar-decision.json` |
| Restore evidence | `decode/data/rounds.jsonl` (`rec=restore`, `14:50:12Z`); `prefill/data/records.jsonl` (`rec=restore`, `12:58:44Z`) |
| Box assembly record | `~/apu-bd-deploy-20261204/l2/data/records.jsonl` (`rec=assembly`, `04:39:50Z`; decks `c5386bf1…`/`ddfdf898…`) |
| Pre-commit anchor | `PRECOMMIT.json` (`6b09040`, `2026-12-04T04:38:10Z`) |

## Notes for reviewer

1. **The substantive negative finding is the L2 arithmetic-probe divergence** at
   temperature 0.0: at 2k the composite program returns an *empty* completion where
   production answers `391` (3/3 reps each way), and at 180k the arms disagree on
   which reps answer. All 14 non-arithmetic keys (12 main + control + needle) match
   across arms at all three depths, and within-arm rep stability held everywhere —
   so this is a narrow, deterministic behavior change localized to the arithmetic
   probe, not a general corruption. Whether it is attributable to the flash2-ts2
   port, the span-L1 change, or their composition (and whether it appears at other
   short-context instruction-following prompts) is the obvious follow-up; an
   investigation has been filed so it survives session resets.
2. The prefill FAIL is a *performance* negative (0.8–4.2% faster, bar 5%), not a
   correctness one; the decode PASS shows the composite keeps its headline decode
   win (−24.3%). A future deployment of a *decode-only* composite (span-L1 without
   the ts2 port) would still be blocked by the same L2 gate until the arithmetic
   divergence is understood.
3. The prefill `d_i` parity artifact (3rd-vs-4th request position on a fresh serve,
   ~23–25 ms, arm-symmetric) is a measurement-structure note for anyone re-running
   this design: either add a third warm or align positions across the two arms.
4. Every correction made during the window is documented in PLAN.md §8–§11 with its
   timestamp and the exact scope (protocol files, gate code, or records). No graded
   data was modified; the only record deletion is the 16 stale refusal artifacts
   (backup kept, exact match documented in §11).

## Root-cause addendum: 2k arithmetic-probe divergence (2026-12-04, post-window)

The window's L2 STOP turned on one key: at 2k, arm A answered the arithmetic probe
(`17 x 23` after ~14k chars of filler, max_tokens 256, temp 0.0) with content
`"391"` in all 3 reps (231 completion tokens, natural stop) while arm B returned
empty content in all 3 reps (256 completion tokens, cap). This addendum attributes
the divergence. It answers the diagnostic question filed as pi-dispatch
investigation 6e745c53-5688-4f33-82cd-ea6397e298d0.

### What the empty completion is (mechanism, from the L2 records)

Not an early stop and not an empty first token. Both arms stream a long
reasoning-channel prefix (the probe's contradictory "count from 1 to 400"
instruction forces extended reasoning). The reasoning channels are byte-identical
for the first 305 characters and then diverge:

- arm A: 768 reasoning chars, then content `391`; 231 completion tokens;
  finish `stop` (25 tokens of budget to spare).
- arm B: 934 reasoning chars; content never starts; 256 completion tokens;
  finish `length`. `391` appears nowhere in arm B's 2k output (content or
  reasoning) — the path had not reached the answer when the cap hit.

So the flip is a near-tie argmax difference in the reasoning channel around
output token ~90, after which arm B takes a longer path that exhausts the 256-token
cap. At 32k the same probe overflows the cap on both arms identically (all 9 sends
reason `391` but emit no content; G-L4's content-or-reasoning check passes), and at
180k the arms sit inside the known above-boundary noise floor (A-vs-A controls
mismatch there too; investigation 46e5626b). The only interpretable, in-regime
divergence is the 2k one.

### Attribution (measured, not inferred)

The spanl1-lds L2 window (2026-12-03) is not a direct baseline for this probe:
its 2k prompt set overflowed the cap on both arms for all 7 keys (identical
empties), so it establishes span-L1 token-identity only on its own prompts. The
missing experiment was therefore run on the box, exactly as the issue proposed:
the BD window's exact 2k arith probe text (sha `2b913043304eb453...`, 1990 fitted
tokens, 2005 server prompt tokens) sent once at temp 0.0 / max_tokens 256 with
full streaming capture against each program, using the window's own
`serve_deck.sh` swap procedure (unit backups under `~/deploy-backups/` as
`pre-attr-b2k.20261204T152452Z` / `pre-attr-restore`; production restored
byte-identical, program sha `4632583b...` read back, guard unit byte-identical,
and the script's own `17 x 23 -> 391` completion probe passed on both swaps):

| program (sha prefix)                          | content  | completion | finish |
|-----------------------------------------------|----------|------------|--------|
| production arm A (`4632583b`)                 | `391`    | 231        | stop   |
| span-L1-only `bbd1589a` (production + split_span_l1 decode) | `391`    | 231        | stop   |
| BD composite arm B (`13b916c9`, span-L1 + flash2-ts2) (L2 records, 3/3 reps) | `` (empty) | 256        | length |

The span-L1 decode kernel reproduces production behavior exactly on this probe
(same 231-token `391` path, same finish). The only program-level difference
between the span-L1-only build and the BD composite is the
`g_ink_attention_flash2_ts2` prefill port. **The 2k divergence is caused by the
flash2-ts2 prefill port, not by span-L1 and not by their interaction.**

### Why ts2 flips a near-tie (documented mechanism)

The prefill port's own REPORT (`apu-prefill-port-20261203/REPORT.md`, "Numerics")
states the port "is not bit-equal where the port changes the math": the reference
body builds the relative-bias table with f16 MMAs (`vector.fptrunc`'d to f16)
where production computes the same quantity in f32 via `vector.dotf`, and the
PV-path merge changes the S/MMA/PV contraction order — "inherent to importing the
reference's body ... the one thing an evaluation run must confirm". This L2 window
plus the attribution probe is that confirmation: the prefill logit shift is small
but real, deterministic under greedy decoding, and sufficient to flip the most
knife-edge prompt in the set (a 25-token budget margin at 2k).

On-box evidence: `l2/data/attr-2k-attribution.json` and
`l2/data/attr-2k-probe-production-20261204.txt` on strix-play.

### Consequences

1. The BD composite remains undeployable as composed: L2 STOP stands, and the
   prefill window already missed the 5% TTFT bar (W3 FAIL), so the ts2 port
   brings a behavior change at negligible prefill gain.
2. The span-L1 decode kernel is clean on this probe and keeps its −24.26% decode
   win (W4 PASS). A decode-only candidate (production + span-L1, no ts2) is the
   surviving path; its own L2 gate (spanl1-lds window) was blocked only by the
   32k/180k token-identity check, which its A-vs-A controls show is at the
   noise floor — i.e., that window needs a logit/perplexity or KL-style metric
   for the above-boundary depths, per the prefill port's next-steps list, not
   free-running token identity.
3. The L2 arithmetic probe is a knife-edge discriminator: at 2k the arms' paths
   differ by ~25 tokens of budget, and at >=32k the cap itself masks the content
   channel on both arms. Any future window that must separate small numeric
   changes should pair this probe with an answer-equivalence check over
   content-or-reasoning at the overflowing depths (G-L4 already does the
   content-or-reasoning check; G-L3's content-only identity is the strict one).
