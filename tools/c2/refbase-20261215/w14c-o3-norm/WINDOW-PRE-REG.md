# WINDOW-PRE-REG — Lane W14-C: O3 norm fusion A/B window (frozen before any swap)

Date: 2026-12-16, frozen on venus before any card window is dispatched. If this file changes
after a window starts, the window is void.

## Arms

| arm | program | sha256 | lines |
|---|---|---|---:|
| A (base)   | deployed `534f6e73…` (W8-A combined) | `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` | 84,701 |
| B (cand.)  | W14-C O3 norm fusion | `ee46b315eeda944ee7e95fc15e1538b00cb76a51728df4718adfca4e57d1f079` | 84,983 |

B is A plus: 3 new kernel defs (c3/c3w/p3, verbatim per-plane arithmetic) and 28 launch-site
rewrites (84 base norm launches → 28 fused). Compile parity and L1 byte-equivalence are already
receipted (EQUIV.md); this window measures the **span** and runs the **content gate**.

## Protocol — W8-A PLAN §5–§7 verbatim (the house 16-adjacent-pair protocol)

- **17 cycles**, each = 2 adjacent slots; **every slot starts from a fresh service** (program swap
  + restart: empty pool, empty prefix cache, cold page tables). Cycle order alternates: odd cycle
  (A,B), even cycle (B,A); cycle 1 = (A,B) warm-up, discarded (W5-A/W6-A/W7-A/W8-A precedent);
  cycles 2..17 = the 16 measured pairs.
- Per slot: install arm program (backup + `.new` + sha verify + atomic `mv` + read-back) → restart
  → wait ready (bounded 900 s) → verify (program sha on disk, unit active, model id, one
  completion) → run the 4×33k workload (4 token-disjoint 33,390-token prompts, `max_tokens 256`,
  `temperature 0.0`, `seed 7`, streaming, 4 concurrent sessions) → record GPU state before/after
  (mclk, junction temp, VRAM, cumulative page faults; per-slot `page_fault_delta`).
- Per-slot gates: prompts-sha pin; shape gate prompt_tokens ∈ [30000, 34000]; prefix-cache gate
  cached_tokens == 0; token-count gate exactly 256 completion tokens (`TOKEN_COUNT_REFUSED`).
- Serialized arms: the two arms of a pair never run concurrently (one loom-serve per device).
- Content gate (W8-A §4 shape): equivalence **tested** at t=1/t=2/t=4, ~102-tok, ≤4 sessions,
  T=0 seed 7, B vs A completions compared; any non-PASS aborts before timing (verdict
  INCONCLUSIVE-GATE). 33k full-text equality is NOT a gate (W5-A EQUIV_UNSTABLE precedent).

## Decision rule (analyzer-computed, frozen here; script to be written with the window driver)

Per pair i: `rT_i = decode_time_sum(B_i) / decode_time_sum(A_i)`.

- **PASS** iff `median(rT, 16 pairs) ≤ 0.995` AND `count(rT_i < 1) ≥ 12/16`
  (the W8-A bar; analyzer prints the binomial tail `P(X ≥ 12 | Bin(16, 1/2))`).
- DRIFT: `|median(decode_time_sum A, cycles 14..17)/median(A, cycles 2..5) − 1| > 0.05`
  → INCONCLUSIVE-DRIFT.
- CARD_FAULT: any run with GPU-1 page-fault delta > 0 → window void, restore once, NO retry.
- Fewer than 16 complete measured pairs → UNDERPOWERED-NO-DECISION (fail closed).
- 3 cumulative failed slots → halt, restore, UNDERPOWERED. HARD CAP 240 min, 15 min stop buffer.

## Power statement — the honest part (computed, not hoped)

The mechanism removes **56 launches per `@llm_verify` call** (band-reachable `g_ink_rms_norm_q8`:
152 → 96 at t=4/spans=1, census_out.txt). W4-E's O3 bucket estimate: −199 launches ≈ 0.137 ms
gap → ≈ 0.688 µs/launch. Linear interpolation for this subset:

    56 × 0.688 µs ≈ 0.039 ms ≈ 0.17 % of a 23.2 ms decode span

That is **below the ±2.5 % instrument noise floor** (W2A/W4A convention) and an order of
magnitude below the 0.995 PASS bar. Pre-registered expectation, stated before the window:

- A span PASS is **unlikely even if the fusion is perfect**; a FAIL/UNDERPOWERED verdict is
  **not** evidence the fusion is broken (byte-equivalence is already L1-proved, EQUIV.md §3).
- The window's real jobs are: (1) the content gate (end-to-end completions B == A at
  t=1/2/4), (2) a no-regression bound (rT median ≤ 1.005 would retire the "fusion hurt decode"
  hypothesis at window resolution), (3) if the analyzer's per-slot decode-time spread happens to
  resolve <1 %, report it descriptively, never as a pre-registered claim.
- If the controller will not spend the card-hour on a 0.17 %-expected effect, the defensible
  alternative is to keep B as the launch-count candidate (−56 launches, O3 bucket partially
  banked) and spend the window on a larger lever; that is a controller decision, recorded here
  so the pre-reg does not pretend otherwise.

## Restore contract (mandatory, every exit path — normal, gate abort, refusal, cap, ERR, SIGINT/TERM)

W8-A PLAN §7 verbatim: program restored from the production backup (`.new` + sha verify
`534f6e73…` + `mv` + read-back); `10-variant.conf` re-installed byte-identical (sha `7c5804bf…`
verified after copy); `daemon-reload`; restart; unit active + READY verified from venus.
The restore receipt (sha read-backs + timestamps) goes to `records/` before the lane closes.

## Evidence destination

All window records (`slots/*.json`, `analyzer-output.txt`, restore receipt) committed under
`tools/c2/refbase-20261215/w14c-o3-norm/records/` before any document cites them
(loom-optimized AGENTS.md §3).