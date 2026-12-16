# W20-A — determinism ablation window (prefix_cache_capacity 2 vs 0) + H-B fingerprint comparison

Lane W20-A (implement-qwen4), casper GPU 1, 2026-12-16 20:24→21:53 UTC (1 h 29 m). Executed
`w18b-det-ablation-stage/RUN-SHEET.md` (sha `82332e22…`) as amended by `ADDENDUM.md` (`29480871…`)
per `w17c-hb-determinism/PLAN.md`, task order A → B → verdict → H-B → S1 → restore. Driver
`bin/w20a-driver.sh` sha `d9cdc212…` (identical on casper), `$W` = `/home/austinsr/w20a-20261216T202445Z`
(label-only deviation from the sheet's `w18b-`). 102/102 rounds valid, 0 refusals. Records `records/`,
logs `log/`. No git commit (task rule).
## Preflight (all pass, fail-closed)

P1/P2 unit active + model served + sudo -n ok. P3 six package pins == pins (`534f6e73…`, `3a111c8a…`,
`ebe653e0…`, `a390abcf…`, `5133094f…`, `00c66e64…`), backups copied + re-verified. P4 live deck
`7581042b…` expected, backup deck `ab5de9d3…` ok. P5 ddir exactly `10-variant.conf` +
`20-stop-timeout.conf`. P6 13 staged files `sha256sum -c` OK. P7 selftests PASS (6/7/3). P8 drain clear,
111 GiB free. **P9 arm-A deck: `deckA-draft0-7581042b.json`** (draft0, cap 2, live deck); forcing
numbers in `records/preflight.json` before round 1: W15-A's 14-FP baseline ran on a draft0 deck
(ADDENDUM §A); live production is draft0 since 2026-12-16T19:22Z (ledger row 21, trap 45, W17-A
PASS_DRAFT0 16/16, draft2 +2.7 % wall / 0 accepted); RUN-SHEET recommendation. Arm B: matching
`deckB-draft0-cap0.json` (`b7021141…`). Guard checked below: arm A reproduced 14.

## Arms A/B — verdict ELSEWHERE (exit 1), `tested`

32 fresh-restart rounds/arm × 4 sessions × 256 tok at 33,390 prompt tokens, T=0 seed 7, prompts
`9beebe04…`; all rounds valid (prompt_tokens 33390, cached_tokens 0, all-zero confirmed).

| arm | deck | valid | distinct FP | repertoire | modal agreement | gate |
|---|---|---|---|---|---|---|
| A (cap 2) | `7581042b…` draft0 | 32/32 | **14** | [5,4,4,4,3,2,2,2,1,1,1,1,1,1] | 15.6 % | FAIL |
| B (cap 0) | `b7021141…` draft0 | 32/32 | **13** | [5,5,3,3,3,2,2,2,2,2,1,1,1] | 15.6 % | FAIL |

```
armA fingerprint_gate exit 1; armB fingerprint_gate exit 1; ablation_decision exit 1
VERDICT: ELSEWHERE - both arms diverge; the prefix-cache reuse path is exonerated; the defect is
paged-KV / H-B / drafter-side (W16-B Arm A outcome (iii)).
AGREEMENT_OK: scorer per-arm gates == fingerprint_gate exit verdicts
```

- Acceptance guard (W16-B (i)): arm A reproduced the W15-A level exactly — 14 distinct fingerprints.
- Cap-0 honoured: canary after arm-B round 1 `{"cached_tokens_per_probe": [0, 0]}` (second probe 0;
  one-sided by design); telemetry `prefix_cache_endpoints` 0 after round 1; served-deck read-back
  `b7021141…`. No `DECK_REJECTED_CAP0` / `CAP0_NOT_HONOURED`. Timing: arm-A round 1 wall 49 s (gate
  >320 s not approached; W15-A 49.6 s anchor confirmed); all rounds 49–50 s.
- Descriptive: all three repertoires (A, B, H-B) draw on the **same four fingerprint families** —
  leading shas `97381798…`, `6cf3969e…`, `861089a4…`, `dddf3b53…` — similar multiplicities, identical
  15.6 % modal agreement (5/32). Divergence converges on few text attractors regardless of cache
  capacity or program patch.

## H-B arm — patched program FAIL ⇒ patch exonerated as a determinism fix (`tested`)

Program swapped to `0a080d35…` (atomics 2→0, fallback_count 192→0), W10-A mv-pattern, deckA cap 2;
other five files re-verified at pins. 32/32 valid:

```
hb fingerprint_gate exit 1 — rounds: 32  valid: 32  distinct fingerprints: 16
repertoire [5,4,4,3,3,2,2,1,1,1,1,1,1,1,1,1]  (same four leading families as arms A/B)
VERDICT: FAIL - defect persists (>= 2 distinct fingerprints)
```

Pre-registered outcome (PLAN §6) realised: patched arm reproduces the defect at baseline level ⇒ the
W17-C H-B patch is **exonerated as a determinism fix** (stands only as IR-provable schedule-independence
hardening). No replication window required (reserved for the patched-PASS outcome, which did not occur);
H-B *as a mechanism family* stays open — one candidate fix tested, not the family.

## S1 no-regression — PASS (cross-program identity within the window)

3 rounds production program + 3 patched, same deckA, short context (`c8d7752a…`, max_new 64, pmin 1
pmax 1024, cold restart/round). `records/s1-compare.json`: `all_identical: true`; per-session
4-tuples of `sha256(content+NUL+reason)` match exactly between programs in all 3 round pairs, leading
`4a06f06d6ac6…` = W15-A cross-window reference (reference-only per D7). No regression.

## Scan — `not_attempted` (time)

Depth scan (8,183/15,990) + boundary probes not run: at 21:51 UTC (restore done, 1 h 27 m elapsed) the remaining budget could not fit probe search + 32 scan rounds (~35–45 min) within the ~2 h budget; the
scan is descriptive (no verdict consumes it), droppable per PLAN §4. Staged driver `bin/w20a-scan.sh`
sha `8ebcdfb3…` (venus only, never executed).

## Restore — verified (host + independent read-back from venus)

Drop-ins removed, `llm.loom` restored from backup (`534f6e73…`, mv-pattern), six pins re-verified,
ddir diff clean, live deck untouched (`7581042b…`), registration ready; 8-token probe (`length`, 8 tok,
`records/restore-completion.json`) and 64-token probe (`length`, 64 tok, `records/restore-64tok.json`).
Independent from venus afterwards:

```
534f6e7353c0… llm.loom | 3a111c8a5efd… prepare | ebe653e0ea88… control | a390abcfc00a… service
5133094f7abd… storage  | 00c66e6404d2… model.json | 7581042bd1cf… live deck   [all == pins]
active; ddir = 10-variant.conf, 20-stop-timeout.conf; :8402 LISTEN
/v1/models from venus: id inkling-4x192k-agent, registration ready
completion from venus: finish length, 16 tokens, reasoning_content non-empty
page faults: 85 in dmesg, newest 2026-11-28T07:10Z (kernel-ts 3,416,187), ≈18.6 d pre-window;
  window spanned kernel-ts ≈ 5,019,352–5,024,255 ⇒ 0 page faults during the window
```

## Pre-registered rule wording — interpretations (no rule changes)

1. RUN-SHEET §4.2 "telemetry prefix-cache capacity == 0": `/metrics` has no configured-capacity gauge,
   only `prefix_cache_endpoints`. Interpreted as deck-sha read-back (cap 0 in file) + gauge 0 after
   round 1 + canary deciding; both passed.
2. RUN-SHEET §2 refused rounds "do not count toward 32": resume-until-32-summaries, 40-attempt cap,
   6-attempt/0-success streak stop (no refusal occurred). PLAN §4 gate is arm-A-round-1 only; arm-B
   round 1 timed (50 s), recorded, not gated; canary = after first successful round (no refusals).
   Label-only deviations: `$W` prefix `w20a-`, drop-ins `30-w20a-*` (restore diffs the pre-window list).

## Friction
Unclear directions: RUN-SHEET §4.2 names a telemetry gauge ("prefix-cache capacity") the 0.3.0 `/metrics`
does not expose — only `prefix_cache_endpoints`; interpreted as above, no rule changed.
Surprising defaults: none — W15-A's drop-in pattern, pins and 49.6 s/round anchor transferred verbatim.
Missing tooling: no `/metrics` gauge for a *configured* prefix-cache capacity — cap-0 honouring needs
the canary + endpoints-gauge proxy instead of a direct field read.

## Pre-existing findings
- No configured-capacity gauge for prefix_cache in `/metrics` (only `prefix_cache_endpoints`) — casper
  `:8402/metrics` — state: worked around via canary + post-round gauge this window.
- Round summaries carry `content == ""`, text in `reason` (reasoning_content build) — fingerprints are
  reason-driven; benign for the gate (hashes both), but "content divergence" wording must say `reason`.
- 85 pre-window amdgpu gfxhub page faults on 0000:64:00.0 in casper dmesg (newest 2026-11-28T07:10Z) —
  state: pre-existing, none during this window, unattributed.
- Live `/v1/models` reports `reasoning: true, default_reasoning_level: high` while W20-A rounds passed
  no reasoning_level — the 256-token budget goes to reasoning+content jointly; cross-window comparisons
  must pin the same field or its absence.