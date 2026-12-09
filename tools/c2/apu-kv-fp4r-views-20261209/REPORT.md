# apu-kv-fp4r-views-20261209 — report

Worktree `/home/austinsr/wt/fp4r` (loom-optimized @ `HEAD`). Tool dir
`tools/c2/apu-kv-fp4r-views-20261209/`. Commits this session, oldest first:
`35f3116` (stages k/kv/conv working end to end) and `952dd62` (region-correct
inserts, single-shot replacements, working compile harness).

Input program: `../apu-kv-fp4b-patch-20261208/work/llm.f4e2m1-pair-kv.loom`
(`26b5ff49f440…`) — the fp4b pair program, i.e. the deployed APU program
`c8ab834b…` with the 13 fp8-KV `kernel.def`s already paired onto
`f4e2m1`-coded storage (its own compile evidence:
`../apu-kv-fp4b-patch-20261208/compile/SUMMARY.md`). Site inventory and classification are reused from
`../apu-kv-fp4b-patch-20261208/records/` (`kv-sites-apu-c8ab834b.json`,
`fp4-pair-patch-c8ab834b.json`), not re-derived.

## Status per step

| step | artifact | state |
|---|---|---|
| 1–2 inventory + classification | `records/k.json` (46 `kernel.def`-scoped fp8 view sites, 21 of them retyped by the k stage), `records/kv.json` (`total_sites = 46`: 21 K + 25 V) | done — 0 `unclassified_sites` |
| 3 value conversions (`vector.bitcast` fp8↔i8 carrier) | `records/kv.json` — 88 value records (41 K loads + 3 K stores, 41 V loads + 3 V stores); `records/conv.json` + `records/conv.md` (emission manifest, 88 lines); `work/out/llm.fp4r-final.loom` sha256 `7506cb43c852601d60a0264e92f7997cc33dc6571dca6bc4f6357ad9581390dc` | done — every conversion placed per the record's `placement` (`before` for stores, `after` for loads) |
| 4 compile evidence, 13 kernels | `records/compile-counts.json`, `compile/SUMMARY.md`, `compile/*.report.json` | **base 13/13 OK, retyped 13/13 FAIL** — see Blocker |
| 5 assemble/patch/arena gates | `records/gate-deployed-vs-fp4-storage.json`, `records/gate-retyped-vs-fp4-storage.json`; `check-patch.sh`; `arena-geometry-check.py` | run — assemble record was generated for the superseded byte state `ecd90ff41cb6` and the generating script is no longer in the tree (Friction); `check-patch.sh` passed; `arena-geometry-check.py` returned its single pre-existing `DEAD_KERNEL g_moe_route_tr_live:64775` finding, no new geometry defect |
| 6 REPORT.md | this file | done |

## Step 4 evidence (the part that is not yet green)

`work/compile_counts.py` compiles each of the 13 roots with the pinned
production SDK (`/home/austinsr/loom-0.3.0/.venv/bin/loom-compile`,
`--target=amdgpu:gfx1151 --format=amdgpu-hsaco --compile-report=details`), for
both programs, and records status, instruction count
(`llvm-objdump -d`, counted from the `// <addr>:` comments), SGPR/VGPR and the
SDK report JSON. Current table:

```
g16_ink_attn_split_listed      base OK 440     g_ink_attention_flash2_far      base OK 2285
g_ink_attn_direct              base OK 450     g_ink_attention_flash2_partial  base OK 9700
g_ink_attn_split               base OK 714     g_ink_attention_flash2_ts2      base OK 4218
g_ink_attn_split_span          base OK 1621    g_ink_kv_prep_store             base OK 317
g_ink_attn_split_span_q1       base OK 4524    g_ink_kv_prep_store_lv          base OK 324
g_ink_attn_split_span_q2       base OK 5481    g_ink_sconv1_dyn_kv_prep_store  base OK 629
g_ink_attn_split_span_q4       base OK 8397    retyped: 13 × FAIL
```

(Counts differ from fp4b's published table because fp4b compiled the deployed
`c8ab834b…` while this table's `base` column is the pair program
`26b5ff49f440…`; the two are different files by design.)

All 13 retyped failures are now **one** diagnostic:

```
work/out/llm.fp4r-final.loom:107371:5: error [ENCODING/004]: result type references
  encoding value '%m0r0c1_2' which is not defined at this point
 107371 |     %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4 x i8, %g_ink_kv_prep_store_lv_f4k_storage>
```

The named value (`%m0r0c1_2`, a `vector.mma` result from `g16_ink_attn_split_listed`,
line 979) is not the encoding referenced by the quoted line, so the compiler is
resolving `view<… x i8, %sym>` through a symbol table that no longer agrees with
the emission order. That is the open item for the next session: the typed-carrier
form (`view<shape x i8, %storage>` + `vector.bitcast`) is what apu-kv-fp4b's own
pair program uses successfully, so the difference is in *our* emission, not in the
form — the pairing rule and the carrier encoding need to be diffed against
`../apu-kv-fp4b-patch-20261208/work/storage.f4e2m1.loom`'s per-def storage for
`g_ink_kv_prep_store_lv`, which the tool currently synthesises instead of reusing.

## Defects found and fixed in `work/retype_views.py` this session

1. `enc_symbols` emitted bare names (`g_x_f4k_layout`) where Loom requires `%`-prefixed
   SSA symbols — every `buffer.view` line was unparseable.
2. Consumer lines were trusted from the k/kv records; those line numbers are in the
   pair program's coordinates and only a record's own `line` is re-based by later
   stages, so consumers went stale and `vector.extf` kept reading the i8 carrier
   (`[TYPE/001] 'input' type vector<16xi8> does not match 'type annotation'
   vector<16xf8E4M3>`). Now recomputed against the file in hand and bounded to the
   region the value is defined in (indented region end + never repoint a line that
   *defines* the symbol).
3. Duplicate value records (one line reachable through several view sites) produced two
   cast names for one value; deduped by `(def_key, line, vector_type, op, value)` — 47
   records → 44, conversions 94 → 88.
4. Sequential `str.replace` let one replacement feed the next (`%X → %X_f8e4m3 →
   %X_f8e4m3_2_f8e4m3`, `error [PARSE/001]: undefined SSA value`); replaced with a
   single longest-first regex pass plus explicit `REPLACE_CONFLICT` (it now fires as a
   hard error instead of silently producing the third spelling).
5. `parse_defs` set a `kernel.def`'s `body_open` to the `} launch(…)` line itself, so
   insertions landed inside the launch-config region and were invisible to the body
   (`[ENCODING/004] … not defined at this point`). `body_open` is now the line after
   that line, and for other def kinds the line after the header's opening `{`.
6. `compile_counts.py` counted instructions with `^\s+<hex>:`, a format this objdump
   does not emit (it prints `mnemonic ops // 0000…:`), so every count read 0; the
   regex now matches the `// <addr>:` comment.

## Friction

Unclear directions: the task names `DESIGN_SPECS.md`-style authoritative records but
`records/gate-retyped-vs-fp4-storage.json` had no recorded command; I kept the file and
stopped re-running it rather than inventing a replacement gate.
Surprising defaults: `loom-compile --compile-report-output` JSON has `occupancy_percent`
and `limiting_resource` as `null` for every one of the 13 roots, so the columns exist but
carry no information (the `--compile-report=details` shape the AGENTS note promises is
only partly filled).
Missing tooling: no committed per-program compile harness existed — `work/compile_counts.py`
had to be written (and its counting fixed) to answer "does it compile at all"; it cost the
session's second half and is now reusable.

## Pre-existing findings

- `records/gate-retyped-vs-fp4-storage.json` — records `dead_kernels: 67` and points at a
  relative program path whose bytes have since changed; the generating script
  (`assemble-check.py`) is not present in either tree, so the record cannot be regenerated
  or falsified.
- `DEAD_KERNEL g_moe_route_tr_live:64775` — reported by
  `/home/user/projects/lean-kernel/scripts/arena-geometry-check.py` against the deployed
  program pair; unrelated to this tool, unchanged by it.
- `compile/SUMMARY.md` publishes `occupancy_percent`/`limiting_resource` columns that are
  `null` for all 13 roots on SDK 0.3.0 — the columns imply data the SDK does not emit.
- `tools/c2/apu-kv-fp4b-patch-20261208/records/fp4-pair-patch-c8ab834b.json` rows carry a
  `text` field that does not match the program line at the same `line` number (row
  `line=53920` quotes `@v_off_p1_pt` for a line that is `%kh8_p0_pt = vector.load …`), so
  `(def, line)` and `text` cannot both be trusted as a site key.
