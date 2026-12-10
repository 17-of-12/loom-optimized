# compile-fp4 — arm-fp4 full compile, gfx1151

**verdict: pass (arm-vs-source equivalence gate; see method below)**
**date:** 2026-12-10 · **worktree:** fp4l2b @ ca28c2b · **target:** amdgpu:gfx1151
**toolchain:** loom-compile / loom-format 0.3.0 (/home/austinsr/loom-0.3.0/.venv)

Arm: `work/arm-fp4` (sha llm.loom `e13ed2b8fed77bdd`, storage `a12a4001ae3dc72a` — the capture-patched files).
Source: `work/pkg-fp4` (the fp4 source pair of the fp4v lane, llm.loom `54d9c8366011fa5f` — the sha committed in tools/c2/apu-kv-fp4v-20261209/records/chain-fp4v-own.json — storage `697d1256462277e3`, byte-identical to the git-committed file). The fp4 program had never been serve-time compiled before this lane — this is its first full-module verify.

## Method — and why "all roots must pass" is the wrong gate for this program

Root-only `loom-compile` is stricter than loom-serve's full-module (command-program)
compilation for this program:

- Unrooted full compile is rejected by design:
  `unrooted module has mixed default entry categories; select roots explicitly` /
  `Command-program roots require the LoomC command-program transaction` (internal to
  loom-serve; `--root=@llm_advance` → `COMPILE/REQUEST: command-program roots require
  loomc_cmd_program_product_build`).
- **The live production baseline itself fails root-only compilation**: on the unpatched
  pkg-fp8 llm.loom, `--root=@g_ink_concat_rms` → `SUBRANGE/009` (lines 37754-37755,
  vector.load footprint origin lower bound not proven). That program is serving 192k
  contexts on this same APU today, so it compiles under serve-time full-module
  compilation. Root-only mode therefore lacks context the serve-time build has
  (launch-argument and config materialization).

So the gate is **arm-vs-source equivalence** (the arm differs from its source only by
the capture patch, byte-proven in check-identity.md):

1. **Full-module verify** — `loom-format --from=text --to=bc` (verifies the complete
   module before writing) on all five program files of the arm.
2. **Per-root gfx1151 codegen sweep** — every one of the arm's 249 exported kernels
   compiled with `loom-compile --root=@<k> --target=amdgpu:gfx1151`, and the identical
   sweep of the 248 source roots. Gate: zero regressions (arm fails where source
   passes) and zero source roots missing from the arm.

## Results

| check | result |
|---|---|
| full-module verify, llm / storage / prepare / control / service | rc=0 / rc=0 / rc=0 / rc=0 / rc=0 |
| model.json parse | ok |
| roots: arm / source | 249 / 248 (only_arm: `g_logits_capture`; only_source: none) |
| roots passing codegen, arm / source | **193 / 193, identical set** |
| regressions (arm fails, source passes) | **none** |
| improvements (arm passes, source fails) | none |
| shared root-only failures | 56 — **identical** arm vs source (root-only artifacts; e.g. `g_ink_concat_rms` SUBRANGE/009 on the live baseline, TARGET/052 target-variant mismatches, TARGET/005 config-materialization) |

Targeted roots (both arm and source, identical verdicts):

| root | arm | source |
|---|---|---|
| g_ink_kv_prep_store | pass | pass |
| g_ink_attention_flash2_far | pass | pass |
| g_ink_attention_flash2_ts2 | pass | pass |
| g_ink_far_zero | pass | pass |
| g_logits_export | pass | pass |
| g_ink_concat_rms | fail SUBRANGE/009 | fail SUBRANGE/009 |
| g_logits_capture (new) | fail TARGET/005 | absent (COMPILE/REQUEST) |

**The new capture kernel in root-only mode** (both arms, same class):
`error [TARGET/005]: target '__loom_target_context_0_0' export 'g_logits_capture'
config '__loom_target_context_0_0' has no materialized value for symbol 'llm.capture_tail'`
— the config symbol is bound at serve time by prepare.loom (`@llm.capture_tail`
per-stage binding), which root-only mode does not perform. The same kernel text is
compiled and served by the spangard R9700 deployment on the same SDK 0.3.0
(tools/c2/spangard-20261130; `g_logits_capture` predates the ca28c2b fix in
bin/kl-patch-seq.py). The gfx1151 serve-time (full-module) verdict lands in the card
smoke (step 5).

## Artifacts

- `work/arm-fp4/sweep-fp4.json` — full per-root verdict table (498 compiles).
- `work/arm-fp4/arm/*.hsa` — 193 passing arm hsaco objects.
- `work/arm-fp4/verify/*.loombc` — bytecode conversions of the five arm files.

## Conclusion

The capture patch changes **no codegen verdict** on gfx1151: 193/193 shared roots
compile identically in arm and source; the only new root is `g_logits_capture`, whose
root-only rejection is an evidenced tooling artifact, not an arm defect. The arm's
five program files verify as complete modules. No stop condition triggered.
