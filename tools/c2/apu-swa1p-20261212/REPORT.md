# apu-swa1p-20261212 — 1-page SWA LDS staging (bench7)

L1 owner: **L1** (APU bench), dispatched 2026-12-12. Branch `bench7/swa1p-20261212` forked from
`main@56d06ed51a11d2b5fe3ae7cd4eba7324ab0a5492` (worktree `/home/austinsr/wt/bench7`); this
lane's commit is `b3fc8f3` (this file) plus the window commits that follow.

This lane executes `tools/c2/swa-lds-staging-20261211/HANDOFF.md`: the 8-page build spent L1 and
the compile gate but not the window, and the handoff specifies the **1-page / 4,608 B rebuild** —
the residency-correct budget — then a 127K-class window. Every statement below comes from the
files in this directory; nothing is copied from the parent lane's report without being labelled.

**Status: COMPLETE. Blocks 1–3 (compile/residency, allocation, L1) and the emulator block passed.
The abort test and the measured window both ran and both produced full artefacts. Gate verdict:
`FAIL` — n = 16 pairs, median ratio **1.0027** (improvement **−0.27 %**), bar 0.975. The APU is
back on the production deck (restore verified). See §6.3.**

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
  §4 instruction-count tax above. **Outcome (§6.3): measured −0.27 % — F1 (|delta| ≤ 1 %) and F3
  (median outside the interval) both fire; the prediction is refuted at this shape.**
- **F2 instrument.** the HAL dispatch-events table row for `g_ink_attn_split_swa` (no per-kernel
  profiler exists on the APU — `profile.c:633 UNIMPLEMENTED`). Collected while arm B is served and
  again at the restore serve, so the A/B per-kernel pair exists.

## 6. Window

### 6.1 Staging (`work/stage_swa1p.sh`, run 2026-12-12T03:32Z, `work/stage.out`, `STAGE OK rc=0`)

Staging never touches the running service; it only proves the pre-registered bytes and builds the
arm-B package, so the window itself is the only thing that re-serves.

| check | result |
|---|---|
| local arm-B program == plan `arms.B.program_sha256` | `f38d9917efbe6df4f40a46f2179eaae63ccfc8d62cf5036a7c584c0a6ae8b809` ✓ |
| live production program == plan arm A | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` ✓ |
| live production storage == plan `arms.*.storage_sha256` | `5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f` ✓ |
| live production deck == plan `production_deck_sha256` | `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07` ✓ |
| both service units | `active` / `active` ✓ (still the production pair; staging restarted nothing) |
| arm-B package `~/models/Inkling-attnv2-pool64-swa1p` | `cp -a` of the production package; `program/llm.loom` swapped to `f38d9917…` via `.archive/llm.loom-<sha>.program` + atomic `mv` + `.sha256` sidecar (row 117); staged copy sha-verified before the move |
| pool-neutrality set | `storage.loom` `5133094f…`, `control.loom` `ce213311…`, `prepare.loom` `3450779e…`, `service.loom` `5dcd083b…` — **byte-identical across the two arms**; only `llm.loom` differs |
| arm-B deck `~/loom-decks/inkling-apu-pool64-swa1p.json` | derived from the production deck, `name: inkling-apu-pool64-swa1p`, absolute `model.path` (row 115), sha `9feda33adfd595091a751be496c4368e314861b063da4159b7a9b8f22ae89645` |
| window trees | `$HOME/apu-swa1p-20261212` (measured) and `$HOME/apu-swa1p-20261212-abort` each hold `plan.json`, `spanwin_swa1p.py`, `gate_swa1p.py`, `run_window_swa1p.sh`, `burstn.py`, `serve_deck.sh`; `gate_swa1p.py --selftest` run on the box as part of staging (8/8) |

`burstn.py` is vendored from the c2 window's own copy on the box, which is byte-identical to the
committed `tools/c2/apu-concurrency-20261203/burstn.py` (`05a52b90…`), so `decode_ms_tok` is
computed by the same engine the pre-registration's formula was written against — not re-derived.

### 6.2 Abort test (`work/abort-window/`, window `2026-12-12T04:13:01Z → 04:22:17Z`)

The plan's abort test, executed in the scratch dir before the measured window:
`preflight → snapshot → serve A → fit-warm A → round A01 → round A02 → SIGTERM → trap(serve
restore → restore-check PASS → GATE)` — every step recorded in `work/abort-window/records.json`,
with `prompts-A.json`, `restore/` (the two unit files + the production deck + `shas.txt`),
`rounds/{A-warm,A01,A02}/` summaries + sampler CSVs, `rounds.jsonl`, `state.json` and
`window.log` committed alongside.

```
GATE apu-swa1p-20261212  verdict=INCOMPLETE
reason: one arm has no valid rounds yet
```

which is the correct verdict for a window that ended with two arm-A rounds and no arm-B round
(`n_pairs = 2 < 16`, arm B has no valid rounds) — the gate renders from the records that exist
instead of refusing to write a file.

Measured cost of one 127K-class round, from the abort test's own summaries: the warm round
(uncached, 4 × 126,996 tokens, `max_tokens` 256) took **467.9 s** wall — 508,044 prompt tokens,
`cached 0` as required for a fresh serve, 1,024 completions — and the two counted rounds,
measured against the now-cached prefix, came in at **101.699** and **100.996 ms/token**
(`A01`, `A02`, both `valid: true`, no reject reasons; the warm round's own per-row rate 9.629
tok/s ⇒ 103.857 ms/token). The 1.7 ms spread between the two counted rounds is the strongest
evidence available that a 2.5 % bar is measurable on this shape.

**The abort test did its job: it burned three driver defects before any measured byte existed.**
Each was fixed in the driver and the fix is committed with the artefacts it produced
(`work/abort-window-attempt{1,2,3,4}*`):

1. `readback()` keyed `--model=` as `model=` (`str.strip("-")` keeps the `=`), so the live
   program/deck/memory were never read from `ExecStart`: preflight and restore-check both failed
   with `deck in ExecStart does not exist: None` while `serve_deck.sh` had in fact restored the
   production deck in 14 s with `registration=ready`. The whole flag dict is now recorded.
2. the gate defaulted to *no plan* when `data/plan.json` was absent (the plan lives next to the
   driver), which silently disabled every plan-derived check — a window whose preflight had
   failed rendered `INCOMPLETE` instead of `FAIL`. A missing plan is now an error
   (`gate_swa1p.find_plan`), and the first abort run re-renders as `FAIL`.
3. `fit-warm` called `run_round` without creating `data/rounds/A-warm/`, so burstn's sampler CSV
   and summary writes raised `FileNotFoundError` after the 468 s round — 8 minutes of GPU time
   per attempt that produced no artefact.

Also from that loop: `bar-decision` now imports the gate's `arm_stat()` instead of carrying a
second copy of the statistic rule (published median and gated median cannot drift), the plan key
`rows` was renamed `rows_per_round` to match the driver (a static AST audit of every `PLAN[…]`
subscript against `plan.json` now passes), `run_window_swa1p.sh --abort-test` runs the plan's
**two** rounds before the SIGTERM (it ran one), and both Python files are `ruff --select F,E9`
clean.

### 6.3 Measured window — verdict **FAIL** (n = 16, ratio 1.0027, −0.27 %)

Window `2026-12-12T04:24:09Z → 05:00:31Z` (36 min 22 s), pid 1970714, `$HOME/apu-swa1p-20261212`,
run by the same driver digest the abort test ran (`spanwin_swa1p.py 64f681f9b322…`,
`gate_swa1p.py 04dad20d49d8…`, `run_window_swa1p.sh 1d131a5b4fab…`). Full artefacts in
`work/results-window/` (`GATE.txt`, `records.json`, `rounds.jsonl`, `state.json`,
`bar-decision-{A,B}.json`, `rehearsal.json`, `prompts-{A,B}.json`, `restore/`, the 32
`rounds/*/summary-*.json` + sampler CSVs, `window.log`, `window-run.out`).

| | arm A (deployed `c8ab834b`) | arm B (`variant1p` `f38d9917`) |
|---|---|---|
| valid rounds | 16 / 16 (0 refused) | 16 / 16 (0 refused) |
| `decode_ms_tok` min / **median** / max | 99.945 / **100.930** / 104.094 | 100.047 / **101.203** / 102.949 |
| suspect rounds (>25 % from own median) | none | none |
| published before the other arm was served | `bar-decision-A.json` 04:41:53Z | `bar-decision-B.json` 05:00:13Z |

```
GATE apu-swa1p-20261212  verdict=FAIL
reason: n=16, median ratio 1.0027 > bar 0.975 (improvement -0.27%)
```

Every non-statistic gate check passes and is recorded: provenance (all 45 records carry
`spanwin_swa1p.py`), `arms_verified` A `c8ab834b…` / B `f38d9917…` both matching the plan, the
row-116 arm-B rehearsal (`present/loaded/restored/before_first_measured_round` all true —
`rehearsal.json`: 17.7 s to `registration=ready`, then restored to `c8ab834b` in 14.6 s),
completeness (16 announced, 16 rounds, no duplicates, no refusals on either arm) and
`restore_check` pass at 05:00:31Z.

**What the number means.** The window's own spread is the finding, not just the median:
arm A's 16 rounds span 99.945–104.094 ms/token (4.1 % wide) and arm B's span
100.047–102.949 (2.9 % wide); the two medians differ by **0.27 %**, i.e. well inside one arm's
own round-to-round noise and inside the 1 % band the parent's **F1** falsifier defines as
"transfer dead". Against the pre-registered prediction (point −3.1 %, interval
[−5.7 %, −1.1 %]) the measurement is **outside** the interval, so **F1 and F3 both fire**, the
0.975 bar is not cleared, and the parent's stop rule applies: at the 1-page budget the LDS
transfer costs instructions (+1.9 %, §4) and buys nothing measurable in wall/decode on this
kernel. The lane's recommendation is therefore the one the handoff itself named as the
alternative — **fusion at the priced bound, not LDS staging** — and staging for
`g_ink_attn_split_swa` retires at this budget unless a shape in the −40 % load-cut regime
(>196K, where the sibling S52 measured −48.6 % device time) is put in front of it.

**Known gap, stated rather than claimed:** the **F2 instrument** (the `g_ink_attn_split_swa` row
of the HAL dispatch-events table) was not collected by this driver. It needs
`--device_profiling_mode=dispatch-events,executable-metadata
--device_profiling_flush_interval_ms=5 --print_device_statistics` on the serve line — different
serve flags from the production arms — so it cannot be recovered from the measured serves
retroactively; `tools/c2/apu-refprofile-20261206` is the precedent for running it as its own
session per arm (`diff_tables.py` on the two tables). Since the wall result is a `FAIL` with the
per-kernel question answered by F1/F3, the F2 read is a follow-up, not a blocker; filed as an
investigation so it survives this lane.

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
- **F2 instrument not implemented by the driver.** The plan names the HAL dispatch-events row as
  the per-kernel instrument but the driver only implements the wall/decode statistic and the gate,
  and the profiling flags change the serve line, so the measurement cannot be recovered from the
  window that ran. Either the plan drops the instrument for windows without profiling, or the
  driver grows an `f2-profile` phase (serve with the profiling flags, one round, dump, restore).
- **`decode_ms_tok` has two meanings in this repo's tooling and only one is bound to the record.**
  `burstn.py` reports `aggregate_tok_s_wall` (completion ÷ wall: 2.188 tok/s for the arm-A warm
  round, because the 468 s wall is dominated by prefill) and per-session `tok_s` (9.629 tok/s,
  the decode-only rate). The pre-registered statistic is the per-row `1000·gen_s/completion`
  (103.857 ms/token there), which is what the gate uses — but a reader comparing this lane's
  numbers against another lane's "decode tok/s" can silently compare the wrong pair. The skill
  should name one of them per metric.
