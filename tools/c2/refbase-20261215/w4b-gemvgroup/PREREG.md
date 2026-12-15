# PREREG (draft) — A/B window for the W4-B fused attention-input group

Status: DRAFT for controller review. Not executed; no card window was run for this lane.

## Hypothesis

Fusing the 304 attention-input launches of a decode step (band 2 ≤ t ≤ 4: 240
`g_mv_q8_0_k2304_t4_q8_r1` + 48 sink + 16 conv) into 48 `g_ink_attngrp8_t4_q8_r1` launches
reduces decode step time by ≈0.2 ms (≈1 %) at the lane's 4-row decode regime, with no change
outside the band.

Arms:
- **A (baseline)**: pristine monolith, sha256 `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`.
- **B (fused)**: patched monolith, sha256 `3c56d4747443e86bc4d7d5faeaf02ee8a23809de06add0dfd8e0e00aa9619618`
  (`tools/c2/refbase-20261215/w4b-gemvgroup/casper-deployed.w4b.loom`).

## Pre-registered gate (run BEFORE any timing)

L1 exact-equality gate from EQUIV.md §4 at t ∈ {1, 2, 3, 4, 8}: all output-buffer hashes
byte-identical between A and B. **Any mismatch aborts the window** — no timing is collected on
a build that is not content-identical. (This gate subsumes the usual correctness smoke test.)

## Regime

- 4-row decode (the lane's primary regime; t = 4 is inside the fusion band 2 ≤ t ≤ 4), at the
  service's standard context length; decode time only (no TTFT), per RESULTS.md:2161.
- No-regression probes: 1-row decode (t = 1, fused kernel inert, wrappers transparent) and
  8-row decode (t = 8 > 4, fused kernel inert) — one short run each per arm, expected Δ ≈ 0.
- **Serialized arms.** The two arms of a pair never run concurrently (lane charter: the
  unexplained concurrency anomaly; one `loom-serve` per device, AGENTS.md §4).

## Protocol — 16 adjacent pairs

16 adjacent (A, B) pairs, interleaved in time (A,B,B,A alternating block order across pairs to
cancel thermal/cache drift), each pair: warm-up discard, then N decode measurements, pair
statistic = median decode step time. A 1–3 % effect needs ≥16 adjacent pairs at usable power
(AGENTS.md trap 21; REPRODUCE.md:80): four pairs at 50 % power cannot exclude a 1.6 %
regression.

## Decision rule (pre-registered; architect may tighten, not loosen, after seeing data)

- **PASS** iff median(B)/median(A) ≤ 0.995 (≥ 0.5 % improvement — half the ≈1 % expected, so
  the bar is robust to a mildly optimistic estimate) **and** ≥ 12/16 pairs favor B.
- **FAIL** (keep baseline; the patch stays in the work dir as a cherry-pick candidate) iff
  median improvement < 0.5 % or < 12/16 pairs favor B.
- **INCONCLUSIVE** iff PASS on the median but 10–11/16 pairs — extend to 32 pairs before any
  decision; do not re-declare.
- No-regression probes: any 1-row or 8-row slowdown > 0.5 % blocks PASS regardless of the
  4-row result (the wrappers must be transparent outside the band).

## Restore (mandatory, per AGENTS.md §4)

stop service → restore the monolith file on the device → verify sha256 `113c95b7…` → restart →
verify service health (one generation + one token count) → record the restore receipt. A window
that ends without the restore receipt is reported as such, not as a clean finish.

## Expected artifact set (for the record tree)

`tools/c2/refbase-20261215/w4b-ab/records/*.json`: per-pair medians, the L1 gate hashes, the
restore receipt. Numbers enter any document only via `gate/derive.py`.