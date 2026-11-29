# Program manifest

Hashes identify the artifacts this work was measured against. The programs themselves are not
distributed here (see `NOTICE.md` §3).

| role | program | size (B) | deployed |
|---|---|---:|---|
| **live** (bundle + moe_pad + conv fusions + T1 combine + 4-bit head + SWA s32 + normquant) | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` | 5,849,037 | 2026-11-28 12:47Z |
| prepare (root `@policy` retargeted to `head_weights.loom`) | `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54` | 16,165 | 2026-11-28 12:47Z |
| SWA s32 | `9a074ca9e0ae3b53…` | 5,872,660 | 2026-11-28 02:47Z |
| head p40 v2 | `648c2f3c0a88c693…` | 5,872,150 | 2026-11-27 20:28Z |
| T1 combine | `13762314b8c0693d…` | 5,872,118 | 2026-11-27 03:51Z |
| conv fusions (fullc2304) | `9bcdfe186111f89a…` | 5,844,674 | 2026-11-26 18:21Z |
| moe_pad | `472c4e015ad0d6ef…` | 5,812,454 | 2026-11-26 11:48Z |
| bundle | `8d6a44e77e1c1f16…` | 5,812,011 | 2026-11-26 |
| guarded U4 (the patcher default) | `3037bff8d13c88a2…` | 6,054,850 | by 2026-11-24 |

**Note on the patcher default.** `tools/reproduce_program.sh` with no second argument reproduces the
guarded U4 program, not the live one. The argument that reaches live is `normquant`. This asymmetry
is a known trap and is stated here rather than left in a script comment.
