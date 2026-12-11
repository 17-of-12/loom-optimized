# Job A results — the fp4 `pool_arg` divisor, closed on the card

**Result: the fp4 arm registers and serves on gfx1151.** A fresh registration cell
(`fp4-arm-night`) ran 2026-12-10 21:12:58 → 21:13:29 (**31 s of the ≤20-minute card budget**),
reached `registration: ready` at **t = 16 s**, produced one real completion on the arm, and the
bench was restored and verified on the same exit path. No GPU fault, 0 gpu/amdgpu/kfd journal
lines since t0 (trap 46 clean).

Machine-readable record: `tools/c2/apu-night-20261210/records/jobA-fp4-arm-night.json`
(`b56b1438d9e73900f64ef681a836906ccfc5bb2c94a171d834559a4b9e05835f`), generated from the
artifacts in `fp4-arm-night/` rather than transcribed from this page.

This is the second independent cell for the same program pair: the `apu-bench-20261210` lane had
already recorded the fix and its own cell (`work/partA/fp4fix-64`, "registration=ready at t=16s,
polls=4; summary errors=0") in
`tools/c2/apu-bench-20261210/records/fp4-pool-bound-fix-20261211.json`
(issue `57f27268-8a08-45ef-9b9b-0c15134db336`). This session reproduced it and filled in the two
artifacts that campaign was missing (the deck byte and the assume inventory), described below.

## 1. Every `pool_arg` assume in the fp4 program (script, not eyeball)

`pool_arg_assumes.py` walks the program text and prints every `index.assume` whose name is
`%pool_arg`, grouped by bound:

| program | file (committed here) | `pool_arg` sites |
|---|---|---|
| repo fp4 pair program (`fd67d865`) | `fp4-repo-fd67d865.assumes.txt` | **16** — `[1, 5315552]` ×4 (`@g_ink_attn_split_span` L44843, `@g_ink_attn_split_span_q1` L45297, `@g_ink_attn_split_span_q2` L45963, +1); `[1, 16777216]` ×3 (`@g_dsp_kv_store_paged` L58665, `@g_dsp_attn_split_full` L59670, `@g_dsp_attn_split_full_v2` L59866); `[16, 5315552]` ×9 (`@g_ink_attention_flash2_far` L1054, `@g_ink_attention_flash2_ts2` L1647, `@g_ink_sconv1_dyn_kv_prep_store` L42310, `@g_ink_kv_prep_store` L44315, `@g_ink_attn_split` L44388, `@g_ink_attn_direct` L44725, +3) |
| pre-fix staged program (`e13ed2b8`) | `fp4-pre-fix-e13ed2b8.assumes.txt` | 16 — `[16, 4194304]` ×9 + `[1, 4194304]` ×4 + `[1, 16777216]` ×3 |

Also reported: 618 distinct non-`pool_arg` assumed indices with 3,425 range constraints (untouched
by this fix). The three `Inkling` program shas involved are pinned in `staged-program-shas.txt`:
`e13ed2b8…` (pre-fix, kept on the host as `llm.loom.pre-fp4bound.20261211T012726Z`),
`a31c5bca…` (the fixed arm program, now installed in
`/home/austinsr/models/Inkling-apu-smoke-arm-fp4`), `c8ab834b…` (the bench program of record).

## 2. The bound, re-derived from the deck (the arithmetic)

`pool_bound.py DECK PROGRAM` → `pool-bound-fp4-derived.txt` (committed):

```
deck            deck-inkling-apu-smoke-arm-fp4.json   (byte-identical to the live
                  /home/austinsr/loom-decks/inkling-apu-smoke-arm-fp4.json, sha cfc140456b11…)
  rows 4  context_capacity 196608  prefill_capacity 4096  draft_depth 3
  memory_bytes  64gib = 68719476736 bytes
kernel          g_ink_sconv1_dyn_kv_prep_store (line 42303)   pool_arg assume [16, 5315552]
  plane_bytes   1104 x 8 planes = 8832
  draft         4096 bytes (the deck's draft cache, draft_depth 3)
  DIVISOR       bytes_per_pool_index = plane_bytes + draft_plane_bytes = 8832 + 4096 = 12928
  POOL          floor(68719476736 / 12928) = 5315553   (5315553 x 12928 = budget - 7552)
  SDK-PROVEN    5315552  (5315552 x 12928 = budget - 20480 — the materializer's residual, which
                                Part A records as upstream's rounding)
```

So the correct bound for a `draft_depth 3` fp4 deck at 64 GiB is **5,315,552**, and the value the
package was rejected with (`[16, 4194304]` at `llm.loom:42549`, `TARGET/059`) is the **pre-d3
fp8** bound: 64 GiB / 16,384 with drafting off (`pool-bound-base-c8ab834b.txt` is the same
derivation for the fp8 program of record: 16,384 + 4,096 = 20,480 → 3,355,440 … the fp8
program's own assume history is in `apu-bench-20261210`). Widening the assume is a pure range
fact — the values it must admit are 5,315,552, and the 3 `[1, 16777216]` sites belong to other
geometries and stay untouched — so it was widened (13 sites: 9 × `[16, …]`, 4 × `[1, …]`) without
semantic change. The program was not regenerated here: the fix ships in
`tools/c2/apu-kv-fp4b-patch-20261208/work/patch_fp4_pair.py::fix_pool_bound()`; this session
verified its output by inventory (section 1) and by serving it (section 3).

## 3. The registration cell, and the state progression

`arm_cell.sh` (the Part A cell protocol, `LABEL PKG DECK MEM PROGRAM PROGRAM_SHA BENCH_PKG
BENCH_SHA CAP GEN`) run as `fp4-arm-night`:

```
[21:12:58] CELL fp4-arm-night   pkg=/home/austinsr/models/Inkling-apu-smoke-arm-fp4
                                 deck=inkling-apu-smoke-arm-fp4  memory_bytes=64gib cap=600s gen=1
[21:12:58] P0 ok (unit active, /health ok, drop-in 0 bytes, bench sha c8ab834b…)
[21:12:58] P1 ok (no loom-serve process)
[21:12:58] P1b ok (previous arm program a31c5bca… backed up; installed a31c5bca…)
[21:12:59] P2 serve --model=…/inkling-apu-smoke-arm-fp4.json --memory_bytes=64gib (timeout 600s) pid 1432979
[21:13:14] P3 registration=ready at t=16s polls=4
[21:13:15] P4 arm completion rc=0: {"id":"loom-1",…,"model":"inkling-apu-smoke-arm-fp4",…
           "finish_reason":"length","usage":{"prompt_token…
[21:13:16] P6 arm program sha read back from the package: a31c5bca… (== installed)
[21:13:27] P5 ok (unit active and /health ok after 12s)
[21:13:27] P6 drop-in unchanged (0 bytes)   [21:13:27] P6 unit=active guard=active
[21:13:27] P6 bench program sha read back from /home/austinsr/models/Inkling-attnv2-pool64:
           c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3 (== registered)
[21:13:27] P6 v1/models lists inkling-apu-pool64-d3-rebased
[21:13:29] P6 one real completion on the bench rc=0: {"id":"loom-1",…,"model":"inkling-apu-pool64-d3-rebased",…
[21:13:29] P6 gpu/amdgpu/kfd journal lines since t0: 0
[21:13:29] CELL fp4-arm-night DONE total 31s exit=0
```

`/v1/status` samples (`fp4-arm-night/poll.tsv`, `/health` + `/v1/status` + the serve pid's CPU
ticks; trap 50: `/health` says 503 until the model is ready, and `/v1/status` carries the reason):

| t (s) | /health | /v1/status | cpu ticks |
|---|---|---|---|
| 1 | 503 | 200 | 1 |
| 6 | 503 | 200 | 3,879 |
| 11 | 503 | 200 | 7,922 |
| 16 | **200** | 200 | 8,672 |

The compile summary inside `status-final.json` for that boot: `commands 289, kernels 4,642,
reused_kernels 47,071, entries 51,713, workers 8, errors 0, warnings 0` and
`preparation_duration_ns 11,094,666,779`.

All artifacts are committed here: `cell.log`, `poll.tsv`, `status-final.json`, `status/s1..s4.json`,
`arm-gen.json`, `verify-bench-gen.json`, `v1-models.json`, `program-before.sha`,
`program-restored.sha`, `serve.log`, `serve-tail.txt`, `spid`, `dropin-before.txt`,
`dropin-after.txt`, `journal-gpu.txt` (empty = 0 lines), plus `arm_cell.sh` and `status_read.py`.

## 4. What this session added to Job A (and the one contradiction)

* **The cell had run but the campaign had no result.** The earlier lane's campaign
  (`apu-bench-20261210`) has `REPORT.md`, `records/` and `work/partA|partB`, but no `results/`
  directory; the fp4 cell's record existed only as `records/fp4-pool-bound-fix-20261211.json`
  with a one-line `verification.result`. This session ran a second cell and wrote the result file
  you are reading, with the raw artifacts next to it.
* **The decks were not in the campaign.** The deck the cell booted
  (`/home/austinsr/loom-decks/inkling-apu-smoke-arm-fp4.json`) and the production deck the unit
  uses (`inkling-apu-pool64-d3-rebased.json`) existed only on the GPU host. Both are committed
  here as byte-identical copies (verified: `cfc140456b11…` 986 B and `6db07d0a50da…` 1,530 B —
  the second matches the sha quoted inside the first's own `options.notes`, which is the check
  that the arm deck really is the production deck with only `name`/`model.path` changed).
* **The pool bound was missing** for the fp4 program even though the cell had run:
  `pool-bound-fp4-derived.txt` now derives it (section 2) and the tool (`pool_bound.py`) is
  committed so the number is regenerable, and the pre-fix program's own bound set is inventoried
  in `fp4-pre-fix-e13ed2b8.assumes.txt`.
* **Contradiction with the task's fact list, and its resolution.** The fact list says Job A's
  blocker is still open ("the fp4 package was rejected"); it had in fact already been fixed and
  recorded by the `apu-bench-20261210` lane (issue `57f27268-…`, fix shipped in
  `patch_fp4_pair.py::fix_pool_bound()`, cell `fp4fix-64` → ready). The correction in the fact
  list that *does* matter is the arithmetic one in section 2: the naive floor at the fp4 divisor
  is 5,315,553, the SDK materializes 5,315,552, and the number the task quotes (5,315,552) is the
  right bound for the d3 deck — the file records which is which, so nobody re-derives a third
  value at 03:00.

## Friction

* `pool_bound.py` takes the deck path as an argument, but the arm deck existed only on the GPU
  host, so the invocation could not even be written from the repo. Fixed: both decks are now
  committed in this directory (`deck-inkling-apu-smoke-arm-fp4.json`,
  `deck-inkling-apu-pool64-d3-rebased.json`), so
  `pool_bound.py deck-inkling-apu-smoke-arm-fp4.json …` resolves from the campaign.
* `arm_cell.sh` needs 6–8 positional arguments (`LABEL PKG DECK MEM PROGRAM PROGRAM_SHA BENCH_PKG
  BENCH_SHA [CAP_S] [GEN]`) and nothing in the campaign recorded the correct values; the values
  used are now written into `cell.log` and this file. Friction fix: a small registry of arms → their
  package/deck/program shas, so a cell invocation is `arm_cell.sh fp4-night` instead of 8
  arguments copied from a chat message.
