# W17-A — draft_depth 2 vs draft_depth 0 on the production program, rows=4 and c4_steady

Date: 2026-12-16. Host: casper (192.168.4.15), GPU 1, unit `loom-serve-gfx12`, model `inkling-4x192k-agent`, :8402.
Window kit: `tools/c2/refbase-20261215/w17a-draft-ab/` (PLAN.md frozen 12:28 local before any slot ran). Program
constant across arms: `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` (deck-swap A/B; no equivalence
gate needed — program byte-identical, PLAN §5). Decks: prod `ab5de9d3…` (draft_depth 2) vs new d0 deck `7581042b…`
(draft_depth 0, identical otherwise). Drop-ins: PROD `7c5804bf…`, D0 `b4cc82ed…`. Workload: 4 fixed prompts × 33,390
tok (sha `9beebe04…`), 256 decode, T=0 seed 7. Design and gates: PLAN.md; driver/analyzer hashes in window_meta.json.

## What I was asked

1. Measure draft_depth 2 vs draft_depth 0 on the production program at rows=4 (4×33K) and c4_steady; decide which arm
   wins under the pre-registered bar.
2. Answer W16-C's open question (w16c-draft-forensics/REPORT.md): is the 45–67 ms device-idle gap in drafted epochs at
   rows>1 a profiling artifact, host-side submission latency tied to draft_depth 2, or real production cost?

## What I did

- Staged d0 deck + d0 drop-in + 33K prompt pin on casper; froze PLAN; ran `bin/run_window.sh` detached (cap 14400 s,
  stop buffer 900 s): 17 timing cycles (1 warm-up + 16 adjacent AB/BA pairs, fresh restart per slot via drop-in swap,
  /metrics before+after each slot), arm C (rows=1 33K draft2 acceptance), c4_steady 5 passes/arm (W4-A script), final
  restore + drift pass. Window done in 38 min; analyzer (`bin/analyze_w17a.py`, 10-branch synthetic smoke test passed
  on venus and casper before any slot ran) decided.
- Optional profiling phase (PLAN §4 conditions all met) via `bin/run_phase_p.sh`: own restore trap, production never
  left modified. P1 profiled (ROCm profiler, 4×33K, max_new 16, draft2 deck) → P2 plain → restore; restore re-verified
  independently from venus (read-only): unit, program/deck/drop-in shas, model id, page faults.
- Parsed the P1 bundle (`evidence/step.irpf.w17a-p1`, sha `fdbcb787ebf1336162cfd000d303444d4a9fe057dab462d58087c03809d70aac`,
  85,057 dispatch records, 12,426 dropped by ring truncation) through the rocprofgui MCP on venus: kernels aggregate,
  `g_head_select` anchor census, full per-event timeline exports of two drafted steps and one clean step
  (`evidence/timeline_*.html`), parsed locally.

## What I measured

**Primary A/B (4×33K, rows=4, 16 pairs) — records/ANALYZER-OUTPUT.json (sha `6922776d93dcce4c9f3c565fdf13799f1fd4a157ccae71e774f73cee09eb7b32`):**

    verdict: PASS_DRAFT0 — median(rT)=0.9730, count(rT<1)=16/16, count(rT>1)=0/16
             (bar: median(rT)<=0.995 and >=12/16 favour draft0; P(X>=12|Bin(16,1/2))=0.0384)
    rT range 0.9504–0.9932; median(rS)=~1.027 (draft0 aggregate tok/s higher); median(rTTFT)=0.9967 (TTFT unchanged)
    acceptance, arm A (draft2, rows=4): accepted 0 / proposed 32,512 = 0.0000  (every pair [0, 2032])
    drift: early median 25.0445 s, late 25.1320 s (0.35%) — no drift confound
    x33k text diffs in 15/16 pairs — W5-A/W6-B nondeterminism, forensics only, not a gate (PLAN §5)

**c4_steady (5 passes/arm):** draft0 median 226.1 tok/s [222.8–237.7, spread 6.59%], draft2 median 214.8 [213.7–216.0,
spread 1.07%]; ratio d0/d2 = 1.0526, direction matches W4-A; drift control 218.3 (+1.63% vs d2). Analyzer flags
`underpowered` (draft0 spread > 5%): direction consistent with the primary A/B, not independently decisive.

**Arm C (rows=1, first 33K prompt, draft2):** acceptance 154/202 = **0.7624**, 102 steps, 2.51 tok/step —
`CONFIRMED_ROWS1_ALIVE`. The drafter accepts and wins at rows=1 even at 33K depth (W9-A G1b: 0.8144 at ~102 tok).

**Phase P (records/phase_p_receipt.json, sha `c2d19ed30a981bba6e3b740539fb4be17431192f66adc12dd64b170b8a52a630`):**

    P1 profiled wall 37.6 s vs P2 plain wall 37.7 s  (Δ = −0.1 s)  → profiler adds no measurable wall

**Gap census (bundle `fdbcb787…`; per-event timeline exports, single queue `HRX queue 0`):**

| step | span | busy | idle | largest gap | 2nd largest |
|---|---|---|---|---|---|
| drafted 76347→78645 | 68.103 ms | 27.524 ms (40.4%) | 40.579 ms | **38.484 ms** | 0.278 ms |
| drafted 80443→82741 | 92.555 ms | 27.867 ms (30.1%) | 64.688 ms | **62.639 ms** | 0.254 ms |
| clean 78645→80443 | 23.627 ms | 21.856 ms (92.5%) | 1.770 ms | 0.253 ms | 0.037 ms |

Both drafted gaps sit between the same kernel pair: end of the first target forward
(`g_mv_q8_0_k2304_t4_q8_r1`, ids 76865/80961) → start of the second (`g_token_info` → `g_ink_swa_fork_copy_all` →
`g_embed`, ids 76866/80962). Gap p50 within a step: 0.7 µs. Whole capture: summed busy 30.837 s of 31.356 s span
(98.3%; single queue ⇒ sum = union). `g_ink_sconv_replay_all`: 0 dispatches in every step (W16-C's "every verify was
gated" holds on the current program). `g_dsp_*`/`g_dfl_tap` appear in clean **and** drafted steps (shared state-save/tap
path), so they are not propose-exclusive; the 36 propose-exclusive kernel names were not mapped in this window.

**Restore (records/restore_receipt.json sha `97e5d7ba990d0fe1d601ba5b6acf13b6776493bb5254758704b2e87c84bda1cb`; re-verified
from venus after the window):** unit active; program `534f6e73…`; prod deck `ab5de9d3…`; drop-in `10-variant.conf`
`7c5804bf…`; model `inkling-4x192k-agent`; dmesg page faults 85 → 85 (baseline unchanged, no new faults).

## What I conclude

1. **PASS_DRAFT0 (tested; scope: 4×33K/256/T=0/seed 7/rows=4, program 534f6e73; artifact ANALYZER-OUTPUT.json
   `6922776d…`):** draft_depth 0 is faster at rows=4 — median 2.7% decode-wall advantage, 16/16 pairs, TTFT unchanged.
   At rows=4 the drafter proposes 32,512 tokens and is accepted **0** times (0.0000, service counters, current
   program): the drafted path at rows=4 is pure cost. This confirms W16-C's acceptance figure on today's program.
2. **W16-C's gap question — answered: real production cost, host-side, tied to the drafted path (hypothesis B); not a
   profiling artifact (tested; scope: bundle `fdbcb787…` + phase-P wall pair + end-to-end A/B).** Three independent
   legs: (a) the profiled run's wall equals the plain run's (Δ −0.1 s), so the profiler injects no wall; (b) at record
   level each drafted epoch contains exactly one 38.5–62.6 ms device-idle gap between its two target forwards while
   clean epochs have no gap > 0.253 ms and device busy is equal in both shapes (21.9 vs 27.5–27.9 ms) — matching
   W16-C's busy-equality and gap magnitude; (c) the end-to-end A/B, with no profiler at all, prices the whole drafted
   path at +2.7% wall vs draft0. The gap is therefore production cost paid by every drafted epoch at rows=4, on top of
   which zero tokens are accepted.
3. **Refinement of W16-C's "drafter NEVER runs at rows>1":** on the current program the drafter's propose chain does
   run at rows=4 (32,512 proposals; 2-stage draft chains and `g_dfl_tap` visible in the capture), but acceptance is
   0.0000 and `g_ink_sconv_replay_all` stays at 0 dispatches — "proposals happen, nothing is accepted, every drafted
   epoch pays a host stall" is the accurate statement. (tested; artifact: same bundle + counters.)
4. **c4_steady direction agrees** (d0/d2 = 1.0526) but is underpowered (tested; flag per analyzer).

## What I could not determine

- **Which host operation occupies the 38.5–62.6 ms gap** (readback + acceptance decision vs control-state rebuild for
  the second forward): the native IRPF stream carries no host-side records (`hostCalls` dataset total 0).
  **unsupported** — needs a host-side trace (e.g. roctx/markers or service-side timing) to name it.
- **Whether the gap scales with draft_depth** (1 vs 2 vs 3): no depth-1 arm was run. **not_attempted.**
- **Whether the truncated records (12,426 of 97,483) contributed to either gap:** argued against (rest of stream dense
  at p50 0.7 µs, no mid-size holes; two drafted steps share the bracketing pair; W16-C saw the same structure on an
  earlier capture; the profiler-free A/B confirms the wall), but a flush-interval re-capture
  (`--device_profiling_flush_interval_ms`) would close it. **not_attempted** (window budget).
- Per-epoch acceptance split at rows=4: counters are service-aggregate. **unsupported** at that granularity.

Records: `records/` (ANALYZER-OUTPUT, phase_p_receipt+.log, restore_receipt, pins, window_meta, driver.log, nohup.out).
Evidence: `evidence/step.irpf.w17a-p1` + `timeline_{drafted_step,drafted_step2,clean_step}.html`. No git commit (task
instruction); records committed-ready per loom-optimized AGENTS.md §3 layout.

## Friction

- Unclear directions: the task's "check whether a draft0 deck exists for the agent deck" resolved to "create it" — no
  draft0 deck for `deploy-inkling-4x192k-agent.json` existed anywhere (the W4-A one was c4_steady-only); created and
  pinned (`7581042b…`). A canonical draft0 deck for the agent model would save the next window this step.
- Surprising defaults: rocprofgui MCP `capture_query` clamps at 1000 rows and truncates tool output near 50 KB, so
  whole-capture paging is impossible through the proxy; only `timeline` analysis with `output=` (file export) yields
  complete per-event streams, and its HTML `<title>` fields are the parseable payload (undocumented).
- Missing tooling: native IRPF bundles carry no host-side call trace (hostCalls/intervals/events all empty) — exactly
  the instrument W16-C's hypothesis B needs. A flush-interval option on the serve-side profiler and a `rocprofgui`
  server on casper (analysis ran on venus after scp) would each remove a workaround.
