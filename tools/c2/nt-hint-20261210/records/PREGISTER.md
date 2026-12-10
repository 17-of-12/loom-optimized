# PREGISTER — R9700 non-temporal cache-hint window (nt-hint-20261210)

Written and committed **before** any measurement of the NT variant on the card.
Everything here is fixed; anything discovered later goes in `RESULT.md`, not here.

Card: casper GPU 1 `GPU-df296ae94fa9916a` (R9700, gfx1201), unit `loom-serve-gfx12`,
listen `0.0.0.0:8402`, model `/opt/loom/deploy-fp8-4x192k-big.json` →
`/opt/loom/Inkling-2-Mini-fp8kv/model.json` (served id `inkling-4x192k-agent`).
Production program sha256 `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`
(re-verified live at 16:5x UTC 2026-12-10 while this file was written).

## 1. Hypothesis and lever (from research/KERNEL-RESEARCH-B-20261210.md item 1)

NVFP4 weights are streamed once per visit-set in decode; marking those loads
`cache_temporal = non_temporal` (`th:TH_LOAD_NT scope:SCOPE_DEV` in the HSACO) should stop
the weight stream evicting the KV that is re-read every step, raising decode throughput.
The claim under test is **decode throughput**, not correctness (correctness is gated
separately in §5).

## 2. Variants (exact bytes that get deployed)

| arm | file | sha256 | marked load ops |
|---|---|---|---|
| base (production) | `work/base/llm.loom` | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` | 0 |
| NT (variant) | `work/nt/llm.loom` | `2bce232cc1042bc64762ba8c6f7e0afeaa082ef9621f9cf2bbbd9d894a5530fd` | 27 |

The attribute pair written on each marked op is exactly
`{cache_temporal = non_temporal, cache_scope = device}` (the spelling the compiler accepts;
`cache_scope` is mandatory whenever `cache_temporal` is present — `STRUCTURE/014`).
`work/mark_nt.py` produces the variant; the set it marks is derived from the same parsed
table published in `records/SITES.md` / `records/sites.json` (`work/sites.py:classify`), so
the marking and the audit cannot drift. `records/mark-report.json` records what was marked.

## 3. Which sites, and what that covers

At the deployed runtime shape a decode step is **4 token-rows**, and the program's own
dispatch (`%t = @llm.tokens`, `%single = t==1`, `%gemm = t>=64`) puts t=4 on neither the
single-token path nor the generated gemm path: it runs the authored `*_r4` kernels. So the
whole-stream set for the measured shape is

* `g_ink_moe_gu_nvfp4_w1_k2304_r4` — 32 load ops, 20 weight/scale (**marked**)
* `g_ink_moe_dn_nvfp4_w1_k1152_r4` — 13 load ops, 7 weight/scale (**marked**)

i.e. **27 marked load ops**, covering per t=4 decode step **10,648 weight+scale bytes =
100 % of the nvfp4 decode-range weight stream** (records/SITES.md §"What the variant must
cover": range `1<t<64 / t=1 (decode)` — 2 kernels — 10,648 B — 100.0 %). Activation, KV and
metadata loads keep the default policy on purpose: the K/V cache is re-read every step and
must stay resident — marking it would defeat the experiment.

Two things are recorded honestly rather than smoothed over:

* The task named `g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i` (+ dn sibling). Its real-name
  forms in the live program are `g_moe_ggu_nvfp4_fused_sc_k2304_rdna4` (t≥64 path, smoke
  arm) and `g_ink_moe_gu_nvfp4_w1_k2304_r4` (t<64 path, measured arm). The measurement uses
  the r4 pair because that is what a 4-row decode step executes; the rdna4 sibling is covered
  by the smoke and by a second compile (§4b).
* The task's `6-site` smoke variant (`sha256 819435cf…`) was produced by a per-line injector;
  the shipped variant marks every weight/scale op in the two kernels (27 sites), which is a
  superset of it and is derived from the parser table instead of a hand list.

## 4. SMOKE evidence (gfx1201 compiles, `--compile-report=details`)

| kernel | base HSACO sha256 | NT HSACO sha256 | verdict |
|---|---|---|---|
| `g_ink_moe_dn_nvfp4_w1_k1152_r4` | `4a567ff3fcfc7a830b42832fa66ee1086b07c5a583a25f13637ace71e93e5cea` | `be939b4992c03d6c1a05b7b0671640b39e066ee8263d5c54e859893ee50b189c` | differs; 373 instructions in **both**, opcode histogram **identical**, 6 loads annotated |
| `g_ink_moe_gu_nvfp4_w1_k2304_r4` | `6c1369df1405dbbdf3d1766d6793ba4dfc09d0552ae88ad3bd9a49deddf82d9d` | `7be2b90a91590f8dcadd3bd6ded468fcf4b37478d651a416b87d436c2a06c79a` | differs; 859 → 860 instructions (see below), 21 loads annotated |
| `g_moe_ggu_nvfp4_fused_sc_k2304_rdna4` (task-named, t≥64) | `13e8a835e52a40fba95e9107b3ddbe9f810f13f764a96ff6fcf6b7e00ea24059` | `8e164c19293dcb0743b0386364cc6874d7f35f084267ce55fafa59ecdc7d4e1c` | differs (13,320 → 13,320 bytes) |

Decoded NT load lines (verbatim from `llvm-objdump -d --triple=amdgcn-amd-amdhsa`):

```
; g_ink_moe_dn_nvfp4_w1_k1152_r4  base
    global_load_b64 v[32:33], v28, s[10:11] offset:4           // 0000000012FC: EE05400A 00000020 0000041C
; g_ink_moe_dn_nvfp4_w1_k1152_r4  nt
    global_load_b64 v[32:33], v28, s[10:11] offset:4 th:TH_LOAD_NT scope:SCOPE_DEV// 0000000012FC: EE05400A 00180020 0000041C
; g_ink_moe_gu_nvfp4_w1_k2304_r4  nt (first two of 21)
    global_load_b32 v4, v14, s[6:7] th:TH_LOAD_NT scope:SCOPE_DEV// 000000001188: EE050006 00180004 0000000E
    global_load_b64 v[48:49], v44, s[10:11] offset:4 th:TH_LOAD_NT scope:SCOPE_DEV// 0000000013C0: EE05400A 00180030 0000042C
```

The instruction word `EE05400A 00000020 0000041C` → `EE05400A 00180020 0000041C` differs in
the operand-hint bits only (cache policy), so the attribute reaches the binary. **The
dn kernel's diff is purely the annotation** (identical instruction count and opcode
histogram). The gu kernel additionally re-schedules: `v_dual_mul_f32` 4→5, `v_mul_f32_e32`
25→23, `s_wait_alu` 21→20, `s_add_co_u32` 26→27, `s_add_co_ci_u32` 21→22, `s_load_b32` 3→2,
`v_lshr/v_lshrrev/v_and/v_mov_b32` and 1 more `global_load_b32`, +1 instruction total — i.e.
marking loads non-temporal changes how the scheduler pairs ALU ops around them. That is a
codegen fact of the lever, not a defect in this build, and it is why the correctness gate (§5)
is run before any timing claim. The smoke gate ("attribute must reach the binary") is met for
all three kernels.

gfx1151 note (the task's second trap): the claimed byte-identical no-op on gfx1151
(`72fae709…` scratch pair) cannot be reproduced from the live program, because the
program's `@rdna4`-targeted kernels refuse gfx1151 with `TARGET/052` — compile rc=1 for both
base and nt at `--target=amdgpu:gfx1151`. The claim therefore stands on the other host's
scratch kernel; it does not gate this R9700 window. (Logged under Pre-existing findings.)

## 5. L1 equivalence gate (before any timing claim)

`work/harness/g2a_probe.py <arm> <outdir>` — the pinned fixed-prompt greedy probe (same
pinned prompt/params as the normquant2 G2a), 3 reps per arm, written to
`<outdir>/g2a/<arm>_rep{1..3}.json` + `<outdir>/g2a/<arm>.json`, each carrying the sha256 of
the program the running service actually resolved (provenance, read back from
`/proc/<ExecMainPID>/cmdline` → model.json → program file). The analyzer compares base vs NT
byte-for-byte; **a content mismatch invalidates the timing claim** and is reported as such.
Compiling the variant is itself part of the gate: the same source compiled twice produced
deterministic shas (a rebuilt NT hsaco reproduced `7be2b90a…`), so the variant binary is not
a one-off.

## 6. Measurement protocol

* **Workload (named): `dec4x32@8k`** — 4 concurrent sessions (the deployed 4-row decode
  shape, t=4), each session prompted with a salted ~8,192-token context and asked for
  `max_tokens=32` at `temperature=1.0, seed=7` (BENCHMARK-METHOD §0: temperature 0 is
  forbidden on this model; `c4_ladder.py` refuses it). Chosen because the modified kernels
  only execute at t=4; the depth is bounded by the pool (`--memory_bytes=28gib`), see §9.
* **Metric** — per row: `ms_per_token = (end − first_token) · 1000 / completion_tokens`
  (pure decode span, ttft excluded). Per run: the **median of the 4 rows**, and the
  aggregate `tok/s = Σ(tokens−1)/Σ decode_s`. Both are recorded; the paired statistic uses
  `ms_per_token` only (the task's "per-row ms/token").
* **Prefix-cache gate**: every run carries a unique salt; any session reporting
  `prompt_tokens_details.cached_tokens > 0` refuses the run (`PREFIX_CACHE_REFUSED`) and the
  row is excluded, not averaged in.
* **Pair count**: **16 adjacent pairs.** Blocks `A1,B1,A2,B2` (8 reps each): the service is
  restarted once per block, arms strictly alternate base→NT→base→NT, so every base rep `i`
  has exactly one NT rep `i` measured in the adjacent block and drift cannot land on one arm.
* **Statistic (AGENTS trap 20 — no mean of means)**: per-pair ratio
  `r_i = ms_per_token_base(i) / ms_per_token_nt(i)`; report the **median of the 16 `r_i`**,
  the per-block medians (8 + 8) and the exact one-sided **sign test** on the count of pairs
  where NT is faster. Averages are reported as description, never as the decision.
* **Noise floor (AGENTS trap 21)**: within-session repeatability on this card is ~2.5 %, so a
  2 % effect is the smallest thing this design can call real; the protocol requires the
  threshold below rather than "any positive number".
* **Decision rule (fixed now)**: **KEEP iff the pooled paired median ratio ≥ +2.0 % AND the
  sign test agrees** (sign agreement = strictly more NT-faster pairs than NT-slower pairs,
  one-sided exact binomial p ≤ 0.05 against p = ½). Otherwise **ROLL BACK**, including a
  large-but-unsigned result. The rule is computed only by `analyze.py`; the same script is
  committed before the results exist, so the rule cannot be retuned after the fact.
* **Validity rules for a pair** (analyzer-enforced): both rows `ok`, `finish_reason ∈
  {stop,length}`, `|prompt_tokens_base − prompt_tokens_nt| ≤ 12`, non-zero completion on
  both sides. Invalid pairs are listed and excluded, never silently dropped.

## 7. Window and restore

`work/harness/window.sh` performs the four blocks behind a shell `trap ... EXIT INT TERM`:
`deploy <variant>` (backup live program → install → `systemctl restart loom-serve-gfx12` →
wait ready) → measure block → next block; on **any** exit path, including SIGINT and
mid-block failure, it runs `restore_production.sh` and verifies. `deploy_program.py` refuses
to deploy a program whose sha256 is not in the pre-registered set (§2) and refuses to restore
over a live program that was never backed up. Tests: `tests/test_deploy_program.py` (provenance,
refusals, sha check), `tests/test_measurement_log.py` (row schema, recomputes `ms_per_token`
and `tok/s` from stored wall/completion values, rejects a tampered row), plus the abort test
in §8. The service is restarted only through `ssh austinsr@192.168.4.15 sudo -n systemctl …`;
nothing is compiled on casper, GPU 0 and `casper-gpu-api` are untouched.

## 8. Abort criteria (stop the window, restore, report)

* any block whose service fails to become ready within 900 s of restart;
* ≥3 invalid rows in one block, or a `PREFIX_CACHE_REFUSED` that leaves a block with <6 valid reps;
* the L1 gate failing (§5);
* service unhealthy after a restore (§7 verification);
* and, before deploying anything at all: if the base block cannot be measured on the
  production program as-is, the lane stops rather than "fixing" the deployment.

## 9. Known deviations from the task sketch (stated, not hidden)

* **No 128K context.** The pool is `--pool_backing=elastic --memory_bytes=28gib` and the
  deployment's 4×192K shape cannot be loaded 4-deep at 128K in this window; the ladder
  collapses to one pre-registered shape (`dec4x32@8k`) measured 8× per arm instead of six
  context lengths measured once. Rationale: the paired design in §6 (16 adjacent pairs) needs
  repetitions to have a distribution at all; a single 128K sample per arm cannot answer a
  2.5 %-noise question.
* **`/opt/loom` write scope.** The deploy path for the variant is the documented
  `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom`; the base copy is additionally saved to
  `work/backup/llm.loom` and `work/backup/live-program.json` before any overwrite.
