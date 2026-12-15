# CHANGES.md -- W2-D (halogen) Port A -- fp8 e4m3 KV on the reference modular tree

- **Date:** 2026-12-15
- **Design of record:** `tools/c2/refbase-20261215/q2-fp8kv/PLAN.md section 2 (Option A)`
- **Skeleton syntax source:** `q2-fp8kv/skeleton/skel_fp8_attn_tile.loom, skel_fp8_kv_write.loom (compile-checked 2026-12-15)`
- **Source of truth (never edited):** `/home/user/projects/loom-optimized/tmp/ref-r9700`
- **Pristine copy:** `tmp_ref_ref (untouched cp -r of the source tree)` -- byte-identical to the source of truth (verified in `records/hashes.json`)
- **Patched copy:** `tmp_ref`
- **Unified diff:** `port-a.diff` (sha256 `3048ff0f98e50de5e8cdd807c23a04fdb70a40c3288d80f35acccbdc4208a615`, diff -ruN tmp_ref_ref tmp_ref (regenerated here and compared: equal))

## Change set (table)

**35 hunks / 35 sites in 6 files; 36 lines removed, 40 lines added.** Declared vs. applied site counts per file (from `records/hunks.json` vs `apply_option_a.py:EXPECTED_COUNTS`):

| file | sites applied | sites declared | sha256 pristine | sha256 patched |
|---|---:|---:|---|---|
| `program/config.loom` | 4 | 4 | `b7bbd0ef6e4768d5…` | `9c9c0aacc7806efc…` |
| `program/dispatch/hooks_attn.loom` | 6 | 6 | `a2c0949a0ffbd9a8…` | `3b615f513c85fced…` |
| `program/dispatch/spans.loom` | 8 | 8 | `ccf2f977ddd825ca…` | `3f1ce36a3c82a7e6…` |
| `program/kernel/attn/attn_kv_append.loom` | 6 | 6 | `b66e77ebebffc2c8…` | `c953df426ec622aa…` |
| `program/kernel/attn/attn_tile.loom` | 6 | 6 | `a320c25bb8b5b470…` | `d8ac0888a4a7ffbf…` |
| `program/storage.loom` | 5 | 5 | `78575909fc39c2d7…` | `d64f31aff8aa1afc…` |

Origin key (per site): **`plan`** = a row of PLAN.md section 2 (or the comment line that row names); **`forced`** = mechanically implied by a plan row -- a view type, a `index.assume` range or a manifest size that has to track a size the plan changed; leaving it stale would ship a wrong program. The forced sites are the 5 in `program/dispatch/spans.loom` (the fork-copy companion edit the plan marks mandatory) and the 3 `program/config.loom` ring-geometry keys of the U1 fix (`:39/:41/:43`, see the Unresolved-sites table).

### `program/config.loom` -- 4 sites (forced: 3, plan: 1)

| line | origin | before | after |
|---:|---|---|---|
| :33 | plan | `config.def @inkling.kv_token_bytes = 4096 : index` | `config.def @inkling.kv_token_bytes = 2048 : index` |
| :39 | forced | `config.def @inkling.conv_origin = 167772160 : index` | `config.def @inkling.conv_origin = 83886080 : index` |
| :41 | forced | `config.def @inkling.ring_bytes = 167772160 : index` | `config.def @inkling.ring_bytes = 83886080 : index` |
| :43 | forced | `config.def @inkling.slot_bytes = 171606016 : index` | `config.def @inkling.slot_bytes = 87719936 : index` |

### `program/dispatch/hooks_attn.loom` -- 6 sites (plan: 6)

| line | origin | before | after |
|---:|---|---|---|
| :55 | plan | `%o4096 = index.constant 4096 : offset` | `%o4096 = index.constant 2048 : offset` |
| :57 | plan | `%o4194304 = index.constant 4194304 : offset` | `%o4194304 = index.constant 2097152 : offset` |
| :62 | plan | `%o167772160 = index.constant 167772160 : offset` | `%o167772160 = index.constant 83886080 : offset` |
| :88 | plan | `%o4096 = index.constant 4096 : offset` | `%o4096 = index.constant 2048 : offset` |
| :90 | plan | `%o4194304 = index.constant 4194304 : offset` | `%o4194304 = index.constant 2097152 : offset` |
| :95 | plan | `%o167772160 = index.constant 167772160 : offset` | `%o167772160 = index.constant 83886080 : offset` |

### `program/dispatch/spans.loom` -- 8 sites (forced: 5, plan: 3)

| line | origin | before | after |
|---:|---|---|---|
| :100 | plan | `// Grid: x = 1024 chunks of 41896 words (the region is 42,901,504 words), y = span.` | `// Grid: x = 1024 chunks of 21416 words (the region is 21,929,984 words), y = span.` |
| :113 | plan | `%chunk_bytes = index.constant 167584 : offset` | `%chunk_bytes = index.constant 85664 : offset` |
| :114 | plan | `%words = index.constant 41896 : index` | `%words = index.constant 21416 : index` |
| :150 | forced | `%src = buffer.view %arena[%src_at] : buffer -> view<41896xi32>` | `%src = buffer.view %arena[%src_at] : buffer -> view<21416xi32>` |
| :151 | forced | `%dst = buffer.view %arena[%dst_at] : buffer -> view<41896xi32>` | `%dst = buffer.view %arena[%dst_at] : buffer -> view<21416xi32>` |
| :153 | forced | `%at = index.assume %j [range(%j, 0, 41895)] : index` | `%at = index.assume %j [range(%j, 0, 21415)] : index` |
| :154 | forced | `%value = view.load %src[%at] : view<41896xi32> -> i32` | `%value = view.load %src[%at] : view<21416xi32> -> i32` |
| :155 | forced | `view.store %value, %dst[%at] : i32, view<41896xi32>` | `view.store %value, %dst[%at] : i32, view<21416xi32>` |

### `program/kernel/attn/attn_kv_append.loom` -- 6 sites (plan: 6)

| line | origin | before | after |
|---:|---|---|---|
| :16 | plan | `%c16_o = index.constant 16 : offset` | `%c16_o = index.constant 8 : offset` |
| :18 | plan | `%c262144 = index.constant 262144 : offset` | `%c262144 = index.constant 131072 : offset` |
| :19 | plan | `%c32768 = index.constant 32768 : offset` | `%c32768 = index.constant 16384 : offset` |
| :20 | plan | `%c16384 = index.constant 16384 : offset` | `%c16384 = index.constant 8192 : offset` |
| :21 | plan | `%c256_o = index.constant 256 : offset` | `%c256_o = index.constant 128 : offset` |
| :90 | plan | `%dst = buffer.view %state[%dst_off] : buffer -> view<8xf16>`<br>`vector.store %value, %dst[0] : vector<8xf16>, view<8xf16>` | `%dstf = vector.extf %value : vector<8xf16> to vector<8xf32>`<br>`%dst8 = vector.fptrunc %dstf : vector<8xf32> to vector<8xf8E4M3>`<br>`%dst = buffer.view %state[%dst_off] : buffer -> view<8xf8E4M3>`<br>`vector.store %dst8, %dst[0] : vector<8xf8E4M3>, view<8xf8E4M3>` |

### `program/kernel/attn/attn_tile.loom` -- 6 sites (plan: 6)

| line | origin | before | after |
|---:|---|---|---|
| :43 | plan | `%cache_view = buffer.view %state[%cache_off] : buffer -> view<8192xf16>` | `%cache_view = buffer.view %state[%cache_off] : buffer -> view<8192xf8E4M3>` |
| :72 | plan | `%c = vector.load %cache_view[%at] : view<8192xf16> -> vector<8xf16>` | `%c8 = vector.load %cache_view[%at] : view<8192xf8E4M3> -> vector<8xf8E4M3>`<br>`%c = vector.extf %c8 : vector<8xf8E4M3> to vector<8xf16>` |
| :89 | plan | `%c = vector.load %cache_view[%at] : view<8192xf16> -> vector<8xf16>` | `%c8 = vector.load %cache_view[%at] : view<8192xf8E4M3> -> vector<8xf8E4M3>`<br>`%c = vector.extf %c8 : vector<8xf8E4M3> to vector<8xf16>` |
| :231 | plan | `%c32768 = index.constant 32768 : index` | `%c32768 = index.constant 16384 : index` |
| :232 | plan | `%c16384 = index.constant 16384 : offset` | `%c16384 = index.constant 8192 : offset` |
| :234 | plan | `%c262144 = index.constant 262144 : offset` | `%c262144 = index.constant 131072 : offset` |

### `program/storage.loom` -- 5 sites (plan: 5)

| line | origin | before | after |
|---:|---|---|---|
| :12 | plan | `// Recurrent region: local ring of 40 visits (4096 B per entry, 1024 entries), then the conv state of 48 visits at ring_bytes + visit * 79872.` | `// Recurrent region: local ring of 40 visits (2048 B per entry, 1024 entries), then the conv state of 48 visits at ring_bytes + visit * 79872.` |
| :31 | plan | `%kv_token_bytes = scalar.constant 32768 : i64` | `%kv_token_bytes = scalar.constant 16384 : i64` |
| :32 | plan | `%page_bytes = scalar.constant 262144 : i64` | `%page_bytes = scalar.constant 131072 : i64` |
| :34 | plan | `%plane_token_bytes = scalar.constant 4096 : i64` | `%plane_token_bytes = scalar.constant 2048 : i64` |
| :37 | plan | `%recurrent_bytes = scalar.constant 171606016 : i64` | `%recurrent_bytes = scalar.constant 87719936 : i64` |

## How the change set was applied (fail-closed contract)

`apply_option_a.py` is the only thing that edits `tmp_ref`; it carries the site table above and refuses to write anything else. Contract, quoted from the script:

```
Fail-closed contract (AGENTS: no silent edits):
  F1  before touching a file its sha256 must equal the sha256 of the same path under
      PRISTINE -- patching twice or patching a hand-edited file aborts;
      in --check mode the target must instead be byte-equal to the recomputed result.
  F2  every site names a 1-based line number and the EXACT expected text at that line
      (multi-line hunks carry the whole block); any mismatch aborts with file:line,
      expected and found.
  F3  per-file and global site counts must equal the declared EXPECTED_COUNTS.
  F4  after the edit, every post-condition regex must match its declared occurrence
      count in the patched text -- this is what catches the 2x element-size class of
      error (a `view<8xf16>` left on an f8E4M3 region, a stale `view<41896xi32>`, a
      stray 32768/262144/4096/171606016 left behind).
  F5  files not listed in EXPECTED_COUNTS must be byte-identical to pristine.

```

Recorded output: `records/hunks.json` (sha256 `a680d0da3b06fbe1…`) -- every hunk with its pristine text, the replacement, the origin, per-file shas and the counts above.

## Acceptance evidence: the diff applies cleanly to a pristine copy

```
$ cp -r tmp_ref_ref/ /tmp/w2d_mkdocs_pristine
$ patch -p1 --dry-run -i /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w2d-porta-impl/port-a.diff   # rc=0
  checking file program/config.loom
  checking file program/dispatch/hooks_attn.loom
  checking file program/dispatch/spans.loom
  checking file program/kernel/attn/attn_kv_append.loom
  checking file program/kernel/attn/attn_tile.loom
  checking file program/storage.loom
$ patch -p1 -i /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w2d-porta-impl/port-a.diff              # rc=0
  patching file program/config.loom
  patching file program/dispatch/hooks_attn.loom
  patching file program/dispatch/spans.loom
  patching file program/kernel/attn/attn_kv_append.loom
  patching file program/kernel/attn/attn_tile.loom
  patching file program/storage.loom
$ diff -r /tmp/w2d_mkdocs_pristine /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w2d-porta-impl/tmp_ref
  -> rc=0, trees identical: True (no output)
```

The tree rebuilt from the diff is byte-identical to `tmp_ref`, the tree `build.py` compiled and `l0.py` checked (see `BUILD.md`, `L0.md`).

## Unresolved sites

Listed rather than guessed. Each row is also reproducible from the records named.

| id | site | what is unconfirmed | what was done |
|---|---|---|---|
| U1 | `program/config.loom` `@inkling.conv_origin` / `@inkling.ring_bytes` / `@inkling.slot_bytes` | W2-D left the three keys at the reference (f16) sizes because PLAN.md section 2 names only `:33 kv_token_bytes`, which left the manifest contradicting the patched program constants (167772160 / 167772160 / 171606016 against the fp8 83886080 / 83886080 / 87719936 that `hooks_attn.loom` and `storage.loom` already carried). | **RESOLVED 2026-12-15 (lane W5-C)** -- the three values are now `forced` sites in `apply_option_a.py` (`:39/:41/:43`, 35 hunks) and `l0.py` A5c/A7 assert them (`ring_bytes == local_visits x ring_visit`, `slot_bytes == storage %recurrent_bytes`, `conv_origin == hooks %o167772160 == ring_bytes`); the rebuilt hsacos are byte-identical to the pre-fix build, which confirms the keys had no codegen consumer. Record: `../w5c-porta-l1b/U1-FIX.md` |
| U2 | `program/dispatch/hooks_attn.loom` -- source or generated? | The task notes the hooks may be generated (`scripts/gen_hooks.py` not found on venus; W2-B is locating it). The package contains no generator, so the file was treated as source and its pristine sha `a2c0949a0ffbd9a8…` was recorded before editing. If a generator appears, the same three constants belong in the template and this file must be regenerated, not hand-patched. | edited as source (6 sites, both hooks), sha recorded |
| U3 | fp8 for the 40 local (SWA) visits | The task facts say fp8 KV covers *global visits only -- the 40 SWA visits use an f16 ring*, while PLAN.md Option A keeps a single storage scheme: `program/storage.loom` has one `%kv_token_bytes` feeding both the global pool (`%pool_bytes`) and the 40-visit local ring, and one writer kernel, so per-visit element types are not expressible in that layout. The plan's reading (fp8 everywhere, ring halved to 83886080 B) was followed. | applied the plan; discrepancy flagged for the architect |
| U4 | `inkling_fork_state`, `inkling_prep_spans`, `inkling_capture_rows` roots | These compile in neither tree: `config.decl @inkling.spans`, `@inkling.packet_capacity`, `@inkling.tokens` have no exact `config.def` (Q1's "unresolved compile-time config" class; the roots are absent from `q1-build/census.json`). `spans.loom` is one of the six files this port changes, so the fork path's compilation could not be exercised. | refusals captured verbatim in `BUILD.md`; the fork-copy arithmetic verified statically instead (`l0.py` A7b/C7) and the root's link step succeeds (rc=0) |
| U5 | runtime page/pool admission for 64-token fp8 pages | The plan cites the SDK's `page_bytes` contract and the deployed 16-token fp8 package as precedent, but nothing on this host can prove that the runtime accepts a 131072 B page for this package without a device/service test. | not attempted (out of scope for Port A) |

