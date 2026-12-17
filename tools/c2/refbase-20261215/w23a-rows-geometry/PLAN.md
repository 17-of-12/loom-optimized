# PLAN — Lane W23-A (implement-qwen4): determinism follow-ups — rows=2 boundary move (2048 vs 2049) + rows=4 nsess=1/2 — PRE-REGISTERED

Pre-registered 2026-12-17 on venus, **before any round ran on a card** in this window. The only
measurements that precede this file are staging/instrument facts (§2), recorded as such.
Card lane: casper GPU 1 (`loom-serve-gfx12`, :8402) — the only lane touching casper this round.
Production identity held constant: program `534f6e73…`, prepare `3a111c8a…`, model.json
`00c66e64…`, storage `5133094f…`, control `ebe653e0…`, service `a390abcf…`, live deck
`7581042b…` (draft0, rows 4, ctx 196608, max_tokens 8192, prefill 4096, cap 2,
admission_overtakes 0), drop-ins `7c5804bf…` + `4aa49897…`.

## 1. Questions, hypotheses, predictions

Established (W22-A `w22a-exact-bisect/records/w22a-exact-verdict-20261217.json`, exact cuts,
tokenizer `a45fdc4e…`): the T=0 nondeterminism boundary at rows=4/prefill 4096 is **exactly**
1024/1025 (1024 none-observed N=6; 1025 nondeterministic-observed, 4 distinct FPs/6 rounds;
1026 nondeterministic, 3/4). EXP-1 rows=1 deck (`41ee65fe…`): 1025 (window slid, single epoch)
and 4097 (**crosses** the single 4096 epoch) both none-observed ⇒ H1 (multi-epoch assembly) and
H2 (window/ring slide) both **refuted as sufficient**. W22-A's discriminator: the minimal
nondeterministic configuration is **multiple active rows AND per-row depth beyond the per-row
epoch budget** (`token_capacity/rows`: 4096/4 = 1024 at rows=4; 4096/1 = 4096 at rows=1).
W22-A left three pre-registered follow-ups; this lane runs two of them (the third, W21-B EXP-2
logit hashing, is a separate lane).

1. **A-arms — does the per-row epoch-budget boundary move with `rows`?** A rows=2 deck
   (`rows 4→2`, `max_sessions 4→2`; per-row budget 4096/2 = **2048**) at exact depths:
   - **A1: 2048, N=6, nsess=2.** Prediction under H-boundary-moves: **none-observed** (depth ==
     per-row budget; W22-A's rows=4 analogue: 1024 none-observed).
   - **A2: 2049, N=6, nsess=2.** Prediction under H-boundary-moves: **nondeterministic-observed**
     (depth crosses the per-row budget by 1 token; W22-A analogue: 1025 nondet).
   - **Window-slide control (design note, pre-registered):** at depth 2048 the 1024-token SWA
     window has **long slid** (last prompt token at position 2047; window covers 1024..2047), so
     the 2048-vs-2049 contrast cannot be a window-slide effect — any difference between A1 and A2
     isolates the **per-epoch budget crossing** (2049 > 2048). W22-A already showed window-slide
     alone is insufficient (rows=1@1025 det) and single-row epoch-crossing alone is insufficient
     (rows=1@4097 det), so a A1/A2 split is strong evidence the boundary tracks `token_capacity/rows`.
2. **B-arms — does the defect need multiple ACTIVE SESSIONS, or just deck rows / shared epoch
   packing?** Production rows=4 deck AS-IS (no swap), exact depth 1025 (known nondet at nsess=4:
   4 distinct FPs/6 rounds):
   - **B1: 1025, N=6, nsess=1** (single session, `prompts1.json` = W22-A's rows=1 cut file,
     sha-identical `1054c9b6…`). Deterministic ⇒ the defect needs **≥2 active sessions**;
     nondeterministic ⇒ deck-rows/shared-epoch geometry alone suffices (no multi-session needed).
   - **B2 (if budget): 1025, N=4, nsess=2** (`prompts2.json`, cuts of base prompts 0–1). With
     B1: the threshold as a function of active sessions at fixed rows=4, depth 1025
     (nsess ∈ {1,2} here; nsess=4 is W22-A's window-1 arm at the same depth and same
     prompt[0] cut). Chosen over "rows=4 @ 2049 nsess=2" because it isolates the session axis at
     a depth whose nsess=4 fanout is already established, and reuses pinned cuts.

**Design caveat, recorded not hidden:** the A-arms change rows AND sessions together vs W22-A
(4→2 and 4→2), the same joint change W22-A's rows=1 arm made and flagged ("rows=1 arms change
both rows and sessions together"). The A-question is the **location of the boundary**, which is
only meaningful if the defect exists at rows=2/nsess=2 at all; the B-arms are the separator for
the session axis. The full decision table (§4) covers the joint outcomes.

## 2. Staging / instrument facts (measured/built before this file, no card rounds)

| fact | value | how |
|---|---|---|
| production pins (9) + unit active + qwen35 inactive/disabled + /v1/models + page-faults 85 | all match §preamble / W17-A baseline | `ssh` sha256sum + systemctl + curl + dmesg count, 2026-12-17 |
| tokenizer | `a45fdc4e7e66a035de236d2694742fed5645327051caace5f8312013a879f9b1` (`w13a-p1-sequence/tokenizer.json`) | local sha256sum |
| cut tool | venv `w22a-exact-bisect/work/venv/bin/python`, tokenizers **0.23.3**; `bin/w23a-cut.py` (this lane) | version print + script |
| base prompts | `prompts_base.json` `9beebe04…`, 4 prompts × 33,375 local ids (asserted in the cut script) | sha + encode |
| cut method identity | regenerated 1025 cuts sha-identical to W22-A pins (`f76e7bf6…` prompts4, `1054c9b6…` prompts1) — asserted in-script, fail closed | `work/cut-method.json` |
| cuts (k = D−15, round-trip asserted 4/4 prompts each depth) | 2048: k=2033, prompts2 `ebd86249…`; 2049: k=2034, prompts2 `23055782…`; 1025: prompts1 `1054c9b6…` (=W22-A), prompts2 `5bb964de…` | `work/cut-shas.txt`, `work/cut-method.json` |
| rows=2 deck | byte-copy of live deck `7581042b…` with exactly two fields changed (`rows 4→2`, `max_sessions 4→2`; diff-verified against the parsed production deck): sha **`18c0c02bc2f9b494ea828162fa2fd92be97fd0fccc2118349fa23a5c1c552d30`** | `bin/w23a-rows2-deck.py`, `work/rows2-deck.json` |
| rows=2 drop-in | production `10-variant.conf` (`7c5804bf…`) with only the `--model=` path changed to `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.w23a-rows2.json`: sha **`183974f5b0efe7116ae662b7517aec21d7565bfc878b74b254aaedc48b05bc02`** | `work/rows2-dropin.conf` |
| field acceptance of rows=2 | **not yet known** — verified on-card by registration-ready + needle after install; a rejection is a stop reason (§8), not a retry target | — |
| workload tool | `w6a_workload.py` `6b142a96…`: prompt file must hold **exactly --nsess** distinct strings ≥1000 chars (cuts are ~5,964 chars at 1025, ~12k at 2048/2049); sessions run **concurrently** (threads); gates: prompts-sha, shape `--pmin D --pmax D` (refuses any `usage.prompt_tokens != D`), token count == 256, `cached_tokens == 0` | script read + W22-A usage |
| W22-A driver defect fix | the as-run W22-A driver called `$W/w20d-restore-verify.sh` but the script is staged under `$W/stage/` (rc=127 at the final verify only). This lane's driver calls `bash "$STAGE/w20d-restore-verify.sh"` | W22-A REPORT + verdict `window.driver_defect_recorded` |

**Exact-cut method (unchanged from W22-A):** cut = `decode(ids[:D−15])` of the salted
`prompts_base.json` prompts; +15 = constant chat-template overhead (measured at two scales in
W22-A); round-trip `encode(decode(ids[:k])) == ids[:k]` asserted per prompt (fail closed).
Service-side verification **before the rounds of that depth**: `/tokenize(cut_text) == D−15`
**and** a 1-token chat probe with `usage.prompt_tokens == D` per distinct text (accept only
`==`). Every round is additionally gated `--pmin D --pmax D`, so a deck-dependent prompt-token
accounting change would REFUSE the round (SHAPE_REFUSED) rather than pass silently; each round
file records the achieved `prompt_tokens` (the per-round receipt on the actual serving deck).

## 3. Design

### Window 1 — A-arms: rows=2 deck via temp drop-in swap (live deck file NEVER written; program files NEVER touched)

Install sequence (W17-A `install_dropin` pattern): sha-verify staged deck + drop-in → copy deck
to the NEW path `…/deploy-inkling-4x192k-agent.w23a-rows2.json` (sha-verify after copy) → back
up the production drop-in to `$W/backup/` (sha-verify backup) → install the rows=2 drop-in
(sha-verify after copy) → `daemon-reload` → `stop → reset-failed → start` → bounded registration
poll (840 s) → `verify_prod` (six package pins must be unchanged by the deck swap) → **needle
sanity** on the rows=2 deck (`17 x 23` → `391`, max_tokens 256). Any failure ⇒ STOP_REASON +
trap-guarded restore of the production drop-in (byte-identical, `7c5804bf…` re-checked).

| arm | depth | N | nsess | prompt file | role | guard |
|---|---|---|---|---|---|---|
| A1 | 2048 | 6 | 2 | `pin-2048/prompts2.json` | boundary-at-budget side (H predicts none-observed) | mandatory |
| A2 | 2049 | 6 | 2 | `pin-2049/prompts2.json` | boundary-cross side (H predicts nondeterministic-observed) | mandatory |

After the last A round: restore the production drop-in from the sha-verified backup,
`daemon-reload`, restart, bounded poll, `verify_prod`. The rows=2 deck file is left at its new
path (unreferenced after restore) as evidence — same treatment as W22-A's rows=1 deck.

### Window 2 — B-arms: production rows=4 deck AS-IS (no drop-in, no file swap)

Mid-window pin re-check first (six pins + live deck + both drop-ins). Then cut-verify 1025
(distinct texts p0/p1 of `prompts2.json`; `prompts1.json[0]` is the same text p0), then:

| arm | depth | N | nsess | prompt file | role | guard |
|---|---|---|---|---|---|---|
| B1 | 1025 | 6 | 1 | `pin-1025/prompts1.json` (=W22-A sha) | session-axis decider at the known-nondet depth | mandatory |
| B2 | 1025 | 4 | 2 | `pin-1025/prompts2.json` | threshold at 2 active sessions | skip if elapsed(T0) > 1800 s |

Round protocol (W22-A, unchanged): every round = `systemctl restart loom-serve-gfx12` (timeout
60) → `registration_poll.py` (bounded 840 s, outer timeout 900) → `w6a_workload.py` (timeout
300) with `--temperature 0.0 --seed 7 --nsess <n> --max-new 256 --pmin D --pmax D --prompts
<cut file> --expect-sha <cut sha>`. Cold restart per round is the defect's trigger surface
(W15-A/W20-A) and guarantees an empty prefix cache; the workload's `cached_tokens == 0` gate is
the receipt. A refused round writes no summary and does not count toward N.

Global cap: at any block start, elapsed from window-1 T0 > **2100 s** ⇒ skip all remaining
blocks, restore, record `cap_stop.json` (a stop reason is a result). Mandatory blocks A1/A2/B1
run at any elapsed time (they are the lane's core; the cap guards the optional B2 and the
overall window).

## 4. Fingerprint definition and decision rules (pre-registered)

Per round: per-session text sha = `sha256(content + NUL + reasoning_content)` (recorded by
`w6a_workload.py` as `rows[k].text_sha256`; recomputed by the companion table — the two must
agree or the round is invalid). Round fingerprint = session-sorted tuple of per-session shas
(2-tuple nsess=2, 1-tuple nsess=1). Per depth: distinct fingerprints, repertoire, per-session
families, pairwise round-pair agreement.

- evaluable depth ⇔ ≥ 3 of N rounds valid; else `insufficient` (do not extrapolate).
- **`nondeterministic-observed`** ⇔ ≥ 2 distinct fingerprints among valid rounds.
- **`none-observed`** ⇔ exactly 1 distinct fingerprint.
- Power at `none-observed` (borrowed W20-A arm-A empirical repertoire, as W22-A did): N=6 →
  P(all same) ≈ 2.7e-5 ⇒ power ≈ 99.997 %; N=4 → ≈ 0.15 % ⇒ ≈ 99.85 %. The rows=2 and nsess=1/2
  repertoires are unknown; the borrowed distribution is a conservative baseline (a richer true
  repertoire would make `none-observed` more surprising, not less). Verdicts are observation
  statements (`tested`), not proofs.

**A-arm verdict (rows=2 boundary move):**
- A1 none-observed AND A2 nondeterministic-observed ⇒ **H-boundary-moves SUPPORTED**: the
  nondeterminism boundary sits at `token_capacity/rows` (2048/2049 at rows=2, as 1024/1025 at
  rows=4); the defect exists at rows=2/nsess=2.
- A1 nondeterministic-observed ⇒ anomaly: boundary at or below 2048 although the per-row budget
  model predicts none at 2048; the rows=2 arm is treated as suspect (receipts re-checked) before
  any verdict is read; recorded, not forced.
- A1 none-observed AND A2 none-observed ⇒ **no fanout at rows=2 crossing 2049** ⇒ the boundary
  is NOT simply `token_capacity/rows`; read jointly with the B-arms (§below) — the pair alone
  cannot separate "boundary moved but the defect needs rows≥4" from "no boundary at 2048".
- A2 evaluable-failure (insufficient valid rounds) ⇒ recorded `insufficient`, no A-verdict.

**B-arm verdict (session axis at rows=4, depth 1025):**
- B1 nondeterministic-observed ⇒ **the defect does NOT need multiple active sessions**: deck
  rows / shared epoch packing geometry alone suffices (one session on the rows=4 deck fans out).
- B1 none-observed AND B2 nondeterministic-observed ⇒ ≥2 active sessions needed, and 2 suffice
  at rows=4/1025 (threshold = 2).
- B1 none-observed AND B2 none-observed ⇒ the observed fanout needs **4** active sessions (or
  4-session-specific geometry); recorded with the caveat that nsess=3 was not run.
- B1/B2 not both evaluable ⇒ per-arm `insufficient`.

**Joint read (pre-registered branches; anything else is recorded, not forced):**
| A2 (rows=2@2049) | B1 (rows=4@1025, nsess=1) | reading |
|---|---|---|
| nondet | any | boundary tracks token_capacity/rows; defect present at rows=2 |
| none | nondet | defect needs deck geometry with ≥4 rows, not ≥2 sessions (rows≥4, sessions≥1) |
| none | none, B2 nondet | needs ≥2 active sessions AND rows≥4 (or rows≥2 with sessions≥4) |
| none | none, B2 none | needs 4 active sessions; rows axis uninformative below 4 |

**Cross-window forensics (descriptive, computed after collection):**
- B1's text(s) vs W22-A's rows=1-deck deterministic 1025 text (`4628e954…`) and vs the W22-A
  rows=4@1025 24-text repertoire (families [5,5,4,4,2,2,1,1]): equal to the rows=1 text ⇒ a
  single session on the rows=4 deck computes like the rows=1 deck; in the W22-A rows=4 repertoire
  ⇒ the fanout family reproduces across windows with one session; neither ⇒ a new family
  (absence-from-sample caveat as in W22-A).
- B2's per-session texts vs the same W22-A repertoires.
- A-arm texts: no prior repertoire exists (new geometry); descriptive only.

## 5. Analysis tools

- `w6a_workload.py` `6b142a96…` (W18-B/W10-A pin) — rounds; gates as §2.
- `bin/w22a_fp_table.py` `e82ad37c…` (W22-A; copied unmodified into this lane's `bin/`) —
  per-depth FP table, `--nsess` parameterized; the analyzer for ALL arms (nsess ∈ {1,2});
  `scan_score.py` is **not** used (it hard-codes the 4-session shape; this lane has no
  4-session rounds).
- `registration_poll.py` `06a41442…`; `w20d-restore-verify.sh` `b8a4e2a2…` (independent
  post-window verification; invoked from `$STAGE/` — the W22-A path bug fixed).

## 6. Budget

Anchors: W22-A 38 rounds in 685 s + 14 rounds (≈18 s/round incl. cold restart + registration +
workload); this window: 22 rounds (6+6+6+4) + 3 depths × 2 texts cut verification + one deck
swap + restore ≈ **13–16 min card time**, inside the ~25 min arms budget. The B2 skip guard
(1800 s from T0) and the 2100 s global cap are the budget discipline; mandatory blocks run first
in each window.

## 7. Restore / verify obligations

Window 1 swaps and restores the drop-in byte-identical (`7c5804bf…` re-checked after restore);
live deck `7581042b…` never written (rows=2 deck is a new path); program files never written
(anti-tamper re-check at install and mid-window). Window 2: verify-only. End state verified by:
**nine shas == production** (six package pins + live deck + both drop-ins) + drop-in dir
contents exactly `10-variant.conf 20-stop-timeout.conf` + no stray `.new` + unit active +
`/v1/models` = `inkling-4x192k-agent` registration ready + needle completion `17 x 23` → `391`
(max_tokens 256) — via the pinned independent `w20d-restore-verify.sh` (`b8a4e2a2…`) — PLUS an
independent **venus read-back** over a separate ssh connection (nine pins, unit state, qwen35
state, /v1/models) recorded in `records/venus-readback.txt`. Never GPU 0, never
`loom-serve-qwen35`, never `casper-gpu-api`; the only service action is `systemctl` on
`loom-serve-gfx12`; if a stray process ever has to be killed, by PID only, never by name.

## 8. Stop reasons (fail closed)

pin mismatch (nine production files / staged tools / cut files / rows=2 deck / rows=2 drop-in)
at preflight or end; registration failure after any restart (including a rows=2-deck rejection —
recorded as the field-acceptance result, then restore); a second loom-serve on the device
(our restart succeeding is the proof of device hold); cut-exactness failure at a mandatory depth
(record + skip that arm; if BOTH A depths fail, abort window 1 to restore); any sign of
program/package mutation (mid-window pin re-check before window 2); global cap breach (restore
first, record `cap_stop.json`).

## 9. Staged tools and records

Staged to casper `$W/stage/` with a `PINS` file (sha-per-line, verified at preflight):
`w6a_workload.py` `6b142a96…`, `registration_poll.py` `06a41442…`, `w20d-restore-verify.sh`
`b8a4e2a2…`, cut files (`work/cut-shas.txt` → staged copy; the four arm files:
`pin-2048/prompts2.json`, `pin-2049/prompts2.json`, `pin-1025/prompts1.json`,
`pin-1025/prompts2.json`), rows=2 deck `18c0c02b…` + rows=2 drop-in `183974f5…`, driver
`bin/w23a-driver.sh` (sha recorded at staging).

Records (this lane, `w23a-rows-geometry/records/`): `preflight.json`, `cut-method.json` +
`cut-shas.txt`, per-depth `cutverify-<D>.json` + logs, per-round JSONs
(`scan2/<D>/x2_<D>_<r>.json`, `scan1/<D>/x1_<D>_<r>.json`), fp tables
(`w23a-fp-table-*.json/.md`), driver log + per-round/poll logs, `pins-after.txt`,
`window1-deck.json` (rows=2 install record), `restore-verify.txt`, `venus-readback.txt`,
`w23a-verdict-<date>.json`.