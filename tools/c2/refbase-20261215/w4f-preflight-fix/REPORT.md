# W4-F — the project preflight dtype table (ids 30/40, the q8_0 spelling, and the shift)

Lane: `refbase-20261215/w4f-preflight-fix`. Target file: `tools/c2/apu-rebase-batch-20261206/preflight.py`.
Written 2026-12-15. **No commit.** The target file was edited **in place** (minimal, reversible: it is a
tracked file, `git checkout -- tools/c2/apu-rebase-batch-20261206/preflight.py` restores it; the diff is
also saved here as `preflight-dtype-table.diff`).

```
sha256 before  010707c930035decd59fe97d37b4791fcb2a809166e81d715ad2acd9152676e0   (== git HEAD bcc3981)
sha256 after   73ac5db671892e56cea2768c5a55eeaeb306ddce3d1aef968ee21944ee2d2619
git diff --numstat   69 insertions(+), 17 deletions(-)   (12 comment, 9 table rows, 1 parser token, 47 test)
```

## The table bug

The lane brief said three things. Two are confirmed, one is **wrong and I retract it here**:

1. **ids 30 and 40 are missing** — confirmed. `GGUF_TYPE_BYTES` at `HEAD` ends at id 16, so `BF16` (30)
   and `NVFP4` (40) raise `GgufError: tensor ... dtype N is not in the size table`. Those are the only
   two ids the unsloth Inkling-2-Mini GGUFs use besides 0 and 8 (`out_casper/spans.json`: 508 f32,
   154 q8_0, 32 bf16, 40 nvfp4 in the old file).
2. **id 8 is mis-spelled** — confirmed, and its size consequence is nil: `HEAD` spells id 8
   `(64, 68) # Q8_1`. `68 = 2 x 34`, so `ceil(n/64)*68 == ceil(n/32)*34` for every `n`; the two
   spellings are *always* byte-identical. What was wrong is the **name and the block shape**: id 8 in
   the ggml enum is `Q8_0` = 2-byte scale + 32 one-byte values per 32 elements = **34 B per 32**.
   (Measured: `shift_demo.py`, id 8 goes `5640192 -> 5640192` on a `2304x2304` record — unchanged,
   as predicted. The H2 note in `h2-ckpt-diff/gguf_head.py:38-41` reached the same conclusion.)
3. **"the table stops at id 28"** — **not true of `preflight.py`.** At `HEAD` its largest id is **16**.
   The table that stopped at 28 is **`tools/c2/refbase-20261215/h2-ckpt-diff/gguf_head.py`'s own copy**
   (still visible in the file, lines 32-62: `0..28`, then 30 and 40 appended from evidence). So
   `h2-ckpt-diff/DIFF.md` friction 1 and the brief both mis-attribute the 28 to `preflight.py`; the
   `? unknown` print (72 of 734) came from `gguf_head.py:200`, which is a *different* tool with a
   *different* failure mode (per-tensor `? unknown` instead of a raise).

**The real defect is bigger than "add 30 and 40"**: from id 2 up, `HEAD`'s table was a **shifted copy of
the ggml enum**. Observed (before → what the id actually is):

| id | `HEAD` said | ggml enum says | consequence |
|---|---|---|---|
| 2 | `(1,2)` BF16 | Q4_0, 18 B/32 | **9x too small, silently** |
| 3 | `(32,18)` Q4_0 | Q4_1, 20 B/32 | 10% small, silently |
| 4 | `(32,20)` Q4_1 | (unused) | — |
| 5 | `(32,21)` Q5_0 | (unused) | — |
| 6 | `(32,24)` Q5_1 | Q5_0, 22 B/32 | 9% large, silently |
| 7 | `(32,33)` Q8_0 | Q5_1, 24 B/32 | 37% large, silently |
| 8 | `(64,68)` Q8_1 | Q8_0, 34 B/32 | size equal, name wrong |
| 9-16 | Q2_K…Q4_XS/IQA_IQ4_N geometry | Q8_1/Q8_K…IQ2_XXS | mixed wrong geometry, silently |
| 30, 40 | absent | BF16, NVFP4 | raise (the 72 unsizable tensors) |

The shift was **latent for H2's evidence** only because those two files happen to use ids 0, 8, 30, 40 —
where 0 is right, 8 is size-neutral, and 30/40 were the ones that raised. Measured demonstration
(`logs/shift-demo.log`): a `2304x2304` Q4_0 tensor (id 2) was sized **10,616,832 B** by `HEAD` where the
answer is **2,985,984 B**.

## Fix

Two hunks in `preflight.py`; nothing else in the repository was touched.

* **`GGUF_TYPE_BYTES`** replaced with the nine ids that a record binds (below), each carrying a comment
  that names the record; ids 9-29 are now **deliberately absent** so they raise instead of guessing
  (the file's own doctrine: "an unknown dtype means an unknown size, and an unknown size must not
  silently become a PASS"). The previous 9-16 entries were not kept: their geometry sat on the wrong
  ids (e.g. old id 12 carried Q5_K's 192 B/256 where the enum's id 12 is Q4_K's 144), so keeping them
  would have preserved a silent mis-size.
* **`gguf_tensors` dims unpacking**: `struct.unpack_from("<%dQ" % ndim, ...)[0]` reduced the dims to
  its *first* element, so `for d in dims` raised `TypeError: 'int' object is not iterable` on **every**
  tensor of every GGUF — one `[0]` removed. This is required to exercise the table at all (and it is
  the whole of the parser diff); see "Pre-existing findings" for what it did not fix.

```
    0: (1, 4),      # F32
    1: (1, 2),      # F16
    2: (32, 18),    # Q4_0
    3: (32, 20),    # Q4_1
    6: (32, 22),    # Q5_0
    7: (32, 24),    # Q5_1
    8: (32, 34),    # Q8_0: 2-byte scale + 32 one-byte values per 32 (not Q8_1 64/68)
    30: (1, 2),     # BF16
    40: (64, 36),   # NVFP4: 4x UE4M3 block scale + 32 B of nibbles per 64 values (0.5625 B/elem)
```

NVFP4 is written `(64, 36)` — the block the brief states (36 B per 64 values) rather than
`gguf_head.py`'s `(16, 9)`. Both reproduce both sides' nvfp4 spans exactly (every nvfp4 element count
here is divisible by 64); `(64, 36)` is the block as measured, with no 16-element granularity implied.

## Test/evidence

**1. `--selftest` existed (11 cases); extended to 14** — three new cases, all hermetic, run in the same
function. `logs/selftest-after.log`:

```
PASS gguf table: ids 2/6/7/8 are the ggml enumerators, not the shifted spellings
PASS gguf table: the four dtype ids of the Inkling-2 GGUFs reproduce their measured spans
PASS gguf table: an id with no record raises instead of being sized with a guess
preflight selftest: OK
```
(the 11 pre-existing cases still pass; the added fixture is a metadata-free GGUF header built in a temp
file, asserting the four real records `output.weight` id 8 → 492,106,752 B,
`blk.0.attn_sink_proj.weight` id 30 → 110,592 B, `blk.0.ffn_down_exps.weight` id 40 → 191,102,976 B,
`loop_kv_res_query.weight` id 0 → 221,184 B — dims and spans as recorded in `out_casper/spans.json`.)

**2. Span check against H2's evidence** — `span_check.py` replays all 734 (old) / 744 (new) recorded
`(name, dtype_id, dims)` records through a synthesised GGUF v3 header and requires the table to return
H2's **measured** span for each, and the parser's per-file byte total to equal the recorded data section.
No GGUF exists on this box (they live on casper at `/opt/loom/...` and `/home/austinsr/ref9700-gguf3/...`),
so the header is reconstructed from the recorded records — only the table/parser is under test, never
the file. Before (`baseline/preflight-before.py`, byte-identical to `HEAD`) vs after:

```
$ span_check.py --preflight .../baseline/preflight-before.py
old: 734 tensors, resolved 662, unknown-dtype 72 {30: 32, 40: 40}, span mismatches 0, parser TypeError: 'int' object is not iterable
new: 744 tensors, resolved 672, unknown-dtype 72 {30: 32, 40: 40}, span mismatches 0, parser TypeError: 'int' object is not iterable
span check: FAILED

$ span_check.py --preflight tools/c2/apu-rebase-batch-20261206/preflight.py
old: 734 tensors, resolved 734, unknown-dtype 0 , span mismatches 0, parser 734 tensors 17617780736 B
new: 744 tensors, resolved 744, unknown-dtype 0 , span mismatches 0, parser 744 tensors 17617780736 B
span check: OK
```

**72 → 0 unknown on both files**, and the parser's byte total per file is **17,617,780,736 B**, identical
to `spans.json`'s `accounting.data_bytes` (and to `sum_recorded_spans`) on both sides. Machine-readable:
`out/before.json`, `out/after.json`.

**3. `shift_demo.py`** (the ids H2's evidence does not exercise), `logs/shift-demo.log`:

```
tensor          id  dims                   before       after        verdict
q4_0.weight      2  2304x2304              10616832     2985984      ok  [Q4_0 is 18 B per 32; old table had id 2 = BF16, 2 B/elem]
q5_0.weight      6  2304x2304              3981312      3649536      ok  [Q5_0 is 22 B per 32; old table had id 6 = Q5_1, 24 B/32]
q8_0.weight      8  2304x2304              5640192      5640192      ok  [Q8_0 is 34 B per 32; old spelling (64,68) sizes identically but is not q8_0]
bf16.weight     30  2304x24                unknown      110592       ok  [absent from the old table -> unknown]
nvfp4.weight    40  1152x2304x128          unknown      191102976   ok  [absent from the old table -> unknown]
```

**4. Consumers/census check (task item 3).** `GGUF_TYPE_BYTES` has exactly one consumer at `HEAD`:
`preflight.gguf_tensors` (`grep -rn GGUF_TYPE_BYTES --include=*.py .` → 3 hits, all in `preflight.py`:
the definition and the two uses in `gguf_tensors`; no other repo file imports or copies it). There is **no census or
gate inside `apu-rebase-batch-20261206/` that consumes it**: `analyze.py` never mentions gguf/dtype,
`window.py` only *invokes* the check (`package_preflight()` → `results/<label>-preflight.json`), and
`stage.sh` only ships the file. Nothing must be re-run for this fix, but **two things are now stale**:
`CONTROLS.md` (§0 "selftest (11 cases)" and the box copy's `md5 81b45d7e1753921221679f796c3ad548`) and
the staged copy on strix-play — re-stage before the next window (`stage.sh` scp's `preflight.py`).
The historical record `onbox/results/20261207T012038Z/package-preflight.json` is not affected: it stays
as measured, and it is evidence for finding 1 below.

## Gate

```
$ bash gate/check.sh
derive: registries and rendering match the records
  REVIEW_REQUIRED  claims   m.dab... (7 pre-existing review items, unchanged by this lane)
  WAIVED           rendering ...
  loom-optimized-bench-record revision 1 — coverage: 174/184 verified (95%) — 174 verified, 5 review_required, 5 waived
  5 item(s) need a human: `research-gate coverage` lists them
  no blocking defect
rc=0
```
Green (`logs/gate-check.log`). `python3 -m py_compile` on the edited file: OK. No number in this report
is registered in `gate/measurements.json` because none of it is a benchmark figure.

## Friction (three lists)

**Unclear directions**
- *"the edited file itself may be edited in place ONLY if you keep it minimal and reversible ... otherwise
  put the proposed diff in your report and leave the original untouched"* — the brief's own facts
  (ids 30/40/8) turned out to describe a *different file's* table and to understate the defect by seven
  rows. I chose **in-place, minimal, with the diff saved here and the before/after sha recorded**, because
  a proposal-only answer would have left a table that silently mis-sizes Q4_0 by 9x for another lane to
  trip over; the alternative (leaving it) is only safe if no card ever carries a non-{0,8,30,40} GGUF.
- *"expected 72 -> 0 on the old file"* — `preflight.py` never printed `? unknown`; it raised `GgufError`
  on the first unknown dtype, so there was no per-tensor count to go 72 → 0 in its own semantics. I
  produced both readings: per-tensor resolution through the table (72 → 0, matching the brief) and the
  parser's behaviour (one `GgufError`, then a `TypeError` nobody had hit).

**Surprising defaults**
- `gguf_tensors`' `[0]` on a multi-field `unpack_from` made the function raise `TypeError` for *any*
  GGUF, not just an exotic one; the existing selftest never touched a GGUF, so 11 green cases hid it.
  Cost: one extra hunk plus the discovery that in-window PASS verdicts were reached without this leg.
- The old table's `(64, 68)` for id 8 is *arithmetically identical* to `(32, 34)` for all inputs, so a
  span check can never distinguish the spellings — the "mis-spelling" was cosmetic for sizes and only
  damaging as documentation. Cost: I had to build `shift_demo.py` to show the ids that *do* differ.

**Missing tooling**
- No GGUF on this box (the 17.6 GB files are on casper), so no real-file end-to-end parse was possible
  without touching a remote host. Workaround: reconstruct the v3 header from `spans.json`'s recorded
  tensor records (`span_check.py`, 734/744 tensors, byte totals compared to the measured data section).
  Cost: the reconstructed header carries `n_kv = 0`, which is precisely the path that hides finding 1.
- No `--selftest` coverage of `gguf_tensors` existed to extend; the three cases here are new, and they
  need a header builder (`_gguf_fixture`) that now lives in the file (30 lines).

## Pre-existing findings (max 5)

1. **`gguf_tensors` cannot parse a real GGUF, and the failure is silent in the verdict.** Its metadata
   loop advances 8 bytes over the key *length* but never the key *bytes*, and treats value type 4 as
   STRING (4 is UINT32; STRING is 8). Reproduced here (`GgufError: metadata value type 1701733735 is not
   supported`), and it is already in the committed record:
   `onbox/results/20261207T012038Z/package-preflight.json` →
   `"checkpoints": {"weights/Inkling-2-Mini-Swift-nvfp4-q8.gguf": null, ...}` with
   `"checkpoint_errors": "...: metadata value type 1701733735 is not supported"` **and still
   `"verdict": "PASS"`**. So the dtype table was *unreachable*, not merely wrong, on the one real package
   this check has ever been run against: any tensor only a checkpoint could provide becomes "unresolved"
   → REFUSE with the misleading "the package provides no such parameter". **This table fix has no effect
   on a real verdict until that loop is fixed** (arrays such as `tokenizer.ggml.tokens` need handling
   too, which is why I did not attempt it here). Written up, not fixed.
2. **`tools/c2/refbase-20261215/h2-ckpt-diff/gguf_head.py` still carries the same shift for ids 2-29**
   (`2: bf16 (1,2)`, `7: q8_0 (32,33)`, `26: bf16_alt`, `28: fp8`, `12: q5_k 192`) — it fixed 8/30/40
   from evidence but not the rest, and its inline comment "as spelled in preflight.py" now points at a
   table that no longer says that. Its spans are still right for the files it was used on (only ids
   0/8/30/40 appear), but it will mis-name and mis-size any Q4_0/Q5_x/IQ file. Out of my write scope.
3. **`preflight.py` has no test that a GGUF is parsed at all** — 11 hermetic cases, none touching
   `gguf_tensors`, which is how the `[0]` bug survived. Fixed here (3 cases); the *coverage* gap remains
   for the metadata path (finding 1).
4. **`CONTROLS.md` records a box copy by md5 (`81b45d7e…`) and "11 cases"**, both now wrong. I could not
   edit it (write boundary) and could not verify the box copy (no card access this lane). Re-stage +
   re-record before the next window.
5. `h2-ckpt-diff/DIFF.md` friction 1 and this lane's brief both place the "stops at id 28" table in
   `preflight.py`; it is `gguf_head.py`'s copy (preflight's stopped at 16). The `? unknown` count 72/734
   is `gguf_head.py:200`'s print, not preflight's raise. Worth correcting in DIFF.md when that lane is
   next touched.