# REPORT — apu-d3pool-residency-20261208 (drafter pool-residency gate, trap 45)

**Registered** 2026-12-08T01:48:07Z, `PREREGISTRATION.md` sha256 `235468d7cfc94e02…` (amend chain = §10 of that file). **Host** strix-play / gfx1151 / `austinsr@192.168.6.143`, units `loom-serve-apu`, `loom-pool-guard-apu`. **Nothing ran against the card or the service in this lane** — no restart, no deck change, no burst; `gate` ran only against the simulated host states in `synth/`.

**Subject (file / field / value, not only a hash):** serve `/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json` (`6db07d0a…`) instead of the live `/home/austinsr/loom-decks/inkling-apu-pool64.json` (`890fbb84…`); the changed field is `draft_depth: 0 → 3` (valid 0..7, `prepare.loom:95`); program `c8ab834b…` unchanged. Route: the registered tool `/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh` (`b6e14985…`).

## Files
| file | role |
|---|---|
| `PREREGISTRATION.md` | the rule: hypothesis, 15 registered gate checks, thresholds **with derivations**, full measurement spec, backup/restore contract, void conditions, verdict precedence, amendments |
| `analyze.py` | the single judge: reads the registration, executes the seven R-expressions, prints WIN / REFUSE / VOID; `--selftest`, `--write-synthetics`, `<summary.json> [--json]` |
| `driver.py` | `gate` / `run` / `run --dry-run` / `analyze --attempt` / `selftest`; imports `analyze` instead of duplicating it; registers the restore before the serve (trap 29) |
| `synth/` | `win.json`, `blowout.json`, `contaminated.json` (generated summaries) + `host-quiet.json`, `host-busy.json` (generated gate states) |
| `results/SYNTHETIC/` | seeded result directory (`summary.json` + the `analysis.txt` that `driver.py analyze` wrote) |
| `docs/DRY-RUN-OUTPUTS.md` | 12 sections — every acceptance command, its exit code, its full stdout |

## Verification (every command run once; full stdout in `docs/DRY-RUN-OUTPUTS.md`)
| command | exit | result |
|---|---|---|
| `python3 -m py_compile analyze.py driver.py` | 0 | OK (python 3.12) |
| `python3 analyze.py --selftest` | 0 | 26 checks ALL PASS — incl. "no mean/average/median anywhere" (trap 20), all 13 verdict paths reachable, 7 thresholds ↔ 7 derivations |
| `python3 analyze.py --dry-run` | 0 | WIN / REFUSE(RR1) / VOID(V3), each traceable to its rule |
| `python3 driver.py --help` · `run --dry-run` | 0 · 0 | subcommands listed; 7 numbered steps with full command strings, per-step timeouts, artefacts, cost, abort-safety |
| `gate --state synth/host-quiet.json` · `--state synth/host-busy.json` · `--json` | 0 · **1** · **1** | PASS (the 15-row registered table) · REFUSE `QUIET`: foreign peer `192.168.6.152` · the same gate as one JSON document |
| `PG_STATE=synth/host-busy.json … gate` · `PG_SS='…192.168.6.152:44120' …` | 1 · 1 | the env-override simulations the acceptance names |
| `python3 driver.py selftest` · `analyze --attempt SYNTHETIC` | 0 · 0 | regenerates `synth/`, gates both states, prints the plan, runs the analyzer suite · WIN, writes `results/SYNTHETIC/analysis.txt` |
Ancestor acceptance (`tools/c2/apu-rebase-l2-20261207/REPORT.md` §11) and the four Amend-1 defects are walked line by line in `docs/DRY-RUN-OUTPUTS.md`: F1 (4 checks vs 2 registered fields) → one 15-entry registry shared by both files via `analyze.check_row` / `driver.gate_document`; F2 (a shell transcript of the analyzer) → `driver.py` imports `analyze.py` and never recomputes a number; F3 (reused attempt dir) → `<UTC-stamp>-<6hex>` runids + `results/LATEST` + atomic writes; F4 (truncated command) → the plan prints the same command string `serve()` executes.

## Run this when
`cd /home/user/projects/loom-optimized/tools/c2/apu-d3pool-residency-20261208 && python3 driver.py run` — ~12-20 min wall (two `serve_deck.sh` calls recorded at 14.5 s / 14.9 s; two 4×60K bursts at ~171 s each from the recorded 352 tok/s prefill rate), registered ceiling 120 min, past which the run is VOID (V5). It needs the box reachable from the controller only on :8402, both registered units active, exactly one `loom-serve` process, the d0/d3 decks and the program matching their pins, and headroom in the swap-backed pool. If `gate` refuses, do not force it: wait for peers to drain (or declare the controller's address as `controller_peer`), resolve a pin mismatch per `PREREGISTRATION.md` §9, then run. Ctrl-C at any point — the restore is registered before the serve and `serve_deck.sh` reverts its own backups on failure.

## Friction
Unclear directions: "deck overlay setting `draft_depth 3`" vs the real serve route — the ancestor runs `serve_deck.sh <deck.json> <model-id> <memory_bytes>`, so there is no overlay file to edit; I registered the real deck paths + shas and the tool, and printed the exact command instead of describing an overlay. Surprising defaults: `evaluate(summary, reg)` accepted a `None` registration sha, printing `rule_sha256: null` verdicts the harness still passed (6 fixtures were judged against a null sha before the fix); `gate --json` also ignored the flag and re-printed the table. Both now resolve/emit one documented object. Missing tooling: no off-box way to seed a result directory — added `analyze.py --write-synthetics`, `driver.py selftest` (regenerates `synth/` from the registration so no hash is hand-typed) and the `--state`/`PG_STATE`/`--ss`/`PG_SS` gate simulations. ~6 turns went to reconciling two divergent versions of `analyze.py`/`driver.py` on the shared NFS tree (row-builder signature, subcommand set, plan layout).

## Pre-existing findings
- `tools/c2/apu-d3pool-residency-20261208/{analyze.py,driver.py}` — two concurrent rewrites of the same pair existed on the NFS tree; row-builder signature, subcommand set and plan layout disagreed.
- The d3 deck `/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json` (`6db07d0a…`) is not a row in `docs/34-DEPLOYMENT-LEDGER.md`, which calls itself the only place a deployment hash is written down.
- `docs/34` pins arm B at `memory_bytes 64gib` while trap 45's retention was measured on a 28 GiB pool (26.8/28 GiB, the 4×192K deck); neither doc says which pool a retention figure was taken against.
- `serve_deck.sh` has no `SV_*`-style namespace isolation (the trap 25 fix exists only for `bin/serve-variant.sh`); the new driver passes only positional args + `PROBE_TIMEOUT`, so it is unaffected.
