# apu-bench-20261210 — the APU bench lane (rows 104 and 64)

Device: strix-play 192.168.6.143, `amdgpu://id/000000e200000080ae8bb2b429a187f4` (gfx1151), SDK 0.3.0
(`/home/austinsr/loom03`), unit `loom-serve-apu` + `loom-serve-guard.service`, port 8402.
Worktree: `/home/austinsr/wt/bench` (HEAD `4800dbb` at checkout). Scratch: `work/`, remote
staging `/home/austinsr/loom-bench-20261210` — every artefact is copied back here.
Card time used: Part A 5 registration-only cells in ~2 min, Part B window(s) + abort test below.

---

## Part A — row 104, the pool-derivation divisor

Machine-readable record: `records/partA-divisor.json` · generator: `work/derive.py` ·
protocol: `work/partA/cell.sh` (+ `run.sh`, `status_read.py`) · per-cell artefacts: `work/partA/<cell>/`
(`cell.log`, `poll.tsv`, `dropin-before.txt`, `journal-since-t0.txt`, `v1-models*.json`, `serve.log`,
`status-after.log`, `summary.json`, `program-backup.loom` restored byte-identical).

### What was measured, and why this shape

Row 104 states a rule (`elastic addressability = pool budget / declared bytes per cache page`) and a
number for one package (`64 GiB / 16,384 = 4,194,304`). A rule of that shape is only observable through
`TARGET/059`, and `TARGET/059` only fires when the materialized pool falls **outside** the range the
program declares for `%pool_arg`. The shipped fp8 program declares `[16, 4194304]`, so at 64gib it
compiles and never tells you the number. `work/derive.py` therefore rewrites **every**
`index.assume %pool_arg [range(%pool_arg, lo, hi)]` in a program to `[lo, lo]`: nothing can satisfy it
at any budget, so every compile fails and each message carries `known facts prove range [N, N]` — the
materializer's pool count for that (package, `--memory_bytes`). The task's four attempts (fp4/fp8 ×
32gib/64gib) are all then observable, plus the production pair as the control. Every attempt ends in a
compile rejection **before any kernel runs**, which is what makes it safe under trap 46; the probe
never issues a generate (see `work/partA/pf4-32.summary.json` — `"verify_gen": null`).

### The table

| package (program sha) | `--memory_bytes` | declared page geometry | pool the SDK proves | ÷ gives |
|---|---|---|---|---|
| Inkling-attnv2-pool64 / production (`c8ab834b…`) | 64gib | 1,024 B/pos × 16 planes + 2,048 × 2 draft = **20,480** | **3,355,440** | 64 GiB ÷ 3,355,440 = 20,480.0195 |
| Inkling-apu-smoke-arm-fp8 (`905e2742…`, storage `5ca4b9c6…`) | 64gib | same (**20,480**) | **3,355,440** | 20,480.0195 |
| Inkling-apu-smoke-arm-fp8 (`905e2742…`) | 32gib | same (**20,480**) | **1,677,712** | 20,480.1172 |
| Inkling-apu-smoke-arm-fp4 (`e13ed2b8…`, storage `a12a4001…`) | 64gib | 1,104 B/pos × 8 planes + 2,048 × 2 draft = **12,928** | **5,315,552** | 12,928.0039 |
| Inkling-apu-smoke-arm-fp4 (`e13ed2b8…`) | 32gib | same (**12,928**) | **2,657,776** | 12,928.0039 |

`4,194,304` — the number in row 104 and the upper bound the fp4 program inherits — is exactly
`64 GiB / 16,384` and it is the pool the **pre-d3** fp8 build materialized (the deck's own notes:
32 GiB → `2,097,152` = 32 GiB/16,384, 48 GiB → `3,145,728` = 48 GiB/16,384, both exact). The `pf4-64`
row reproduces the value `apu-kv-fp4-l2-20261210` recorded from the real rejection
(`cell-b/status/s10.json`: `requires range [16, 4194304] but known facts prove range [5315552, 5315552]`)
to the unit, so the probe does not perturb the number it reads.

### The divisor

**D = bytes per pool index = `plane_bytes` + `draft_plane_bytes`, not `%block_bytes`.**

* fp8 (both the production pair and the fp8 arm, which agree to the unit): 1,024 × 16 = 16,384 **plus**
  2,048 × 2 = 4,096 of draft cache → **20,480**. 3,355,440 × 20,480 = 68,719,411,200 = 64 GiB − 65,536;
  1,677,712 × 20,480 = 34,359,541,760 = 32 GiB − 196,608.
* fp4: 1,104 × 8 = 8,832 **plus** the same 4,096 → **12,928**. 5,315,552 × 12,928 = 68,719,456,256 =
  64 GiB − 20,480; 2,657,776 × 12,928 = 34,359,728,128 = 32 GiB − 10,240.
* The 4,096 is the **draft cache**: with `draft_depth 0` the same fp8 program pair measured 32 GiB/16,384
  (2,097,152) and 48 GiB/16,384 (3,145,728) exactly — the deck's own recorded numbers. The +4,096
  appears exactly when drafting is on, which is why row 104's 16,384 is right for the pre-d3 arithmetic
  and wrong for the d3 build it is quoted against.
* `%block_bytes` (16,384 fp8 / 17,664 fp4) is a **page** size (16 positions × the per-position bytes), and
  the SDK divides by the bytes it must address **per pool index**, pages and draft halves alike.

Row 104's verdict: the quoted `4,194,304` is not what the d3 build materializes (3,355,440 measured on
two independent fp8 packages). The declaration the fp4 package carries (`[16, 4194304]`) is an fp8
pre-d3 number; with `draft_depth 3` and fp4 geometry the rule yields 5,315,552, i.e. above the declared
bound — hence `TARGET/059` on every pool-indexed kernel. **Cause still recorded as undetermined** (per
the task): the fp8 pair admits no single integer `(D, R)` reproducing both budgets while the fp4 pair does
(`D = 12,928`, residual `R = B − D·pool` ∈ [7,552, 10,240] serves both), so the exact residual handling
stays upstream's; the *divisor itself* is measured on both packages and is not `%block_bytes`.

### Row 104 follow-up: the fp4 pool_arg bound fix (2026-12-11)

The row-104 divisor is what this campaign's follow-on issue (57f27268) needed: the staged
`Inkling-apu-smoke-arm-fp4` pair parked registration with 886 `TARGET/059` rejections because the
fp4 program carried the fp8 pre-d3 bound `[16, 4194304]` while the fp4 geometry materializes
5,315,552 at 64gib. The fix widens exactly the 13 fp8-bounded `pool_arg` assumes (9x `[16, 4194304]`
+ 4x `[1, 4194304]`; the 3 assumes already at `[1, 16777216]` stay) to `[16, 5315552]` /
`[1, 5315552]`, as a new counted, fail-closed step (`POOL_BOUND_MISMATCH`) in
`apu-kv-fp4b-patch-20261208/work/patch_fp4_pair.py` with selftest controls, so any re-derivation of
the fp4 program from base `c8ab834b` is born with the right bound:

* repo program `26b5ff49` → `fd67d865` (the only diff is the 13 bound lines); record regenerated.
* staged APU program `e13ed2b8` → `a31c5bca` (same 13-site substitution; verified the KL-capture
  hunks are byte-identical across the substitution), installed rm+cp with a timestamped backup +
  `.sha256` sidecar.

Registration-only cell `work/partA/fp4fix-64` (Part A protocol: no generate, trap-guarded
restore-and-verify): **registration = ready at t=16s**, `errors=0`, `diagnostic_codes={}`; restore
read back `a31c5bca`, unit active, one real production completion rc=0, 0 gpu journal lines since
t0 — 31s total, exit=0. No OOB: the arena derives from the storage's `%pool` runtime parameter,
allocated and indexed by the same materialized pool. First execution of the fp4 KV kernels (a
matched-pair generate) is left to the next fp4 KL-capture lane under its own trap-46 boundary;
this fix proves the pair registers.

### Restore evidence (every cell)

`work/partA/<cell>/cell.log` ends with the sha read back from the live package, the unit state, the
guard state, `v1/models`, a real completion (or `verify_gen: null` for the never-registered probe cells)
and the gpu/amdgpu/kfd journal count since t0. Example (`p8-64`): program sha read back
`c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3`, `unit=active guard=active`,
`v1/models=["inkling-apu-pool64-d3-rebased"]`, completion rc=0, 0 gpu journal lines since t0. The
restore runs from an `EXIT/INT/TERM` trap in `cell.sh`; the abort test for the same trap shape is in
`work/partB/abort-test.log`.

---

## Part B — row 64 (W=64 padding) on the card

Pre-registration (script-generated, committed **before** any measurement): `work/partB/preregistration.json`
(`work/partB/preregister.py`, sha256 `f311909c21d9da8761796d9fbf2607cf22c4736da07c92c83f4d46a9304cff34`);
probe `work/partB/probe.py` + `work/partB/probe-spec.json` (sha256 `9bc1ceaa8beffb21170f9f8e7a7509f03fcbeea24eb4007e1c1dccdda34e0ab6`,
hashed into the registration); protocol `work/partB/window.sh`; analyzer `work/partB/analyze.py`
(carries no constants of its own — it reads the rule out of the registration; exercised on
`work/partB/selftest/rounds.jsonl`: a synthetic +3.1 % / 16 pairs → PASS, +1.1 % → INCONCLUSIVE, and a
broken pair dropped and listed).

**Registered content (summary — the file is the authority).** Two variants, one verdict each, no pooling:
`gemm` = `g_gemm_bf16_store_m128_n64` W72→W64 (LDS 27,680→24,608 B, tier 8→10, program `e62b9301…`);
`gdn` = `g_moe_gdn_nvfp4_sc_f16o_k1152_m128i` W72→W64 (LDS 36,864→32,768 B, one byte above the tier-8
cliff, tier 8→10, program `babe4053…`). Workload: decode only, deck rows 4 / draft_depth 3, one
in-flight session, 128-token probe at temperature 0 seed 64, streamed. Metric
`1000·(wall − ttft)/completion_tokens`; pair statistic `(base − variant)/base`. 16 adjacent pairs per
variant (arms alternate base,variant inside a round — trap 21). Floor 2.5 %, raise-only from the baseline
arm's own MAD, cap 10 %; PASS needs `|median| > bar` **and** ≥ 12/16 sign agreement (exact one-sided
binomial p = 0.00387); otherwise INCONCLUSIVE.

**Abort test (trap 29)** — `work/partB/abort-test.log`: the window was started, the first cycle completed,
then the process was SIGTERMed; the trap printed
`RESTORE: …/Inkling-attnv2-pool64/program/llm.loom sha read back c8ab834b…(== registered baseline)`,
`RESTORE: unit healthy after 11s`, and the follow-up checks read `active` for `loom-serve-apu` and
`loom-pool-guard-apu` plus a `v1/models` listing `inkling-apu-pool64-d3-rebased`.

**The window** — `work/partB/both/` (`rounds.jsonl` sha256 `7efae161e14f2c857b2285383b92ae411ee98e6a7ee9327b477b25f8316338be`,
`window.log` 64 cycles, `bar-decision.json`, `analysis.json`). 2026-12-10 19:55:07 → 20:13:12 EST
(18 min 05 s of card time; ≈ 20 min including the abort test, budget 45 min). End of window:
`window complete: 64 measurements`, `RESTORE: … sha read back c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3
(== registered baseline)`, `RESTORE: unit healthy after 13s`, `window exit rc=0 restore_ok=1`; 0
gpu/amdgpu/kfd journal lines and 0 `error|failed|DATA_LOSS` unit-log lines since 19:50 (trap 46 clean).
All 32 pairs valid — no dropped pair.

| round | gemm base | gemm W64 | gdn base | gdn W64 |   (ms per 1,000 decoded tokens, prefill removed) |
|---|---|---|---|---|---|
| 1 | 15.75 | 15.75 | 15.57 | 15.60 |
| 2 | 15.58 | 15.63 | 15.57 | 15.73 |
| 3 | 15.80 | 15.97 | 15.81 | 15.58 |
| 4 | 16.07 | 16.10 | 15.79 | 15.73 |
| 5 | 15.53 | 15.78 | 15.60 | 15.61 |
| 6 | 15.51 | 15.56 | 16.13 | 16.09 |
| 7 | 15.77 | 15.76 | 16.14 | 16.16 |
| 8 | 16.15 | 15.59 | 15.56 | 15.60 |
| 9 | 15.53 | 15.57 | 15.77 | 15.82 |
| 10 | 16.08 | 16.04 | 15.64 | 15.72 |
| 11 | 15.83 | 15.97 | 15.61 | 15.76 |
| 12 | 15.72 | 15.58 | 15.53 | 15.73 |
| 13 | 15.74 | 15.76 | 15.71 | 15.54 |
| 14 | 15.74 | 15.60 | 15.78 | 15.55 |
| 15 | 16.15 | 16.15 | 15.59 | 15.58 |
| 16 | 15.59 | 15.74 | 15.53 | 15.77 |

```
bar-decision.json  gemm bar 0.025 (baseline mad_ratio 0.01037, n 16, "base")
                   gdn  bar 0.025 (baseline mad_ratio 0.00580, n 16, "base")
verdict lines      gdn(g_moe_gdn_nvfp4_sc_f16o_k1152_m128i) W72->W64 LDS 36864B->32768B tier 8->10
                   (32,768 B is one byte above the tier-8 cliff) emulator +5.70% | n=16 pairs,
                   median rel_diff -0.00146 (-0.15%), bar 0.02500, sign 10/16 -> INCONCLUSIVE:
                   |median| 0.00146 <= bar 0.02500
                   gemm(g_gemm_bf16_store_m128_n64) W72->W64 LDS 27680B->24608B tier 8->10
                   emulator -1.98% | n=16 pairs, median rel_diff -0.00177 (-0.18%), bar 0.02500,
                   sign 10/16 -> INCONCLUSIVE: |median| 0.00177 <= bar 0.02500
```

### What row 64 now says

Both sides of the padding trade-off were measured and **neither moved decode**: 15.745 → 15.755 ms/1k for
gemm (−0.18 %) and 15.623 → 15.723 ms/1k for gdn (−0.15 %) — i.e. 63.5 → 63.5 and 64.0 → 63.6 tok/s
single-stream. Against the pre-registered rule both are INCONCLUSIVE (no claim is admissible below the
2.5 % floor), and that is the honest resolution of the row: the emulator's magnitudes (−1.98 % gemm,
+5.70 % gdn) are **not reproduced on the APU**, and the 8.00× bank-conflict penalty at W=64 cancels the
tier-8→10 gain to within the session's own spread (baseline MAD 0.6–1.0 %, so the window's resolution was
well under the floor it used). Nothing in this measurement says W=64 is free — it says its decode effect
is ~0.2 %, two orders of magnitude below what the emulator mixed and below the floor we are allowed to
claim — so the row cannot be closed with a number, only with the pair of measurements above plus the two
static facts (LDS 27,680→24,608 B and 36,864→32,768 B) already in it. The combined program
(`a80344bb…`, both patches) stays unmeasured on the card by design: the row asks per kernel, and the
pre-registration forbids pooling the two variants into one number.

