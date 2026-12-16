# W12-A — expert-id tap card window on casper (measure E)

Lane: W12-A (implement-qwen4). Date: 2026-12-16. Host: casper GPU 1, unit `loom-serve-gfx12`.
Records: `records/w12a-window-run.json`, `records/w12a-e-numbers.json`,
`records/w12a-parser-fixes.json`, `records/w12a-preexisting-findings.json`.
Evidence: `work/casper-evidence/` (pulled from casper; shas in the run record). No commit made
(controller commits).

## What I was asked

Run the W11-B pre-registered expert-id tap plan (`w11b-expert-tap/PLAN.md`) as a card window on
casper and produce measure E (distinct experts per MoE visit) with the raw ids committed. Restore
production (program `534f6e73…`) READY with a real completion. Bounded probe rule: two failed probe
attempts → stop and restore.

## What I did

1. **Rehearsed everything on venus first**: patcher against the pinned bases (outputs match the
   W11-B pins for llm/storage/prepare), service/model assembler, capture/analyze scripts
   (synthetic-row unit tests), driver (`bash -n`, `py_compile`).
2. **Four window attempts.** Runs 1–3 died at tap-arm registration; each rejection is verbatim in
   `records/w12a-parser-fixes.json` (FIX-1..5). All five fixes are fail-closed (sha-pinned), and
   FIX-5 is a **pre-existing W11-B defect** (their `control.expert-tap.loom` pin `9537d2c5…`
   contains a literal `\g<lead>` — a `re.sub` lambda replacement that never expanded the group
   reference; the pin was never parsed by any binary). Fixed in the lane copy only
   (patcher `01c666ed…`, control `13cd2435…`); the W11-B tree was not touched.
3. **Dry-run proof before run 4**: the fixed package registered READY on `127.0.0.1:8405` with
   production still holding GPU 1 — `registration ready, commands=92 kernels=1591 errors=0` in
   45 s; production untouched (page faults 87 before/after).
4. **Run 4 (the window)**: `run_w12a.sh` (`066e34c7…`) — P0 pins → P1 pre-generation on production
   (4×33k, 256 tok, T=0, cached=0, wall 37.1 s) → P1b re-tokenize (teacher `a11ce8ca…`) → P2
   backup + scratch tap package (live package never modified) → P3 stop → P4 tap arm READY in 5 s →
   P5 probe (attempt 1 OK) → P6 capture 4 sessions → determinism replay → P7 restore. Window wall
   03:04:19Z → 03:06:23Z = **2 m 04 s** (budget ~25 min).
5. **Pulled all evidence** to `work/casper-evidence/` (23 MB) and ran the corrected E analysis
   (`bin/analyze_e2.py`).

## What I measured

**Probe (plan Step 6, probe-corrected; the plan's 512-tok-append probe cannot pass by design —
the tap is silent on prefill, t≥64 takes the gemm branch).** Attempt 1, 6 s:
512-tok prefill row magic 4 (channel proof), then a single-token decode append carrying
**magic `0x54505845` ('EXPT'), t=1, visits=48, valid** (`probe-attempt1.json` sha `ad194997…`).

**Capture**: 1016 decode rows (4 sessions × 254 steps), each 8192 B, ids in [0,128); raw integrity
ok (`raw_bytes == rows × 8192`, raw sha `02064579…`). 45 s for all four sessions.

**Determinism**: session 0 re-driven in a fresh session — **254/254 steps byte-identical ids**
(`replay.jsonl` sha `2621b645…`). tested, scope: t=1 appends at 33k context.

**E numbers** (authoritative: `capture/E-report-corrected.json` sha `a4e9c423…`):

| metric | value | scope |
|---|---|---|
| A workload footprint / visit | 104.07 / 128 (gu), 111.5 / 128 (q8) | 8128 draws/visit, whole workload |
| B t=4 approximation E_v / visit | 18.93 / 32 (gu), 19.56 / 32 (q8) | per step index, 4 sessions unioned (PLAN caveat a) |
| B cache-served fraction | **0.4084 (gu), 0.4055 (total)** | distinct 2.93 GB/step vs issued t4 4.93 GB |
| C cross-step reuse, t=1 | 0.4388 (gu), 0.3987 (q8) | same-visit previous-step overlap |
| D within-visit ties, t=1 | **0 / 48,768 visit slots** | top-8 never ties at t=1 |

The first analysis (`analyze_e.py`, `E-report.json` sha `6ab34f56…`) had a scope mismatch in its
"pooled" section (workload footprint compared to per-step issued volume → −2.25); caught
pre-publication, superseded by `analyze_e2.py`, flagged in both records.

**Restore**: production back on program `534f6e73…`, drop-in dir `[10-variant.conf
20-stop-timeout.conf]`, unit active, model `inkling-4x192k-agent`, real completion
(`'The user asks for exactly one word: ready. Need comply. Final'`), GPU page faults **87 before
and 87 after** — zero tap-induced faults. Receipt `restore_receipt.json` sha `e9cc286a…`
(stop_reason "window completed"); independently re-verified from venus after the window.

## What I conclude

- **tested**: the W11-B tap package serves and captures on casper once FIX-1..5 are applied; the
  EXPT row format matches the plan (magic/t/48 visits/ids<128) and is deterministic across
  sessions at 33k context.
- **tested (approximation)**: a hypothetical concurrent t=4 step would touch ~19 of 32 expert
  slots per visit as distinct weights → **~40.6% of the 4.2 GB gu issue volume is intra-step
  duplicates** a step-level cache could serve, *if* the gemm access pattern lets duplicates hit —
  that last condition is not measured here. Single-stream t=1 shows ~44% cross-step reuse per
  visit, consistent in magnitude.
- **tested**: production is restored and healthy; the live package was never modified (scratch
  package + second drop-in, the dispatch-authorized deviation).

## What I could not determine

- A **real concurrent t=4 step**: the window deck served `max_sessions 1`, t=1 appends only; B is
  an approximation (different prompts at the same step index), not a t=4 measurement.
- Whether the ~40% duplicate fraction translates to real HBM-traffic savings (kernel access
  pattern / cache hierarchy unmeasured).
- Tap behaviour at t>1 and t≥64 (gemm branch) — not attempted; out of this window's scope.
- Whether the W11-B llm/storage/prepare pins would *also* have failed had control.loom parsed —
  run 4 served all five files successfully, so they parse; but W11-B never linked the package,
  so their build receipt covers the kernel only (finding 1).

## Friction

Unclear directions: the PLAN's Step-6 probe (512-tok append → magic row) is unpassable by design
(tap silent on prefill); I executed the plan's intent (bounded, two attempts) with a corrected
two-part probe and recorded both parts. The dispatch did not say which deck fields kind
`sequence` accepts — cost three aborted runs to learn empirically (finding 3).
Surprising defaults: the serve `{"event":"ready"}` log line means socket-bind, not model
registration — runs 1–3 emitted it while registration was failing (finding 2); the W11-B patcher
shipped a pin that no binary can parse and its lane report's build receipt did not catch it
(finding 1); `pkill` is banned on casper (fleet guard intercepts it — good rule, first surprise).
Missing tooling: no in-repo doc lists accepted deck/model.json fields per service kind;
`registration_poll.py` + a port-8405 dry-run were the only ways to iterate on registration
cheaply (the dry-run loop cost ~45 s/iteration and saved a window each time).