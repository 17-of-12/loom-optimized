# REPORT — Lane W19-A: card window executing the W18-D two-arm KL closure (534f6e73 vs 113c95b7)

W19-A (implement-qwen4), 2026-12-16. Executes the pre-registered W18-D window
(`../w18d-kl-twoarm/{PLAN.md,RUN-SHEET.md}`) on casper GPU 1. **Verdict: PASS** — the docs/23 L2 rung
is closed for the deployed pair at the pre-registered scope; ledger row 20's named deviation is
closed by ledger row 22 (lean-kernel commit `0f01bf7`). Claim class `tested`, n = 1 position.

## 1. Preflight (all shas verified before any mutation; `records/preflight-venus-20261216.json`)

Venus side — capture packages `tmp/w18d-20261217/pkg-kl-{A,B}` (12 files hashed): arm A llm
`8a0dc174…`, arm B llm `9e5c760f…`; five support files byte-identical between arms
(storage `5ca4b9c6…`, prepare `aa8d5185…`, control `3d9ac16a…`, service `b1c75c8e…`[`…66c75…`],
model.json `ea19784b…`). Scripts: probe `6a743635…`, capture `b4a003df…`, ids `b43011dc…` (103),
npz `ab319690…`, poll `06a41442…`, scorer `60448f59…`, deck `5a2d7b11…`, patcher `2a7fba05…`
(d2edf75). Source arms: `113c95b7…` (step0-pristine) and `534f6e73…` (two local copies agree).

Casper read-back 19:53Z: unit active; all six package files at production pins (llm `534f6e73…`,
prepare `3a111c8a…`, control `ebe653e0…`, service `a390abcf…`, storage `5133094f…`, model.json
`00c66e64…`); live deck `7581042b…` (draft0); drop-ins `10-variant.conf` `7c5804bf…` +
`20-stop-timeout.conf` `4aa49897…`; `/v1/models` = `inkling-4x192k-agent` registration ready;
GPU-1 page faults 85; MainPID 2694861, NRestarts 0. W18-A post-deploy pins
(`w18a-deck-deploy/evidence/casper-work/deploy_receipt.json`) matched item-for-item.

## 2. Two defects in the W18-D execution artifacts (first time the driver ever ran)

1. **RUN-SHEET §2 staging source**: it stages capture-package support files from
   `tmp/w15a/pkg-base`, which carries the PRODUCTION pre-patch pins, while the driver's
   `install_arm()` checks them against the POST-patch `PIN_KL_SUPPORT` — as written it fails closed
   at arm-a install with production already stopped. Fix: staged all six files per arm from the
   built capture packages (12 files hashed, all match §0 pins).
2. **Driver pin off by one character**: `window_w18d.sh` `PIN_KL_SUPPORT` service.loom pin read
   `b1c75c8e73e247da31266c74…` (offset 23 = `4`); the actual capture-package service.loom —
   identical in pkg-kl-A/B (`cmp`), equal to the W18-D evidence-log value, and equal to the support
   file W15-A served (`w15a preflight.json` stage_pins) — is `…66c75…` (offset 23 = `5`). The first
   arm-a attempt **failed closed** at 19:55Z before any serve (production package mixed for ~2.5 min;
   no arm was ever served on it). Fix applied to the as-run copy only via
   `bin/w19a-fix-driver-pin.py` (refuses unless the wrong token occurs exactly once; corrected pin
   re-checked against both staged files' hashlib shas): driver sha `f3c18603…` → `3f284b65…`.
   A byte-level audit of **all 18 driver pins** found this to be the only mismatch. The W18-D tree's
   copy was left untouched (pre-registration record); the defect is filed as a finding.

This is the sha-mangling trap W18-D's own REPORT warned about — rendered tool output showed `…6c74…`
for a file whose true sha is `…6c75…`; only byte-level extraction (python hashlib / on-host bash
comparison) caught it.

## 3. Captures (window TS `20261216T195444Z`; card occupancy ≈ 3.2 min of ≤ 90)

Timeline (UTC): preflight ok 19:54:53 → arm-a first attempt failed closed 19:55 → fix → arm-a ok
19:57:27 (probe + A1) → arm-b ok 19:57:50 (probe + B1 + cold restart + B2) → restore verified
19:58:05. Probes on both arms: `PROBE OK: 1 row(s), 800256 B each, pad 0x80644000 x6, body NaN 0,
inf 0, finite 200058/200058` (identical to W15-A's recorded probe).

| rep | arm | row sha256 (800,256 B, position 102) |
|---|---|---|
| A1 | A = 113c95b7 + kl patch (reference) | `588ca82f5cd7a9e5a47bd71b07fe570f0d16b0301d72b6ad23e6f9fdb2eaa858` |
| B1 | B = 534f6e73 + kl patch (deployed candidate) | `588ca82f5cd7a9e5a47bd71b07fe570f0d16b0301d72b6ad23e6f9fdb2eaa858` |
| B2 | B, cold restart | `588ca82f5cd7a9e5a47bd71b07fe570f0d16b0301d72b6ad23e6f9fdb2eaa858` |

All three byte-identical — and equal to W15-A's 3-rep A-vs-A floor row (same sha): the reference arm
reproduces byte-for-byte the row W15-A measured on the candidate alone.

## 4. Scoring + verdict (pinned scorer `60448f59…`, venus)

```
A-vs-B:  positions 1  depth 102..102
  full-vocab KL      mean 0.000000  p95 0.000000  max 0.000000
  trunc KL (llama.cpp rule) mean 0.000000  p95 0.000000  min 0.000000
  same top token     100.000%   (1/1)
  RMS delta p        0.000%   med 0.0000%  99.9pct 0.000%
B-vs-B:  positions 1  depth 102..102
  full-vocab KL      mean 0.000000  p95 0.000000  max 0.000000   (floor)
  same top token     100.000%   (1/1)
```

Verdict per the frozen rule (`w18d PLAN §5`): **C1 floor PASS** (B1/B2 byte-identical, KL 0.000000),
then **PASS**: KL mean 0.000000 AND top-1 100.000 % AND `row_sha(A) == row_sha(B)` (strong form:
identical bytes). `records/{kl-stats-A-vs-B.txt,kl-stats-B-vs-B-floor.txt,kl-rep-shas-venus.txt,
w19a-kl-verdict-20261216.json}`. Scope: depth 102, plain_qa, one position, one window — closes the
deviation only there; not a distribution-level claim at other depths.

## 5. Ledger + gates (lean-kernel)

- AGENTS.md §1 checked in **both** trees: no deviation note there; the deviation lives in ledger row
  20's GATE HONESTY text, and row 22 closes it. No AGENTS edit made.
- Row 22 committed `0f01bf7` (docs/34 only). Exemption commit `879e9cf` (doc-staleness-allow.txt:
  `scan_score.py`, an external loom-optimized token in another lane's uncommitted docs/50 row — the
  file's presence verified; the tool's own suggested remedy).
- Gates: `deploy-ledger-check.sh` RC=0 (live llm/prepare match anchors; serving config + APU anchor
  match); `doc-staleness-check.sh` PASS (52 exemptions, fail=0); `docs-index.py --check` OK — regen
  produced **zero diff** (docs/34 committer date same-day as row 21's), so no INDEX commit was
  needed; `cpu-only-check.sh` → **GATE: PASS_PUBLIC** (33 sections, 32 PASS, 1 SKIP = redaction,
  the public-tree set; receipt `evidence/gate-receipt-20261216.json`, log
  `evidence/cpu-only-check-20261216.log`).

## 6. Restore (driver-verified + independent venus-side read-back)

Driver restore phase 19:58:05: six files from the window's own preflight backups, pins re-verified,
drop-in dir diff clean, daemon-reload, start, registration ready, completion 8 tokens. Independent
`bin/w19a-restore-verify.sh` (byte-level comparisons on the host): all six package pins OK; deck
`7581042b…` (draft0); drop-in dir exactly `10-variant.conf` (`7c5804bf…`) + `20-stop-timeout.conf`
(`4aa49897…`); no stray `.new`; unit active (MainPID 2694861 → 2703292, NRestarts 0);
`/v1/models` = `inkling-4x192k-agent`, registration ready; needle `17 x 23` → `391` (finish stop,
50 tokens, cached 0 — first attempt at max_tokens=16 spent the budget on reasoning_content,
re-run at 256; recorded in the verdict record); GPU-1 page faults **85 → 85** (delta 0);
`loom-serve-qwen35` untouched (inactive/disabled). All W18-A post-deploy pins re-verified.

## 7. What this window does NOT prove

Distribution equivalence at any depth other than position 102; anything ≥ 8,192 (instrument limit);
anything about the drafter path (sequence deck, no drafting); performance; the W4-B §4 executed
buffer oracle (still not run — optional hardening).

## Friction

Unclear directions: none — the brief, PLAN and RUN-SHEET were consistent except the two execution
defects in §2 (resolved by faithful equivalent steps, both recorded).
Surprising defaults: the W18-D driver's one-character pin error survived `bash -n` and the whole
pre-registration because the driver had never been executed — first-run pin defects are invisible
until a card window; rendered tool output actively mangles sha characters (here `5`→`4`), so any
pin transcription must be byte-level verified, which is exactly what caught it.
Missing tooling: a driver-phase smoke test that runs `install_arm`'s pin comparisons against staged
files without serving (would have caught defect 2 on venus, minutes before the window, instead of
with production down on the card).

## Pre-existing findings (max 5)

1. `w18d-kl-twoarm/bin/window_w18d.sh` (committed tree copy, sha `f3c18603…`) still carries the
   wrong service.loom support pin (`…66c74…`); the corrected as-run copy is
   `w19a-kl-window/evidence/casper-work/window_w18d.sh.as-run` (`3f284b65…`). Any future re-run of
   the W18-D driver as-committed fails closed the same way. — state: open, recorded here.
2. RUN-SHEET §2's staging commands (pkg-base support files) contradict the driver's post-patch
   support pins — same tree, same file. — state: open, recorded here.
3. `docs/50-OPEN-ITEMS.md:255` (another lane's uncommitted +55 lines) referenced `scan_score.py`
   bare, failing the core doc-staleness gate; unblocked with a narrow allow-list exemption
   (`879e9cf`). The docs/50 lines themselves remain uncommitted by their owner. — state: gate green,
   owner's commit pending.
4. A process still LISTENs on casper `:8081` although `loom-serve-qwen35` is inactive+disabled
   (ledger records the unit dead since 2026-12-04). Not ours; untouched; the socket's owner was not
   identified (out of scope). — state: observed, unexplained.
5. The window driver's per-rep poll logs share one filename (`poll-<model>-<TS>.log`), so arm-b's
   restart poll overwrote arm-a's and B1's poll logs; registration success is still evidenced by
   driver.log timestamps + successful captures. — state: cosmetic evidence gap, recorded.