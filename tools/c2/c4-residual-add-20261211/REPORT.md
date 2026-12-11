# C4 — the dead residual add: verdict (a), defs retired

Lane: `c4-residual-add-20261211` · program `c8ab834b…` (== sha256 of the served
`/home/user/projects/inkling/tmp/reproduce/apu/llm.loom`, byte-identical) · APU host only, no card, no service.

## Verdict: hypothesis (a) — the add is already folded; both defs are vestigial

`g_ink_add` and `g_post_add_norm` have **0 launch sites** and **zero identifier
references** outside their own `export("…")`/`@name` definition lines (2 refs each in
the base file, 0 in the retired file). Every residual add in the live program is paid
inside a neighbouring kernel that already reads and writes the residual row.

### Where the residual add actually happens (read from `llm_advance`, 4,601 launch sites)

The per-token inner loop of every live `_add` combine/sconv kernel carries the fold.
Both families verified at the body level (e.g. `g_ink_sconv_span_add_c2304` L84-86,
`g_ink_moe_combine_sconv_span_add_c2304` L109-111):

```
%rv = view.load %res_view[%tk, %ch] : view<[%tokens]x2304xf32> -> f32
%ya = scalar.addf %rv, %y : f32          // residual += block output
view.store %ya, %out_view[%tk, %ch]      // updated residual written in the same pass
```

That is exactly `g_ink_add`'s semantics (`out = a + b` over a `[tokens]x2304` f32 row),
executed with the row already resident from the block-output write.

| live kernel (fold) | launches | path |
|---|---:|---|
| `g_ink_sconv1_stat_add_c2304` | 80 | attention, static span |
| `g_ink_sconv_add_stat_c2304_tiled` | 80 | attention, static tiled |
| `g_ink_sconv_span_add_c2304` | 40 | attention, span |
| `g_ink_sconv_spancap_add_c2304` | 40 | attention, span-capped |
| `g_ink_moe_combine_sconv_add_tiled` | 96 | MoE combine |
| `g_ink_moe_combine_sconv_span_add_c2304` | 48 | MoE combine, span |
| `g_ink_moe_combine_sconv_spancap_add_c2304` | 48 | MoE combine, span-capped |
| `g_dsp_add_norm` / `g_dsp_add_norm_q8` | 6 / 5 | **drafter**: add + rmsnorm fused |

443 launches per `llm_advance` perform the residual add in-kernel.

Entry and no-add variants: layer-0 residual is the embedding itself — `g_embed`
stores the raw row to `%x` and the weighted row to `%h`; `g_ink_copy_buf` copies the
weighted embedding back to `%x` as the initial residual, and the entry sconv variants
(`g_ink_sconv1_stat_c2304` 16, `g_ink_sconv_span_c2304` 8,
`g_ink_sconv_spancap_c2304` 8) run without an add because there is no prior residual
to add. The `g_ink_concat_rms*` family (144/72/72/24/…) is the loop core's
(cur/msg) **pair norm**, not a residual add.

### Which kernel absorbed what

- `g_ink_add` (elementwise 2304-d row add) — absorbed by the seven `_add`
  combine/sconv kernels above (attention path + MoE combine path).
- `g_post_add_norm` (`x += y; h = rmsnorm(x)·w_next`, 72×32 groups) — its fused
  add+rmsnorm pair is the drafter path's live `g_dsp_add_norm` (11 launches). The
  target path never needs the fused pair: the `_add` fold does the add in the
  combine/sconv pass and the next stage's rms norm is the separate `g_ink_rms_norm*`
  kernel — a fused add+norm there would double-norm.

## The retirement

`work/llm.retired.loom` (sha256 `d8fdedf7…`): pure deletion of two hunks,
verified with `diff -u`:

- base 31250–31317 (68 lines): `// x[t] += y[t]; …` comment + `g_post_add_norm`
- base 32440–32470 (31 lines): blank + `g_ink_add`

**Δ text: −99 lines / −4,913 B** (8,017,381 → 8,012,468). No line added or changed.

## Safety proof (before → after)

1. **Census** (`loom-kernel-diff.py --selftest` → PASS): 279 → 277 defs
   (kernel 248 → 246; func 29, config 2 unchanged); 277 shared, all 277 bodies
   byte-identical, 0 differing; only-A = exactly `{g_ink_add, g_post_add_norm}`,
   only-B = ∅. Launch census reproduced: 199 distinct launched kernels /
   9,093 program launch sites (llm_advance 4,601; llm_verify 4,283;
   dflash_warm 41; dflash_propose 130; two prep commands 1+1; shared GEMM dispatch
   table 36) — matches the C2 route census (248/9,093/199/49).
2. **Full-module semantic validation** (`loom-lint`, both entry categories):
   667 → 664 findings; the multiset difference is exactly the 3 `constant-name`
   notes (`%zero`×2, `%zero_f`×1) inside the two deleted defs.
3. **Live-set L1 identity** — per-root HSACO compile, `loom-compile 0.3.0`,
   190 target-compatible launched kernels per side (199 minus the 9 launched
   kernels authored for the other ISA family):
   - gfx1151: 158/158 compiled both sides; **0 sha256 mismatches, 0 size mismatches,
     0 status mismatches**; the 32 standalone-compile failures (e.g.
     `g_ink_concat_rms` SUBRANGE/009 — caller-range-dependent sub-range proofs,
     pre-existing) are the **identical set** on both sides.
   - gfx1201: 142/142 compiled both sides; **0 mismatches** of any kind; 48-failure
     set identical both sides.
   - Per-kernel sha256 table: `records/hsaco-identity.json`.
   - Method note: a whole-program product build is a runtime transaction
     (`loomc_cmd_program_product_build`, done by loom-serve at registration);
     no offline CLI compiles the mixed-entry module, so lint + per-root matrix is
     the strongest no-service compile evidence.
4. **Compile-time delta** (190-root matrix wall, 2 concurrent): gfx1151
   17.64 s → 17.63 s; gfx1201 18.47 s → 18.81 s. No measurable delta (noise).

## Emulator / card window: closed, no window

The retirement removes nothing from the live dispatch sequence: the launch set is
unchanged (census) and every launched kernel's HSACO is byte-identical (matrix).
Per-dispatch `wgs` and `wave_instructions` counters are therefore structurally
invariant, and serve-path byte savings are **0** — the dead defs already contributed
0 dispatches and 0 per-token traffic; the only delta is 4,913 B of program text
loaded once at registration. There is no change to A/B on the card, so per the
loop_ctrl precedent (a measured zero is a legitimate result for this shape) the
direction closes at the census level. **No card window pre-registered.**

## Records

- `records/census-before-after.json` — loom-kernel-diff inventory of both programs
- `records/llm-advance-census.json` — per-command launch-site census
- `records/hsaco-identity.json` — per-kernel HSACO sha256 before/after, both targets
- `records/lint-diff.json` — full-module lint finding diff
- `records/defs_census_c4.json` — SMOKE-phase census of the two defs
- `work/compile_matrix.sh`, `work/roots{1151,1201}.txt`, `work/{before,after}/<tgt>/matrix.tsv`

Not deployed: the served program is untouched. Picking the retired text into the
program of record is a deploy-lane step (lean-kernel/AGENTS.md §1 conditions), out
of scope here (no card).

## Friction

- `loom-compile` has no offline whole-program path for mixed-entry modules; the
  error ("unrooted module has mixed default entry categories; select roots
  explicitly") is accurate but the only whole-program compiler is the runtime. A
  `loom-compile --check-only` for the full module would make the "full program
  compile before/after" step a single command.
- Standalone per-root compilation silently fails for caller-range-dependent
  kernels (`g_ink_concat_rms` family, SUBRANGE/009); per-root matrices must be
  read as "identical compilable sets on both sides", not "all kernels compiled".
- Plain `diff` ranges and `diff -u` ranges disagree for pure deletions whose
  surrounding context is non-unique (closing-brace triplets); verify pure-deletion
  edits with unified diff context.
- The SMOKE-phase note had the hunk line ranges wrong (31314/32468 vs actual
  31250/32440); caught by the diff before anything was reported.
