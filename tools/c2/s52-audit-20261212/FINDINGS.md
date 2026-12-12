# S52 LDS staging — is it in the deployed attention kernel? (L1 audit, no card)

Question: `inkling:kernel-autotune/RESULTS.md` §52 records an LDS-staging span kernel **DEPLOYED to
APU production** (−24.2 % wall, 2026-12-05). The tier-memory lane compiled the deployed program's
attention family and read **LDS = 0** on q1/q2/q4. Both cannot be true. This settles it.

Deployed program: `/home/user/projects/inkling/tmp/reproduce/apu/llm.loom`,
sha256 `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` (8,017,381 B) — verified.
Compiler: `loom-compile 0.3.0 --target=amdgpu:gfx1151`. All compiles rc=0.

## Per-kernel table (deployed program `c8ab834b`, fresh compiles, this worktree)

| kernel | LDS B | VGPR (rounded) | SGPR | occ % | limiting | tier |
|---|---:|---|---:|---:|---|---:|
| `g_ink_attn_split_span_q1` | **0** | 82 (96) | 64 | 100 | max_waves | 16 |
| `g_ink_attn_split_span_q2` | **0** | 107 (120) | 76 | 75 | amdgpu.vgpr | 12 |
| `g_ink_attn_split_span_q4` | **0** | 176 (192) | 106 | 50 | amdgpu.vgpr | 8 |
| `g_ink_attn_split_span` | 0 | 144 (144) | 56 | 62 | amdgpu.vgpr | 10 |
| `g_ink_attn_split` | 0 | 60 (72) | 38 | 100 | max_waves | 16 |
| `g_ink_attn_split_swa` | 0 | 56 (72) | 35 | 100 | max_waves | 16 |
| `g_ink_attn_split_swa_span` | 0 | 144 (144) | 55 | 62 | amdgpu.vgpr | 10 |
| `g_ink_attn_combine` | 0 | 23 (24) | 24 | 100 | max_waves | 16 |
| `g_ink_attn_direct` | 0 | 60 (72) | 32 | 100 | max_waves | 16 |
| `g16_ink_attn_split_listed` | 0 | 56 (72) | 34 | 100 | max_waves | 16 |
| `g16_ink_attn_combine_listed` | 0 | 16 (24) | 20 | 100 | max_waves | 16 |
| `g16_ink_attn_split_listed_swa` | 0 | 56 (72) | 44 | 100 | max_waves | 16 |
| `g_ink_attention_flash2_far` | 18944 | 238 (240) | 62 | 37 | amdgpu.vgpr | 6 |
| `g_ink_attention_flash2_ts2` | 41600 | 240 (240) | 68 | 31 | amdgpu.lds | 5 |
| `g_ink_attention_flash2_swa` | 41600 | 256 (264) | 65 | 31 | amdgpu.vgpr | 5 |
| `g_ink_attention_flash2_partial` | 31040 | 243 (264) | 84 | 18 | amdgpu.lds | 3 |
| `g_ink_attention_flash2_partial_swa` | 31040 | 251 (264) | 67 | 18 | amdgpu.lds | 3 |
| **`g_ink_attn_split_span_l1` (S52 staged)** | **4096** | 96 (96) | 64 | 100 | max_waves | 16 |

The S52 staged row is compiled from `apu-spanl1-lds-20261203/patched_a.llm:24541`
(program sha `bbd1589a…`, the row-15 deploy). Fresh hsaco md5 `2f675ed1b2429d2ab0bde2790bcf2721`
= the attr lane's `compile/base-lds.hsaco`. Fresh q1 hsaco md5 `0251bab848af6505eda3d40e4162d7cc`
= the attr lane's `compile/base.q1.hsaco`. Both bind.

**The comparison that is the answer:** staged `span_l1` = 4096 B LDS, VGPR 96; deployed `q1` =
0 B LDS, VGPR 82. Same occupancy tier (16), same limiting resource (max_waves). The staging is a
4 KiB workgroup allocation (`buffer.alloca<workgroup> %cLDS 4096`, view `2x16x32x4xf8E4M3`) that the
deployed q1 does not have.

## Verdict: (c) — the staging was dropped by a later deployment. It is a deployment gap.

Ledger rows relied on (`lean-kernel:docs/34-DEPLOYMENT-LEDGER.md`):

- **Row 15, 2026-12-05 18:53** — `4632583b…` 5,855,509 B → `bbd1589a…` 5,855,563 B, **spanl1 LDS**.
  Arm B of the spanl1 window deployed: `span_l1` KV staged once per step through LDS (3 → 1 fetches),
  L1 byte-identical, decode 189.294 → 143.398 ms/token/row (−24.2 %, 16/16, p=1.5e-5), soak KEEP.
  → the deployment **landed**. (a) is refuted.
- **Row 16, 2026-12-06 00:04** — `bbd1589a…` → `854354a3…` 5,909,119 B, far/near prefill port.
  `apu-bf-deploy-20261205/work/composition.json`: `identities.g_ink_attn_split_span_l1.identical =
  true`, bf_sha = ref_sha = `0f75c97e…` — the staged kernel is **byte-identical to arm B** in the
  row-16 program. → the staging **survived** row 16.
- **Row 17, 2026-12-07 10:51** — `854354a3…` → `c8ab834b…` 8,017,381 B, **rebase arm B promoted**.
  The rebase is a fresh build from `apu-rebase-20261206/ref/ref.llm.loom` (sha `a0c2d09a…`), a
  different reference whose q1 body has **0** `buffer.alloca<workgroup>` sites; the generator
  `gen_rebase_fp8.py` carries **no** LDS-staging code. The honest program has 0 `span_l1`; the
  family is q1/q2/q4, all LDS 0. → the staging was **dropped** here.
- **Row 18, 2026-12-08 13:12** — deck only (`draft_depth 0 → 3`), program `c8ab834b…` unchanged.

Why not the others: (a) refuted — row 15 landed and soaked. (b) the rename `l1 → q1` is real, but
the staged one is **not** live under any name: `span_l1` has 0 occurrences in the deployed program
and q1 carries 0 LDS vs the staged 4096. (d) refuted — the staged design uses LDS (4096 B, with
589,824 `ds_store_b32` + 1,769,472 `ds_load_b32` measured on the attr lane's full-page fixture),
not registers.

## Q4 — does anything in the current program use LDS for the KV read path?

Yes, but only the **prefill** path. The flash2 family stages K/V tiles into LDS (far 18,944 B;
ts2/swa 41,600 B; partial/partial_swa 31,040 B). The **decode** span family — q1/q2/q4,
split_span, split, split_swa, split_swa_span, combine, direct — is entirely LDS 0: the 192K decode
KV read path goes straight to registers. The S52 lever was on the decode span path; it is absent.

## What the gap is worth at the trace's 132.75 GB/s

`apu-profile-20261212/REPORT.md` measured the deployed q1 at **132.75 GB/s**, 94.78 ms of the
138.05 ms step (68.66 %), moving 12.58 GB — 72 % of the 184 GB/s hot rate, 51.9 % of the model's
256. The S52 lever measured **−24.2 %** on the decode wall. Restoring the staging raises in-flight
bytes per wave on that one kernel; closing 132.75 → 184 GB/s is −27.9 % on the q1 term, the same
order as the −24.2 % it measured. So the deployment gap is worth ~24–28 % on the dominant kernel,
~23–26 ms of the 94.78 ms q1 term.

## What the KV window should test

Graft the S52-style LDS staging onto the deployed q1 (tier-memory Plan 2, arm B: 4,096 B, wave-0
stages the page, the other two waves read through LDS) and test whether the q1 kernel's per-dispatch
device time moves ≥ −20 % while the wall moves ≥ 2.5 % — i.e. whether the −24.2 % lever still fires
on the rebase's q1, which the trace shows running at only 72 % of the hot rate.

## Friction

- The task's fact list named `span_l1` against `c8ab834b`; that symbol resolves to nothing in the
  deployed program (0 occurrences). The staged kernel lives only in the row-15/16 lineage
  (`bbd1589a`/`854354a3`), renamed to the unstaged `q1` in the rebase. Any future task on this
  kernel must carry both names and both lineages.
- The rebase's reference `ref/ref.llm.loom` is a different lineage that never carried the staging;
  the drop was not a deliberate revert but an inheritance. Nothing in ledger row 17 or the rebase
  window records that the −24.2 % lever was dropped by the promotion.

## Pre-existing findings

- `apu-spanl1-attr-20261209/FINDINGS.md` already established the `l1 → q1` rename and q1's 0 `ds_*`
  instructions, and bound the staged hsaco (md5 `2f675ed1…`). This audit adds the fresh per-kernel
  LDS table, the row-16 composition identity, and the rebase-reference provenance.
- `docs/TIER-MEMORY-20261212.md` §4 already stated "the S52/V2 LDS-staging arm is not in the
  deployed q1 (0 LDS)". This audit confirms it and pins the exact deployment (row 17) that dropped it.
