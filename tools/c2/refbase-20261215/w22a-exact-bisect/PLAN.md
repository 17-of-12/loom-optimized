# PLAN — Lane W22-A (implement-qwen4): exact-depth determinism bisect + rows=1 epoch-vs-window experiment (EXP-1) — PRE-REGISTERED

Pre-registered 2026-12-17 on venus, **before any round ran on a card** in this window. The only
measurements that precede this file are staging/instrument facts (§2), recorded as such.
Card lane: casper GPU 1 (`loom-serve-gfx12`, :8402) — the only lane touching casper this round.
Production identity held constant: program `534f6e73…`, prepare `3a111c8a…`, model.json
`00c66e64…`, storage `5133094f…`, control `ebe653e0…`, service `a390abcf…`, live deck
`7581042b…` (draft0, rows 4, ctx 196608, max_tokens 8192, prefill 4096, cap 2,
admission_overtakes 0), drop-ins `7c5804bf…` + `4aa49897…`.

## 1. Questions

Established (W21-A `w21a-depth-bisect/records/w21a-depth-verdict-20261216.json`, W21-B
`w21b-hypothesis-audit/REPORT.md`): nondeterminism onset is bracketed in (510, 1026] but the
nominal pair (1024, 1025) was never hit (arms landed 1026/1027); at rows=4/prefill_capacity 4096
the epoch boundary (4×1,024 tokens/epoch, `packing.c:15` token_capacity shared by rows) and the
1,024 SWA window boundary (cWIN=1024) are the same integer, so H1 (multi-epoch prefill-state
assembly) and H2 (window/ring addressing) are indistinguishable by depth alone.

1. **W1 — exact-depth rows=4 scan.** Hit 512, 1024, 1025 exactly (accept `usage.prompt_tokens`
   == D, never ±2), map onset within (510, 1026] at 640/768/896/1020, replicate 1026 if budget.
   This decides where the boundary actually is relative to 1024, and with exact depths the
   W21-A bracket verdict becomes a pair verdict.
2. **W2 — EXP-1, the geometry separator (H1 vs H2).** A **rows=1 deck** (new deck file; the live
   deck is never modified) makes 1,025 tokens single-epoch (epoch row budget = token_capacity =
   4,096 shared by 1 row) **while the 1,024 window still slides** (prompt occupies positions
   0..1024; the last token's window covers 1..1024). Predictions:
   - rows=1 @ 1025 **deterministic** ⇒ window-slide alone is not sufficient; the defect needs
     multi-epoch assembly (H1 supported as sufficient mechanism).
   - rows=1 @ 1025 **nondeterministic** ⇒ window/ring addressing (H2) is sufficient on its own.
   Positive control: rows=1 @ 4,097 crosses the single 4,096 epoch (window already sliding at
   1025, so the 1025→4097 contrast isolates epoch-crossing). Negative control: rows=1 @ 1,024
   (single epoch, window not yet slid).

## 2. Staging / instrument facts (measured before this file, no card rounds)

| fact | value | how |
|---|---|---|
| production pins + deck + drop-ins + unit active + /v1/models | all match §preamble | `sha256sum` over ssh, 2026-12-17 |
| package tokenizer.json | `a45fdc4e7e66a035de236d2694742fed5645327051caace5f8312013a879f9b1` — byte-identical to `w13a-p1-sequence/tokenizer.json` on venus | `sha256sum` on casper + venus |
| service `/tokenize` endpoint | exists (POST `/tokenize` → `{"tokens":[…]}`); `/v1/tokenize` 404 | curl probes, 2026-12-17 |
| chat-template overhead | **constant +15**: `/tokenize("hello world")`=2 vs `usage.prompt_tokens`=17 (1-token chat probe); `/tokenize(prompts_base prompt[0])`=33,375 vs W21-A recorded achieved usage 33,390 | two scales agree |
| local tokenizer agreement | tokenizers 0.23.3 (venv, same version as casper's) on `a45fdc4e…`: all 4 base prompts = 33,375 ids = service count | local encode |
| cut round-trip | decode(ids[:D−15]) → re-encode == ids[:D] exactly, 4/4 prompts at every target depth (512/640/768/896/1020/1024/1025/1026/4097) | local dry run |
| workload tool shape gate | `--pmin D --pmax D` refuses any session with `usage.prompt_tokens != D`; `--nsess 1` requires a 1-prompt file (`PROMPTS_BAD` otherwise) | w6a_workload.py `6b142a96…` read + selftest |

**Exact-depth cut method (this lane, recorded):** for target usage depth D, cut each salted base
prompt (`prompts_base.json` `9beebe04…`, 4×197,430 chars, salt "Report N of four." at the front,
survives truncation) to `ids[:D−15]`, decode, assert re-encode round-trip == ids exactly (fail
closed, named error; the dry run above shows 9/9 depths × 4/4 prompts round-trip), sha-pin the
cut files. Service-side verification **before any round of that depth**: `/tokenize(cut_text)`
== D−15 for each prompt (service's own tokenizer), then one `max_tokens 1` chat probe per cut
prompt reading `usage.prompt_tokens` — accept **only == D** (this is the receipt that the +15
overhead is constant for this exact text). Any mismatch ⇒ depth marked `cut-exactness-failed`
with the achieved number recorded, no rounds run at that depth. Rounds are additionally gated
`--pmin D --pmax D` (SHAPE_REFUSED otherwise). No ±2 tolerance anywhere; W21-A's probe-search
tolerance edge is what produced the 1026/1027 landings this window exists to remove.
rows=1 arms reuse the rows=4 cut files at 1024/1025 (same sha ⇒ text identity across windows by
construction) plus a 1-prompt file (`prompts1.json`, prompt[0] cut) per depth, because
`load_prompts` requires file-count == nsess; depth 4097 is cut fresh for both.

## 3. Design

### Window 1 — rows=4 exact-depth scan (production config AS-IS: no drop-in, no file swap)

| depth | N | role | skip guard (elapsed from window-1 T0 at block start) |
|---|---|---|---|
| 1024 | 6 | nominal pair, side A (single-epoch side if the epoch model holds) | mandatory |
| 1025 | 6 | nominal pair, side B (first multi-epoch token AND first window-slide token) | mandatory |
| 512  | 6 | below-boundary control (W21-A: 510 deterministic) | mandatory |
| 640  | 4 | bisect | skip if elapsed > 1500 s |
| 768  | 4 | bisect | skip if elapsed > 1680 s |
| 896  | 4 | bisect | skip if elapsed > 1860 s |
| 1020 | 4 | bisect, last depth < 1024 | skip if elapsed > 2040 s |
| 1026 | 4 | replicate of W21-A's achieved depth with an exact cut (W21-A already has 1026 @ N=4) | skip if elapsed > 2220 s |

Round protocol (W21-A pattern, unchanged): every round = `systemctl restart loom-serve-gfx12`
(timeout 60) → `registration_poll.py` (bounded 840 s, outer timeout 900) → `w6a_workload.py`
(timeout 300) with `--temperature 0.0 --seed 7 --nsess 4 --max-new 256 --pmin D --pmax D
--prompts <cut file> --expect-sha <cut sha>`. Cold restart per round is the defect's trigger
surface (W15-A/W20-A) and guarantees an empty prefix cache; the workload's `cached_tokens == 0`
gate is the receipt. A refused round writes no summary and does not count toward N.

### Window 2 — EXP-1 rows=1 arms (temp drop-in swap; live deck file never touched)

Deck: **new file** `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.w22a-rows1.json`
— byte-copy of the live deck with exactly two field changes: `"rows": 4 → 1`,
`"max_sessions": 4 → 1` (one resident session owner; the workload is 1 session either way —
recorded as a design choice, not a measurement). Generated on venus by byte replacement, JSON-
parsed back, diff-verified to differ in exactly those two fields, sha-pinned; staged to casper
and sha-verified there before install. The drop-in for the arm is a copy of the production
`10-variant.conf` (`7c5804bf…`) with only the `--model=` path changed to the rows1 deck; sha-pinned
staged, installed with sha verify after copy (W17-A `install_dropin` pattern), `daemon-reload`,
`stop → reset-failed → start`, bounded registration poll. Program files are NEVER touched
(anti-tamper sha re-check at every window-2 block boundary).

| depth | N | sessions | role | skip guard (elapsed from window-2 T2 at block start) |
|---|---|---|---|---|
| 1025 | 6 | 1 × 256 | **the decider**: single epoch, window slid | mandatory |
| 4097 | 4 | 1 × 256 | positive control: crosses the single 4,096 epoch | skip if T2 elapsed > 900 s |
| 1024 | 4 | 1 × 256 | negative control: single epoch, no slide | skip if T2 elapsed > 1080 s |

Rounds: same restart/poll protocol; `--nsess 1 --max-new 256 --pmin D --pmax D`. `scan_score.py`
(hard-coded 4-session shape) is **not** run on window-2 blocks; the companion `w22a_fp_table.py`
(§5) is the analyzer there. After the last block: restore the production drop-in from the
sha-verified backup (byte-identical, sha `7c5804bf…` re-checked), `daemon-reload`, restart, poll,
then full restore verification (§7). The rows1 deck file is left at its new path (unreferenced
after restore) as evidence; the live deck path is never written.

Global hard cap: at any block start, elapsed from window-1 T0 > 3300 s ⇒ skip all remaining
blocks, restore, record `cap_stop.json` (a stop reason is a result).

## 4. Fingerprint definition and decision rules (pre-registered)

Per round: per-session text sha = `sha256(content + NUL + reasoning_content)` (recorded by
`w6a_workload.py` as `rows[k].text_sha256`; recomputed by the companion table — the two must
agree or the round is invalid). Round fingerprint = session-sorted tuple of per-session shas
(4-tuple rows=4, 1-tuple rows=1). Per depth: distinct fingerprints, repertoire, per-session
families, pairwise round-pair agreement.

- evaluable depth ⇔ ≥ 3 of N rounds valid; else `insufficient` (do not extrapolate).
- **`nondeterministic-observed`** ⇔ ≥ 2 distinct fingerprints among valid rounds.
- **`none-observed`** ⇔ exactly 1 distinct fingerprint.
- Power at `none-observed` (W21-A §4 arithmetic, W20-A arm-A empirical repertoire
  [5,4,4,4,3,2,2,2,1×10]/32): N=4 → P(all same) ≈ 0.15 % ⇒ power ≈ 99.85 %; N=6 → ≈ 2.7e-5 ⇒
  power ≈ 99.997 %. Rows=1 arms have no established empirical repertoire; the same distribution
  is borrowed as a conservative baseline (a richer true repertoire would make `none-observed`
  more surprising, not less). Verdicts are observation statements (`tested`), not proofs.

**Window-1 boundary verdict:** H (boundary at the 1024/1025 epoch+window integer) is
**supported** iff exact-1024 `none-observed` AND exact-1025 `nondeterministic-observed` (and 512
`none-observed`). Exact-1024 `nondeterministic-observed` ⇒ boundary below 1024 — the 640/768/896/
1020 arms locate it. Exact-1025 `none-observed` ⇒ boundary above 1025; recorded, not forced.
640..1026 are descriptive onset-curve points; no rule consumes them individually.

**EXP-1 verdict** (A = rows=1@1025, B = rows=1@4097, C = rows=1@1024; all verdicts per §4):
- A none + B nondet ⇒ **H1 supported as sufficient** (epoch-crossing produces nondeterminism on
  a single-row deck; window-slide alone does not).
- A nondet ⇒ **H2 sufficient** (single-epoch window-slide alone produces nondeterminism),
  regardless of B.
- A none + B none ⇒ neither H1 nor H2 sufficient at rows=1 ⇒ mechanism requires rows≥2 packing
  geometry or another locus; recorded as a refutation-of-sufficiency for both, with C checked.
- C nondet ⇒ anomaly falsifying the epoch/window model at rows=1@1024 (no slide, single epoch);
  the rows=1 arm is treated as suspect and its receipts re-checked before any verdict is read.
Cross-window consistency: rows=4@1024/1025 (window 1) vs rows=1@1024/1025 (window 2) use the
same cut-text shas; any cross-window comparison is text-identity guaranteed.

## 5. Analysis tools

- `w6a_workload.py` `6b142a96…` (W18-B pin) — rounds; gates: prompts-sha, shape (==D), token
  count (==256), cached_tokens==0.
- `scan_score.py` `6c977b12…` (W18-B pin) — window-1 blocks only (4-session shape gate),
  cross-check for the companion table.
- `bin/w22a_fp_table.py` (new this lane; generalized from `w21a_fp_table.py` `6716e697…` with an
  `--nsess` parameter) — per-depth FP table for both windows; descriptive only, no gates.
- `registration_poll.py` `06a41442…`; `w20d-restore-verify.sh` `b8a4e2a2…` (independent
  post-window verification).

## 6. Budget

Anchors: W21-A 30 rounds + 7 probe searches = 1008 s; this window: 38 rows=4 rounds + 14
rows=1 rounds + 9 depths × 4 prompt verifications (tokenize + 1-token probe) + one deck swap +
restore. Estimate ≈ 35–45 min card time. The per-block guards in §3 are the budget discipline;
mandatory blocks run first in each window.

## 7. Restore / verify obligations

Window 1: verify-only (no files swapped). Window 2: drop-in swapped and restored byte-identical
(sha `7c5804bf…`); live deck `7581042b…` never written (rows1 deck is a new path); program files
never written. End state verified by: six package pins + live deck + both drop-ins + drop-in dir
contents exactly `10-variant.conf 20-stop-timeout.conf` + no stray `.new` + unit active +
`/v1/models` = `inkling-4x192k-agent` registration ready + needle completion `17 x 23` → `391`
(max_tokens 256) — via the pinned independent `w20d-restore-verify.sh` (`b8a4e2a2…`) — PLUS an
independent venus read-back over a separate ssh connection (pins, deck, drop-ins, unit state,
/v1/models) recorded in `records/venus-readback.txt`. Never GPU 0, never `loom-serve-qwen35`,
never `casper-gpu-api`; the only service action is `systemctl` on `loom-serve-gfx12`; if a
stray process ever has to be killed, by PID only, never by name pattern.

## 8. Stop reasons (fail closed)

pin mismatch (six files / live deck / staged tools / cut files / rows1 deck / rows1 drop-in) at
preflight or end; registration failure after any restart; a second loom-serve on the device;
cut-exactness failure at a mandatory depth (record + skip; if BOTH mandatory window-1 depths
fail, abort to restore); any sign of program/package mutation (mid-window pin re-check before
window 2); global cap breach (restore first, record `cap_stop.json`).

## 9. Staged tools and records

Staged to casper `stage/` with a `PINS` file (sha-per-line, verified at preflight):
`w6a_workload.py` `6b142a96…`, `scan_score.py` `6c977b12…`, `registration_poll.py` `06a41442…`,
`prompts_base.json` `9beebe04…`, `w20d-restore-verify.sh` `b8a4e2a2…`, cut files
(`records/cut-shas.txt`), rows1 deck + rows1 drop-in (shas recorded in `records/staged-shas.txt`
at staging), driver `bin/w22a-driver.sh` (sha recorded at staging).

Records (this lane, `w22a-exact-bisect/records/`): `preflight.json`, `cut-method.json` +
`cut-shas.txt` + `scan/pin-<D>/prompts.json{,1}` per depth, per-round JSONs
(`scan4/<D>/x4_<D>_<r>.json`, `scan1/<D>/x1_<D>_<r>.json`), `scan-<D>.json/.txt` (window 1),
probe-verification logs (`log/cutverify-<D>.log`), driver log, `pins-after.txt`,
`restore-verify.txt`, `venus-readback.txt`, `w22a-exact-verdict-<date>.json`.