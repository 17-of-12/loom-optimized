# W15-A report — records-row receipts + docs/23 L1/L2 on deployed 534f6e73 (casper, gfx12)

Lane W15-A, 2026-12-16. Card window on casper GPU 1 (loom-serve-gfx12, :8402), only lane on casper
this round; no git commit. Casper dir `/home/austinsr/w15a-20261216T141656Z`; records under
`tools/c2/refbase-20261215/w15a-gates-window/records/` (+ `evidence/`, manifest 77 files).

## Prep (card-free, venus)

- Records tap from the deployed monolith via `bin/mkw15a_tap.py` (fail-closed anchors; base pins
  re-read from the live host): 5 program files + model.json, variant `w15a-tap-seq`. Two patcher
  bugs fixed pre-window (detail: finding 4): a leaked `\g<lead>` backreference in control.loom —
  first deploy attempt died on it, production restored before any measurement — and a probe gate
  grepping a string the decoder never prints. `bin/compile_tap.sh` (SDK 0.3.0, gfx1201): root
  compile + `loom-link` gate on the T package rc=0 (3.2 MB materialized; same gate passed on
  pristine base). L1 fixtures via `bin/gen_fixtures_w15a.py`/`run_emu_w15a.sh`/`verify_fixtures_w15a.py`.
  l2battery selftest (task-required first):
  `evidence/l2battery-selftest-20261216.log`, **148 OK, SELFTEST: PASS**, sha256 `7b688261…8657`.

## Receipts (live tap, H-A rotation)

`bin/w15a_ha.py`: 4 sessions on the T arm — D (oversize probe + follow-up), A (66×512 appends +
completion), B (same, second slot), C (66 + 5 tail); 207 appends, 0 refused. Receipts in
`records/w15a-receipts.json` + `A/B/C/D.jsonl`.

- **R1 zero-fill**: `cov` zero in all 207 span dumps; rows 0..3 all actively published (map words
  nonzero); first publishes (D,0)→(A,0) in run order.
- **R2 rotation**: A/B/C rows never change write origin (pure appends; `write_changes: []`,
  `read_ne_write_appends: []` ×3). One rotation-like event: D's +8 follow-up re-published its row
  with a new write origin (33997100032 → 34171330048, R2.D).
- **R3 fork-record ordering (closes W12-B open item)**: over 207 spans — `at_fork` 5 (all
  first-publish spans, start=0=fork; no continuation span), **`diff_slot` 0/207** (read==write
  everywhere), `legacy_triple` fires 0, `need_widened` fires 0, `cov_nonzero` 0. B's first
  continuation publish: `fork: 0, at_fork: false, diff_slot: false`.
- **Determinism decision**: the host-first ordering W12-B worried about (write_slot raised before
  the parent exists ⇒ diff_slot true) is **not observed**: no span carries read≠write, fork word is
  0 at continuation publishes. Neither the shipped gate (`nz_start & at_fork & diff_slot`) nor
  W11-A's widened gate has trigger surface here; W11-A stays a NO-OP (host writes no records[2],
  R1 concurs). Scope: sequence-append traffic ≤33K; generation-time fork_copy not exercised by the
  sequence endpoint — out of scope.

## L1/L2 (docs/23 ladder, `lean-kernel/docs/23`)

- **L1 (kernel oracle)** — tap kernel `g_ink_records_tap` on the bridge oracle, 3 fixtures,
  byte-exact (`evidence/l1-emu-verify-20261216.log`, `ALL FIXTURES PASS`, sha256 `58a934fb…64f`):
  tap-basic (header + continuation + legacy-fork span + inactive span + table), tap-cap16 (17→16
  dumped, cap holds), tap-rowgate (row ≥4 → gate −1×7, table unaffected). Grids [3,1,1]/[17,1,1]/[1,1,1], block [128,1,1]. `proved_symbolic` at the emulator
  rung (gfx1201_r9700 preset), scope = the 3 fixtures.
- **L2 (full-vocab KL)** — kl-patched package K (deployed base + `inkling/bin/kl-patch-seq.py`
  hunks, 16 anchors exactly once) as `w15a-kl-seq`; probe: 1 row × 800256 B, body 200058/200058
  finite, pad `0x80644000`×6 (`records/kl-probe-fixed.log`). Sentinel is **0x80644000, not −inf**:
  measured in the kl lane's strix-play capture (`inkling/work/kl/rows.pkl`, 12 ctx × 128 depths) and
  reproduced live on casper (my first gate expected −inf and refused a correct row —
  `records/kl-probe-attempt1.log`; fail-closed worked, fixed with the measurement). A-vs-A floor,  depth 102, plain_qa 103 tokens, chunk 102, 3 cold-restart reps: bins byte-identical (sha256
  `588ca82f…2eaa858` ×3, `records/kl-rep-shas.txt`); `records/kl-stats-AA-floor.txt`: full-vocab
  KL **0.000000** all 3 pairs (pinned `inkling/tools/kl-stats.py`). Body softcap-consistent (all
  within ±30, max 28.42). Which region the host streams (capture-tail select output vs the raw
  logits region — whose padded-weight columns give exactly this constant pad) is **unsupported**;
  the sentinel is stable across both hosts and all depths either way.
- **Not run, stated**: reference-vs-candidate L2 impossible this window — only one arm exists (T
  dumps records rows not logits; W11-A is a records-gate NO-OP; no candidate logits package).
  tool_call corpus (1,099 tokens) unusable at depth ≥4,090 (W15-B extending it) — depth 102
  plain_qa only, as directed. Scoring via pinned kl-stats.py (l2battery reproduces the formula,
  selftest D5 verifies); l2battery's registered cells target W8-C Port A packages — selftest-only.

## Fingerprint control

32 salted fresh-restart rounds, 33K prompts, draft0 deck (pin `50b7453c…`), unmodified production
program restored first (pins re-verified). Gate `w11a-determinism-a/bin/fingerprint_gate.py` over
`records/fingerprint-rounds/` (32 files). Result (`records/fingerprint-verdict.txt`):
**rounds: 32, valid: 32, invalid: 0, distinct fingerprints: 14 — VERDICT: FAIL, defect persists
(>= 2)**; positive control behaves as registered (W11-A baseline: 34 rounds / repertoire {4,3,3,4} /
agreement 5.9%). `tested`; scope = 32 rounds × 4 sessions × 256 new tokens at 33K, temp 0 seed 7.

## S1 (W11-A artifact no-regression)

Short-context equivalence gate (`evidence/s1-ab-compare-20261216.txt`): 3 fresh-restart rounds per
arm, temp 0 seed 7, nsess 4, max_new 64, prompts 1..1024 (`records/s1-rounds/`); S1-A production
program, S1-B W11-A artifact `ff1433ea…` (pin-checked swap). **All 6 rounds × 4 sessions produced
identical completion fingerprints** (per-session content+reasoning sha256 `4a06f06d…`, `a66bf0d3…`,
`7cbec825…`, `87f382ec…`) — artifact is a NO-OP as predicted, **no regression**. The
16-adjacent-pairs-at-4x33K variant was **not_attempted** (budget: fp control alone took ~27 min;
short-context gate is the fallback the task allowed).

## Restore

`window.sh --stop-after restore` (`records/window-stdout-final.log`), re-checked independently
(casper clock 14:59Z): llm.loom `534f6e7353c0544f…` = PIN_LLM, all 6 package files at pin; drop-in
dir exactly `10-variant.conf` + `20-stop-timeout.conf` (diff vs preflight clean); `/v1/models` =
`[inkling-4x192k-agent]`; unit active; real completion (`records/restore-completion.json`, finish
`length`, 8 tokens) plus an independent 64-token probe with genuine reasoning text (W15A-RESTORE-OK).
(The window's check printed `head: ''` — it reads `message.reasoning`, this build emits `message.reasoning_content`; cosmetic.) Timeline (casper): tap 14:25→receipts, kl 14:28 (post probe-fix), prod 14:29→14:56
(fp + S1-A), w11a →14:58 (S1-B), restore 14:59 VERIFIED. Card occupancy ≈ 35 min.

## Friction

Unclear directions:
- kl capture layout is documented as "pad x[200058:200064] = -inf x6" (W13-A REPORT:51;
  `inkling/bin/kl-patch-seq.py`:96-97, whose g_logits_capture does emit a −inf select), but bytes
  captured on BOTH hosts end in 0x80644000 ×6 — a context-independent constant (rows.pkl 12 ctx ×
  128 depths; casper live arm). A gate written from the prose refused a correct row; until the doc
  is corrected, the measured sentinel is the only safe gate.

Surprising defaults:
- Host splits an oversize append (4096 tokens, capacity 512) into 8 separate 512-span epochs, each
  publishing its own record row (D session, `records/D.jsonl`).
- `rows_by_key` in the receipts analyzer is last-write-wins per (model, slot): sessions sharing a
  slot hide each other's rows (R1's cov claim unaffected — iterates all spans).

Missing tooling: none blocking.

## Pre-existing findings (max 5)

1. kl capture pad sentinel is 0x80644000 ×6 (constant, both hosts, all depths) — the −inf claim in
   W13-A REPORT:51 / kl-patch-seq.py:96 does not match captured bytes.
2. Host chunks oversize appends into capacity-sized span epochs (8×512 for a 4096 append).
3. diff_slot never true in 207 spans; fork word 0 at continuation publishes — W12-B's host-first
   ordering not observed.
4. Tooling defects found and fixed this window: patcher `\g<lead>` leak (compile suite covered only
   llm.loom; now all 5 program files parse-checked); H-A unpack bug (2- vs 3-tuple; partial records
   under `records/ha-attempt1/`).