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

Pre-registration (script-generated, committed before any measurement): `work/partB/preregistration.json`
from `work/partB/preregister.py`; probe `work/partB/probe.py` + `work/partB/probe-spec.json`
(hash pinned in the registration); protocol `work/partB/window.sh`; analyzer `work/partB/analyze.py`
(no constants of its own — it reads the rule out of the registration).

*(measurement sections appended below)*
