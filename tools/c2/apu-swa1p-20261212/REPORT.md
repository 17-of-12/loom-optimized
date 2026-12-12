# apu-swa1p-20261212 — 1-page SWA LDS staging (bench7)

L1 owner: **L1** (APU bench), dispatched 2026-12-12. Branch `bench7/swa1p-20261212` forked from
`main@56d06ed51a11d2b5fe3ae7cd4eba7324ab0a5492` (worktree `/home/austinsr/wt/bench7`); this
lane's commit is `b3fc8f3` (this file) plus the window commits that follow.

This lane executes `tools/c2/swa-lds-staging-20261211/HANDOFF.md`: the 8-page build spent L1 and
the compile gate but not the window, and the handoff specifies the **1-page / 4,608 B rebuild** —
the residency-correct budget — then a 127K-class window. Every statement below comes from the
files in this directory; nothing is copied from the parent lane's report without being labelled.

**Status: blocks 1–3 (compile/residency, allocation, L1) and the emulator block are complete and
passed. The APU is currently given back (production serving, no window running); the window is
queued behind the decision recorded in §6.**

## 0. Artifacts and the lineage proof

| artifact | sha256 |
|---|---|
| `base.loom` (copied from `swa-lds-staging-20261211`, sha re-verified) | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` |
| `variant1p.loom` (this lane, PGS=1) | `f38d9917efbe6df4f40a46f2179eaae63ccfc8d62cf5036a7c584c0a6ae8b809` |
| `base_swa.hsaco` (copied from `swa-lds-staging-20261211`) | `fd7f6c3259d175e49c17f2804492838ea59b68931b4450a3fc8804c37b31875b` |
| `variant1p_swa.hsaco` (this lane, compiled here) | `543006c235a73254897c2903c66f1b8e3db00d40cd9fba5fe3d3666fcee605ac` |
| `regress8.loom` (this lane, PGS=8 rebuild) | `b535c262798a0d326e696f41b452933c56a80ffb9c668aa24d9af9ff46d659e2` |

The compile command was established before anything was built (`work/compile-probe/`):

```
/home/austinsr/loom/.venv/bin/loom-compile base.loom --target=amdgpu:gfx1151 \
    --format=amdgpu-hsaco --root=@g_ink_attn_split_swa --output=<out>
# rc=0  ->  fd7f6c3259d175e49c17f2804492838ea59b68931b4450a3fc8804c37b31875b
```

i.e. it reproduces the committed `base_swa.hsaco` byte-for-byte, so this lane's toolchain is the
same one that produced the parent lane's artifact. Two spellings were ruled out by running them
(`work/compile-probe/base.log`, `base_noroot.log`, `base2.log`):

* `-o <path>` → `loom-compile.c:343: INVALID_ARGUMENT; loom-compile accepts at most one input file
  or '-' for stdin; got 3 inputs` (`base.log`, `base2.log`) — the flag is `--output=`; `-o` is not
  an option on this build, so the path is parsed as two extra positional inputs. The successful
  run's output file is still named `base_norootflag.hsaco` for the same historical reason.
* no `--root` at all → `error [COMPILE/REQUEST]: unrooted module has mixed default entry
  categories; select roots explicitly`. **`--root=@g_ink_attn_split_swa` is mandatory** for
  `base.loom`; the parent's §2 command line omits it, so the command as documented there cannot
  have produced their artifact.

**The parent lane's documented hsaco shas disagree with the committed files.**
`swa-lds-staging-20261211/REPORT.md` §0 lists `base_swa.hsaco 04f304d87170190a…` and
`variant_swa.hsaco 7889590d479a2100…`; the committed files hash to `fd7f6c3259d175e4…` and
`34cb611d221d9787…`, and a fresh compile of `base.loom` reproduces `fd7f6c32…` exactly. Filed as
an investigation rather than silently corrected here (it is the parent lane's record, not this
lane's file).

`patch_swa_staging1p.py` **generalises** the parent's single-budget patcher instead of forking it:
`--pages N` derives the slot count, the byte budget, the three staging views and the slot-index
expression from one formula. `--pages 8` regenerates the committed 8-page source **byte-identically**
(`work/regress8.loom` = `b535c262…` = `swa-lds-staging-20261211/variant.loom`), which proves the
1-page diff is the parent's diff minus the page dimension and nothing else. `--pages 1` is §0's
`variant1p.loom`. The patcher refuses to run on a source that carries any staging marker (no
double patching), and both the 8- and 1-page runs were executed with `--expect-sha256`.

## 1. Compile gate — residency (HANDOFF §1, §2.2)

`loom-compile variant1p.loom --target=amdgpu:gfx1151 --format=amdgpu-hsaco
--root=@g_ink_attn_split_swa --compile-report=details` → `work/variant1p.report.json`,
`status OK`.

| resource | kind | scope | units | rounded | independent tier | limiting |
|---|---|---|---|---|---|---|
| `amdgpu.sgpr` | unconstrained_resource | SIMD | 36 | 128 | **16** | false |
| `amdgpu.vgpr` | pooled_resource | SIMD | 60 | 72 | **16** | false |
| `amdgpu.lds` | pooled_resource | occupancy domain (131,072 B) | **4,608** | 5,120 | **16** | false |
| `amdgpu.workgroup_slots` | fixed_limit | — | — | — | **16** | false |

**Residency = 16 subgroups/SIMD, and all four constraints now agree on the tier: nothing is
limiting.** The gate is ≥ 14; the measured value is 16, the same tier as base — so the 8-page
build's `amdgpu.lds → tier 3` regression is fully undone at 4,608 B.

The cross-check the parent's Friction asks for, done both ways, because the two LDS figures in
this repo disagree (documented in `docs/50`, the C2 finding):

| target | LDS pool | allocation for 4,608 B | subgroups/SIMD |
|---|---|---|---|
| compile preset `gfx1151` (this report) | 131,072 B | 5,120 B | 16 (cap = workgroup_slots tier) |
| emulator device (HANDOFF's formula) | 65,536 B | 4,608 B → **14** | 4,608 B, no rounding → 14 |
| emulator device w/ 1,024 B granularity | 65,536 B | 5,120 B → **12** | 12 |

The handoff's own number (14) is the *unrounded* division; with the 1,024 B allocation granularity
the same device gives 12. Both are ≥ … no: **14 passes the gate, 12 does not**. The gate as written
is a compile-report gate ("if the variant's limiting resource is not `max_waves` **or** its
residency is below 14, stop and report") and the compile report answers 16 with no limiting
resource, so the gate passes. The 12-vs-14 spread is recorded in `## Friction` rather than argued
away. (Base reference: the base kernel has `amdgpu.lds` 0 units and the same tier 16.)

## 2. Allocation check (the C1 wedge guard)

`tools/c2/apu-swastage-20261211/allocation-check.py`, run on the **real** files, in `gates/`:

```
allocation-check-base.txt           PASS {"kernels":230,"commands":6,"funcs":0,"allocas":326,
                                        "command_parameters":3093,"launch_sites":9057,"views":4739}
allocation-check-variant1p.txt      PASS {...,"allocas":327,...,"command_parameters":3093,
                                        "launch_sites":9057,"views":4742}
allocation-check-variant1p-vs-base  base PASS / variant PASS   rc=0
```

0 findings on both arms; `command_parameters` 3,093 and `launch_sites` 9,057 **identical**, so the
kernel's launch ABI is unchanged. +1 alloca and +3 views are exactly the workgroup buffer and its
three views. (Identical counts to the parent's 8-page run, which is the expected signature of the
one-line diff.)

## 3. L1 byte-identity — both shapes, both arms

`run_l1.py` (ported from the parent's `run_l1.py`, arms swapped to
`{base: base_swa.hsaco, variant: variant1p_swa.hsaco}`, seeds keyed `swa1p-<shape>` so this pair's
inputs are reproducible without colliding with the parent's `l3-<shape>` seeds).

| shape | grid / block | base `pm` / `pl` / `po` | variant | byte-identical |
|---|---|---|---|---|
| `near` (pos 10 → n_keys 11, s_eff 2, chunk 6) | `[1,8,64]` / `[96,1,1]` | `8858a673657db88d…` / `93d3c88fad2ed2b9…` / `7996743bc8900206…` | all three equal | **yes** |
| `deep` (pos 1023 → n_keys 1024, s_eff 64, chunk 16) | `[1,8,64]` / `[96,1,1]` | `65e36863d9d7e408…` / `ce6b4426b04d201c…` / `82853bd9ea163950…` | all three equal | **yes** |

Input bytes were generated once per shape and reused for both arms (`info.raw` sha
`7ca80414e7be2b12…` near, `f2dd9326effc2b76…` deep, identical across the two arms — the record
asserts it), so the comparison is byte-for-byte the same launch, not two draws.

Records: `records/l1-near.json`, `records/l1-deep.json` (per-leg exit, output shas, input
`info.raw` sha, and the arm hsaco sha actually run). Both legs `exit 0`, `harness: ok`,
`DEVICE ... arch=gfx1151 ... lds_kb=64`. The transformation moves K, V and the rel-bias dot
through LDS but keeps every fp instruction, its operands and its order **textually identical**
(verified at patch time by the block diff — `work/run_l1.log`, and the diff is
`%k`→`%lo_kp + %i` with the `%i_b` bound proven by `scf.for`), so L1 is arithmetic-preserving by
construction and byte-confirmed at both shapes.

**The `near` partial-page case the 8-page patcher needed `pg8` for is inert here**: at PGS=1 there
is no remainder to name (`rem` by 1 is 0 → the slot is `%c0`), which is exactly why L1 passing for
`near` proves nothing about the page math but proves the *materialisation* is intact. The real
structural evidence for partial pages comes from the parent's `l1/near` PASS at PGS=8 plus the
`regress8.loom` byte-identity above.

## 4. Emulator — the −63.4 % load cut at one page, and the tick collapse

`extract_emulator.py` was validated against the parent lane first: run on
`swa-lds-staging-20261211/l1/{near,deep}/{base,variant}/plugin-out` it reproduces **all four** of
that lane's committed `emulator-mix.json` entries and all four `emulator-ticks.json` entries
exactly (`mix_match True / ticks_match True` ×4), so the two lanes' numbers are directly
comparable. `run_l1.py` now writes both record files itself, so no emulator figure in this report
is hand-summed.

| shape | metric | base | variant 1-page | Δ | parent's 8-page variant |
|---|---|---|---|---|---|
| near | wave_instructions | 91,224 | 92,952 | **+1.9 %** | 96,504 (+5.8 %) |
| near | global loads (all) | 1,824 | 768 | **−57.9 %** | 768 |
| near | global family (all) | 12,816 | 11,760 | −8.2 % | 11,760 |
| near | LDS ops | 0 | 2,112 (`ds_load_b128` 1,056 / `ds_load_b64` 528 / `ds_store_b128` 352 / `ds_store_b64` 176) | +2,112 | 2,112 |
| near | simulated ticks | 2 | 1,025 | ×512 (2 → 1,025) | 1,025 |
| deep | wave_instructions | 3,059,712 | 3,117,568 | **+1.9 %** | 3,309,056 (+8.2 %) |
| deep | **loop global loads** (`b128`+`b64`) | **155,136** | **56,832** | **−63.37 %** | **56,832 (−63.4 %)** |
| deep | `global_load_b128` | 105,984 | 40,448 | −61.8 % | 40,448 |
| deep | `global_load_b64` | 49,152 | 16,384 | −66.7 % | 16,384 |
| deep | global family (all loads+stores) | 173,568 | 75,264 | −56.6 % | 75,264 |
| deep | LDS ops | 0 | 196,608 (`ds_load_b128` 98,304 / `ds_load_b64` 49,152 / `ds_store_b128` 32,768 / `ds_store_b64` 16,384) | +196,608 | 196,608 |
| deep | simulated ticks | 2,050 | 4,098 | **×2.00** | 22,539 (**×11.00**) |
| deep | mean workgroup span (ticks) | 1,025 | 2,049 | ×2.00 | 22,539-class collapse |

Three things were asked and all three are answered by measurement, not by inheriting the parent's
labels:

1. **The −63.4 % load cut survives at 1 page.** `56,832` is *bit-for-bit the same number* the
   8-page variant produced (`swa-lds-staging-20261211/records/emulator-mix.json`
   `deep/variant.global_load_mnemonics` = `b128` 40,448 + `b64` 16,384), and every other variant
   counter — LDS ops, vector family, near-shape loads — is also identical. The task's framing is
   right: the barrier structure serialises pages, so staging depth is **inert** for the memory
   path. Verified: the two variants differ in LDS bytes only and their emulator signatures are
   identical except where the slot count is physically observable.
2. **Depth's real cost is not loads, it is residency.** The 1-page build removes the ×11 tick
   collapse entirely (deep 4,098 vs base 2,050 = ×2.00, which is the structural per-workgroup
   serialisation the parent predicted and nothing more; the 8-page arm's 22,539 came from 3
   subgroups/SIMD, not from its LDS size). It also costs **+6.2 % fewer** instructions than the
   8-page build (+1.9 % over base vs +8.2 % over base) — the extra `mul`/`rem`/`assume` trio and
   the wider register footprint disappear with the slot arithmetic.
3. **The new stop rule fires on the +1.9 % instruction count.** At the 1-page budget the kernel
   emits 3,117,568 instructions against the base kernel's 3,059,712 on the same input. On the
   model's own instruction-class arithmetic a positive count of this size caps the achievable wall
   gain at roughly the load-cut value minus the instruction tax, and the F2 falsifier (< −20 %
   per-kernel while wall ≥ 2.5 %) can only be met if the *device* time falls — which the sibling
   S52 measured at −48.6 % for a smaller +instruction count. This is a prediction-quality issue,
   not a correctness one; recorded in §5's prediction section and in `## Friction`.

## 5. Pre-registration for the window (written before the window, per AGENTS.md)

Recorded here, before the measured block, and this is the only place the shape/bot choice is made.

- **Depth: 127K-class — 4 rows × 127,000 tokens, `max_tokens` 256, `temperature` 1.0, 10 s round
  gap, context capacity 196,608.** Chosen over 192K-class for the reason the handoff and the wall
  model both give (`docs/WALL-TIME-MODEL-20261211.md` §6, quoted in the parent's §3): at the 2.5 %
  bar a 192K-shape window cannot pass on this arithmetic — its best case is **−2.16 %** — while
  the 127K point is **−3.1 %**. A 192K run would be under-powered by construction, so the shape is
  pre-registered here rather than discovered afterwards.
- **Arms.** A = the deployed production package, program `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3`
  (`inkling-apu-pool64-d3-rebased`). B = the same package with `program/llm.loom` replaced by
  `variant1p.loom` (`f38d9917…`) — the only delta in the arm, staged atomically (copied into
  `/tmp`, staged into place, then sha-verified: `docs/50` row 117).
- **Statistical rule (script-computed, not narrated).** `ratio_i = decode_ms_tok(B_i)/decode_ms_tok(A_i)`
  for the 16 adjacent pairs; `decode_ms_tok = median over the 4 rows of 1000·gen_s/completion`;
  suspect exclusion >25 % from an arm's own median; **verdict PASS iff n = 16 and median ratio ≤
  0.975** and the content/gate checks pass; `INSUFFICIENT` if n < 16. Computed by
  `gate_swa1p.py`, which writes `data/GATE.txt`.
- **Aborts.** The runner script owns the `EXIT/INT/TERM` trap; the live abort test (start → SIGTERM
  → show the trap restore + `restore-check` + `GATE.txt`) runs in a scratch window dir first, in a
  separate directory from the measured window (`$HOME/apu-swa1p-20261212-abort`).
- **Arm-B rehearsal before the measured block (docs/50 row 116).** Two consecutive windows lost
  their treatment arm to a *load-time* failure that took ~922 s to surface, because serve→ready and
  serving-for-measurement were one state. This window serves B **probe-only** first: load, poll
  `/v1/status` until `registration == ready` (fail immediately on `failed` and capture the
  compilation message), record `data/rehearsal.json`, and only then serve B for the measured block.
- **Prediction (inherited from the parent's §3, not re-derived here).** point **−3.1 %** wall at
  127K-class; interval **[−5.7 %, −1.1 %]**; per-kernel `g_ink_attn_split_swa` HAL device time
  **−40 % … −55 %**. Falsifiers F1–F4 inherited unchanged, plus the parent's new rule: the
  **new stop rule** (a *positive* per-kernel line retires LDS staging for this kernel) and the
  §4 instruction-count tax above.
- **F2 instrument.** the HAL dispatch-events table row for `g_ink_attn_split_swa` (no per-kernel
  profiler exists on the APU — `profile.c:633 UNIMPLEMENTED`). Collected while arm B is served and
  again at the restore serve, so the A/B per-kernel pair exists.

## 6. Window

Not yet run at the time of this commit — see the note below. [filled in by the window run]

## Friction

- **Both hsaco shas in the parent's §0 are wrong for the files they name** (`04f304d8…` vs
  committed `fd7f6c32…`; `7889590d…` vs committed `34cb611d…`), and the command line their §2
  documents (no `--root`) cannot compile `base.loom` at all. A fresh compile with `--root=` gives
  the committed bytes, so the artifacts are right and the record is stale. Filed as an
  investigation; fixing a parent record is not this lane's edit to make silently.
- **The compile report and the emulator disagree 2× on the LDS pool for gfx1151** (131,072 B vs
  65,536 B). The HANDOFF's gate formula (14) uses the unrounded 4,608 B; applying the compiler's
  own 1,024 B allocation granularity to the same 64 KiB device gives 12, which would *fail* the
  ≥14 gate. The gate as written is answered by the compile report (16), but a single
  "correct" residency for this variant does not exist across the two tools. The gate should say
  which target it means, or the residency rule should be derived from one tool.
- **`-o` vs `--output=`.** `loom-compile` rejects `-o <path>` but the error names the output path
  as an *input* file (`unrecognised file: …hsaco`), and the `--source=main` recipe documented in
  the parent lane is wrong. Both cost a cycle to discover; the correct command line now lives in
  this lane (`work/compile-probe/base.log`) and should be folded into the skill.
