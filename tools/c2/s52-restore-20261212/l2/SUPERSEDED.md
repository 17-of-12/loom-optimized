# SUPERSEDED — do not run this harness

This directory holds a second, independent pre-registration for the S52 LDS-staging window, written
by the lane that reconstructed the patch. **The window of record is
`tools/c2/s52-window-20261212/`** and it is the only one that may be run.

## Why this one loses

| | this harness (`l2/`) | the window of record |
|---|---|---|
| production deck pinned | `$HOME/loom-decks/inkling-apu-pool64.json` | `$HOME/loom-decks/inkling-apu-pool64-d3-rebased.json` (sha `6db07d0a…`) |
| deck matches what the box serves | **no** | yes |
| rehearsed on the box (`--probe-only`, abort test) | no | yes, twice each, restore verified |
| analyzer anti-inversion proof | `gate_spanl1.py --selftest` 14/14 | `analyze.py --selftest` reproduces row 15's published verdict, plus 7 synthetic verdicts |
| load-rehearsal contract (`registration_poll.py`) | not wired | wired in every wait |

A window that pins a deck the service is not running is the C1 plan-v1 defect: the preflight STOPs on
plan/live registration drift, and if it did not, the measurement would describe a different program
set than the deployment. `one loom-serve per device` means only one of these can run at all.

## What is kept, and why

`build_armB.sh` is useful (it assembles an arm-B package and verifies every file other than the
program is byte-identical), and `spanwin.py` is a faithful copy of the proven span window driver. Both
are reference material; `run_window.sh` now exits 3 with this file's message so the harness cannot be
run by accident.
