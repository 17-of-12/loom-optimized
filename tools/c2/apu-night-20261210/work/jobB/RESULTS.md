# Job B results — the `loop_ctrl-par` program measured on the gfx1151 card

**Verdict: INCONCLUSIVE — the fusion is not measurable on the card.** No KEEP, no promotion.
16/16 adjacent pairs valid (`dropped: []`), **paired median decode-time improvement −0.43 %**
(0.4 % *slower* for the variant) — inside the pre-registered 2.5 % noise floor, and only 6/16
rounds favour the variant. Machine-readable record:
`tools/c2/apu-night-20261210/records/jobB-card-window.json`
(`c479cc1f835a7e91de044cff91fff2ab9d53a16f0810d2e0e496760c8dfec04a`).

Window: 2026-12-10 22:01:12 → 22:09:43 (America/New_York) = **8 min 31 s of the 60-minute
budget**. No reboot, no recovery, 0 gpu/amdgpu/kfd journal lines in the final 40 min. The window
ended with the base program restored and verified (sha `c8ab834b…`, unit `active`, guard
`loom-pool-guard-apu` `active`, `/v1/models` = `inkling-apu-pool64-d3-rebased`, one real
completion rc=0). A separate **abort test** (`window-abort-test.log`, 2026-12-11T03:33:26Z,
SIGTERM 6 s into a 1-pair window) exercised the same restore path: unit healthy after 12 s,
guard `active`, real completion rc=0, **zero rounds written**.

## The numbers (`analyze_paired.py` → `analysis.json`, both committed here)

| item | value |
|---|---|
| valid pairs / requested | 16 / 16 (`dropped: []`) |
| primary metric | decode ms/token per row = (wall − ttft)/completion_tokens, mean of 4 rows |
| paired median improvement (base/variant − 1) | **−0.00425** (−0.43 %) |
| paired quartiles / min / max | −0.00881 / +0.005621 ; −0.028933 / +0.025786 |
| rounds where the variant is faster | 6 / 16 (exact two-sided binomial p = 0.4545) |
| rounds faster by more than the 2.5 % floor | 1 / 16 (p = 0.00052) |
| rows where the variant is faster | 24 / 64 |
| secondary: aggregate tok/s ratio (variant/base) median | 0.995185 |
| within-arm spread, base decode ms/token | 23.1945 – 24.3016 |
| within-arm spread, variant decode ms/token | 23.2875 – 24.3859 |
| rule (pre-registered) | KEEP iff paired median ≥ +2 % **and** ≥ 12/16 same-sign; else INCONCLUSIVE |
| verdict / keep | `INCONCLUSIVE` / `false` |

Every one of the 32 measurements carries the `program_sha` the pre-registration expects for its
arm (base `c8ab834b…`, variant `a9f22191…`) — checked by the analyzer, so this is not trap 2
(measuring the wrong file) and not trap 46 (the pair never mismatched program/storage).

## Emulator vs card — the direction the task asks for

The emulator's number for this chain is a **wave-instruction ratio**:
`records/census.json` → `"ratio_parallel_over_base": 0.5918820828086808`, and `NOTES.md`
"par/base = 0.592 (t=1), 0.761 (t≥4)" (63,928 wave-instr/token vs the base chain's 108,008 at
t=1 / 84,056 at t≥4). It counts issued instructions; it is not a throughput model. My window ran
at depth 32 per row, so the applicable figure is the **t≥4** one (0.761).

* If issued instructions converted to time 1:1, the 23.9 % instruction reduction would have shown
  up as about **+31 %** decode speed. Measured: **−0.43 %** (median ratio 0.9957). The card
  disagrees with that reading by **~31 percentage points**, in the direction of *no gain*.
* Read the other way: the card also does **not** reproduce the 0.59× slowdown a naive "more
  instructions = slower" reading of the t=1 number would predict — it measures parity.
* This is one 4-row × 32-token workload per arm against a chain-level instruction count, so the
  honest claim is "no measurable effect at this depth", not "the emulation was wrong".

## Facts verified (each checked, none inherited)

* **The bench.** unit `loom-serve-apu` `active`; guard unit `loom-pool-guard-apu` `active`
  (the exact name from the task — `is-active` answered `active`, so the silent-`inactive` trap
  could not have hidden here); deck
  `/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json`; listen :8402, `/health` ok;
  package `/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom` sha
  `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3`, 8,017,381 B ✓.
* **The variant program.** `work/jobB/llm_ctrl_par.loom`, sha `a9f221916bb8161c…`, 108,946
  lines — generated from `c8ab834b` by `work/jobB/make_ctrl_par.py`, which installs the
  `g_ink_ctrl_par` kernel and rewires 48 non-gemm branches, leaving every `apply`/`apply_lv`
  call site verbatim (the generator asserts this and prints the block sha). Verified here
  independently of the generator: extracting the `g_ink_ctrl_par` kernel text from the generated
  program and from `loop-ctrl-par-20261210/work/kernels/ctrl_par.kern.loom` gives the same sha
  `fa6b5fe6ac98dc6db570c9fcc929aed848818f986fbb587837c332c3cabc2f13` (5,819 B) in both; the
  kern.loom **file** sha is `d01823342822dbbaae6db108713f2c65e6d4468544621c2378d6d287ccb8c9d2`
  (it also contains `g_ink_ctrl_par_cat`), which is the value the pre-registration records as
  `kernel_source_sha`.
* **L1.** `tools/c2/loop-ctrl-par-20261210/records/{l1-gate,census,compile}.json` +
  `work/{kernels,chains}` (L2 commit `9279d0b`): tolerance 1e-5, measured max |delta z|
  4.291534423828125e-06 (t=1) / 8.1097412109375e-06 (t=16), max |delta out|
  3.159046173095703e-06, `cat_byte_identical: true`, `apply_byte_identical: true`, negative
  controls NC1 (w_down byte flip) and NC2 (pure cur, no zeroed block) both bit. The task's
  statement that this is **not bit-identical** (dot grouping differs) is carried verbatim in the
  pre-registration rather than softened.
* **A fresh compile of the changed kernel for the real card.**
  `compile/ctrlpar-gfx1151.hsaco` sha `a5990b8fd628544e…` (9,176 B, hrx_loom 0.3.0,
  `--target=amdgpu:gfx1151 --root=@g_ink_ctrl_par`, status OK / 0 errors, 693 KB details
  report). A single-root compile parses the **whole** program, so this doubles as the structural
  check on `llm_ctrl_par.loom`; the serve itself was the end-to-end registration proof (the
  variant booted healthy in 11–14 s in all 16 variant cycles).

## Deviations from the task text (stated, not hidden)

1. **A fresh bridge re-run was skipped, deliberately.** The task asks L1 to be re-measured on the
   card-disconnected chain. `loop-ctrl-par-20261210`'s `work/runs/` (the 16 emulator runs) exist
   only in the sibling worktree `/home/austinsr/wt/loopctl2/…` and are uncommitted there; the
   committed `records/l1-gate.json` measured exactly the kernel source this program embeds
   (byte-identity verified by the generator and by sha). Re-running the emulator for this
   program's single kernel would have cost 30–60 min of the remaining budget, and the session
   budget was spent instead on the card window, which is the deliverable. Evidence path kept
   honest: the record was **fetched byte-identically and committed into this campaign**
   (`work/jobB/l1-gate.json`, sha `b53f474b324396485fbc5cb4e6f4efb09a39968d50b01e2d98b057b3ae979d45`,
   plus `census.json`), so every Job B claim resolves inside this campaign.
2. **Depth is 32, not the campaign's tier ladder.** The task fixes "4 rows × a depth you can
   complete in the budget"; the pre-registration picks 32 generated tokens per row (128 tokens per
   measurement, a 2.13 s measured window per probe) and says so. The prompt-length tiers in
   `tools/c2/apu-test-tiers-20261206/NOTES.md` (2K probe 1.5 s … 261K 289 s) size *prompts*, not
   generation depth, so they cannot answer "how deep should a decode-only paired probe be"; the
   depth chosen is the one the fusion actually changes — decode steps.

## Honest limitations of this measurement (read before quoting the −0.43 %)

1. **Sensitivity.** Base rounds span 23.1945–24.3016 ms/token and variant rounds
   23.2875–24.3859 ms/token — a ~4.8 % within-arm spread whose two ranges overlap almost
   completely (the arm-to-arm `window_s` gap across the 16 rounds ranges 0.2–128.5 ms on 2.13 s
   windows), so the observed per-pair range (−2.89 % … +2.58 %) sits inside the noise the 2.5 %
   floor was set for. A real effect smaller than ~3 % is invisible to this window at any number
   of pairs.
2. **Depth.** 32 tokens/row ≈ 8–11 decode steps with `draft_depth 3`, so only a few hundred
   launch-days of the fused kernel's per-token work were exercised, and the first tokens of a
   fresh session pay prefill/prologue costs the steady state would not.
3. **One sample per arm per round.** Pairing is adjacent and the order alternates (odd rounds
   base-first, even rounds variant-first, recorded), but each arm contributes one probe per
   round; the analyzer's `provisional` rule (≥4 pairs for a verdict) is satisfied 4× over.
4. **The variant was never byte-compared to the L2 program at whole-file level** beyond the
   generator's own assertions (branch bodies verbatim, `apply` sites verbatim) and the
   single-root compile — a full-file structural diff vs the L2 module is not something the
   campaign provides.

## What was built here (all committed in `work/jobB/`)

`make_ctrl_par.py` (the generator), `llm_ctrl_par.loom` (the variant program, `a9f22191…`),
`compile/ctrlpar-gfx1151.hsaco` + `.report.json` + `.log`, `preregister.py` +
`preregistration.json` (immutable; `self_sha a5bc6cedac08a146…`), `l1-gate.json` +
`census.json` (the fetched L1 evidence), `probe.py` + `probe-spec.json`, `window.sh`,
`analyze_paired.py` + `analysis.json` (the post-fix script's output — the pre-registered version
crashed before writing anything, see Friction), `rounds.jsonl` (32 measurements),
`window.log`, `window-abort-test.log`, `artifacts/` (the 32 per-probe JSON files), `RESULTS.md`
(this file), and `NOTES.md`.

## Friction

* `window.sh` originally defaulted `LOCAL_DIR` to the NFS worktree path, so the first launch on
  strix-play died with "preregistration.json missing" (the file exists only on the NFS box).
  Fixed: `LOCAL_DIR` now defaults to the script's own directory, so the same file works on either
  host, and the preregistration is staged next to it. Cost: one 6-second failed launch.
* `analyze_paired.py` raised `ValueError: too many values to unpack` on
  `statistics.quantiles(imps, n=4)` (it returns three values; the pre-registered version
  destructured two) — found *after* the window, fixed in one line, and the statistic it computes
  is unchanged. The pre-registration still hashes the pre-window version; the fix is recorded in
  `NOTES.md` instead of silently re-hashing.
* The abort test could have appended its own round to the analyzed `rounds.jsonl`, so it ran in a
  separate stage (`/home/austinsr/loom-night-20261210-abort`), which needed `STAGE` to become
  settable in `window.sh` (it was hardcoded). The run also exposed a real defect: `window exit
  rc=0` was printed twice, because the `INT TERM` trap ran the restore and then `exit`, re-entering
  the `EXIT` trap. Fixed with `trap 'exit 143' INT TERM` so the restore lives only in `EXIT`
  (`restore_base` is also guarded by `restore_done`).
