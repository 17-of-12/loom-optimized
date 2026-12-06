# PLAN.md — apu-f16-arena-20261206 (the f16 arena serve window) — registered, NOT run

Window: `tools/c2/apu-f16-arena-20261206/` · plan_version 1 · status **pre-registered
2026-12-06; measurement not started** (the task says: build it and prove what can be proved on
CPU; do not deploy).
The decision is computed by `gate.py` (committed before the first invocation) from `plan.json` +
`data/rounds.jsonl` alone — no live query, no hand arithmetic, no statistic chosen after seeing
data (docs/TOOLING.md rule 4).

## Question

Does the f16-arena program (`work/ours_f16.llm`, sha256
`8b470204886afd5f8513fb21015372a161f8d88427897eb696bd5b2ea27fb39b`) beat the incumbent BF program
(`854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360`) on **long-context prefill
latency**, at a pool cost the deck can carry?

The measured reason to ask: far is **45.6 % of a 261k prefill (132.08 s of 289.00 s)** and
**28.5 % at 126k (30.35 s of 106.59 s)**, at **37 % occupancy** (`apu-bf-profile-20261206`,
`apu-far-vgpr-20261205`). The variant compiles far at **43 % / 200 VGPR / 1,864 instructions** —
byte-identical to the donor's object. Nothing about the arena has ever been measured on a card.

## Arms

| arm | program | sha256 | role |
|---|---|---|---|
| BF (incumbent) | `tools/c2/apu-bf-deploy-20261205/work/arm_bf_from_b.llm` | `854354a3579fe000…fd077360` | baseline, currently served |
| F16A (candidate) | `tools/c2/apu-f16-arena-20261206/work/ours_f16.llm` | `8b470204886afd5f…a27fb39b` | this window |

Reference numbers the candidate is scored against (all previously measured, same box, same decks):

| metric | BF measured | source |
|---|---|---|
| 261,144-token single-row TTFT | **289.002 s** | `apu-bf-profile-20261206/NOTES.md` §"126k / 261k long-prefill TTFT" |
| 126,011-token single-row TTFT | **106.013 s** | same table (reproduces bf-deploy's 105.9 s within 0.1 %) |
| pool committed, 4 × 192,011, cap 16 | **34.691 GiB** of 64.0 | `apu-bfcache-20261205/REPORT.md` §3 (identical across B8/BF16/BF24/BF32) |
| 4×192K warm round | TTFT 921.95 / 925.56 / 925.70 / 925.84 s, round wall 960.87 s | `apu-bf-profile-20261206/NOTES.md` §Admission |
| 4×192K repeat round | TTFT 20.48 / 24.05 / 24.18 / 24.31 s, wall 58.96 s, cached 188,413–188,416 | same |
| f16 arena expected pool | **46.691 GiB** (+12.000), gate ≤ 58 GiB | `REPORT.md` §2 / §5 |

## Protocol (fixed before the first invocation)

**Stage 0 — the arithmetic pre-check (before any request is served).**
The compiled program and the deck must agree about the pool, or nothing else is interpretable
(`REPORT.md` §5.2–5.3):

1. Stage the candidate package whose `storage.loom` declares `kv_position_bytes 2048` /
   `pool_bytes = pool × 2048 × 16` (32,768 B/position) — the variant's kernels address 32,768 B per
   position, so a package that still bills 16,384 B is a different program.
2. Serve with `--memory_bytes=64gib` (the production value) and **read the pool back from the
   served status** (`/v1/status` pool report, as `apu-pool64-20261203/status-64gib.json` does).
   Assert `pool_positions × 32,768 B == memory_bytes`; the expected value is **2,097,152**.
   A readback of 4,194,304 (the fp8-derived value) means the serve would bill 128 GiB of pool and
   the arm is invalid — abort before measuring, do not "measure anyway".
3. Preflight: `loom-compile` the staged program for the target GPU (the shipped
   `scripts/preflight.sh` pattern) and require zero compilation errors — the exact check that
   killed the arm-A/spanl1-lds deploys (TARGET/059).

**Stage 1 — the bfcache repeat-round gate, run verbatim** (`tools/c2/apu-bfcache-20261205/REPORT.md`
§2 protocol; the same harness class as `tools/c2/apu-bf-profile-20261206/window.py` with
trap-based restore):

* production deck (`inkling-apu-pool64`) with only `name` / `model.path` / `options.notes` changed
  (drift-checked field-by-field against the production deck, exactly as the bfcache window does);
* restart the serve unit on the arm deck → **post-serve program readback must match the arm pin**
  (`8b470204886afd5f…`);
* **warm round**: rows s1–s4, 4 × 192,011 prompt tokens, concurrent, sha-pinned prompts
  (`soakprompts.json`), **all four `cached_tokens = 0` required for the round to be valid**;
* **repeat round**: same rows, same prompts;
* **the rule** (all required, all pre-registered, no re-derivation later):
  - **4/4 rows `cached_tokens ≥ 180,000`**
  - **repeat round wall ≤ 340 s** (BF measured 58.96 s; B8's failure mode was 690–693 s)
  - **pool committed ≤ 58 GiB** (expected 46.691 GiB; the arm-A/BF gate value, reused unchanged)
  - registration `ready`; zero compilation errors; zero journal error-class lines in-window;
    zero new dmesg `page fault|GCVM|oom` lines; **probe-391 present** after the repeat
    (`17 x 23` → `391`, sha_ws `a934c244755c405fd11c6887686bf3c9c1cac9c2b5c9287343bbc76b5719ae63`);
* soak pins: `/v1/status` polled during the warm round (peak snapshot saved) + after each round.

**Stage 2 — the long-prefill legs, on the c262 deck** (`inkling-apu-bfprof-c262`, context 262,144;
same deck `apu-bf-profile-20261206` used for the BF numbers):

* **one 261,144-token single-row request** and **one 126,011-token single-row request**, same
  fixtures (`prompt-261k.json` reuse), `max_tokens 4`, TTFT from the server, plus the
  `--print_device_statistics` + `dispatch-events` + `flush_interval` serve flags so the per-kernel
  tables come out (the kit: `~/.agents/skills/loom-benchmark/scripts/profile_requests.py` staged
  byte-identically, the two documented deviations recorded in `apu-bf-profile-20261206`);
* **per-kernel tables are mandatory** (`table-c261.md`, `table-c126.md`), because the claim is
  about one kernel: **`g_ink_attention_flash2_far` must go from 132,082.99 ms to ≈114 s at 261k**
  (its instruction count is −13.7 %) and from 30,351.95 ms to ≈26.2 s at 126k; if far's own
  dispatch total does not move, the occupancy thesis is wrong and the arm fails regardless of
  wall-clock luck. Report far's ms, ms/token and % of busy next to the BF rows above;
* also record `g_ink_attention_flash2_ts2` (BF: 3,732.49 ms at 261k) to confirm the predicted
  non-result on ts2 (it is 1.3 % of the prefill; its object is smaller but its VGPR is +2).

**Stage 3 — the quality gate (answerable keys, answer-first)**

Three keys, all on the c262 deck: **2,005-token**, **32,780-token** and **180,045-token** prompts
whose answer is pinned in `answerable_keys.json` in this window (2k/32k reuse the
`apu-determinism-defect-20261206` fixture — `17 x 23` → `391`, sha_ws `a934c244755c…`; the 180k
key's expected answer is pinned at protocol commit from the incumbent's own recorded response).

For each key, per graded repetition (two repetitions per key):

* request with **`max_tokens ≥ 1024`** and **`finish == "stop"` only** — a response with
  `finish_reason == "length"` or `"content_filter"` (or any non-stop value) **excludes the sample
  and counts as a failure**, it is never silently skipped (the exact defect class filed as
  `apmx-github-83-excessive-inference-lengths-served-under-reused-load`,
  `apu-determinism-defect-20261206`);
* **content hash must be non-empty and match the pinned answer** — **never compare empty content**;
* **the reasoning channel is hashed separately** (`reasoning_content` / the thinking channel the
  0.3.0 server emits) and **must be non-empty** — `sha256("")` is a failure, and the two
  repetitions of the same key must produce the **same reasoning hash** (the same-path determinism
  control the defect window asked for);
* any answer mismatch with `finish == "stop"` is an **L1-equivalence failure to adjudicate** (the
  KV dtype changed, so a difference from BF is a numerics result, not a flake) — it blocks KEEP
  and gets its own report, it is not averaged away.

**Stage 4 — deploy / restore.** Deploy only if stages 0–3 all pass: production package + deck
swapped to the candidate with verified backups and post-serve readback equal to the pin; any
failure at any stage → restore program + deck from the verified backups and abort with
`ABORT-RESTORE-FAILED` if the restore itself fails (never leave production on a failed arm).

## Expected effect and the abandon rule (both fixed now)

* **Prediction.** far is 45.6 % of the 261k prefill (132.08 s). The variant's far object is −13.7 %
  instructions and +1 resident subgroup per SIMD (6 → 7). Attributing the whole instruction delta
  to wall time — the conservative form, since far is one kernel of 160+ and the rest is unchanged —
  gives **261k TTFT ≈ 289.0 s − ~18 s ≈ 271 s**; the same logic at 126k gives
  **≈ 106.0 s − 4.1 s ≈ 101.9 s**. ts2 is expected to be unchanged (1.3 % of the prefill, +2 VGPR).
* **KEEP bar.** median 261k TTFT ratio **candidate / BF ≤ 0.95** (≥ 5 % faster) **and** 126k ratio
  **≤ 0.98**, with stages 0/1/3 clean and the per-kernel table showing far's own total moved.
* **ABANDON rule.** If the ratio is **> 0.98** after the registered rounds, **close the f16-arena
  lane**: `apu-fp8-mma-20261206` named this the *only live path to 43 %* and said "a card
  measurement is the deciding measurement"; a null card result then means the 43 % occupancy is
  bought but not converted, the 12 GiB is spent for nothing measurable, and the remaining far
  levers are tiling/shape (not dtype) — which retires the premise of this window and is reported
  as such. A KEEP also re-opens the storage-programme question (`FINDINGS.md` §4: the f16 arena is
  "a program programme, not a patch"), because production would be carrying two KV geometries.

## Artifacts this window will produce (all committed, per window convention)

`plan.json` + `data/plan_commit.json` (the anchor), `gate.py`, `data/rounds.jsonl`,
`window.py` (stop-units → stage 0 readback → warm → repeat → probe → c262 legs → restore → verify,
with trap-based restore), `answerable_keys.json`, `soakprompts.json`, `results/`
(`records.jsonl`, `samples-{warm,repeat}.csv`, `status-peak-warm.json`, `verify-live.json`,
`table-c{126,261}.md` + `.json`, serve logs), `REPORT.md`.

## What is deliberately NOT in this plan

* No deployment now (the task forbids it) — stages 0–4 run only when the plan is executed.
* No change to inference infrastructure (vLLM/llama.cpp launch scripts, model endpoints, provider
  configs) — the variant is a program/package + deck field pair.
* No new benchmark harness: the kit and the window pattern are the ones `apu-bf-profile-20261206`
  and `apu-bfcache-20261205` already validated on this box.
