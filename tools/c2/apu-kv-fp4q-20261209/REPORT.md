# apu-kv-fp4q-20261209 — the fp4 arena row model in the L1 harness, and the three arms it scores

**Status:** §§1–3 inherited and green (retyped program compiles 13/13 on gfx1151, arena gate
`pass`); §4 is this lane's work — the single arena row model in `gen_inputs.py`, the fp4 decodes
in `oracle.py`, the pair-record closed form in `bounds.py` — and all three L1 arms now run:
reference **byte-exact**, the two fp4 arms **running with a measured residual** (§4, filed).
**Product claim:** 8,832 B/token vs 16,384 B/token (−46.1 %) — the number this lane exists for.
**Predecessors:** `../apu-kv-fp4f-20261209/` (commit `5abff84`, merged) and, behind it,
`../apu-kv-fp4r-views-20261209/` (`35f3116`, `952dd62`, `a760432`). Everything is copied forward.

---

## 1. The defect and the fix (`work/retype_views.py`, `enc_symbols`)

The measurement inherited from the fp4r lane:

| program | rc |
|---|---|
| base (`llm.base.loom`, `c8ab834b`) | 0 |
| pair-kv program (`llm.f4e2m1-pair-kv.loom`, `26b5ff49`) | 0 |
| `llm.fp4r-final.loom` (synthesised triple) | 1 — 4× `error [ENCODING/004]: SSA encoding value not visible at point of use` |
| **base + pair-kv's `lv` def** | **0** |
| base + synthesised `lv` def | 1 — same 4 errors |
| retyped + base's `lv` def | 0 |

So the defect was the *synthesised* `f4e2m1` triple, not the retype.

`enc_symbols(def_name, plane)` became `enc_symbols(def_name, plane, body)`:

* **a def whose views are already inline `f8E4M3` gets no encoding at all** (`[]`) — the def
  addresses that array without one, so the retype writes the inline carrier `view<8x32x4xi8>`
  instead of inventing `%<def>_f4k_{layout,schema,storage}`;
* a def that does carry coded views (`view<… x i8, %sym>`) keeps the private triple, with the
  `%` sigil rule from `a760432` unchanged (the pair-patch table stores the bare identifier;
  the program spells every encoding as an SSA name, and without the `%` the file does not parse).

Two spellings followed from the same rule, both measured rather than argued:

* the inline carrier is unspaced (`view<8x32x4xi8>`), matching every inline view the program
  itself writes (`view<8x32x4xf8E4M3>`, `view<[%tokens]x8x32x4xf32>`);
* the vector carrier is unspaced too (`carrier_vector("vector<16xf8E4M3>") -> vector<16xi8>`).
  `gen_inputs.view_bytes`/`arena_elem` split a type on `x` and read the last part as the element
  type, so `view<8x32x4 x i8>` dies there with `view element type ' i8' has no known width` even
  though `loom-compile` accepts it. The first fp4f output hit exactly that and was regenerated.

`--stage k/kv/conv` count is now `encoding_symbols_added: 0`, `defs_addressing_inline: 12`
(was 36 symbols); everything else about the edit set is unchanged (`retyped_this_stage` 21 + 21,
`lines_changed` 67, `value_conversions_recorded` 44 — identical to the fp4r records).

Artifacts: `work/retype_views.py`, `work/out/llm.fp4f-{k,kv,final}.loom`,
`records/{k,kv,conv}.{json,md}`.

| file | sha256 |
|---|---|
| `work/out/llm.fp4f-k.loom` | `c6ea8434f5659f58628454c72904a98aaa1350382f3eb43b3368b8b1693b73a4` |
| `work/out/llm.fp4f-kv.loom` | `ab16f369644dfd21acf209ffab5febf0693fbd880d90426ca1339018077a01ba` |
| `work/out/llm.fp4f-final.loom` | `dc22eaf78f55c354145f5422353a2135e0b067e90e3ad20c36be450e84d85206` |

## 2. Compile — all 13 roots, gfx1151, base vs retyped

`--root` does **not** scope loom-compile's verification: the compiler verifies every `kernel.def`
in the program, so a root row is a compile of the whole program's def set. Stated once, not per
row. Command, table and the 26 objects + detail reports are in `compile/SUMMARY.md` and
`work/compile/` (`work/compile_counts.py`).

**base 13/13 OK, retyped 13/13 OK.** The fp4r lane's 13/13 FAIL is gone. Five roots also changed
code, which is the proof the retyped program is really the one being compiled:

| root | base instr | retyped instr | SGPR base→retyped | VGPR base→retyped |
|---|---:|---:|---:|---:|
| `g_ink_attn_split_span_q1` | 4524 | **4485** | 56 → 66 | 82 |
| `g_ink_attn_split_span_q2` | 5481 | **5460** | 72 | 107 → 102 |
| `g_ink_attn_split_span_q4` | 8397 | **8354** | 106 | 176 |
| `g_ink_attention_flash2_partial` | 9700 | **9735** | 84 | 243 |
| `g_ink_attention_flash2_ts2` | 4218 | **4220** | 75 | 255 |

The eight untouched-count roots include `g_ink_kv_prep_store` (317) and `g_ink_kv_prep_store_lv`
(324): the `vector.bitcast` carrier bridge is folded away there, so the retyped def costs nothing.
`g_ink_far_zero`, the 14th kernel the L1 chain needs (not an f8E4M3 KV site, so not in the 13),
was compiled too: `llm.fp4f-final.g_ink_far_zero.hsaco` = `ede5a01c0a9bea0c…`, byte-identical to
the reference program's `far_zero` object — the correct result for a kernel the retype cannot touch.

## 3. Arena gate (`lean-kernel/scripts/arena-geometry-check.py`)

Both pairs, deck `rows 4 / context 196608 / memory_bytes 68719476736 / pools kv=4194304
draft=16777216`:

```
# retyped vs the fp4 storage  ->  records/gate-retyped-vs-fp4-storage.json
VERDICT: PASS
[PASS] program_parse      283 definitions (248 kernel.def, 29 func.def, 6 command.def)
[PASS] storage_roots      1 storage root(s): llm_storage:34
[PASS] stride_agreement   every region the program addresses is declared by the storage (1,104 B/plane, 2,048 B/plane)
[PASS] bounds_and_pools   arena 37,044,092,928, max offset 32,630,654,160 (margin 4,413,438,768)
                           arena 68,719,476,736, max offset 34,762,424,319 (margin 33,957,052,417)

# deployed (c8ab834b) vs the same storage  ->  records/gate-deployed-vs-fp4-storage.json
VERDICT: REFUSE  reason: STRIDE_MISMATCH
[REFUSE] stride_agreement   program [1024, 2048] vs storage [1104, 2048]
```

That contrast *is* the product claim in gate form: the retyped program addresses 1,104 B/plane
(8,832 B/token across the 8 KV planes), the deployed program addresses 1,024 B/plane (16,384
B/token over the 16 planes the deck serves) and is therefore refused by the fp4 storage.

## 4. L1 chain — `kv_prep_store → far_zero → far → ts2` (this lane's work)

`work/l1/` is the harness copied forward from `../apu-kv-fp4f-20261209/work/l1` (itself a copy of
`apu-l1-harness-20261206/work`). The predecessor lane's arms A and B were both `REFUSED
ARENA_ROW_MODEL` — the fixture had no host representation for an fp4 position record — and its
report ended by naming that as the lane's remaining gap. This lane closes the gap: the answer to
*"where are a layer's K and V bytes, and how many bytes is a plane"* now has **one source** in
`gen_inputs.py` (`half(ad, which)` / `plane_addr(ad, plane, slot)`, built by `kv_addressing` from
the program's own `func.def inline @g_kv_offset*` body), and every consumer asks it instead of
re-deriving the arithmetic:

| consumer | what it used to do | what it does now |
|---|---|---|
| `gen_inputs.shape_table` / `make_arrays` | `(layer·2+2)·pool·pos_bytes`, `KVH × D` rows | `arena_bytes(sh)` and `half()`'s `off/bytes/payload/scale/carrier` — a pair-record arena is 11,305,408 B (10,240 records + the 448 B the last V carrier reaches past the last record), and its planes are the decoded values, not a slice |
| `oracle.writer_reference` | wrote `k8`/`v8` at plane rows it computed itself | `carrier_row_for(row, 'k'\|'v', sh, addressing)` — the row bytes *and* their address come from the addressing |
| `oracle.expected_arena` | sorted plane-major offsets | `plane_addr(...)` per row, applied in ascending offset order (so a neighbouring store's bytes win exactly as the hardware leaves them) |
| `oracle.reader_planes` | sliced `[2L·pool·pb, (2L+1)·pool·pb)` | `pair_record` → `_carrier_half` (the program's own widest view at that address); `plane_major` → byte-for-byte the old slice |
| `bounds.max_reachable_offset` | one closed form (plane-major) | two closed forms, one per addressing model, each still cross-checked through the static gate's own `Address.last_byte_at` |
| `chain3` (3 call sites) | `(plane·pool+slot)·pos_bytes`, `(2L+2)·pool·pb_r` | the same `plane_addr` / `arena_bytes`, so the scorer cannot disagree with the fixture |

The fp4 decode the predecessor lacked now exists (`oracle.fp4_record_bytes`,
`fp4_record_decode`, and the fixture's `gen_inputs.finite_fp8_bytes`): a record's payload bytes
are random *and* finite as e4m3, because 0x7F/0xFF are the two e4m3fn NaNs and a fixture that
puts one in a K payload makes the *program's* fp8 carrier read NaN and the score measure NaN.

Maps (all three resolve inside this worktree — `records/l1-arms-fp4q2.json` is generated from the
three run records and carries the shas, the geometries and every score):

```
work/l1/kernel-map.fp4q2-own.json   fp4q2        work/out/llm.fp4f-final.loom dc22eaf7…  compile1151
work/l1/kernel-map.fp4q2-rfp8.json  fp4q2-rfp8   (same program, the fp8 reader variant)
work/l1/kernel-map.ref.json         rebase-fp8-honest  (copied from apu-rebase-20261206)
```

| arm | addressing | pos_bytes | writer | far.out | ts2.out |
|---|---|---|---|---|---|
| **R** — reference `llm.rebase-fp8.honest.loom` `c8ab834b` | plane_major | 1,024 | **byte-exact 20,971,520 / 20,971,520** (`n_diff 0`) | 24,762 exact, `max_abs 0.014659881591796875` | 1,661 exact, `max_abs 0.0008425712585449219` |
| **A** — this worktree's retyped program `dc22eaf7…` | pair_record | 1,104 | 11,305,408 B, 11,258,587 exact (`n_diff 46,821`, `max_byte_delta 193`, slots 107/256) | 240,020 exact, 49,152 NaN where the expectation is a number | 155,815 exact, same 49,152 |
| **B** — the same program's writers, fp8 reader arena | pair_record | 1,104 | 11,305,408 B, 11,268,726 exact (`n_diff 36,682`) | identical to A (the two maps differ only in `name`) | identical to A |

**The control still holds.** Arm R is the reference program run through *this* worktree's
`gen_inputs.py`, and its writer score is `n_diff 0` with the same `far`/`ts2` numbers the shared
harness's archived run of the same map reports (`n_exact 24,762 / 1,661`, the same max_abs to the
last digit) — the row-model change is behaviour-preserving for a single-element program, which is
the property the predecessor lane proved by key-by-key diff and this lane re-proves by number.

**Arms A and B run; they do not yet pass, and the report says so.** All four stages return `rc=0`
where the predecessor refused to build the fixture, so the fp4 row model is exercised end to end —
but the writer's arena is 46,821 bytes off (0.41 % of 11,305,408, `max_byte_delta 193`, 107 of
256 written slots exact) and 49,152 of the 393,216 reader outputs come back NaN where the host
expectation holds a number. The shape of the residual is the mixed-element question itself: two
1,024 B fp8 carriers cannot both live in a 1,104 B record (K at +0 reaches 496 B into the V half,
V at +528 reaches 448 B past the record), so the K plane the reader sees and the K plane the
record *claims* cannot both be satisfied, and a run can only tell you which one the hardware left.
Deciding that — `arena_views()['fp4_record']` vs `['carrier']` as the scorer's answer for a
mixed-element program — is the next piece of work on this lane, filed as an investigation rather
than resolved by assumption here.

## 5. Reproducing

```bash
cd tools/c2/apu-kv-fp4q-20261209        # §§1-3 artifacts copied forward; §4 is this lane
python3 work/retype_views.py k   --program ../apu-kv-fp4b-patch-20261208/work/llm.f4e2m1-pair-kv.loom \
        --out work/out/llm.fp4f-k.loom --json records/k.json --markdown records/k.md
python3 work/retype_views.py kv  --program work/out/llm.fp4f-k.loom --base-sha <sha of that file> \
        --out work/out/llm.fp4f-kv.loom --json records/kv.json --markdown records/kv.md --prev-json records/k.json
python3 work/retype_views.py conv --program work/out/llm.fp4f-kv.loom --json records/kv.json \
        --json-out records/conv.json --out work/out/llm.fp4f-final.loom --markdown records/conv.md
python3 work/compile_counts.py                       # the 26-row table in compile/SUMMARY.md
python3 /home/user/projects/lean-kernel/scripts/arena-geometry-check.py <program> <storage> \
        --rows 4 --context 196608 --memory-bytes 68719476736 --pool kv=4194304 --pool draft=16777216 \
        --json records/<record>.json                 # both pairs, §3
cd work/l1                                        # §4 — the three arms of this worktree
python3 chain3.py --mode program --kernel-map kernel-map.ref.json       --layer 7 --page-map identity
python3 chain3.py --mode program --kernel-map kernel-map.fp4q2-own.json --layer 7 --page-map identity
python3 chain3.py --mode program --kernel-map kernel-map.fp4q2-rfp8.json --layer 7 --page-map identity
# each writes work/l1/runs/chain3/<name>-L7-identity/chain3_results.json;
# records/l1-arms-fp4q2.json is generated from those three files by
# work/l1/gen_arms_record.py — every number in §4's table is read back from a run
# record, none is retyped.
```

## Friction

1. **The `%`-sigil class of bug cost two lanes.** `loom-compile` accepts `view<8x32x4 x i8>` but
   `gen_inputs` does not, because it splits the type on `x`. A type grammar shared with the SDK
   (or one `parse_view_type()` imported by both instead of re-implemented in `gen_inputs.py` and
   `bounds.py`) would have made this a single failure domain.
2. **`--root` not scoping verification** is documented behaviour but still reads as a per-root
   result in a table; one line in the compile tool's header now says so once (step 2 asked for
   that).
3. **The L1 fixture has no vocabulary for an fp4 row** (§4) — the refusal exists only because I
   added it; before that it was a `ValueError` traceback escaping `make_arrays`. `chain3` should
   own geometry refusals (a `REFUSE CODE:` path) rather than letting the fixture crash.
4. **Nothing in `bin/`** for this repo — the gate is `gate/check.sh` / `gate/derive.py`, and the
   task text's `./bin/test` is pi-dispatch's command, not this repo's.
5. **(this lane) the addresser parser only recognised four scope kinds.** `RE_DEF` in
   `gen_inputs.py` matched `command|template|kernel|procedure` but not `func.def` — and
   `@g_kv_offset*` is defined with `func.def inline`, so `parse_scopes` had never seen the arena
   addresser of any program and every fp4 rule was a constant next to the code. Adding `func` is
   one token; the class of bug is the same one as item 1 (parsers re-implemented per file instead
   of one grammar shared with the SDK).
6. **(this lane) "the row's bytes" was asked in five places and answered five times.**
   `shape_table`, `make_arrays`, `writer_reference`, `expected_arena`, `reader_planes` (and
   `bounds`, and three `chain3` call sites) each had their own arithmetic; one of them
   (`_widest_view`) read a *buffer's total size* as a *view width* and turned a 11,305,408 B arena
   into 45,218,112 B. The fix is one accessor (`half()` / `plane_addr()`) plus
   `records/l1-arms-fp4q2.json` generated from the run records so the document cannot drift from
   the runs; the deeper fix is for the harness to expose one geometry object per program.
