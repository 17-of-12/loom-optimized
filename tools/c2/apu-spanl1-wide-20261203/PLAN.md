# PLAN — apu-spanl1-wide-20261203 (plan version 3): how to measure arm C. Pre-registered, **not run** by this dispatch.

Written and committed **before** any timing of `patched_c.llm` on strix-play; nothing here may be edited after
the first measured round except by appending. v1/v2 live in `../apu-spanl1-lds-20261203/PLAN.md` (v2 = the
decode-only amendment that arm B actually executed); v3 keeps v2's statistic, validity bounds, bar rule and
restore discipline verbatim and changes only the arms, the pairing, and the gate inputs.

## 1. The question, in one line

Does arm C (`patched_c.llm`, sha256 `324f90c7a2673fa815861043763fd4fcef3667c16d88829bb9bc265dc4234d73`)
lower the decode-step rate versus **arm B** (`../apu-spanl1-lds-20261203/patched_a.llm`,
`bbd1589a3001d31d9e8b5ca325a654cffe7ec1ae2846270e9fcc9ad69e59d426`, measured **143.398 ms/token** at
4 x 191,996 in `../apu-spanl1-lds-20261203/REPORT.md`)? Direction **not predicted**: arm C issues 1.96x more
bytes per instruction (REPORT §1) but holds 6 instead of 16 resident subgroups/SIMD (§2), and the plan tests
only ">= bar faster", never which effect wins.

## 2. The two arms

| | control (arm B) | treatment (arm C) |
|---|---|---|
| program | `$HOME/models/Inkling-attnv2-pool64-spanl1lds/program/llm.loom` | `$HOME/models/Inkling-attnv2-pool64-spanl1wide/program/llm.loom` |
| sha256 | `bbd1589a3001d31d9e8b5ca325a654cffe7ec1ae2846270e9fcc9ad69e59d426` | `324f90c7a2673fa815861043763fd4fcef3667c16d88829bb9bc265dc4234d73` |
| deck | `$HOME/loom-decks/inkling-apu-pool64-spanl1lds.json` | `deck-inkling-apu-pool64-spanl1wide.json` (every field identical except `name` + `model.path`) |
| service | `loom-serve-apu.service` @ `--memory_bytes=64gib`, port 8402 | same unit, only `--model=` swapped |

Arm C is installed as a **new package** (arm B's package is never edited): copy arm B's `model.json` next to
`patched_c.llm`. `programs: "source"` — the card compiles `llm.loom` on the box, which is the point: arm C's
gfx1151 codegen is the code under test (the emulator certified the IR, and the 135-root compare certified
that the other 134 kernels are byte-identical).

## 3. Protocol (v2 §A2 with control = arm B, treatment = arm C)

1. **Warm once per arm, never per pair.** Serve an arm, fire the four pool64 prompts (seeds 11..14, each
   fitted to [191,500; 192,000] measured tokens via the server's own `POST /tokenize`, exactly once per arm,
   never refit) in one 4-row round at `max_tokens 256`; recorded `rec=warmup`, never counted, `cached_tokens`
   expected 0. Prompt texts + sha256 go to `data/prompts-<arm>.json`; every later round sends those exact
   bytes and re-verifies the sha before firing. **The treatment's fitted sha256s must equal the control's**
   (same tokenizer, same prompt set) — a mismatch aborts the window to restore.
   Blocks: **Block 1 = 16 valid adjacent control rounds (B1..B16), one swap, Block 2 = 16 valid adjacent
   treatment rounds (C1..C16)**, paired by index (pair i = (B_i, C_i), control first). Any monotonic drift
   over the window then biases **against** a PASS.
2. **Decode-only rounds.** Each measured round re-sends the four byte-identical prompts concurrently,
   `max_tokens 256`, `temperature 1.0`. A round counts only if **every row** has `cached_tokens >= 180,000`,
   `ttft_s <= 120`, `ok`, `finish in {stop, length}`, and the round `wall_s <= 300` (hard `timeout -k 15 300`;
   a killed round is a rejection, never a round).
3. **Cost.** ~21 min fit+warm per arm and ~37 min per 16-round block (both measured by the arm-B window),
   2 swaps ≈ 5 min ⇒ ≈ 2 h, well inside v2's 240-min budget. If the budget is exhausted, stop, restore, and
   report the rounds on hand: fewer than 16 valid pairs is `INSUFFICIENT`, never "no effect".
4. Recorded per round in `data/rounds.jsonl`: `pair_index`, `arm`, `program_sha` read back from the service,
   `tag`, `aggregate_tok_s`, per-session `tok/s` + `ttft` + `err`, `wall_s`, the `/v1/status` snapshot
   (`data/status-<arm>-<pair>.json`), plus the driver's own jsonl/csv untouched.

## 4. The statistic and the pass rule (fixed now, unchanged in kind from v1/v2)

Per row: `decode_ms_tok = 1000 * gen_s / completion_tokens` (`gen_s` = first-to-last content chunk, the pool64
driver's `chat()`). Per round: the **median of the four rows**. Pair i: `d_i = B_i − C_i`. Over the n = 16
pairs after suspect exclusion, arm C **passes** iff both

* **P1 (size):** `median(d) > 0` **and** `median(d) / median(B) >= bar`, and
* **P2 (sign):** `#{i : d_i > 0} >= 13` (exact one-sided binomial `p = 0.0106`; ties count for neither side).

**bar = 0.05**, with v2 §A2.6's one-time adjustment applied once: after the control block and before the first
treatment round, `mad_ratio = median(|v_i − median(v)|) / median(v)` over the control's 16 valid rounds; if
`mad_ratio > 0.025` the bar becomes `min(0.10, max(0.05, 2 * mad_ratio))`, decided in
`data/bar-decision.json` (data, mad_ratio, bar, UTC) whose timestamp the gate verifies precedes the first
treatment round. The rule only ever **raises** the bar.

**Suspect rule:** a valid round whose `decode_ms_tok` deviates > 25 % from its own arm's median is flagged
`suspect`, excluded from both medians, still reported; if exclusion leaves n < 16 the verdict is
`INSUFFICIENT`. **Rejections:** max 2 per arm (refused validity or killed by the timeout, each recorded with
its reason); max 1 re-warm per arm, allowed only when a round failed on `cached_tokens < bound`.
**Verdicts:** `PASS` / `FAIL` / `INSUFFICIENT` / `DEPLOY-FAILED` (treatment never came up ready or produced
zero rounds — plausible here and worth stating: arm C's 16 KiB LDS changes on-device residency, the compile
report says `launchable: true`, and the emulator ran the same hsaco family).

## 5. Restore discipline (identical to v2 §5/§A3)

Serve every arm through `serve_deck.sh`, which backs the units up to `$HOME/deploy-backups/<unit>.pre-<label>.<UTC>Z`,
refuses to overwrite an existing backup, and auto-restores if the new combination does not come up ready. At
the end of the window (or on any abort) restore the **pre-window** unit files snapshotted in `data/restore/`,
`systemctl daemon-reload` + restart `loom-serve-apu` and `loom-pool-guard-apu`, then `restore-check` verifies
the served program sha equals the pre-window sha recorded in the snapshot (today `4632583b80b36cfe…`, the
deployed arm A package), `/v1/models` answers and one real completion returns. All three packages (A, B, C)
stay on disk afterwards. No `--device_profiling_*` flag is added in this window and nothing is built on the box.

## 6. Gate and tooling

`gate_spanl1.py` from `../apu-spanl1-lds-20261203/` (**unchanged**, selftest 14/14 in its `gate-selftest.txt`)
plus `spanwin.py` / `run_window.sh` from the same directory. The window writes `plan.json` as a verbatim
machine-readable rendering of this file **before its first request**; the gate reads only `plan.json` +
`data/rounds.jsonl` and recomputes G1 (one terminal record per announced index), G2 (validity recomputed from
raw row data, read-back sha must match the arm's declared sha, the round value must recompute), G3 (pairing +
suspect exclusion) and G4 (bar rule re-derived from control data + timestamp check). Its output is pasted into
the measurement window's REPORT. `data/GATE.txt` is produced on every exit path, including the abort path.

*Pre-registration statement:* this file and `REPORT.md` are committed together on 2026-12-03; no measurement of
arm C on strix-play exists at the time of writing and no arm-C observation informed any number in it. The
control value quoted in §1 (143.398 ms/token) is arm B's published result, not a new measurement.
