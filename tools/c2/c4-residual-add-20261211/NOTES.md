# C4 working notes — 2026-12-11, APU host (austinsr-Venus-series), SDK 0.3.0

LOOM=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile

## SMOKE (<=25 min) — done
- Census via `/home/user/projects/lean-kernel/scripts/loom-kernel-diff.py` (selftest PASS).
  Confirmed: 248 kernel defs / 9,093 launch sites / 199 launched / 49 dead (== C2 route census).
- `g_ink_add` (base 32441-32470), `g_post_add_norm` (base 31251-31317): 0 launch sites,
  0 refs beyond the def's own two lines.
- `llm_advance` = live decode command, base lines 67536-86990, 4,601 launch sites.
- Residual add read from the launch order: folded into the 7 `_add` combine/sconv
  kernels + drafter `g_dsp_add_norm` (443 launches per llm_advance). Entry:
  `g_embed` + `g_ink_copy_buf` seed the residual; no-add sconv variants at layer 0.

## Key commands
```bash
# retired variant: pure deletion of the two defs (+ 1 comment line + blank)
sed -n '31250,31317p' llm.base.loom  # g_post_add_norm hunk
sed -n '32437,32473p' llm.base.loom  # g_ink_add hunk (3 context lines precede)
diff -u llm.base.loom llm.retired.loom   # two deletion hunks only

# census
python3 /home/user/projects/lean-kernel/scripts/loom-kernel-diff.py llm.base.loom llm.retired.loom --json records/census-before-after.json

# lint (full module, both entry categories)
/home/austinsr/loom-0.3.0/.venv/bin/loom-lint llm.base.loom      # 667 findings
/home/austinsr/loom-0.3.0/.venv/bin/loom-lint llm.retired.loom   # 664 findings

# per-root HSACO matrix (190 roots per target; 2 concurrent; 120 s cap each)
bash work/compile_matrix.sh amdgpu:gfx1151 work/roots1151.txt llm.base.loom    work/before/gfx1151
bash work/compile_matrix.sh amdgpu:gfx1151 work/roots1151.txt llm.retired.loom work/after/gfx1151
bash work/compile_matrix.sh amdgpu:gfx1201 work/roots1201.txt llm.base.loom    work/before/gfx1201
bash work/compile_matrix.sh amdgpu:gfx1201 work/roots1201.txt llm.retired.loom work/after/gfx1201
```

## Results
- gfx1151: 158 ok / 32 fail both sides; 0 sha/size/status mismatches.
- gfx1201: 142 ok / 48 fail both sides; 0 sha/size/status mismatches.
- Compile wall: 17.64/17.63 s (gfx1151), 18.47/18.81 s (gfx1201).
- sha256: base c8ab834bde52… (== served copy), retired d8fdedf7c76c….
- Δ text: −99 lines / −4,913 B.

## Gotchas hit
- `--root=` values need the prefix; bare `@name` args count as input files
  ("got 200 inputs").
- Full-module `loom-compile` without roots: "mixed default entry categories";
  with only command roots: "require loomc_cmd_program_product_build" (runtime-only).
- `g_ink_concat_rms*` fails standalone (SUBRANGE/009) in BOTH programs — pre-existing.
- 18 launched GEMM kernels are authored `@rdna3` (9) / `@rdna4` (9); each target
  compiles its own 190.
