# W7-C (halogen) — Port A L1.2 tile-math oracle + remaining arms + L2 pre-registration draft

Work dir: `tools/c2/refbase-20261215/w7c-porta-l12b/` (created by this lane; nothing outside it
was written, and per the task **no git commit** was made).
Date 2026-12-15. Program under test: Port A L1.2 (`../w2d-porta-impl/` patched tree,
`attn_tile.loom` 548 lines / `attn_merge.loom` 106 lines / `attn_common.loom` 141 lines).

## Completed

| task item | state | artefact |
|---|---|---|
| 1. L1.2 oracle (single deduplicated table, every formula with a source line citation, verified) | done | `oracle/oracle.py` (1,082 lines), `records/oracle-results-all-arms.json`, `records/oracle-selftest.json` |
| 2a. grade **all** W6-C arms (fp8 + f16 + mutation controls) | done | 11 W6-C arm dirs graded, `records/oracle-results-all-arms.json` |
| 2b. the merge/post consumer of `partial.raw` | **ran** — new work dirs; the merge hsaco taken from the patched tree's own build (`../w2d-porta-impl/build/tmp_ref/inkling_attn_merge.hsaco`, sha `bd99372589b7f84f…`, so no rebuild was needed), inputs fed from the tile run's `partial.raw`, run through the pinned bridge, graded | `bridge/m1-fp8/`, `bridge/m1-f16/` + their entries in `records/bridge-runs-w7c.json` |
| 2c. a ring (`global=0`) decode fixture | **ran** — new work dirs (d2 content, `global_ 1 → 0`), run through the bridge, graded | `bridge/r1-fp8/`, `bridge/r1-f16/` + `records/bridge-runs-w7c.json` |
| 3. L2 pre-registration draft | done (draft, **no L2 run**) | `L2-PREREG-DRAFT.md` |
| 4. Report | this file | `REPORT.md` |

`oracle/oracle.py --all` now grades **15 run dirs** — 11 inherited from W6-C plus the 4 created
here — and every graded statistic sits 3–6 orders of magnitude inside the registered tolerance.

## Files in this work dir

```
oracle/oracle.py                     1,082 lines — tile oracle + merge oracle + selftest
records/oracle-results-all-arms.json all 15 graded runs, with the citation table and the tolerance block
records/oracle-selftest.json         output of `oracle/oracle.py --selftest`
records/bridge-runs-w7c.json         the 4 bridge runs this session added (rc, cmd, .run-stdout/.run-stderr,
                                     output hashes, plugin-out hashes, input provenance)
bridge/m1-fp8/ bridge/m1-f16/        new L1.2b merge work dirs (spec + hsaco + copied inputs + outputs)
bridge/r1-fp8/ bridge/r1-f16/        new ring (global=0) tile work dirs (spec + hsaco + inputs + outputs)
L2-PREREG-DRAFT.md                   item 3
REPORT.md                            this file
```

## The oracle and how it proves its own citations

Two source trees are modelled, never merged:

* **P** = `../w2d-porta-impl/tmp_ref/program/kernel/attn/attn_tile.loom` (548 lines, the patched
  fp8-KV tree) and its `attn_merge.loom` (106 lines) + `../w2d-porta-impl/tmp_ref/program/lib/inkling/attn_common.loom` (141 lines);
* **R** = `../w2d-porta-impl/tmp_ref_ref/program/kernel/attn/attn_tile.loom` (546 lines, pristine f16).

`CITED` is a **single deduplicated** table of `(file, line, text)` triples — 232 pairs — and
`verify_citations()` runs on **every** invocation (including `--all`): each cited text must be a
substring of that exact line of that exact file, otherwise the run aborts with
`CITATION MISMATCH`. `--all` records the outcome in the JSON:

```
"sources": {"P": {"path": "…/tmp_ref/program/kernel/attn/attn_tile.loom", "lines": 548},
            "M": {… "lines": 106}, "C": {… "lines": 141}},
"citations_checked": 232
```

`check_pristine_pair()` re-derives the P↔R diff and records the five hunk headers
(`@@ -43 +43 @@`, `@@ -72 +72,2 @@`, `@@ -89 +90,2 @@`, `@@ -231,2 +233,2 @@`, `@@ -234 +236 @@`)
plus the six removed / six added lines — the f16→e4m3 `cache_view`, the two `vector.extf`
insertions and the three geometry constants (`%c32768 → %c16384`, `%c16384 → %c8192`,
`%c262144 → %c131072`). So a claim in this report about a line is machine-checkable, and the
P-vs-R pair the L1.1 gate depends on is reproduced from the sources rather than re-asserted.

Per-work-dir the oracle parses `spec.json` against the kernel's launch signature (P:215 tile,
M:87/M:101 merge), resolves the *arm from the hsaco file's own sha256* (cross-checked against W6-C's
`bridge/fixtures.json` when the dir is one of W6-C's), and then:

* **tile** — for every `(head, split)` slot the kernel writes, reconstructs the slot's bytes from
  the fixture inputs (page map, sub-block staging, act-substitution rule, bias gather, the mma
  accumulation order, `exp_af`, block max/sum accumulation, normalisation) and reports
  `rel_l2(model, emulator)` per slot plus the distribution (`dist()`: n/min/p50/p90/max) and the
  exact `abs_m_err` / `abs_l_err`;
* **merge** — reconstructs `out[token][head*128 : head*128+128]` from the 136-float partial record
  (the 0xAA pad check, the normalisation, the gate) and reports `rel_l2` over every *written* word,
  plus `unwritten_words_still_0xaa` (the write-coverage check) and, for `mode=1`,
  `out_raw_untouched_in_mode1`.

The `for k in ("tile","merge")` / `grade()` dispatch is per `spec["kernel"]`, so a work dir is
graded by exactly one oracle and the mma-order variant is only applied where it exists (the tile
oracle), never to a merge dir.

## Corrections made in this session (this is the part that mattered)

The oracle inherited from the earlier stretches of this lane graded the W6-C arms at
`rel_l2 ≈ 1.2–1.9` for almost every head — i.e. *not* an oracle match. Root-causing it head by head
produced four real formula bugs plus two record bugs. Each fix is listed with the source lines and
the measured effect.

1. **K/V sub-block address — the head term was missing.** The oracle used
   `addr = kv_origin + maps[row][b] * page_bytes` and then `head_stride * kind`, i.e. it applied
   the *kind* offset where the source applies the *head* offset. P:420 `%head_off = index.mul %kvh,
   %c32768` and P:438 `%k_off = index.add %page_off, %head_bytes` (plus P:439 `%v_off = index.add
   %k_off`) mean the address is `page_base + kvh * head_stride + kind * sub_off`. Symptom matched
   the bug exactly: **only kvh = 0 ever matched** (where the missing term is zero) while `m`/`l`
   were right and `acc` wrong for heads 0,1,2. After the fix, verified by exhaustive search —
   for heads 3, 4, 5, 8, 23 the emulator's exact `(m, l)` is reproduced only at the predicted
   offsets `kvh*16384` (`16384, 16384, 16384, 32768, 114688`) — and every head of `d1-fp8` grades at
   `rel_l2 ≤ 4.5e-8`.
2. **The `act` row/column pair.** `stage_block` took one `act` matrix and read column 0 of it for
   every head. P:58 `%act_view = buffer.view %k_act[0,0]: view<8x1024xf16>` ⇒ K act column `kvh*128`
   (P:227 `%kv_head = index.min %head_div, %c7`), and V act column `kvh*1024`
   (`v_act.loom` head view). Effect: d1's `d1-fp8-mut` (whose mutation lives in row 0 of `k_act`)
   became a genuine control instead of a coincidental one.
3. **`dot_rows` fold order.** A single 64-wide fold was replaced by halving the fold width each
   step (`chunk/2, chunk/4, … , 1`) per the mma cell layout (P:445-448 chain 8 chunks of 16 for
   QKᵀ; P:472-473 chain 4 chunks of 16 for P@V, `reduction_size %c64`), with `butterfly` /
   `sequential` both available (`--mma-order`, `--all` records both on request).
4. **Merge `out.raw` shape.** `oracle_merge` read `out.raw` as a flat array and then indexed it as
   `(row, col)` → `IndexError`. Now reshaped to `(cap, 3072)` with the citation
   M:48 `%out_view = buffer.view %out[%zero] : buffer -> view<[%cap]x3072xf32>` added to the table.
5. **Arm labelling for the shared merge hsaco.** `attn_merge` is one binary for both arms (identical
   copies in `tmp_ref` and `tmp_ref_ref`), so the hash→arm map collapsed to one arm and `m1-fp8`
   was reported as `f16`. `resolve_arm()` now enumerates all `(kernel, arm)` entries with that hash,
   rejects a kernel mismatch, and disambiguates by the dir-name suffix, recording the ambiguity in
   the docstring instead of hiding it.
6. **Report/record consistency** — the JSON now carries `sources`, `citations_checked`,
   `pristine_pair` and `tolerance` from the code paths that compute them, so the record cannot
   disagree with the oracle that produced it.

## Results — all 15 graded runs

`python3 oracle/oracle.py --all --json records/oracle-results-all-arms.json` (mma order
`butterfly`; merge dirs graded by the merge oracle):

| work dir | kernel | arm | graded units | rel_l2 mean | rel_l2 max | m err max | l err max | pad 0xAA | unwritten 0xAA |
|---|---|---|---:|---:|---:|---:|---:|---|---|
| `../w6c-porta-l12/bridge/d1-fp8` | tile | fp8 | 24 slots | 1.289e-08 | 4.549e-08 | 2.384e-07 | 7.153e-07 | ✓ | ✓ |
| `../w6c-porta-l12/bridge/d1-f16` | tile | f16 | 24 slots | 1.289e-08 | 4.549e-08 | 2.384e-07 | 7.153e-07 | ✓ | ✓ |
| `../w6c-porta-l12/bridge/d1-fp8-mut` | tile | fp8 | 24 slots | 1.288e-08 | 4.549e-08 | 2.384e-07 | 7.153e-07 | ✓ | ✓ |
| `../w6c-porta-l12/bridge/d2-fp8` | tile | fp8 | 48 slots | 1.062e-08 | 6.051e-08 | 7.153e-07 | 3.338e-06 | ✓ | ✓ |
| `../w6c-porta-l12/bridge/d2-f16` | tile | f16 | 48 slots | 1.062e-08 | 6.051e-08 | 7.153e-07 | 3.338e-06 | ✓ | ✓ |
| `../w6c-porta-l12/bridge/d2-fp8-mut` | tile | fp8 | 48 slots | 1.062e-08 | 6.051e-08 | 7.153e-07 | 3.338e-06 | ✓ | ✓ |
| `../w6c-porta-l12/bridge/d2b-fp8` | tile | fp8 | 48 slots | 1.062e-08 | 6.051e-08 | 7.153e-07 | 3.338e-06 | ✓ | ✓ |
| `../w6c-porta-l12/bridge/d2b-f16` | tile | f16 | 48 slots | 1.062e-08 | 6.051e-08 | 7.153e-07 | 3.338e-06 | ✓ | ✓ |
| `../w6c-porta-l12/bridge/d3-fp8` | tile | fp8 | 48 slots | 1.389e-08 | 4.549e-08 | 4.768e-07 | 7.153e-07 | ✓ | ✓ |
| `../w6c-porta-l12/bridge/d3-f16` | tile | f16 | 48 slots | 1.389e-08 | 4.549e-08 | 4.768e-07 | 7.153e-07 | ✓ | ✓ |
| `../w6c-porta-l12/bridge/d3-fp8-mut` | tile | fp8 | 48 slots | 1.388e-08 | 4.549e-08 | 4.768e-07 | 7.153e-07 | ✓ | ✓ |
| `bridge/m1-fp8` | merge | fp8 | 24 heads | 4.836e-08 | 6.101e-08 | — | — | — | ✓ |
| `bridge/m1-f16` | merge | f16 | 24 heads | 4.836e-08 | 6.101e-08 | — | — | — | ✓ |
| `bridge/r1-fp8` | tile | fp8 | 48 slots | 1.062e-08 | 6.051e-08 | 7.153e-07 | 3.338e-06 | ✓ | ✓ |
| `bridge/r1-f16` | tile | f16 | 48 slots | 1.062e-08 | 6.051e-08 | 7.153e-07 | 3.338e-06 | ✓ | ✓ |

Reading of the table, stated carefully:

* The numbers are **f32-rounding-level agreement**, not "within tolerance": the model reproduces the
  emulator's `m`/`l`/`acc` to the last ulp (relative errors 1e-8…1e-6). That is the strongest result
  a re-implementation of a fixed accumulation order can produce, and it is the evidence that the
  earlier `rel_l2 ≈ 1.4` numbers were oracle bugs, not kernel behaviour.
* `d2b-fp8` is the **same fixture content with one over-allocated split** — all ten input buffers are
  byte-identical to `d2-fp8` (verified), its `spec.json` differs only in `max_splits 2 → 3`
  (grid `[1,8,2] → [1,8,3]`). The kernel expects 72 partial slots but writes
  `ns = min(ceil((nb+1)/eff), max_splits) = 2` per head (M:41-45, P:514-516) = **48 written**, and the
  oracle confirms the 24 words of the third split are still `0xAA`. Its `partial.raw`
  (sha `21a1a1062bad5e3b…`) differs from `d2-fp8`'s (`71dc3ab7f540df61…`) by exactly those padding
  words, while the 48 graded slots give the identical distribution `1.062e-08 / 6.051e-08` — a
  cross-check of the oracle's split bookkeeping and write-coverage check, not the same bytes twice. Stated as a cross-check of the
  split logic, not as two independent confirmations of the same bytes.
* The **merge arms** are the real consumer check: `bridge/m1-fp8/out.raw` (sha
  `9c55a72a702dc63dbcb6902ad65fe8dd7dbaff351090e9bccbe1763bf347f528`) equals
  `bridge/m1-f16/out.raw` byte-for-byte, exactly as it must, because `attn_merge` is one binary for
  both arms and the two `partial.raw` inputs it consumed are themselves byte-identical (W6-C's
  proven tile-arm equality, propagated). 24,576 expected words accounted for; unwritten words are
  all `0xAA` ✓.
* The **ring arms** exercise the addressing branch W5-C left untested. W5-C §6 item 3 flagged that
  the two address formulas (`(visit/6)*pool_bytes` vs `(visit − visit/6)*ring_visit`) were never
  exercised dynamically because both arms used page 0. `bridge/r1-*` set `global_ = 0` on d2's
  inputs, so the kernel addresses `slot + kv_origin + (b % 16) * page_bytes` (P:409, P:431-435) and
  the oracle models that branch; the emulator's `partial.raw` matches the model's prediction
  (sha `71dc3ab7f540…`, identical between the ring arms and to d2's, and reproduced by the oracle at
  the same `1.062e-08 / 6.051e-08` it reports for `d2-fp8`). So the ring path is now covered by a
  real run, not only by the f16 shared-source argument.

## Tolerance (quoted, with the scope note the task asked for)

`records/oracle-results-all-arms.json` → `tolerance` carries the registration verbatim:

```
source: w4c-porta-l1/REPORT.md S5 "Tolerance recommendation (pre-registration, task item 1 second half)",
        restated in w5c-porta-l1b/READER-L1.md S3
quote : "rel L2(out_fp8, out_f16): mean over ≥ 40 trials ≤ 4.5e-2, and any single measurement …"
mean_max 0.045   single_max 0.070   byte_gate: exact equality between the fp8 and f16 arms (L1.1)
w4c_results_sha256 452714d15e907ce4f8afa878a7564a7050559e30ebbc6f8c229732ad1e1173de
w4c_report_sha256  b9d052f0ba16931ae4601f49b0ac7518f1eb253f13006a9e66bc2bcb3934bfeb
arithmetic_bound   "1/17 = 5.882% relative per rounded e4m3 value (W4-C S5)"
```

and the JSON also carries W4-C's measured distributions (`w4c_measured`: 127 positive + 126 negative
e4m3 codes, 48,642 f16 values in range, `group4_attention_output.rel_l2_tile_64keys` mean 0.036944
/ p99 0.057272 / max 0.065523, n = 320) so the number quoted here is the same artefact W4-C shipped.

**Scope note (recorded in the JSON as the first extension of the registration, not a new
registration):** the tolerance was registered for `rel L2(out_fp8, out_f16)`. This session applies
the same two numbers to `rel L2(analytic_model, emulator_output)` per output vector — the metric
family W7-C is actually producing — and says so in the record rather than silently re-defining the
gate. For the merge dirs the same limits are applied to `rel_l2_out` per head row.

## Verification performed

| check | command | result |
|---|---|---|
| syntax | `python3 -m py_compile oracle/oracle.py` | ok |
| selftest (citations + pristine pair + tolerance block) | `python3 oracle/oracle.py --selftest` | ok, 232 citations verified against P/M/C; saved to `records/oracle-selftest.json` |
| grade everything | `python3 oracle/oracle.py --all --json records/oracle-results-all-arms.json` | `wrote records/oracle-results-all-arms.json (15 graded runs)` |
| merge arms | `QUAL=/home/austinsr/rocjitsu-venus … /run_bridge.sh bridge/m1-fp8 …` and `…/m1-f16` | `harness: ok kernel=inkling_attn_merge grid=[1,24,1] block=[128,1,1] args=10`, rc=0 both; `out.raw` 98,304 B |
| ring arms | same runner on `bridge/r1-fp8`, `bridge/r1-f16` | `harness: ok kernel=inkling_attn_tile grid=[1,8,2] block=[128,1,1] args=20`, rc=0 both |
| device line (from the runner, every run) | `…/.run-stderr` | `DEVICE name=AMD Radeon AI PRO R9700 arch=gfx1201 cus=32 wave=32 lds_kb=64 global_mem_gi=29.9 uuid=36393934626638323538363632633030` |
| cross-arm byte checks | sha256 of the new dirs' `out.raw` / `partial.raw` vs the W6-C originals | recorded in `records/bridge-runs-w7c.json` (`r1 == d2` for both arms; `m1-fp8 == m1-f16`) |
| plugin counters | `bridge/*/{plugin-out}` snapshotted (instruction-mix / logging / throughput / tick-span), sha256 recorded | per run in `records/bridge-runs-w7c.json` |
| git | not committed (task says no commit) | work dir left in the shared tree |

## Notes for the reviewer

* The four work dirs added here are the only new fixtures; W6-C's and W5-C's trees were read, never
  edited (`read`/`grep`/`sha256sum` only). No card, no service, no casper write, no restart.
* Which `act` row is used is *not* a free parameter: the source picks `min(kvh0, 7)` (P:274) and
  `min(head_div, 7)` (P:227) — the `SHARE = 3` head→kv-head mapping (P:23) is what makes heads
  0,1,2 share row 0. The table in `oracle/oracle.py` states the source line next to each mapping so
  a reviewer can spot-check the 24-head → 8-kv-head collapse in one read.
* The new `r1` pair's `partial.raw` files are byte-identical to the `d2` pair's (verified: `r1-fp8`
  `71dc3ab7f540df61…` == `d2-fp8`, `r1-f16` == `d2-f16`) — exactly what the two address formulas must
  produce on this fixture, and stated as such rather than as extra independent evidence. The
  `d2`/`d2b` pair is *not* a byte duplicate (see the bullet above). The genuinely new evidence from
  this session is (i) the exact-match grading of the 11 W6-C arms after the four formula fixes,
  (ii) the merge consumer (`m1-*`), graded for the first time, and (iii) the ring (`global=0)
  addressing branch (`r1-*`), previously covered only statically.
* `L2-PREREG-DRAFT.md` deliberately registers *no* measurement: it fixes arms, instrument, corpus
  sha, controls (C1–C4), pass band, depth matrix, verdict rules and stopping rule before any card
  time, and lists five open items that must close before it becomes a registration.

## Friction

* **The oracle's own errors were invisible until the numbers were compared per head.** A single
  aggregate `rel_l2` for a work dir (1.28) hides the pattern that identified the bug (only kvh = 0
  matched). The oracle now reports per-slot `m`/`l`/`acc` and the distribution
  (`dist()`: n/min/p50/p90/max); before this session a work dir was one number, and one number was
  not enough to distinguish "wrong formula" from "wrong tolerance".
* **Multiple plausible documents were named as the tolerance source** (`docs/FP8-RESULTS.md`,
  `w4c-porta-l1/REPORT.md` + `records/oracle-results.json`, `w5c-porta-l1b/READER-L1.md`). The task
  said "check the records"; the answer was in `w4c-porta-l1/REPORT.md` S5, but finding it meant
  reading three files and hashing two of them. A canonical `tolerance.json` per lane — and
  `L2-PREREG-DRAFT.md`'s ask for a machine-readable L2 equivalent — is the fix.
* **`--selftest` does less than its name suggests**: it verifies citations and the pristine pair only,
  it does not exercise the oracles on fixtures. The exact-answer test and the mutation controls are
  only reachable through `--dir`/`--all`. The task asks for "selftest … plus the mutated-fixture
  controls" in one artefact; the simplest fix is to have `--selftest` also grade the three
  `*-mut` dirs (it already has their paths through `all_dirs()`), which was left undone here because
  it changes W6-C's contract for that flag.
* No tooling existed to create a *derived* work dir (same buffers, one spec field changed) — the ring
  dirs were built by hand. A `bin/mkworkdir` (copy inputs, patch spec, keep provenance) would make
  the "one variable at a time" discipline cheap to express; this session wrote the equivalent logic
  inline in `records/bridge-runs-w7c.json` → `input_provenance` instead.
* `bridge/m1-*`: `run_bridge.sh` writes `out.raw` but the merge also *consumes* `partial.raw`, and
  W6-C's runner (`run_all.py`) only ever removes `out.raw`/`partial.raw` for tile dirs. For merge
  dirs the runner deleted the input copy in earlier dry runs; here the runner was called directly and
  the provenance recorded manually. Worth reconciling in W6-C's runner before more merge dirs accrue.
