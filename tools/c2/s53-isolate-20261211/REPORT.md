# S53 isolating experiment — SMOKE finding (2026-12-11): the named pair does not isolate patch vs weight policy

Task: decide whether the S53 composite ×1.2797 (`kernel-autotune/RESULTS.md` §53;
`loom-optimized:tools/c2/apu-rebase-batch-20261206/`) can be spent as a **patch claim** or is a
**weight-policy claim**, by pre-registering the isolating experiment named in
`docs/WALL-TIME-MODEL-20261211.md` §5 item 2: `llm.rebase-fp8.loom` vs `llm.rebase-fp8.honest.loom`
inside one package, one weight policy.

**Stop condition (task step 1): the two programs differ in more than the weight policy → that is the
finding; say so and stop. MET. Steps 2–4 (arm packages, pre-registration, analyzer) were not run.**

## What the diff shows (records/s53-isolate-smoke-20261211.json, records/program-diff-raw.diff)

Shas re-read from the files (match the brief and docs/50 row 75):
`llm.rebase-fp8.loom` = `0f407ac5…` (8,017,435 B); `llm.rebase-fp8.honest.loom` = `c8ab834b…`
(8,017,381 B). Lineage from `tools/c2/apu-rebase-20261206/out/assumes-patch.json` (assume-patch/1):
source `0f407ac5…` → out `c8ab834b…`, storage `5133094f…`, 25 patches, 23 clauses left as written.

- `loom-kernel-diff.py`: 110,226 lines each; 279 defs each (248 kernel, 29 func, 2 config);
  **279 shared, 0 only-A, 0 only-B; 263 bodies byte-identical, 16 differ; every argument list
  identical.** The 16 differing bodies differ **only** in `index.assume` lines (0 non-assume diff
  lines across all 16).
- Raw diff: exactly **25 removed + 25 added lines, 100 % `index.assume` clauses**, 54 B total:
  9× `range(%pool_arg, 16, 2147483584)` → `…, 4194304)` (kv pool), 4× `range(%pool_arg, 1, 2147483584)`
  → `…, 4194304)` (kv pool), 3× `range(%pool_arg, 1, 2147483584)` → `…, 16777216)` (draft pool),
  8× `range(%layer_arg, 0, 47)` → `(…, 0, 7)` + 1× `range(%kv_slot_arg, 0, 47)` → `(…, 0, 7)` (planes).
- Weight declarations **identical in both programs**: 17 × 492,106,752 B, 0 × 259,275,168 B — the
  q8/Swift family. The deployed program `854354a3…` is the mixed p40 flavor
  (15 × 259,275,168 + 6 × 492,106,752).

## What the isolating experiment actually varies

Exactly one thing: the **assume-honesty patch** — 25 `index.assume` range clauses narrowed from the
reference's loose ranges to the storage's geometry (`assume-honesty/patch-assumes.py`). It varies
**no weight policy** (both arms declare the same q8/Swift family and share storage `5133094f…`; the
deployed p40 policy serves *neither* program — batch attempt 4 `error.code 3`: "weight policy for
'output.weight' requires 259275168 bytes, reflected parameter has 492106752"), and it varies **no
fp8-KV rebase** (both arms carry it). The dispatch premise ("honest" = candidate built with the
*deployed* weight policy) is refuted by `out/WEIGHT-DOCS.sha256` (honest's partners are the Swift
package, "verified byte-identical to the arm-B package the batch window ran"), batch REPORT §5 /
amendment 3, and the programs' own declarations above.

A window on this pair would measure the on-card cost of 25 range clauses — a real, servable,
probably-small question (range narrowing can change emitted addressing per
`assume-honesty/compile-verify.py`'s docstring) — but it **cannot decompose ×1.2797 into patch vs
weight-policy**, because neither confounded factor (program generation deployed-fork vs
reference-rebase; p40 vs q8 head) moves in this pair.

## Why the decomposition that would answer the question is unbuildable from existing artefacts

1. **Patch (program) at fixed weights**: needs deployed `854354a3…` and candidate `c8ab834b…` under
   one package. No single package weight policy matches both (15+6 mixed vs 17 pure-q8 declarations);
   the p40 package's refusal of the candidate is already measured (attempt 4).
2. **Weight policy at fixed program**: needs one program built in both head flavors. The rebase lane
   shipped only the q8 program half — the p40 change is two halves (program half
   `view<492106752xi8>` → `view<259275168xi8>` + stage-table half, batch REPORT §5) and only the q8
   half exists.

Consequence: ×1.2797 remains a ratio of two packages (its own record's words) and stays unspendable
as a patch claim; docs/50 row 75's "still owed" card window is mis-specified — the pair it names is
the assume-patch A/B, not the confound A/B. Answering the question requires a new build (a p40-flavor
rebase program, or a deployed-flavor candidate), not the pre-registered window.

## Pool arithmetic and allocation note (context only — no arms were built)

docs/50 row 104: fp8 addressability = 64 GiB / (1,024×16 + 2,048×2) = 68,719,476,736 / 20,480 =
3,355,443.2 → floor 3,355,443; the SDK materializes 3,355,440 (3 indices short of its own division).
Both arms' `pool_arg` assumes (loose ≤ 2,147,483,584; honest ≤ 4,194,304 kv / ≤ 16,777,216 draft)
are ≥ the materialized pool, so the pool contract holds for either arm; arm B already registered at
64 GiB in S53 attempt 5 (`pool_limit_bytes 68719476736`). Assume clauses reference no storage
allocations, so the trap-52 "every allocation the program references is declared in storage.loom"
check is **arm-invariant** for this pair (single storage `5133094f…`) — it would be run once, not per
arm, if either arm were ever served.

## Boundary compliance

No card, no service, no compile, no arm package, no deck touched. Read-only: two programs, two
records, one diff tool run, one raw diff. Artefacts: this file + `records/` (JSON record generated
from the artefacts, not re-typed; raw diff; kernel-diff inventory).
