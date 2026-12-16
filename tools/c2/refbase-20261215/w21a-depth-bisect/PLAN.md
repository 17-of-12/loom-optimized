# PLAN — Lane W21-A window 2: T=0 determinism depth bisect — PRE-REGISTERED

Pre-registered 2026-12-16T22:0xZ on venus, **before any round ran on a card** (nothing below was
measured by this lane except the staging shas and the pin read-backs). Card lane: casper GPU 1
(`loom-serve-gfx12`, :8402), the only lane touching casper this round.

## 1. Question and hypothesis

At what prompt depth does T=0 nondeterminism begin? Established facts (not re-measured):

- W15-A: L2 capture at depth 102 byte-identical across reps; at **33,390** prompt tokens
  (4 sessions × 256 tok, T=0 seed 7, fresh restart per round) each session shows a repertoire of
  3–4 texts: **14 distinct fingerprints over 32 rounds** (W15-A), reproduced by W20-A arm A
  (14/32, deck `7581042b…` draft0) and arm B cap-0 (13/32) — all three repertoires draw on the
  same four fingerprint families (`97381798…`, `6cf3969e…`, `861089a4…`, `dddf3b53…`).
- Host geometry (W19-C `packing.c:15`): 4 rows share `prefill_capacity 4096` → epoch row budget =
  token_capacity shared by 4 rows ⇒ **4×1,024 tokens per epoch**; a single-epoch prefill per
  session ends at depth ≤ 1024; > 1024 requires multi-epoch prefill-state assembly (the W7-D
  root-cause locus).
- **Hypothesis H: deterministic at depth ≤ 1024, nondeterministic at depth > 1024** — the
  single-epoch/multi-epoch prefill boundary.

## 2. Design

| depth | N rounds | purpose | prompt source |
|---|---|---|---|
| 1024 | 4 | boundary, single-epoch side | cut (probe search) |
| 1025 | 4 | boundary, first multi-epoch token | cut (probe search) |
| 2048 | 4 | gradient | cut |
| 4096 | 4 | gradient | cut |
| 8192 | 4 | gradient | cut |
| 512 | 4 (droppable, §6) | below-boundary control | cut |
| 33,390 | 6 (droppable, §6) | positive control — replicates the W15-A/W20-A depth | **pinned `prompts_base.json` `9beebe04…` as-is** |

**Deviation from the dispatch's "33000", recorded pre-run:** the top depth is **33,390** using the
pinned 4-prompt base file unchanged, not a 33,000-token cut. Reasons: (a) 33,390 is token-exact by
construction (the file's prompts measure exactly 33,390 `usage.prompt_tokens`; W15-A/W20-A verified
this) — a 33,000 cut would add probe-search error surface for no scientific gain; (b) it makes this
block directly comparable to the 32-round W15-A and W20-A baselines (same prompts sha, same depth,
same program `534f6e73…`, same live deck `7581042b…` draft0); (c) both depths are ≫1024, so the
boundary question is unaffected.

Round protocol — **production config as-is, no drop-in, no file swap** (task rule: "live production
534f6e73 + deck 7581042b stays; no program/deck change; just rounds"):

- every round = `systemctl restart loom-serve-gfx12` (timeout 60) → registration poll (bounded
  840 s, outer timeout 900) → `w6a_workload.py bd_<depth>_<r>` with
  `--temperature 0.0 --seed 7 --nsess 4 --max-new 256 --pmin <D-8> --pmax <D+8>`
  `--prompts <depth file> --expect-sha <sha of the depth file>` (timeout 300).
- cold restart per round is the defect's trigger surface (W15-A/W20-A pattern) and also guarantees
  an empty prefix cache (the production deck's `prefix_cache_capacity 2` cannot warm a round);
  the workload's `PREFIX_CACHE_REFUSED` gate (cached_tokens == 0) is the receipt.
- a refused round writes no summary; the refusal line is logged and the round does not count
  toward N (W18-B RUN-SHEET §2 pattern).

**How the prompt is cut (task requirement — recorded here, executed mechanically):** for each cut
depth D and each of the 4 base prompts (197,430 chars, salted at the front "Report N of four.",
33,390 tokens each): probe search against the live service — probe #1 = the full prompt at
max_tokens 1 reading `usage.prompt_tokens`; then a bounded binary search (≤ 18 probes total) over
**character offsets** of `p[:off]`, seeded at ±12 % of the linear chars/token guess, accepting the
first offset with `|prompt_tokens − D| ≤ 2`. This is the W20-A `w20a-scan.sh` probe_search with two
recorded deviations: seed range narrowed (±12 % instead of full [0, len]) and probe cap raised
(18 instead of 11) so ±2 is reachable — the W20-A scan never executed, so there is no empirical
anchor for the 11-probe full-range version; from a ±12 % seed (≈ 47k chars) 18 bisections bracket
< 1 char. Every probe is logged (`log/scan-probe-<D>.log`). ±2 unreachable ⇒ bracketing-only
fallback: achieved depth recorded per prompt; if any prompt's achieved depth falls outside [D−8,
D+8] the workload gate refuses those rounds and the depth is scored `insufficient` (§5). The cut
prompts are written to `scan/pin-<D>/prompts.json`, **sha-pinned** (`records/scan-prompt-shas.txt`)
before any round of that depth, distinctness asserted (salt at the front survives truncation).
The 33,390 block uses the pinned file directly — no cut, `--expect-sha 9beebe04…`.

## 3. Fingerprint definition

Per round: per-session text sha = `sha256(content + NUL + reasoning_content)` (recorded by
`w6a_workload.py` as `rows[k].text_sha256`; `scan_score.py` recomputes it from content+reason —
the companion table checks the two agree). Round fingerprint = the **session-sorted 4-tuple** of
per-session shas (identical definition to `scan_score.py` / `fingerprint_gate.py` / W15-A).
Per depth: distinct fingerprints, repertoire (multiplicities), per-session family membership,
pairwise round-pair agreement — from `scan_score.py` (pinned `6c977b12…`, parameterized shape gate,
descriptive) + companion `bin/w21a_fp_table.py` (new this lane; analysis only, no gates).
`fingerprint_gate.py` (pinned `d433e6f7…`, hard-coded shape (30000,34000)) is run **only** on the
33,390 block as a secondary receipt where it is shape-legal; its PASS branch needs ≥16 rounds, so
at N=6 it can only return FAIL (exit 1, ≥2 distinct) or INCONCLUSIVE (exit 2, 1 distinct — the
under-powered outcome, recorded as such, never read as PASS).

## 4. Decision rule (pre-registered; per depth)

- evaluable depth ⇔ ≥ 3 of N rounds valid; else `insufficient` (do not extrapolate).
- **`nondeterministic-observed`** ⇔ ≥ 2 distinct fingerprints among valid rounds.
- **`none-observed`** ⇔ exactly 1 distinct fingerprint.
- Power at `none-observed` (assumes rounds iid from the W20-A arm-A empirical repertoire
  [5,4,4,4,3,2,2,2,1,1,1,1,1,1]/32; P(all N rounds same FP) = Σ_p (c_p/32)^N):
  N=4 → Σc⁴/32⁴ = 1530/1048576 ≈ 0.00146 ⇒ power ≈ **99.85 %**;
  N=6 → Σc⁶/32⁶ = 28842/1073741824 ≈ 2.7e-5 ⇒ power ≈ **99.997 %**.
  A `none-observed` at 33,390 in this window would therefore contradict the 14-in-32 result and is
  treated as a window defect (re-run), not as a finding — this is why the 33,390 block carries
  N=6 and a droppable status rather than N=4.
- Verdicts are **observation statements** (`tested`), not proofs of determinism: one window, one
  sampler config, bounded N.

**Boundary verdict (pre-registered):** H is **supported** iff depth 1024 is `none-observed` AND
depth 1025 is `nondeterministic-observed` (and 512, if run, `none-observed`). If 1024 is
`nondeterministic-observed`, H is **refuted at this scope** (boundary lower). If 1025 is
`none-observed`, the boundary lies above 1025 and H needs revision — recorded, not forced.
2048/4096/8192 are descriptive gradient points; no rule consumes them.

## 5. Refusals / insufficient

A depth with ≥ 2 refused rounds out of N is `insufficient`; the refusal lines (SHAPE_REFUSED /
PREFIX_CACHE_REFUSED / TOKEN_COUNT_REFUSED / RUN_ERROR) are recorded verbatim. No depth is retried
beyond its N (no resume-until pattern — N is fixed pre-registered; a stop reason is a result).

## 6. Budget and skip rules (card ≤ 30 min)

Estimate (anchors: W20-A 49–50 s/round at 33,390 incl. restart+poll; probe prefill ≈ linear in D):
probe searches ≈ 3–4 min, cut-depth rounds ≈ 8 min, 33,390 block ≈ 5 min, verify ≈ 1 min ⇒ ≈ 18–20 min.
Pre-registered budget guards, decided at block start from elapsed card time (window start = first
restart): **skip 512 if elapsed > 15 min; skip 33,390 if elapsed > 22 min**; each skip is recorded
`not_attempted` with the elapsed number and the guard that fired. Skipping 33,390 does not weaken
the boundary verdict (W15-A/W20-A already establish that depth); skipping 512 removes only the
below-boundary control. Depth order puts the boundary pair first (1024, 1025), then the gradient,
then the controls.

## 7. Restore / verify obligations

This window swaps **no files** and installs **no drop-in** — restore is verify-only: at the end,
the six package pins (`534f6e73…` / `3a111c8a…` / `ebe653e0…` / `a390abcf…` / `5133094f…` /
`00c66e64…`), live deck `7581042b…`, drop-in dir exactly `10-variant.conf` + `20-stop-timeout.conf`,
no stray `.new`, unit active, `/v1/models` = `inkling-4x192k-agent` registration ready, needle
completion `17 x 23` → `391` (max_tokens 256) — via the pinned independent
`../w20d-twin-kl-window/bin/w20d-restore-verify.sh` (`b8a4e2a2…`), which window 1 already ran
clean post-restore. Never GPU 0, never `loom-serve-qwen35`, never `casper-gpu-api`; kill nothing
by name other than `systemctl restart loom-serve-gfx12` (the unit itself); `timeout` on every
poll/restart/workload.

## 8. Stop reasons (fail closed)

pin mismatch (six files / live deck / staged tools) at preflight or end; registration failure
after any restart; a second loom-serve on the device; probe search PROBE_ERROR; budget guard
exceeded at a mandatory depth (1024/1025/2048/4096/8192); any sign of a program/deck mutation
(mid-window pin re-check before the last block).

## 9. Staged tools (venus-verified shas) and records

| file | sha256 | source |
|---|---|---|
| `w6a_workload.py` | `6b142a9675ad94fd0ea64d321108633a167e00186d15730a5db72e0af892643d` | w9a-combined-proddeck/bin (W18-B pin) |
| `scan_score.py` | `6c977b126ae636210e36e1b9fe9bca7f2d6da0ccb3e84e580881c7621dcc25a0` | w18b-det-ablation-stage/bin (W18-B pin) |
| `fingerprint_gate.py` | `d433e6f736ef57a8ddef242db6f656c5a5866b27a8213282b4a702017aecaeef` | w11a-determinism-a/bin (33,390 block only) |
| `registration_poll.py` | `06a414420630c85e107a93d70e890531fbefdc2f85c8ef6952ffbde51d307725` | windowlib |
| `prompts_base.json` | `9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c` | w10a-deploy/evidence/casper-work |
| driver `bin/w21a-depth-driver.sh` | recorded in this lane's records at staging | new this lane, adapted from `w20a-scan.sh` (`8ebcdfb3…`, never run) |

Records (this lane, `w21a-depth-bisect/records/`): `preflight.json`, per-depth
`scan/pin-<D>/{prompts.json,offsets.json}` + `scan-prompt-shas.txt`, per-depth round JSONs
(`bd_<D>_<r>.json`), `scan-<D>.json/.txt` (scan_score), `w21a-depth-fingerprints.json` (companion
table: per-round FP, per-session repertoire, pairwise agreement), probe logs, `fp-gate-33390.txt`,
driver log, `pins-after.txt`, restore-verify output, `w21a-depth-verdict-<date>.json`.