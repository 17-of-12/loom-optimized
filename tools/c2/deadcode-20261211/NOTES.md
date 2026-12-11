# deadcode-20261211 — NOTES

L3 of the c2 route lane: retire the dead kernel surface of the APU program (49
defs with zero launch sites, 14 of them MoE). No card window (nothing is
served; the proof is compile-level).

## Inputs

- **base**: APU program `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3`
  (8,017,381 B, 110,226 lines) — the materialized copy at
  `/home/user/projects/inkling/tmp/reproduce/apu/llm.loom`, copied verbatim to
  `base/llm.base.loom`.
- **dead set**: the 49 names of `tools/c2/c2-route-20261210/work/def-launch-census.json`,
  independently re-confirmed on the base copy (248 defs, 9,093 sites, 199
  distinct, 49 dead, 14 MoE — exact match, `work/census-reconfirmed.json`).

## Procedure

1. `work/delete_dead.py` — fail-closed deletion. Block shape in this IR:
   `kernel.def ... {` (geometry prologue) → `} launch(args) {` (body opens) →
   bare column-0 `}` (body closes). A detector that stops at the `} launch(`
   line truncates the block at the prologue and orphans the whole body — the
   first draft of the script did exactly that (295 lines instead of 8,700);
   the line-count sanity check caught it.
   Checks that must all pass or nothing is written: exactly 49 blocks, no
   overlap, one `} launch(` per block, no top-level def inside a block, zero
   residual word-boundary references to any dead name outside the blocks,
   199 kernel defs + 29 func + 2 config remaining, launch census per-kernel
   identical (9,093 sites).
2. `work/normalize_junctions.py` — collapse blank runs at the 49 junctions to
   one blank line (79 lines). Re-runs the variant-matches-base-minus-blocks
   assertion first.
3. `work/loom-kernel-diff.py` (copied from lean-kernel/scripts) base variant
   `--json` — the live-set identity proof.
4. `loom-link` product build, 6 command roots, both targets, both programs.
5. `work/isa_matrix.py` — 199 live roots × {gfx1151, gfx1201} × {base,
   variant}, hsaco sha256 per pair (796 compiles).
6. `work/isa_matrix_dead.py` — the 49 dead names as roots: base must compile,
   variant must not (196 compiles).

## Commands (as run)

```
loom-link <prog> --target=amdgpu:gfx1151 --to=bc \
  --root=@llm_prep_q8_0g_q4_0s --root=@llm_advance --root=@llm_verify \
  --root=@llm_dflash_warm --root=@llm_dflash_propose --root=@llm_prep_f32e_bf16c \
  --output=<out>.loombc            # + --strip-debug for the identity check

loom-compile <prog> --target=amdgpu:gfx1151 --format=amdgpu-hsaco \
  --root=@<name> --output=<name>.hsaco
```

Note: the APU program's prep command is `@llm_prep_q8_0g_q4_0s` (the splitctx
lane's base used `@llm_prep_q8_0_q4_0`), and there is a 6th root
`@llm_prep_f32e_bf16c`.

## Cost

| step | wall |
|---|---|
| census re-confirmation (regex, local) | < 1 s |
| classification (reading program text + lane docs) | ~1.5 h |
| deletion + fail-closed checks | < 1 s |
| 4 loom-link product builds | ~2 s total |
| ISA matrix 796 compiles (4 workers) | 33.8 s |
| dead-root matrix 196 compiles | 7.7 s |

~2 h total incl. classification and doc. Budget was ~5 h; the card window did
not happen (no card needed).

## Where things are

- `records/classification.json` — the 49-row classification table
- `records/deletion.json` — per-block line ranges + final byte/line stats
- `records/verification.json` — every check, every hash
- `records/isa-matrix.json` — 796 + 196 per-root results
- `records/*.loombc`, `records/*.plan.txt` — build artifacts
- `base/`, `variant/` — the two program copies
