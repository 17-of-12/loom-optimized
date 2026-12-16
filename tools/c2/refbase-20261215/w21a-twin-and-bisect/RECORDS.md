# W21-A records index (lane implement-qwen4, 2026-12-16)

This lane wrote no records of its own under this directory except this index + REPORT.md;
the runners wrote theirs where their sheets put them:

## Window 1 — fp8-twin KL closure (W20-D runner)
- `../w20d-twin-kl-window/records/w20d-kl-verdict-20261216.json` — verdict FAIL, instrument
  identity, scorer outputs verbatim, restore receipts (sha `647e8c7294854580…`)
- `../w20d-twin-kl-window/records/kl-stats-{C1-vs-C2-floor,Bfp8-vs-Cf16,Cf16-vs-Bfp8-rev}.txt`
- `../w20d-twin-kl-window/records/kl-rep-shas-venus.txt`
- `../w20d-twin-kl-window/records/casper-window/` — driver.log, preflight.json,
  restore-completion.json, poll-*.log, kl-*.log, ddir before/after, meta jsons
- `../w20d-twin-kl-window/work/{B1,C1,C2}.bin` + `*.meta.json` — the captured rows
  (800,256 B, position 102; row shas: B1 `588ca82f…` = W19-A expectation, C1 == C2 `7f81b1b9…`)
- casper-side window dir: `/home/austinsr/w20d-20261216T215756Z` (backups + arm stages left in place)

## Window 2 — determinism depth bisect
- `../w21a-depth-bisect/PLAN.md` — pre-registration, frozen before any round (`be7f8ebc…`)
- `../w21a-depth-bisect/records/w21a-depth-verdict-20261216.json` — per-depth results, boundary
  verdict, prompt-cut method, power notes (sha `3125e34e…`)
- `../w21a-depth-bisect/records/w21a-depth-fingerprints.json` + `w21a-depth-table.md`
- `../w21a-depth-bisect/records/casper-scan/` — 30 round JSONs (`<depth>/bd_*.json`, full texts)
  + `pin-<depth>/{prompts.json,offsets.json}` (the cuts + probe receipts)
- `../w21a-depth-bisect/records/casper-records/` — scan-*.json/.txt, fp-gate-33390.txt,
  scan-prompt-shas.txt, preflight.json, pins-after.txt, restore-verify.txt
- `../w21a-depth-bisect/records/casper-log/` — driver.log, scan-probe-*.log, bd_*.log, poll-*.log
- `../w21a-depth-bisect/records/attempt1-probe-defect/` — the dead first launch (PROBE_ERROR)
- `../w21a-depth-bisect/bin/w21a-depth-driver.sh` (as-run sha `eaf5ec7e…`), `bin/w21a_fp_table.py`
- casper-side window dir: `/home/austinsr/w21a-20261216T220536Z`

## Production end state (both windows)
`/opt/loom/Inkling-2-Mini-fp8kv` six pins + live deck unchanged (window 1 swapped them per arm and
restored; window 2 never swapped); `w20d-restore-verify.sh` VERIFY_FAILS=0 after each window;
final venus read-back in REPORT.md §Restore.