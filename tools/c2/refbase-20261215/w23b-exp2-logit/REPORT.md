# Lane W23-B (EXP-2 logit-hash): tooling + decks + staged window — 2026-12-17/18

**Status: staged, NOT run.** No card, no service touched. Design authority:
`../w22b-logit-export/REPORT.md` (W22-B, frozen pre-registration; verdict rules §4.5 are the
scorer's and were not re-registered). This lane built the instrument and the staging artifacts
the W22-B §4 ladder calls for, and proved them on venus.

## What was asked

Build EXP-2 logit-hash tooling + sequence deck, stage the window. Concretely (W22-B §4):
the multi-session KL capture tool (§4.4 harness), the row-difference tool (§4.3.2, rule-4
instrument), the sequence decks (rows4/16384/p4096 + rows1/16384/p4096, §3.3), the id files
(gates G-id-1/G-id-2), the window driver with fail-closed staging, restore-verify reuse,
RUN-SHEET, and the venus scoring path (§4.3.1 dedupe aggregator).

## What was built (all in this lane's `bin/`, shas in `PINS`)

| artifact | sha256 (12) | proof |
|---|---|---|
| `w22b-kl-multi.py` — multi-session capture, thread-barrier concurrency, per-session ids, position chain + sha validation | `acf67b34…` | selftest 35 PASS (event shapes verified against W20-D as-run stream + SDK docs; refusal paths exercised) |
| `w22b-rowdiff.py` — position-wise raw-logit differences, rule-4 instrument (sound form, §9.1 below) | `c7e2762d…` | selftest 28 PASS incl. decision table on the SHIPPED function |
| `w23b-dedupe.py` — §4.3.1 aggregator → `records/w22b-row-dedupe.json` | `67ac4d5b…` | selftest PASS (multi-row chunks refused, not guessed; bin/meta sha cross-check refuses) |
| `w23b-meta-convert.py` — multi-meta → kl_capture-format position view (bridge to the pinned kl_npz/kl-stats/rowdiff) | `564a38a5…` | selftest PASS (5 refusal paths) |
| `w23b-build-ids.py` — gated ids builder | `e0dff77e…` | receipt `records/w23b-ids-build-receipt.json`: G-id-1 (33375×4) + G-id-2 (pin-1025 local 1010 == service) PASS, tokenizers 0.21.0 |
| `bin/deploy-w22b-kl-rows4-p4096.json` (deck B) | `ff03baf4…` | §3.3 spec; ranges checked vs pkg-kl-B `llm.loom` (context [16,1048576] ⊇ 16384; tokens [1,8192] ⊇ 4096; rows4 precedented by deck A on this package) |
| `bin/deploy-w22b-kl-rows1-p4096.json` (deck C, max_sessions 1) | `a39c458e…` | same; rows1 form precedented by W22-D `dbddd637` |
| deck A | `5a2d7b11…` | w18d `deploy-w18d-kl.json` content-identical, staged under `decks/` |
| `window_w23b.sh` — driver (phases: preflight/install/arm-a/arm-b/arm-c/restore) | see `PINS` | `bash -n` clean; `--stage-check` PASS; staged with PIN_MULTI substituted |
| `w23b-stage-check.sh` — pre-window venus dry check | `940fee0d…` | PASS; **negative test: tampered mirrored file → rc=1, restored → rc=0** |
| ids files (6 + base) | `PINS` | built + gated; `ids1-1025[:1010]` verified byte-equal to W22-A's pin-1025 chat cut (1010 tokens) |

Staging state: `work/stage-mirror/` = the full casper layout (stage/ tools/ decks/ ids/
RUN-SHEET, PINS); receipts `records/w23b-stage-check-20261217.json` (staged tree + driver
shas) and `records/w23b-ids-build-receipt.json`. RUN-SHEET.md carries the §2–§8 procedure.

## What was measured (corpus facts the design rests on)

- The four salted base texts differ at **exactly token index 2** and nowhere else across all
  33,375 tokens (measured over the full arrays) — arm B's four concurrent sessions therefore
  get single-token-different inputs, reproducing W22-A's x4 geometry in logit space.
- `ids1-1025[:1010]` == W22-A pin-1025 chat cut (sha tie in the ids receipt, G-id-2 PASS).
- kl_capture.py's `len(ids)-1` boundary **refutes** W22-B §3.2's "512+512+1 = 3 appends"
  claim for that tool: 103 ids → max depth 102 (W20-D as-run log), so a 1025-id file yields
  no row at 1025. Arm A runs via kl-multi full-depth submissions (engine chunking) with a
  recorded kl_capture fallback. RUN-SHEET §3/§9.2.
- Deck legality ranges verified against the installed pkg-kl-B program (not against prose).
- All 6 pkg-kl-B + 6 production package pins + 3 decks + 10 tool pins re-hashed on venus at
  staging; every literal traced to a `sha256sum` receipt, none transcribed.

## Deviations from the pre-registration (full list: RUN-SHEET §9)

1. **Rule-4 instrument is not sound as written.** "max|Δx| < top1−top2 AND differs ⟹
   impossible" fails: a flip needs δc−δa1 > gap ≥ margin, and the sharpest universal bound
   from d = max|Δx| is *differing argmax ⟹ d > max(margin)/2*. The REPORT's own example
   ("margins 10, third column 9 below top1, d=4.5") is internally inconsistent (a column 9
   below top1 *is* the second column when top2 is 10 below top1). rowdiff implements the
   sound form: IMPOSSIBLE only on `d ≤ max(m)/2` + differs (theorem-level contradiction →
   stop); the literal zone `max/2 < d < max` + differs → OK with a recorded-deviation note.
2. ids4-* are per-session 4-array files (verdict rule 2's "4 families" + W22-A x4 geometry
   require four different texts); ids1-* = base text 0 (W22-A `prompts1.json = cuts[0]`).
3. Arm C = fresh sessions per depth (W22-A's x1 protocol), not cumulative appends.
4. Harness = in-process thread barrier (the §4.4 "(equivalent)" option; tighter skew; keeps
   ALL rows per session, not kl_capture's `rows[-1]`).
5. `prompts_base.json` is at `w10a-deploy/evidence/casper-work/` (pinned sha `9beebe04…`);
   the REPORT's cited `w22a-exact-bisect/work/` path does not exist on venus.
6. Scoring bridge (`w23b-meta-convert.py`) because multi metas differ from kl_capture's;
   multi-row chunks refused until a real window shows the engine's row layout.

## What remains unproven / not attempted

- **No live-service test of the window** (no card granted): probe gate, registration poll,
  deck-B 4-session epoch behaviour, engine chunking of >prefill submissions, and the
  restore-verify run are all `not_attempted` — they are the window itself. Claim class:
  `tested` (venus selftests + stage-check + negative test) for the tooling; `unsupported`
  for any live-window behaviour.
- The multi tool's event-chain validation is proven against the SDK-documented stream shape
  and W20-D's recorded stream, not against a live 4-session epoch (no such stream exists yet).
- Row layout of a 4-span epoch response (1 vs k rows) is unknown until the window runs;
  the dedupe/convert tools refuse rather than guess.

## Friction

Unclear directions: W22-B §3.2's kl_capture append arithmetic is wrong for the tool it names
(see deviation 2) — the ladder should name the mechanism per arm, not assume kl_capture fits.
Surprising defaults: the REPORT's rule-4 bound was presented as settled but is refutable by
its own example; pre-registration prose needs the same measurement discipline as the numbers.
Missing tooling: nothing blocking — but a live 4-session epoch response sample would settle
the multi-row chunk question that two tools now have to refuse.