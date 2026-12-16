# W13-B (halogen) — the in-package Loom half of the host-side `records[2]` write, and whether the C half is reachable

Date 2026-12-16 · lane dir `tools/c2/refbase-20261215/w13b-cov-hostloom/` · no card, no service
· **no git commit** (controller commits, per the dispatch).

## 0. Verdict

The Loom half exists and is built. Two forms are produced, both from a fail-closed scripted
patcher over the deployed control program `control.loom` (`ebe653e0…`):

| variant | file | what it is | verdict |
|---|---|---|---|
| **exact** | `casper-deployed.w13b-control-cov-exact.loom` | W12-B's prescription applied to the file W12-B cites: the bindings record is read as 5 fields and `rows[row][2]` is stored | **shippable** — the compiler's own printer reproduces exactly the intended 7 lines and nothing else; every other compiled artifact is byte-identical to the base |
| **dual** | `casper-deployed.w13b-control-cov-dual.loom` | the same write behind a runtime record-width test, so one file is correct on a 32-byte-record host *and* on a 40-byte-record host | correct but **not shippable as-is**: its per-root gfx1201 compile now reports a new `TARGET/001` diagnostic (§5) |

The C half **is** present on this host as source (`/home/user/projects/inkling/reference/hrx-system`,
2026-11-22) and the exact edit is citable to the line (§3), but it **cannot be built here**:
no `bazel` (the checkout pins 8.4.1 and no bazelisk), no `cmake`, no `clang`/`clang-18/19`, no
`ninja`, and no source tarball in the pip venv (§6). So the Loom half can be reviewed and
compiled now; it cannot be *exercised* on a host until a matching `loom-serve` binary exists.

## 1. Findings — Loom side

**Where the origins records are written in the package.** The deployed Inkling-2-Mini-fp8kv
package installs three program files; the one that materialises the host's bindings table into
the origins table is the **control program**:

| file | sha256 | role |
|---|---|---|
| `tmp/w10a-deploy/control.loom` | `ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633` | `@encode_state` — copies the host bindings record into the origins rows |
| `tmp/w10a-deploy/storage.loom` | `5133094f…` | allocates and zero-fills the tables (`origin_stride = 40`, `records[2] := 0`) |

`docs/CARD-DEPLOY-CONFIG.md:26` and `programs/MANIFEST.md` record control = `ebe653e0…`; the
same hash was re-taken from the live package on casper
(`/opt/loom/Inkling-2-Mini-fp8kv/program/control.loom`) earlier in this lane.

**Scope correction.** 534f6e73 (`w8a-combined/build/casper-deployed.w8a-combined.loom`, the
"deployed base" named in the task) and W11-A's `casper-deployed.w11a-det.loom` (`ff1433ea…`)
contain **zero** occurrences of `encode_state` — they are the **llm program**, 136
`kernel.def export(...)` roots. W12-B patched that same llm program
(`casper-deployed.w12b-cov.loom`, `73551b49…`, patch at line 21799, `+8` lines) and their own
report says that program-side store covers **at_fork events only**, so the host-side write
remains required. The host-side write lives in `control.loom`, which is what this lane patched;
`@encode_state` there matches W12-B's description line-for-line (verified in full this session,
`EXPECTED{2459…2486}` inside `mkw13b.py`).

**The 40-byte origins row and the missing fifth field.** `control.loom:2465-2468` derives the
row capacity as `buffer.length(%origins) / 40`; `storage.loom:67-68`
(`%origin_stride = scalar.constant 40`, `%map_origin = %bounded_rows * %origin_stride`) and
`storage.loom:151` (`view<[%row_count]x5xi64>`) prove the row is exactly 5 × i64 = 40 bytes, and
`storage.loom:168` zero-fills field [2] at table creation. `@encode_state` then writes
[0] read, [1] write, [3] position — and never [2], because the record handed to it by the host
has only four fields (their layout: row index, read origin, write origin, position). That is
exactly W11-A's "`records[2]` is host-written, the program cannot see it".

**What the Loom side CAN write vs what C must supply** (the precise division):

| value | owner | citation |
|---|---|---|
| row index, read origin, write origin, position | C, already published | `model.c:1148-1153` (`record`, `record+8`, `record+16`, `record+24`) |
| **`cov` (the contract's `cov := S`)** | **C, not yet published** — the 5th field, `record + 32`; the candidate expression is `row->step.source_position` (`model.c:1093`; W12-B §4 names this field) | new store, §3 |
| mapping record field 4 → `rows[row][2]` | **Loom** — this lane's patch | `control.loom:2471-2483` + the new load/store |

The Loom side can only ever store what the host put in the record; it cannot invent `cov`,
because at the moment `@encode_state` runs the function has no view of the ring — only the
bindings buffer and the origins buffer. Hence: **the rotation is C's, the publication is shared,
and the write of `records[2]` is Loom's half of a two-file change.**

## 2. Findings — C side (see also §6 for reachability)

The C half is the pair W12-B cited, re-read from the reference checkout this session:

```
loom/src/loom/serve/service/text/control.c:68    4ull * state->row_count * sizeof(int64_t),
loom/src/loom/serve/service/text/model.c:1149    ... .data + count++ * 32;
loom/src/loom/serve/service/text/model.c:1150-53 store record+0 = i, +8 = read_origin,
                                                 +16 = origin, +24 = row->position
loom/src/loom/serve/service/text/model.c:1155-63 the invoke args: bindings buffer, count,
                                                 origins buffer  == @encode_state's 3 params
```
The three invoke arguments at `model.c:1155-1163` are exactly `@encode_state(%bindings, %count,
%origins)` — that is the proof that the patched Loom function is the callee of this C path.

## 3. Implementation

`mkw13b.py` (16 KB, fail-closed): pins the base hash, asserts all 28 lines of the function
verbatim, asserts anchor uniqueness and SSA-name uniqueness, splices, then re-counts every
operation it touched; any mismatch aborts **before** writing. Output is byte-deterministic —
two fresh directories produced identical hashes (`artifacts.sha256` re-verified with
`sha256sum -c`).

**exact** (`w13b-control-cov-exact.patch`) — W12-B's change applied to `control.loom`:
* 5 lines modified: `view<[%length]x4xi64>` → `view<[%length]x5xi64>` on the `%records` view
  **and on all four `view.load` annotations** (each `view.load` names its view type);
* 2 lines added: `%cov = view.load %records[%i, 4]` and `view.store %cov, %rows[%row, 2]`.

  > **Correction to W12-B's sizing.** They sized the Loom half at "2 lines". It is 7 touched
  > lines (5 modified + 2 added), because widening a `buffer.view` invalidates every `view.load`
  > that names it. The 2-line version does not compile; the 7-line version does (verified §4).

**dual** (`w13b-control-cov-dual.patch`) — the same write plus a runtime record-width test so
that the *one* artifact is correct before and after the C change:

```
%w13b_row_bytes = scalar.divui (buffer.length %bindings as i64), %capacity64   ; %capacity64 = origins/40
%w13b_has_cov   = scalar.cmpi eq, %w13b_row_bytes, (40 : i64)
scf.if %w13b_has_cov { <5-field body: writes [0],[1],[2],[3]> } else { <legacy body verbatim> }
```
Why this is exact rather than heuristic: `row_count == buffer.length(%origins)/40` is *exact*
(storage.loom sizes the table at `rows * 40`, and `control.loom:2467-2468` already divides by
that same 40), so `buffer.length(%bindings) / row_count` is 32 on today's host (`control.c:68`)
and 40 on a patched host, with no rounding. Anything other than 40 selects the legacy body
byte-for-byte — the W11-A staging rule ("the fix is a no-op, never a regression"). Note the
`scalar.cmpi` type annotation is the **operand** type (`: i64`), not `: i1` — the first draft
used `: i1` and `loom-format`/`loom-check` rejected it with `TYPE/001`; that is now asserted in
the patcher.

## 4. Compile (SDK 0.3.0, `/home/austinsr/loom-0.3.0/.venv/bin`)

| check | base | exact | dual |
|---|---|---|---|
| `loom-format` | exit 0 | exit 0 | exit 0 |
| `loom-check` | `0 passed, 1 failed` (roundtrip whitespace, W11-A's known non-idempotence) — 0 `error [` | same verdict, 0 `error [` | same verdict, 0 `error [` |
| `loom-compile --format=vm --root=@encode_state` | exit 0, 16-byte module (`function:null`, `entries:0`) | byte-identical | byte-identical |
| `loom-compile --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root=@encode_state` | exit 1, `AMDGPU/025` (host-callable signature is not a valid HAL kernel ABI — pre-existing) | **exit 1, same `AMDGPU/025`**, log identical after path/line normalisation | exit 1, **`TARGET/001` instead** (§5) |
| whole-module compiles (`--format=vm`, `--target=amdgpu:gfx1201`) | exit 0 / exit 1 (`LOWERING/044` ×42) | identical | identical |
| all 86 `func.def` roots × 2 formats + 2 module compiles, per side | — | **`unexpected diffs : none`** | **`unexpected diffs : none`** |

Full sweep: 522 compile invocations (86 roots × 2 formats × 3 files, + 6 whole-module), driven by
`bin/compile-all.sh`, results in `build/sweep.log` and the verdict in `build/parity.txt`.
`bin/parity.py` compares each variant against the base after normalising the compiled file's
path and every source position (both are embedded in the reports and shift with any edit); only
the four artifacts of the edited function (`r@`/`h@encode_state`, plus the whole-module pair) are
allowed to differ, and the report prints what changed on each.

Strongest single receipt for **exact**: `loom-format control.loom` vs `loom-format
casper-deployed.w13b-control-cov-exact.loom`, blank lines removed, is exactly

```
<   %records = buffer.view %bindings[%origin] : buffer -> view<[%length]x4xi64>
>   %records = buffer.view %bindings[%origin] : buffer -> view<[%length]x5xi64>
<     %row64 = view.load %records[%i, 0] : view<[%length]x4xi64> -> i64      (and the other 3 loads)
>     %cov = view.load %records[%i, 4] : view<[%length]x5xi64> -> i64
>     view.store %cov, %rows[%row, 2] : i64, view<[%capacity]x5xi64>
```
**Limitation, stated plainly:** the *artifacts* of the vm compile of `control.loom` are identical
for all three files (`--format=vm` emits a 16/40-byte module with `entries: 0` and
`function: null` for this program), so "compiles identically" cannot witness a body change on the
vm side; it is witnessed by the formatter round-trip above and by the hsaco-side reports, which
quote the function text. The R1–R3 device receipts from `w11a-determinism-a/VERIFY-PLAN.md`
(golden-token / fingerprint runs on a device) **cannot be produced by this lane**: they need a
serving binary that loads this program, and the C half is not rebuildable here (§6). What this
lane provides is the compile-level half of that gate plus the exact artifact to run it with.

## 5. The `dual` variant's compile regression (open)

`h@encode_state` for `dual` reports, twice:

```
error [TARGET/001]: target 'amdgpu-rdna4' export 'encode_state' config 'amdgpu.rdna4.core'
  has no target-low contract for 'buffer.length' in '@encode_state'
 2465 |   %origin_length = buffer.length %origins          <- pre-existing base line
 2479 |   %w13b_bytes = buffer.length %bindings            <- the new line
```
The base and the exact variant report only `AMDGPU/025` on this function. Two facts follow.
(a) The diagnostic fires on the **unchanged** line 2465 as well, so `buffer.length` is a latent
condition of this function on `amdgpu.rdna4.core`, not a defect invented by the new line — the
base's ABI error was simply reported first. (b) Adding *any* second `buffer.length` changes which
diagnostic the compiler reports, so the staging-safe form is not free.

Options, in order of preference: (1) ship **exact** and drop dual; (2) keep dual but derive the
record width without `buffer.length` (a `config.get` key or an `inline.cache` constant in the
card), which needs a card change; (3) ask the SDK whether `amdgpu.rdna4.core` will ever provide a
contract for `buffer.length` in a host-callable export. Not filed as an investigation: it is a
design consequence of this lane, not an unrelated breakage, and the recommended action is (1).

## 6. Reachability of the C half on this host (task item 3)

* **Source present**: `/home/user/projects/inkling/reference/hrx-system` — the 2026-11-22
  checkout W12-B cited; the two cited files were read in full this session (§2).
* **Toolchain absent**: probed for `bazel`, `bazelisk`, `cmake`, `ninja`, `ninja-build`, `clang`,
  `clang-18`, `clang-19`, `lld` — none present; the checkout pins `.bazelversion` = `8.4.1`, so
  even a distro bazel would need the pinned wrapper. No IREE/`loom-serve` build tree exists here.
* **pip venv is binary-only**: `/home/austinsr/loom-0.3.0/.venv/lib/python3.14/site-packages`
  ships the `loom` Python package (dialects, `loom-compile`, `loom-check`, `loom-format`) and the
  `loom-serve` **ELF binary**; there is no C source tarball under the venv, so there is no
  pure-Python/site-packages patch path for the C half.
* **Version skew**: the reference checkout is at `17.11.7688725750-1` (2026-11-22) while casper
  runs `17.11.7718286333-1`; the C diff must be produced against the shipped tree, not this one.
* **Verdict**: source-readable, citable, **not rebuildable on this host**. The C half needs either
  the SDK maintainer's tree/container or a bazel 8.4.1 + clang setup; until then the exact Loom
  artifact can be reviewed and compiled but only exercised through a paired deploy on casper.

## 7. Files

```
mkw13b.py                                patcher (both variants, fail-closed, deterministic)
casper-deployed.w13b-control-cov-exact.loom   shippable artifact (7-line change)
w13b-control-cov-exact.patch
casper-deployed.w13b-control-cov-dual.loom    staging variant (runtime record-width test)
w13b-control-cov-dual.patch
bin/compile-all.sh                       522-invocation compile sweep
bin/parity.py                            per-artifact parity vs base (path/line normalised)
build/sweep.log, build/roots.txt, build/parity.txt   sweep evidence (build/{base,exact,dual}/ gitignored)
artifacts.sha256                         sha256 of every tracked file in this lane
```

## Friction

**Unclear directions**
1. Task item 4 says "build it … on the deployed base 534f6e73 (+ w11a)", but 534f6e73 and
   `casper-deployed.w11a-det.loom` are the **llm** program and contain no `@encode_state`; item 2
   said "on top of w11a or w12b patched program". The file that actually holds `@encode_state` is
   `control.loom` (`ebe653e0…`), which is what W12-B cites and what this lane patched. One line in
   the task naming the target file would have removed the ambiguity (I burned time discovering
   that the monolith and the llm program do not contain the function).
2. "R1–R3 receipts + fingerprint gate (from w11a VERIFY-PLAN.md)" — W11-A's R1–R3 are device
   runs that need a serving binary; the task also says "no service". §4 states which half of that
   gate this lane could actually produce.

**Surprising defaults**
3. `loom-compile --format=vm` on `control.loom` emits a 16/40-byte module with `function:null` /
   `entries:0` for every root, so a "vm parity" claim for this file proves very little; and
   `--target=vm` is rejected outright (`target 'vm:' must name a non-empty family and selector`),
   so `--format=vm` has to be used *without* `--target`.
4. The compile reports embed the compiled file's absolute path and every diagnostic embeds
   line/byte offsets, so comparing base-vs-patch artifacts requires normalisation before any
   equality claim is meaningful (parity.py now does it; the first version produced 54 false
   failures).
5. `loom-check` fails `[roundtrip]` on the *base* itself (W11-A documented the non-idempotence);
   it is not a signal about the patch, and the only honest use of it here is the `error [` count.

**Missing tooling**
6. No C toolchain (`bazel`/`bazelisk`/`cmake`/`ninja`/`clang`) → the C half cannot be built or
   exercised here; the acceptance criterion "rebuildable?" can only be answered "no" on this host.
7. No in-repo harness for the *control/storage* programs: `w12b-cov-programside/bin/compile-all.sh`
   only knows the llm program's `kernel.def` roots, so this lane had to grow its own
   (`bin/compile-all.sh`, `bin/parity.py`). A shared per-program compile harness would remove
   that per-lane cost.

## Pre-existing findings (max 5)

1. `loom-format` is not idempotent on any file, so `loom-check` reports `0 passed, 1 failed` for
   the untouched base too (documented by W11-A; reproduced here on `control.loom`).
2. `loom-compile --target=amdgpu:gfx1201` fails for **every** `func.def` root of `control.loom`
   (86/86, `AMDGPU/025`/`LOWERING/044`/`TARGET/001`) and the whole-module hsaco compile reports
   42 `LOWERING/044` errors — the deployed control program does not AOT-compile for gfx1201;
   it is loaded, not codegen'd. Any "compile parity" claim for this file inherits that.
3. `buffer.length` has no `amdgpu.rdna4.core` target-low contract, and `control.loom:2465`
   already uses it in the deployed program (§5).
4. The reference C checkout (`17.11.7688725750-1`, 2026-11-22) is 24 days behind what casper runs
   (`17.11.7718286333-1`), so C-side citations age; W12-B's provenance note should carry the
   deployed version alongside the checkout date.
5. W12-B sized the Loom half at "2 lines"; it is 7 touched lines (5 `view`/`view.load`
   re-typings + 2 added). Their own artifact compiles; a literal 2-line version does not.
