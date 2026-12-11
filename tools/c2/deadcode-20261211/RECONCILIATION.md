# deadcode-20261211 — RECONCILIATION (independent re-derivation on `deadcode/retire-20261211`)

**Status: the lane's deliverable was already committed on main as
`08315a1` ("c2-deadcode-20261211 L3: retire the 49 dead kernel defs").
This branch re-derived the same retirement independently (different
census, ref-map, patcher, and verification tooling) and found
**agreement on every cross-checked number**. This document records that
agreement. It supersedes nothing: `REPORT.md`, `records/deletion.json`
and `records/classification.json` of `08315a1` remain the record of
record. Nothing here is merged into main.**

All figures below are derived by `work/reconcile.py` and
`work/measure.py` from the committed files and the records in this
directory; both scripts recompute every number (no hand-typed figures).
`records/reconciliation.json` holds the raw derived data.

## 1. Same task, same base, same dead set

| item | committed `08315a1` | this branch | match |
|---|---|---|---|
| base program | `base/llm.base.loom`, sha256 `c8ab834b…e8d6e3`, 8,017,381 B / 110,226 lines | `/home/user/projects/inkling/tmp/reproduce/apu/llm.loom`, sha256 `c8ab834b…e8d6e3` | byte-identical |
| census | 248 kernel.def, 9,093 launch sites, 199 distinct launched, 49 dead (14 MoE) | 248 kernel.def, 9,093 launch sites, 199 distinct launched, 49 dead (14 MoE) — `records/census-independent.json` | identical |
| dead set | `records/deletion.json` → 49 names | `records/diff-base-after.json` → 49 names | **identical name-for-name** (reconcile.py) |
| classification | 49/49 retired_by_design, 0 orphaned_by_patch, 0 census_blind | same verdict, per-def replacement + card status in this branch's working analysis | same |
| card program | 20 of the 49 still launched (card 164 kernels, 8,358 lines) | 20 of the 49 launched, same 20 names — `records/census-card.json` | identical name-for-name |
| reference lineage | dead set == reference `a0c2d09a` (2026-12-06) dead set | same — `records/census-reference.json` (all 49 already dead on 2026-12-01/06) | same |

## 2. Two variants, one code surface

The committed variant (`variant/llm.deadcode.loom`, sha256
`20a07717…9dced`, 7,528,557 B / 101,447 lines) and this branch's
variant (`out/llm.deadcode.loom`, sha256 `12cd9f35…79269`,
7,529,596 B / 101,488 lines) differ by **41 lines in 15 hunks, all on
this branch's side: 30 blank lines + 11 doc-comment lines, 0 code
lines** (reconcile.py classification of `diff variant/… out/…`).
Their `normalize_junctions.py` stripped the comment runs above 7 of the
deleted defs and collapsed junction blanks; this branch's patcher kept
them. Read-back:

```
$ diff variant/llm.deadcode.loom out/llm.deadcode.loom
< (0 lines)          > (41 lines: 30 blank, 11 comment, 0 code)
$ python3 -c "...classify..."   # via work/reconcile.py
code_identical: true
```

`out/` is gitignored (reproducible: `python3 work/make_deadcode.py
base/llm.base.loom`); the committed variant is the one to use.

## 3. Live-set identity — two independent proof chains, same verdict

Committed (`records/verification.json`):
- `loom-link` product build (6 command roots): rc=0 ×4, link time
  0.38/0.40 s (base) → 0.38/0.41 s (variant);
- **stripped product `.loombc` byte-identical per target**:
  gfx1151 `a0516930…` (2,357,322 B), gfx1201 `274cf592…` (2,358,176 B);
- plan symbols 265 = 265; ISA matrix 600/600 rc-0 pairs bit-identical;
  98 standalone-fail pairs fail identically (196/196 diagnostics match);
  0/49 dead names as exact tokens in the stripped product.

This branch (`records/measurement.json`):
- per-root HSACO matrix (c4 roots, 190 roots/target, 2 concurrent),
  **two stable passes each target**: ok 158 (gfx1151) / 142 (gfx1201),
  every ok root's HSACO sha256+size identical base vs variant, fail
  sets identical (32 / 48 roots);
- 12-root multi-root HSACO artifact **byte-identical**
  (`8a4b57cd…b62bc53` both sides);
- `loom-compile --compile-report=details` on `@g_ink_moe_topk`:
  reports identical modulo source locations, artifact 9,176 B OK both
  sides; 190-root module text-summaries byte-identical (both stop
  FAILED_PRECONDITION at module link, identically);
- `loom-kernel-diff.py` (selftest PASS): only-a 49 / only-b 0, 230
  shared bodies byte-identical;
- `loom-lint`: 667 → 564 findings, Δ = 103 removed pattern-lines,
  **0 added** — all 103 are the pre-existing cosmetic
  `constant-name` errors (`%zero` ×49, `%zero_f` ×32, `%one_f` ×10, …).

Cross-check (derived in this verification, from
`records/isa-matrix.json` vs `work/{base,after}*/{t}/matrix.tsv`): the
ok-pair sets are **exactly equal** (300 = 300, same (root, target) pairs).
This branch's 80 fail pairs (32 gfx1151 + 48 gfx1201) are a strict subset
of the committed 98 fail pairs; the 18 extra fail pairs are 9 roots ×
gfx1201 + 9 roots × gfx1151, all `TARGET/052` target-scope failures in
both committed programs (the `target(@rdna4)` GEMM twins on gfx1151 and
the unsuffixed GEMMs on gfx1201). The 9 unsuffixed GEMMs are in this
branch's gfx1151 roots (ok on both sides there) but not in its gfx1201
roots; the 9 twins are in neither of this branch's roots files. No
contradiction between the two runs.

## 4. Compile-time measurement (complementary, not conflicting)

| measurement | base | after | note |
|---|---|---|---|
| product build (`loom-link`, 6 command roots) | 0.38 / 0.40 s | 0.38 / 0.41 s | committed result — no measurable change |
| per-root matrix wall (190 roots, 2 concurrent), pass 1 | 17.03 / 16.89 s | 15.95 / 15.67 s | this branch; −6.3% / −7.2% |
| per-root matrix wall, pass 2 | 16.63 / 16.92 s | 15.90 / 15.73 s | this branch; −4.4% / −7.0% |

Per-kernel codegen is unchanged (identical HSACO bytes); the per-root
matrix delta is the frontend parsing 487,785 B (−6.08%) less source per
invocation. The committed "no measurable change" statement refers to
the product build and stands.

## 5. What this branch commits

Evidence records only (census ×5, refmap, kernel-diff, measurement,
wall-times, compile reports ×4, lint norms ×2, reconciliation), the
producer scripts (`work/census.py`, `work/refmap.py`,
`work/make_deadcode.py`, `work/measure.py`, `work/reconcile.py`,
`work/compile_matrix.sh`, roots files), the four `matrix.tsv` files,
and the `.gitignore` additions for its intermediates. Its variant
program is **not** committed — `variant/llm.deadcode.loom` from
`08315a1` is the artifact of record.
