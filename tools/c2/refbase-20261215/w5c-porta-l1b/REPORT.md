# Lane W5-C (halogen) — Port A: reader L1 in the emulator + the U1 config fix

- **Date:** 2026-12-15 · **Work dir:** `tools/c2/refbase-20261215/w5c-porta-l1b/`
- **Task:** (1) apply the U1 config fix through the generator, update L0 A5c/A7, re-run L0, rebuild,
  regenerate docs; (2) run the `inkling_attn_tile` **reader** L1 that W4-C specified but never ran;
  (3) record it. No git commit, no card, no service, no casper write, `tmp/ref-r9700` untouched.
- **Detail docs:** `U1-FIX.md` (item 1), `READER-L1.md` (item 2), `CHANGES.md` (file inventory)
- **Headline:** L0 35/35 after the fix (and provably 33/35 before it with the new checks), the rebuilt
  hsacos byte-identical to W2-D's, and the reader L1 **PASS** — the patched fp8 reader's `out.raw` is
  **byte-for-byte the same 98 304 bytes** as the pristine f16 reader's on the same fixture.

---

## 1. U1 fix + L0

`program/config.loom` (patched tree, `:37-43` after the fix) — the three keys W4-C filed as U1 now
carry the fp8 sizes instead of the f16 ones:

```
config.def @inkling.conv_bytes = 3833856 : index
config.def @inkling.conv_origin = 83886080 : index     <- was 167772160
config.def @inkling.ring_bytes  = 83886080 : index     <- was 167772160
config.def @inkling.slot_bytes  = 87719936 : index     <- was 171606016
```

`apply_option_a.py` **is** the generator of `tmp_ref`, so the fix went into the generator (39 changed
lines): three new `forced` sites at `:39/:41/:43`, `EXPECTED_COUNTS["program/config.loom"]` 1 → 4,
`EXPECTED_TOTAL` 32 → 35. Re-running it reproduces the tree:

```
patched: 6 files, 35 hunks (35 declared), 36 lines removed / 40 added
  program/config.loom                          4 sites  b7bbd0ef6e47 -> 9c9c0aacc780
  program/dispatch/hooks_attn.loom             6 sites  a2c0949a0ffb -> 3b615f513c85
  program/dispatch/spans.loom                  8 sites  ccf2f977ddd8 -> 3f1ce36a3c82
  program/kernel/attn/attn_kv_append.loom      6 sites  b66e77ebebff -> c953df426ec6
  program/kernel/attn/attn_tile.loom           6 sites  a320c25bb8b5 -> d8ac0888a4a7
  program/storage.loom                         5 sites  78575909fc39 -> d64f31aff8aa
```
(`records/apply-option-a-postfix.txt`; `port-a.diff` regenerated 202 → 212 lines,
sha `6cf01545da383225…` → `3048ff0f98e50de5…`)

L0 post-conditions updated per `w4c-porta-l1/records/u1-config-fix.md` (A5c: the `config.loom` diff
set is now `{kv_token_bytes, conv_origin, ring_bytes, slot_bytes}`; A7: `conv_origin ==
hooks %o167772160 == ring_bytes`). **Proof the new checks are not vacuous** — the new `l0.py` run
against the *pre-fix* tree (`records/l0-newchecks-on-prefix-tree.json`):

```
FAIL [A5c] A5c config.loom diff is exactly {kv_token_bytes, conv_origin, ring_bytes, slot_bytes} ...
FAIL [A7] A7 conv state size untouched (79872 B/visit, 48 visits, 3833856 B) and its origin equals the patched ring end
33/35 checks passed -> /tmp/l0-newonold.json
```

Post-fix L0 run (`records/l0-postfix.json`, stdout `records/l0-postfix-stdout.txt`):

```
PASS [A5c] ... changed: kv_token_bytes 4096 -> 2048; ring_bytes 167772160 -> 83886080
       (== 40 x 2097152, the same product as hooks %o167772160=83886080, checked in A5b);
       slot_bytes 171606016 -> 87719936 (== storage %recurrent_bytes=87719936, checked in A6);
       conv_origin 167772160 -> 83886080 ... every other key byte-identical)
PASS [A7] ... @inkling.conv_origin 83886080 == hooks %o167772160 == @inkling.ring_bytes 83886080
35/35 checks passed, all_pass: true
```

Rebuild (`build.py`, all 9 roots, `records/build-postfix-stdout.txt`): `build.json` came out
**byte-identical** to W2-D's committed record (`records/w2d-before/build-tmp_ref.json`), e.g.
`inkling_attn_tile 29664 B 2ea93217b681481b…`, `inkling_attn_kv_append 9192 B 5192860e9e343531…`.
The six compiled roots contain no `config.def` line at all, so these three keys have no codegen
consumer — the fix repairs the manifest without moving a byte of binary (full argument in
`U1-FIX.md` §4). `mkdocs.py` regenerated `CHANGES.md` / `BUILD.md` / `L0.md` / `records/hashes.json`
(`BUILD.md` sha unchanged at `56af6e51…`, since the build record is unchanged); W2-D's hand-written
`REPORT.md` got a dated addendum because its "32 hunks / 32 sites … `6e2fde44…`" figures are now
stale (pre-edit copy: `records/w2d-before/REPORT.md`).

## 2. Reader L1

W4-C's `bridge/attn_tile-spec.md` was implemented as its **recommended first variant** — the
bit-identical differential (pristine f16 reader vs patched fp8 reader on one fixture) — which is
strictly stronger than an oracle compare because any delta can only be the port.

```
$ QUAL=/home/austinsr/rocjitsu-venus bash .../loom-bridge/run_bridge.sh "$PWD" "$PWD/spec.json" 1200
DEVICE name=AMD Radeon AI PRO R9700 arch=gfx1201 cus=32 wave=32 lds_kb=64 global_mem_gi=29.9 uuid=36393934626638323538363632633030
harness: ok kernel=inkling_attn_tile grid=[1,24,1] block=[128,1,1] args=20      (both arms, rc 0)
```

| arm | hsaco | `out.raw` sha256 |
|---|---|---|
| `bridge/r-fp8-global` (patched, `tmp_ref` build) | `2ea93217b681481bb6e52a741bb82ddfbeabb16af688254f610c5137ad8bda14` | `00d94f3c8256280836ded5507ad9a4faf9886b02a3560264184398a4090d0777` |
| `bridge/r-f16-global` (pristine, `tmp_ref_ref` build) | `c4ba2cfc4c8b928a2404501429f4e24e69b3c0be1a494272850a254060320741` | `00d94f3c8256280836ded5507ad9a4faf9886b02a3560264184398a4090d0777` |

```
"gate": "PASS"   "identical": true   "n_values": 24576   "values_differing": 0
"max_abs_diff": 0.0  "max_rel_diff": 0.0  "rel_l2": 0.0   "n_nan_a": 0  "n_nan_b": 0
```

Fixture chain (all sha-verified, `bridge/fixtures.json`): the fp8 arm's `state.raw` **is** the page
W4-C's writer put in the emulator (`3b418cce664ce5c2…`, equal to the locally regenerated expected
page); the f16 arm's `state.raw` is the same cache re-laid out at the f16 layout (element *i* =
`fp8_e4m3_decode`(byte *i*), 262 144 B); `k_act.raw`/`v_act.raw`/`rows.raw` are sha-identical to
W4-C's; `spans.raw` sets `pos = 8` so the visible key range 8…15 splits 8 keys from the **cache** and
8 from the activations — with `pos = 0` the test would never read the cache. The two hsacos are the
same binaries W2-D/Q2 recorded, and W5-C independently confirmed `tmp_ref_ref` is byte-identical to
`tmp/ref-r9700` (79 files, 0 mismatches).

Emulator counters (`records/plugin-counters.json`) show the two binaries differ exactly where the
port changed: 345 408 vs 305 472 wave instructions (+13.1 %), `v_cvt_f16_f32_e32` 14 592 vs 2 304,
`v_bfe_u32` 14 592 vs 2 304, `global_load_b64` 1 632 vs 96 / `global_load_b128` 4 992 vs 6 528, with
identical matrix (1 536 `v_wmma_f32_16x16x16_f16`), LDS (23 616) and global-byte families — same tile
math, same data volume, different element path.

**Sensitivity control** (`bridge/r-fp8-mutate`, `records/mutation-control.json`) — a bit-identical
differential can still be vacuous, so one fp8 byte was changed (token 0, kv head 0, K, `0x3e →
0x38`) and the patched run repeated: `out.raw` becomes `8270a411a17ed3c3…`, with
`values_changed: 3072` = 8 tokens × **exactly query heads {0,1,2}** × 128 dims — the three query heads
that share kv head 0 under the GQA 3:1 mapping. The reader's output is a function of the fp8 page and
addresses it per the patched layout.

## 3. What remains

**Is Port A L1-complete?** The two attention roots that Port A touches now have L1 runs on the
emulator: `inkling_attn_kv_append` (W4-C, `w-global` + `w-local`, `state.raw` sha-identical to the
oracle's `expected.raw`) and `inkling_attn_tile` (this lane, patched-vs-pristine bit-identical +
mutation control). With the U1 open item also closed, **Port A's remaining work is not "fix the port",
it is breadth**:

1. **The tile's decode/split arm** — mode 1 (`dc_single`, `len == 1`) and the `partial.raw`
   accumulation path never executed (the partial stayed at its `0xAA` init in both arms). This is the
   biggest single uncovered branch of the reader.
2. **Pool addressing with a non-zero `kv_origin`** — both arms used page 0, where the global and local
   formulas coincide; the `(visit/6)*pool_bytes` vs `(visit − visit/6)*ring_visit` divergence is only
   checked statically (L0 A5/A5b).
3. **Multi-span / multi-tile grids** — 1 span, 1 tile, 8 tokens; a full 16-token tile and its masked
   tail are untested dynamically, and the writer pair never covered a span with `len > cap`.
4. **`L1.2` numpy oracle for the tile math** — W4-C's oracle covers the fp8 round-trip and the
   attention math, not the tile kernel's own math; binary-vs-binary equality proves the port, not the
   arithmetic.
5. **3 of the 9 roots still don't compile** (`inkling_capture_rows`, `inkling_fork_state`,
   `inkling_prep_spans`) — an upstream blockage (Pre-existing findings #2), so those roots cannot have
   any L1 until it clears.
6. **L2+ for the campaign** — the runtime capacity-admission item from `q2-fp8kv/PLAN.md` (131 072 B
   pages) and on-device serving are outside L1 and outside this lane.

---

## Friction

**Unclear directions**
1. Where the regenerated L0 record belongs: `l0.py --out` defaults to `w2d-porta-impl/records/l0.json`
   (overwriting W2-D's record) while W5-C's own records live in `w5c-porta-l1b/records/`. The task said
   "update … re-run l0.py" without naming the destination. I wrote both (the generator's own default in
   w2d, plus a copy in w5c) and kept the pre-fix record at `records/w2d-before/l0.json`.
2. "rebuild the affected roots" — `build.py` has no "affected" mode (only `--roots <list>`); I rebuilt
   all 9. Whether the task wanted a 1-root rebuild or the full set is not stated; full is safer but
   slower.
3. Whether the *hand-written* `w2d-porta-impl/REPORT.md` was in scope for "keep a record of every
   edit". It became factually stale (32 → 35 sites, `config.loom` sha) as a side effect of the fix, so I
   added a dated addendum and a backup rather than leaving the contradiction (see `CHANGES.md` row).

**Surprising defaults**
1. `apply_option_a.py` and `port-a.diff` count **sites per file** (35) while `port-a.diff` itself has
   14 `@@` hunks (202 → 212 lines) — two incompatible counting conventions in one lane; the earlier
   W2-D doc quoted 32, the new output quotes 35, and neither number is derivable from the other without
   reading the script.
2. `mkdocs.py` writes `BUILD.md`/`L0.md`/`CHANGES.md` from `build.json` and `records/l0.json`, so
   regenerating docs after a *behaviour-neutral* rebuild silently changes two of three docs and leaves
   the third's sha identical — easy to misread as "docs not updated".
3. `run_bridge.sh` puts the plugin logs in `<workdir>/plugin-out/` and rewrites them per run, so
   artifacts must be hashed/copied by hand (no `--out-dir`), and its default 300 s timeout plus
   `guest/.run_bridge.lock` serialise runs silently.
4. `l0.py --out` (see above) overwrites the lane's L0 record when run from its own directory.

**Missing tooling**
1. No shared fixture/spec generator for "any root's L1" in the bridge: W4-C had
   `gen_writer_inputs.py`, W5-C had to write `gen_reader_inputs.py` from scratch, and the two now
   duplicate the same formats (spans table, rows record + page map, activation buffers). A single
   `gen_inputs.py <root>` in `loom-bridge` would remove the re-derivation and the risk of an
   unrepresentative fixture (e.g. `pos = 0` making the reader blind to the cache).
2. No pair-comparison tool in the bridge: `run_bridge.sh` reports rc only; every lane re-implements
   "hash the outputs, byte-compare, numeric-compare" (`w4c …/check_*`, now `check_reader_pair.py`).
   Built-in `compare <dirA> <dirB>` would standardise the acceptance artifact.
3. No cross-lane registry of which roots have L1 records — answering "what remains for Port A" needed a
   manual diff of `w2d-porta-impl`, `w4c-porta-l1` and `w5c-porta-l1b`. A `records/l1-coverage.json`
   (root → variants run → gate result) in the campaign dir would make item 3 of the report a lookup.
4. No way to record "spec written / spec run / spec passed" on the spec document itself:
   `w4c-porta-l1/bridge/attn_tile-spec.md` still reads *never run* and, being in the previous lane's
   directory, cannot be updated by the lane that ran it.

## Pre-existing findings

1. **`mkdocs.py`'s `pristine_copy_matches_source_of_truth` is a tautology.** It compares each
   `tmp_ref_ref/<rel>` hash against `sha(os.path.join(HERE, "tmp_ref_ref", rel))` — the same file twice
   (`apply_option_a`/`mkdocs` line in `patch_evidence()`), so the field can never be false; it never
   compares to `SOURCE_OF_TRUTH`. W5-C verified the claim itself: 79 files, 0 mismatches vs
   `/home/user/projects/loom-optimized/tmp/ref-r9700`. Fix: compare against `applier.SOURCE_OF_TRUTH`.
2. **3 of the 9 build roots do not compile** in W2-D's tree —
   `inkling_fork_state` / `inkling_prep_spans` / `inkling_capture_rows` fail with
   `error [SYMBOL/007]: config '@inkling.spans' / '@inkling.packet_capacity' / '@inkling.tokens'
   requires an exact definition for final compilation`, identical pre- and post-fix, and upstream
   `q2-fp8kv/records/skeleton-compile-20261215.json` already lists "whole-package compile (blocked on
   Q1 SYMBOL/005 packet_capacity collision)" as not proven. Not a W5-C regression; blocks any L1 for
   those roots.
3. **The two `port-a.diff` counting conventions disagree** (14 `@@` hunks vs 35 "sites/hunks") and W2-D's
   hand-written `REPORT.md` was not in `mkdocs.py`'s output set, so its figures went stale the moment
   the generator changed. `REPORT.md` should be generated (or its numbers derived) like the other three
   docs.
4. **The reader spec's status lives in the wrong lane.** `w4c-porta-l1/bridge/attn_tile-spec.md` is the
   only place the reader's launch args are documented, and its "never run" status cannot be corrected by
   the lane that ran it (W5-C may not write in w4c), so the campaign now holds two half-truths: w4c says
   "written, never run", w5c says "ran, passed".
5. **Emulator plugin `grid` field disagrees with the requested grid for `grid_x`** (reports
   `[128,24,1]` for a spec `grid [1,24,1]` with `block [128,1,1]`, while `workgroups: 24` is correct):
   the x dimension is reported in threads rather than workgroups. Harmless but it makes the log unsafe
   to diff against a spec without knowing the convention (same in W4-C's writer logs).
