# REPORT4 — the two gates speak the REBASE's kernel names (CPU only)

Lane: make gate 1 (`lean-kernel:scripts/arena-geometry-check.py`) and gate 2 (this
harness: `work/chain3.py` + `work/bounds.py` + `work/oracle.py`) usable on the rebased
program (`../apu-rebase-20261206/out/llm.rebase-fp8.loom`), so the eventual card window
measures instead of discovering. No card was touched in this lane; everything below is
static analysis or emulator runs on `gfx1151`.

## 1. Gate 1 (static) on the rebased artifact

`arena-geometry-check.py` needed no name adapter — it parses every kernel definition in
the program, it does not enumerate a fixed name list, so the rebased program's kernel
names were already its own. What it needed was a **registered pair**, added in
`lean-kernel:scripts/arena-pairs.json` (commit `a82f12e`), because an unregistered pair
is a discovery guess rather than a pinned triple.

Verbatim, current code, every registered triple (`--pairs`):

```
OK       f16-arena-variant        refuse (STRIDE_MISMATCH)
OK       f16-arena-converted      refuse (OUT_OF_BOUNDS)
OK       f16-window-base          refuse (OUT_OF_BOUNDS)
OK       apu-rebase-fp8           refuse (OUT_OF_BOUNDS)
```

All four rows are `OK`, i.e. each printed verdict equals the one recorded when the pair
was triaged — the gate's behaviour on the **old** inputs is unchanged. The rebased
program's own row and the reason recorded for it:

* `apu-rebase-fp8` → `refuse (OUT_OF_BOUNDS)`. `stride_agreement` **passes** (every
  region the program addresses is declared by `out/storage.rebase-fp8.loom`,
  1,024 B/plane, exactly what the fp8 conversion promises). The refusal is inherited from
  the reference program's `index.assume` ranges: the paged readers admit layer 0..47
  (plane 94) against a 16-plane declaration — `max_offset 408,223,235,072` vs arena
  `68,719,476,736` (margin `-339,503,758,336`). The f16 reference pair refuses at
  3,264,577,828,864 — exactly 8.0× the fp8 reach, the f16 stride ratio
  (`records/gate-ref-pair.json`). **A refusal, not a crash: the gate answered.**

`--selftest` (same run):

```
  OK     storage-geometry         expect STORAGE_GEOMETRY   got STORAGE_GEOMETRY
  OK     unparsable-storage       expect UNPARSABLE_STORAGE got UNPARSABLE_STORAGE
  OK     unparsable-program       expect UNPARSABLE_PROGRAM got UNPARSABLE_PROGRAM
  OK     layout-split             expect LAYOUT_SPLIT       got LAYOUT_SPLIT
  OK     pool-not-admitted        expect POOL_NOT_ADMITTED  got POOL_NOT_ADMITTED
  OK     vacuous-program          expect VACUOUS_PROGRAM    got VACUOUS_PROGRAM
  OK     extra-storage-root       expect pass               got pass
  OK     paged-f16-stride-1024-vs-2048 expect STRIDE_MISMATCH    got STRIDE_MISMATCH
  OK     paged-f16-coherent       expect pass               got pass
  OK     paged-one-byte-past      expect OUT_OF_BOUNDS      got OUT_OF_BOUNDS

PAIRING
  OK     pair:f16-arena-variant                       expect refuse:STRIDE_MISMATCH got STRIDE_MISMATCH
  OK     pair:f16-arena-converted                     expect refuse:OUT_OF_BOUNDS got OUT_OF_BOUNDS
  OK     pair:f16-window-base                         expect refuse:OUT_OF_BOUNDS got OUT_OF_BOUNDS
  OK     pair:apu-rebase-fp8                          expect refuse:OUT_OF_BOUNDS got OUT_OF_BOUNDS
  OK     sha-drift: UNPARSABLE_PAIR
  OK     bad-schema: UNPARSABLE_PAIR

SELFTEST: PASS
```

### Correction to the brief's baseline (a retraction, not a fix)

The brief states the known-good baseline is "the deployed pair passes (`854354a3` + its
storage + the pool64 deck)". That is **not** what the gate prints today, and has not been
since `6ca2500`: the pair that pairs `854354a3` with its fp8 storage is registered as
`f16-window-base` → `refuse:OUT_OF_BOUNDS` (re-triaged from `refuse:POOL_NOT_ADMITTED`
when the `index.assume` parser was fixed in `e548452`), and the one pair that *was*
`pass` (`f16-arena-converted`, registered pass in `67a4974`) is also re-triaged to
`refuse:OUT_OF_BOUNDS`. `bf-4x196k` sits in `unavailable` (its storage left the shared
tree; the program sha still verifies). Every one of those rows prints today exactly what
the registry records, which is the regression the brief asks for — but the word "passes"
in the brief was stale, and the three synthetic `pass`/`STRIDE_MISMATCH`/`OUT_OF_BOUNDS`
triples the brief cites are the selftest cases, not a live pair.

## 2. Gate 2 (the L1 chain) — the adapter

`work/chain3.py` used to hardcode its target as four module constants (`DEFAULT_PROGRAM`,
`reduced_manifest.json`, `gen_inputs.KERNEL_SYM`, `compile1151_small`). The target is now
resolved from `--mode` plus an optional **kernel map**:

* `--mode deployed` / `--mode variant` — the built-in targets (the old constants, and the
  f16 window's reader program + `f16.*` hsacos). Byte-for-byte the old behaviour.
* `--mode program --kernel-map FILE` — any program described by
  `{"schema":"l1-kernel-map/1","name","program","program_sha256","hsaco_dir",
  "kernels":{kind:symbol}}`, optionally `"hsacos":{kind:path}`, `"layout_scope"`,
  `"reader_program"/"reader_expect_sha"/"reader_kernels"`.
* `--mode program --program P --expect-sha S --hsaco-dir D` — the inline form of a map.
  `--program`/`--expect-sha`/`--kernel-map`/`--hsaco-dir` given with `--mode
  deployed|variant` is a named refusal (`MODE_CONFLICT`), and the cross-checks between a
  map and the inline flags are named refusals too (`PROGRAM_DISAGREES`,
  `HSACO_DIR_DISAGREES`, `EXPECT_SHA_DISAGREES`).

Fail-closed set (each one exercised): `KERNEL_MAP_UNREADABLE`, `KERNEL_MAP_SCHEMA`
(wrong/absent schema, missing field, non-dict `kernels`, empty symbol),
`UNKNOWN_KERNEL_KIND` (a kind that is not one of `kv_prep_store/far_zero/far/ts2`, or an
`hsacos` key that isn't a mapped kind), `INCOMPLETE_KERNEL_MAP` (a map that shrinks the
chain — a shorter chain run under the same name), `MAP_PROGRAM_MISSING`,
`MAP_PROGRAM_SHA` (the program's sha moved away from the pinned one),
`MAP_HSACO_MISSING`, `MAP_HSACO_DIR_MISSING`, `KERNEL_MAP_REQUIRED`,
`HSACO_DIR_REQUIRED`. Nothing is ever silently skipped: `gen_inputs.find_hsaco` still
dies with `NO_HSACO` if a kind's object is absent from the directory.

Maps committed:

* `work/kernel-map.our-reduced.json` — mirrors the values the chain hardcoded
  (`arm_f_small.llm`, sha `db010413…`, `compile1151_small`, the four symbols).
* `../apu-rebase-20261206/kernel-map.l1.json` — the rebased program (sha `0f407ac5…`),
  its own `hsaco_dir` and `layout_scope: "command"`.

One extra field the map had to buy: **`layout_scope`**. `gen_inputs.all_sizes` merges one
size per SSA buffer name across *every* command of the program, and the reference program
declares `%head` at 492,106,752 B in `@llm_advance`/`@llm_verify` but at 84,934,656 B in
`@llm_dflash_propose` (the drafter's token count) — so the chain refused the program with
`buffer %head is 492106752 bytes in one scope and 84934656 in another` before running
anything. `all_sizes(..., only=scope_closure(cmd_key))` (exposed as
`layout_scope:"command"`) sizes the program from the command under test and its
templates; the disagreement is still a refusal *inside* that closure. The built-in
targets keep `layout_scope:"program"`, so their sizing is unchanged; the rebased map uses
`"command"`.

## 3. Gate 2 run on the rebased program

`chain3.py --mode program --kernel-map ../apu-rebase-20261206/kernel-map.l1.json
--layer 7` → `work/runs/chain3/rebase-fp8-L7-identity/` (emulator `gfx1151`, all four
stages dispatched):

```
writer      rc 0  harness: ok kernel=g_ink_kv_prep_store       grid=[128,1,1] block=[256,1,1]   args=9
far_zero    rc 0  harness: ok kernel=g_ink_far_zero            grid=[1,1,1]   block=[256,1,1]   args=2
far         rc 0  harness: ok kernel=g_ink_attention_flash2_far grid=[8,8,1]  block=[768,1,1]   args=13
ts2         rc 0  harness: ok kernel=g_ink_attention_flash2_ts2 grid=[8,8,1]  block=[192,1,1]   args=18
```

Static bounds for that run (same `bounds.py`, now fed from the map): writer
`max_offset 20,971,519 == arena 20,971,520` (margin 0, max slot 1279 on the arena's last
byte, `scale(madd(15, 1280, 1279), 1024) + 1024 - 1`, verdict pass); far margin
1,179,648; ts2 margin 0. Reader geometry from the rebased program: `pos_bytes 1024`,
`arena_elem f8E4M3`, `row_bytes 1024` for all three arena kernels.

Compiling the rebased program's kernels (`hrx_loom 0.3.0`, `--target=amdgpu:gfx1151`,
`work/compile1151_rebase-fp8/`) and diffing against ours:

| kind | rebased hsaco | our reduced hsaco | |
|---|---|---|---|
| `far_zero` | `ede5a01c0a9bea0c…` | `ede5a01c0a9bea0c…` | **identical object code** |
| `far` | `b7dd6dc7beb9b3be…` | `b7dd6dc7beb9b3be…` | **identical object code** |
| `kv_prep_store` | `01ae20864d18b6c2…` | `f1661d93dbe39c99…` | differs; the arena it writes hashes the same (`f9bc4af6…`, 20,971,520/20,971,520 bytes exact) |
| `ts2` | `2e7f875298c0749d…` | `a3565fe98beeff40…` | differs **and** the outputs differ |

Oracle scores, rebased vs ours at the same shape (L7, identity page map):

| stage | ours (`deployed-L7-identity`) | rebased (`rebase-fp8-L7-identity`) |
|---|---|---|
| writer | 20,971,520/20,971,520 exact, writeback `f9bc4af6…` | 20,971,520/20,971,520 exact, writeback `f9bc4af6…` |
| far `out` | 24,762 exact, max_abs 0.014659881591796875 | 24,762 exact, max_abs 0.014659881591796875 |
| far `far_m` | 1,523 / 3,072 | 1,523 / 3,072 |
| far `far_l` | 340 / 3,072 | 340 / 3,072 |
| far `far_end` | 128 / 128 | 128 / 128 |
| ts2 `out` | 3,768 exact, max_abs 0.0008120536804199219 | **1,661 exact**, max_abs 0.0008425712585449219 |

So the rebased program's `far`/`far_zero` compile to *and produce* exactly what ours do,
its writer writes a byte-identical arena from different code, and its `ts2` is the one
stage whose numbers move (3,768 → 1,661 exactly-matching elements of 393,216). That is a
rebase-correctness question for the rebase lane, not a gate defect — the gate ran the
kernel and reported it.

## 4. Gate 2 still behaves on the OLD inputs

All three built-in invocations were re-run into scratch dirs and diffed against the
committed records (`chain3_results.json`, paths normalised):

| invocation | vs committed record |
|---|---|
| `--mode deployed --layer 7` | one added metadata key `shape.arena_elem: null → "f8E4M3"`; `geometries`, `writer`, and **every stage's `rc`/`score` byte-identical** |
| `--mode variant --reader-arena f16 --layer 7` | same single key; reader scores identical |
| `--mode variant --reader-arena fp8 --layer 7` | same single key; readers refused as before (`far`/`ts2` empty, writer+far_zero run) |
| `--mode program --kernel-map work/kernel-map.our-reduced.json --layer 7` | **stage measurements identical** to `--mode deployed` (`shape` and `geometries` equal, all four stages rc 0 with equal scores) — the map reproduces the built-in target |

The single changed key comes from this session's `gen_inputs.py` fix: `parse_kernel` now
reads `vector.load %x[...] : vector -> view<i8[N]>` (the form the reference and the f16
variant both use) in addition to the `buffer.view` spelling, so `arena_elem` is now
derived (`f8E4M3`) where the older record had `null`. Verdicts unchanged.

## 5. Files

* `work/chain3.py` — target resolution (`load_kernel_map`, `target_deployed`,
  `target_variant`, `resolve_target`, `hsaco_for`), `--mode program`, `--kernel-map`,
  `--program`, `--expect-sha`, `--hsaco-dir`, `GEOM_KINDS`, `refuse()`; variant mode's
  reader program/sha/kernels now come from the target instead of three constants.
* `work/gen_inputs.py` — `kernel_sym` and `symbol` parameters (the kind→symbol table and
  the per-kernel symbol are injectable instead of read from `KERNEL_SYM`), the
  `vector.load` view form in `parse_kernel`, `scope_closure()` + `all_sizes(..., only=)`
  + `shape_table(..., layout_scope=)`.
* `work/kernel-map.our-reduced.json` (new), `../apu-rebase-20261206/kernel-map.l1.json`
  (new).
* `work/compile1151_rebase-fp8/` (new): the rebased program's four chain kernels compiled
  to gfx1151 HSACOs (+ compile logs).
* `work/runs/chain3/rebase-fp8-L7-identity/` (new): the run record (`chain3_results.json`,
  per-stage `spec.json`, `run.log`, `.run-stdout/.run-stderr`, hsaco copies; `.raw`
  fixtures gitignored per the window's rule).
* `work/.gitignore` — ignore `work/compile1151_rebase-fp8/*.report.json` (multi-MB
  compile reports; the hsaco and its log are the record, as for `compile1151_small`).

---

## Addendum (2026-12-07): what the `n_exact` column in §3's table means, and the gate

The §3 table is unchanged; this addendum corrects how its last row may be read.

`n_exact` (exact-matching elements, e.g. "3,768 exact" ours vs "1,661 exact" rebased,
of 393,216) is bit-equality against the f64 host oracle — a rounding fingerprint, not
a correctness rate. Both arms in that table are inside the documented device-rounding
class (max_abs 8.1e-4 vs 8.4e-4, every element <= 1e-3, zero > 1e-2); the 3,768 ->
1,661 difference between them is a different-but-legal rounding, **not** a correctness
difference, and the same metric read against the known-bad variant's zero model gives
100% — inverted for the controls. §3's framing ("a rebase-correctness question for the
rebase lane") overstated it: the gate that exists to answer exactly that question now
lives in the tree as **`work/chain-gate.py`** (metric + thresholds in
`work/chain_metric.py`, promoted from prototype 913fd366; historical numbers in this
report untouched).

Committed results (`records/`, exit codes in `records/gate-run-20261207.txt`):
deployed-L7-identity **ACCEPT** (0); rebase-fp8-L7-identity **ACCEPT** (0);
rebase-fp8-honest-L7-identity (`c8ab834b...`, the assume-narrowed patch, fresh
emulator run this session) **ACCEPT** (0); variant-L7-identity-rf16 **REFUSE** (1);
variant-L7-identity-rfp8 **BOUNDS-REFUSED** (2). `--controls` is the battery and
passes. The patched program's device buffers are byte-identical to the unpatched
arm's on every scored buffer (`records/patched-vs-unpatched-l1.json`), so the honest
patch's codegen change (ts2 vgpr 256->240, sgpr 75->68, spill rows 9->46; writer
01ae2086->f1661d93) moves no L1 output at this shape; `far`/`far_zero` objects are
byte-identical already. Kernel-map provenance for the honest arm:
`../../apu-rebase-20261206/kernel-map.l1.json` (+ `compiled-hashes.json`; the
unpatched arm's map is kept as `kernel-map.l1.unpatched.json`).
