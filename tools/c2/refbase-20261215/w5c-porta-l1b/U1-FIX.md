# U1-FIX — `program/config.loom` ring geometry (lane W5-C, 2026-12-15)

**What this closes.** U1 was filed by lane W4-C
(`../w4c-porta-l1/records/u1-config-fix.md`): W2-D ported only the row list of
`q2-fp8kv/PLAN.md` section 2, which names `config.loom:33 kv_token_bytes` but not the other three
ring-geometry keys, so the patched manifest contradicted the patched program constants. W4-C
recorded the diff and deliberately did not apply it ("a design call, not a mechanical one").
W5-C applied it and proved what it does and does not change.

## 1. The fix (three values, `program/config.loom`)

| line | key | reference (f16) | patched now | forced by |
|---|---|---|---|---|
| `:39` | `@inkling.conv_origin` | 167772160 | **83886080** | `dispatch/hooks_attn.loom` `%o167772160` = 83886080 (patched ring end) |
| `:41` | `@inkling.ring_bytes` | 167772160 | **83886080** | 40 local visits × 2 097 152 B/visit (`storage.loom`, A5b) |
| `:43` | `@inkling.slot_bytes` | 171606016 | **87719936** | `storage.loom` `%recurrent_bytes` = ring 83886080 + conv 3833856 (A6) |

`:33 @inkling.kv_token_bytes` (4096 → 2048) was already a W2-D site and is unchanged by this work.

## 2. Applied through the generator, so a rebuild reproduces it

`apply_option_a.py` **is** the generator of `tmp_ref`, so the fix went into the generator, not into
the tree (task item 1). Diff `records/w2d-before/apply_option_a.py` → `w2d-porta-impl/apply_option_a.py`
(39 changed lines) adds:

```python
    # U1 fix (W5-C): the three remaining ring-geometry keys have to track the same halving --
    # left at the reference values they contradict the patched storage/hooks constants in the
    # same package (w4c-porta-l1/records/u1-config-fix.md; forced by the :33/31/37 rows).
    ("program/config.loom", 39,
     "config.def @inkling.conv_origin = 167772160 : index",
     ["config.def @inkling.conv_origin = 83886080 : index"],
     "forced"),
    ("program/config.loom", 41, ... "config.def @inkling.ring_bytes = 83886080 : index" ..., "forced"),
    ("program/config.loom", 43, ... "config.def @inkling.slot_bytes  = 87719936 : index" ..., "forced"),
```

plus the accounting and the docstring:

```python
 EXPECTED_COUNTS = {
-    "program/config.loom": 1,
+    "program/config.loom": 4,
 EXPECTED_TOTAL = sum(EXPECTED_COUNTS.values())      # 35 hunks (32 W2-D + 3 U1 config keys)
```

Result of `python3 apply_option_a.py` (`records/apply-option-a-postfix.txt`, the whole stdout):

```
patched: 6 files, 35 hunks (35 declared), 36 lines removed / 40 added
  program/config.loom                          4 sites  b7bbd0ef6e47 -> 9c9c0aacc780
  program/dispatch/hooks_attn.loom             6 sites  a2c0949a0ffb -> 3b615f513c85
  program/dispatch/spans.loom                  8 sites  ccf2f977ddd8 -> 3f1ce36a3c82
  program/kernel/attn/attn_kv_append.loom      6 sites  b66e77ebebff -> c953df426ec6
  program/kernel/attn/attn_tile.loom           6 sites  a320c25bb8b5 -> d8ac0888a4a7
  program/storage.loom                         5 sites  78575909fc39 -> d64f31aff8aa
```

`--check` on the patched tree passes (the script's own post-checks now include
`config.def @inkling.ring_bytes = 83886080` / `slot_bytes = 87719936` / `conv_origin = 83886080`,
one occurrence each, and the old f16 values zero occurrences).

`port-a.diff` regenerated: 14 diff hunks, 202 → 212 lines,
sha256 `6cf01545da383225aaaba50e…` → `3048ff0f98e50de5e8cdd807…`
(byte-identical copy kept at `records/port-a-postfix.diff`).

Read-back of the patched tree (`w2d-porta-impl/tmp_ref/program/config.loom:37-43`):

```
config.def @inkling.conv_bytes = 3833856 : index
config.def @inkling.conv_origin = 83886080 : index
config.def @inkling.ring_bytes = 83886080 : index
config.def @inkling.slot_bytes = 87719936 : index
```

## 3. L0 post-conditions (A5c, A7) — the two changes W4-C specified

`l0.py` diff (`records/w2d-before/l0.py` → `w2d-porta-impl/l0.py`, 43 changed lines):

* **A5c** previously asserted the `config.loom` diff set was exactly `{kv_token_bytes}`; it now
  asserts `{kv_token_bytes, conv_origin, ring_bytes, slot_bytes}` and that every other key is
  byte-identical to `tmp_ref_ref`.
* **A7** previously only checked that the conv state stayed f16; it now also asserts
  `@inkling.conv_origin == hooks %o167772160 == @inkling.ring_bytes` in the patched tree (and
  `== ` the reference's own ring in `tmp_ref_ref`), i.e. the origin tracks the *patched* ring end.

Proof the new assertions actually bite — the **new** `l0.py` run against the **pre-fix** tree
(`records/l0-newchecks-on-prefix-tree.json`, stdout `records/l0-newchecks-on-prefix-tree.txt`):

```
FAIL [A5c] A5c config.loom diff is exactly {kv_token_bytes, conv_origin, ring_bytes, slot_bytes} ...
FAIL [A7] A7 conv state size untouched (79872 B/visit, 48 visits, 3833856 B) and its origin equals the patched ring end
33/35 checks passed -> /tmp/l0-newonold.json
```

Post-fix run (task: "re-run l0.py (expect pass)") — `records/l0-postfix.json` +
`records/l0-postfix-stdout.txt`: **35/35 ok, `all_pass: true`**, including

```
PASS [A5c] ... changed: kv_token_bytes 4096 -> 2048; ring_bytes 167772160 -> 83886080
       (== 40 x 2097152, the same product as hooks %o167772160=83886080, checked in A5b);
       slot_bytes 171606016 -> 87719936 (== storage %recurrent_bytes=87719936, checked in A6);
       conv_origin 167772160 -> 83886080 (== ring end, the U1 fix from
       w4c-porta-l1/records/u1-config-fix.md; every other key byte-identical)
PASS [A7] ... @inkling.conv_origin 83886080 == hooks %o167772160 == @inkling.ring_bytes 83886080
```

The pre-fix L0 record (`records/l0-prefix.json`, old `l0.py`, 35/35) is kept for comparison.

## 4. Rebuild — the fix is provably inert at artifact level

`build.py --tree tmp_ref --out build/tmp_ref --roots <9 roots>` (`records/build-postfix-stdout.txt`)
recompiled all 9 roots; `build.json` (post-fix, `records/build-tmp_ref-postfix.json`) is
**byte-identical** to W2-D's committed record (`records/w2d-before/build-tmp_ref.json`, snapshot
taken before the rebuild). All six hsaco-bearing roots match to the byte, e.g.

```
inkling_attn_tile      29664 B  2ea93217b681481bb6e52a741bb82ddfbeabb16af688254f610c5137ad8bda14
inkling_attn_kv_append  9192 B  5192860e9e343531b9f68d21ab677272ae7b36958181d6e64b20ac3218d79cc6
```

Why: the linked modules of all six hsaco-bearing roots contain **no `config.def` line at all**
(`grep -c '^config.def' build/tmp_ref/<root>.link.loom` → `0`, and `^config.decl` → `0`, for each
of the six), i.e. `loom-link` resolves the config values into each root's closure instead of
emitting the manifest line. The three roots that do NOT compile are exactly the ones whose linked
module still carries unresolved `config.decl` lines (`@inkling.spans`, `@inkling.packet_capacity`,
`@inkling.tokens`) — a blockage the upstream Q2 record itself lists as not proven, unchanged by
this work (Pre-existing findings #2). So for the six compiled attn roots these three keys had **no
codegen consumer**, exactly as W2-D's A5c note said; the fix repairs the manifest's internal
consistency (and what any future consumer of `@inkling.ring_bytes`/`slot_bytes`/`conv_origin`
would read) without moving the binary.
The three non-attn roots (`inkling_capture_rows`, `inkling_fork_state`, `inkling_prep_spans`)
still fail to compile (`compile_rc: 1`, `status: "compile_failed"`) exactly as in W2-D's record —
see Pre-existing findings.

## 5. Docs regenerated

`python3 mkdocs.py` (task: "rebuild mkdocs if docs track hashes") regenerated
`CHANGES.md`, `BUILD.md`, `L0.md`, `records/hashes.json`; copies in `records/{CHANGES,BUILD,L0}-postfix.md`
+ `records/hashes-postfix.json`:

```
wrote CHANGES.md  13311 bytes  sha256 f20bb89aa48d3fda66ec7481ee2c69c21369f03a8d536ae56ddc81eb69201338
wrote BUILD.md    10300 bytes  sha256 56af6e51fdc6c20383ba886d4705d5b72e2359f48627ce75e79cf2353fe4a6a6
wrote L0.md       13695 bytes  sha256 fd9e0ee0e5fb5e236f14cd93390f0d823c61b72c08486e8e8b6a595092878a0d
wrote records/hashes.json  53569 bytes
```

`BUILD.md` is unchanged (its content is derived from `build.json`, which is unchanged); `CHANGES.md`
now retires the U1 row instead of listing it as unresolved, and the origin-key legend now covers the
3 `forced` config sites.

## 6. Independent check of W2-D's pristine-copy claim

`mkdocs.py` computes `pristine_copy_matches_source_of_truth` — see Pre-existing findings #1 for why
that expression is a tautology. W5-C verified the claim itself instead of trusting it: 79 files
compared between `/home/user/projects/loom-optimized/tmp/ref-r9700` and
`w2d-porta-impl/tmp_ref_ref` → **0 mismatches** (the f16 reader HSACO used for the differential
comes from that tree).
