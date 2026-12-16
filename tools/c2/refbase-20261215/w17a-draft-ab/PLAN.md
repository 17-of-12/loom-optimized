# PLAN — Lane W17-A (implement-qwen4): deck-swap A/B — draft_depth 2 vs draft_depth 0 on the production program at rows=4, casper R9700 GPU 1

Pre-registered 2026-12-16T17:27:18Z (this file's mtime is the freeze time), BEFORE any service
mutation or measurement on casper. Any decision number taken before this file existed is void.
The decision rule (§3) is frozen here before a single slot runs; the analyzer
(`bin/analyze_w17a.py`, sha pinned in §10) recomputes every ratio from raw committed records and
its output is the decision — never the driver's, never a mean of means.

**Disclosure (staging vs measurement).** Before this freeze, at 17:26Z, three NEW artifact files
were staged on casper (deck `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.draft0.json`,
drop-in candidate `$W/dropins/dropin_d0.conf`, prompt file `$W/prompts_33k1.json`; §10 shas). File
creation only: nothing was installed, no systemd unit touched, no request made beyond the
read-only read-backs of §0. No measurement predates this freeze.

## 0. State read back before this plan (read-only, 2026-12-16T17:20Z±2m, `ssh austinsr@192.168.4.15`)

- `systemctl is-active loom-serve-gfx12` → `active`; `/v1/models` → id `inkling-4x192k-agent`.
- `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` → `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` (production; deployed by W10-A after W9-A PASS).
- `.../program/prepare.loom` → `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54`.
- drop-in `/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf` → `7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302` (production; live ExecStart carries `--parameter_idle_ms=0` — the deck's notes text saying 15000 is stale; the drop-in bytes are the truth and are pinned as-is).
- decks: `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json` → `ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed` (fields read back: name inkling-4x192k-agent, draft_depth 2, rows 4, max_sessions 4, context_capacity 196608, max_tokens 8192, prefix_cache_capacity 2, admission_overtakes 0); older big draft0 deck `.../deploy-fp8-4x192k-big.draft0.json` → `50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516` (NOT the arm-B deck: different name/max_tokens/admission_overtakes — see §1; the arm-B deck is the new file of §10, created by byte-replacement from the live production deck).
- `/metrics` (schema "1", incarnation 1 cumulative): `draft_proposed_tokens` 82, `draft_accepted_inputs` 49 (cumulative since incarnation 1; includes W9-A's t=1 gate runs).
- GPU-1 cumulative dmesg page faults: **85** (dmesg ring rotates — W9-A ended at 87 on 2026-12-15; the falsifier uses per-slot deltas, not the cumulative). No stray `*.new` files in the program dir. GPU-1 VRAM used 20,828,454,912 B.
- `/home/austinsr/refwin-20261214/c4_steady.py` present (6,011 B, Dec 14) — the exact script of the 218.8 / 229.8 / 226.1 references.
- Venus (local): 33k timing prompts `tools/c2/attnvar-window-20261213/evidence/prompts.json` → `9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c` ✓ (4 distinct prompts, 197,430 chars each, distinct "Report N of four." salt at the FRONT); casper copy at `/home/austinsr/wt/w9a-combined-proddeck/work/prompts.json` re-hashed to the same sha in §0 staging.
- Harness pins re-verified this session: `w6a_workload.py` `6b142a96…` and `acceptance.py` `8dfac17b…` byte-identical W6-A/W9-A reuse (copies in this directory's `bin/`, shas §10).

## 1. Arms, premise, and the deck diff

The PROGRAM IS CONSTANT for the whole window: `534f6e73…` (production) is never swapped, never
restored-over, and re-verified on disk at every slot (anti-tamper). The treatment is the DECK:

| arm | program | deck file | deck sha | draft_depth | drop-in | drop-in sha | model id |
|---|---|---|---|---:|---|---|---|
| A (draft2) | `534f6e73…` | `deploy-inkling-4x192k-agent.json` (production, untouched) | `ab5de9d3…` | 2 | production `10-variant.conf` | `7c5804bf…` | `inkling-4x192k-agent` |
| B (draft0) | `534f6e73…` (same) | `deploy-inkling-4x192k-agent.draft0.json` (new, §10) | `7581042b…` | 0 | `dropin_d0.conf` staged | `b4cc82ed…` | `inkling-4x192k-agent` (same — deck name kept) |

**Arm-B deck construction (recorded, byte-level):** the live production deck (sha-verified
`ab5de9d3…` at staging time) with exactly one byte-sequence replaced: `"draft_depth": 2` →
`"draft_depth": 0` (asserted exactly one occurrence). `diff` = exactly one line pair (15c15).
All other bytes identical: name `inkling-4x192k-agent`, rows 4, max_sessions 4,
context_capacity 196608, prefill_capacity 4096, max_tokens 8192, continuation_epochs 1,
prefix_cache_capacity 2, admission_overtakes 0, same `model.path`/preset/programs, same notes.
Result sha `7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e`, 2,002 B.
The arm-B drop-in is the W4-A recipe applied to the live production drop-in: exactly the
`--model=` line re-targeted to the arm-B deck (diff = 2 lines, one `<` one `>`); device
(`--device=amdgpu://GPU-df296ae94fa9916a`), pool (`--pool_backing=elastic
--memory_bytes=32256mib`) and all other flags preserved byte-identical; sha
`b4cc82ed7bddcacd3fc97120f2acce98752e72284635df1c8d49e579537013d5`.

Why not the older draft0 deck (`50b7453c…`, W4-A's): its name (`inkling-fp8-4x192k`),
max_tokens (32768) and absent `admission_overtakes` differ from production, so it is not
"the same deck with draft_depth 0" and would change the model id and two more knobs. The
dispatch's "all other bytes identical" requirement forces the new file.

**Premise (W16-C, `w16c-draft-forensics/REPORT.md`, verified from the profwin capture and
deployed control.loom):** at rows>1 the `@epoch` occupancy/context gate fires (4 spans, all
speculative, `first_count=4>1` ⇒ `control_state[1676]` flag ≠ 0 ⇒ propose suppressed, span length
forced to 1): all 36 `@llm_dflash_propose`-only kernels dispatched 0 times in the 86,837-record
profile; acceptance 0.0000 at rows>1 in every measurement (W9-A: 0/32,512 per arm at 4×33K;
c4_steady 0.0), while rows=1 accepts (W9-A G1b: 158/194 = 0.8144). The drafted profiled steps
carried a single 45–67 ms device-idle gap at record 150 with device busy EQUAL in both shapes
(21.07–21.43 clean vs 22.20–22.90 drafted ms); W16-C attributes it to host-side submission
latency at a command-submission boundary, ranking (1) verify-path feedback readback + sampling,
(2) profiler flush stall, (3) pool work. **Question this window answers: what is the total
production cost of running draft_depth 2 instead of 0 at rows=4, end to end, on the production
program, same day, adjacent pairs?** W16-C's cross-window context: pristine draft2 25.28 s vs
pristine draft0 24.95 s decode-sum median (W9-A A_dsum vs W8-A A_dsum) ≈ 1.3 %; W4-A c4_steady
draft0 226.1 vs draft2 218.8 tok/s ≈ +3.3 %. Architect D1's "2–3× iteration-wall" figure came
from the profiled capture and is NOT expected to survive an end-to-end measurement; if it does,
this window is the receipt.

## 2. Question

On the live casper service, program `534f6e73…` constant: is the draft_depth 0 deck faster than
the production draft_depth 2 deck at 4×33K/256 (T=0, seed 7), by how much (median ratio B/A,
sign count), is the 45–67 ms drafted-step gap a material production cost, does the drafter run
and accept at rows=1 with a 33K prompt (arm C), and does the c4_steady +~3 % draft0 direction of
W4-A reproduce on today's program?

## 3. Decision rule (FROZEN — the analyzer's output is the decision)

Definitions (identical metric family to W5-A/W6-A/W7-A/W8-A/W9-A): per run
`decode_time_sum` = Σ per-session `decode_s`; per measured pair i:
**rT_i = decode_time_sum(B_i)/decode_time_sum(A_i)** (decision; B = draft0, A = draft2),
`rS_i = agg_tok_s(B_i)/agg_tok_s(A_i)` (secondary, reported). Per-arm median TTFT reported
(secondary; prefill-dominated, no bar). "Pair favours B" ⇔ rT_i < 1.

**PASS_DRAFT0 iff median(rT) ≤ 0.995 AND count(rT<1) ≥ 12/16.**
**PASS_DRAFT2 iff median(rT) ≥ 1.005 AND count(rT>1) ≥ 12/16.**
**INCONCLUSIVE-BAND otherwise** — name the unmet clause (median inside the (0.995, 1.005)
dead-band, and/or sign count < 12/16 in the median's direction). No verdict upgrades, no
extension phase pre-registered; the deployment decision is the controller's.

Bar provenance: the ±0.5 % dead-band and the 12/16 sign count are the W8-A/W9-A bar applied
symmetrically (W9-A: PASS bar median(rT) ≤ 0.995 AND ≥ 12/16); P(X≥12|Bin(16,½)) = 0.0384
(analyzer-reported context, not a second bar). W4-A's ±2.5 % band is the single-pass c4_steady
noise floor and does NOT apply here (fresh restart per slot, adjacent pairs, 16 of them).

**Deck-identity clause (FROZEN, fail closed):** every measured B slot's acceptance record must
show the drafter did not run (`depth` 0, `acceptance` null, measured `draft_proposed_tokens`
delta 0 or absent, `generated` = 1024). Any B slot failing this ⇒ verdict `INCONCLUSIVE-DECK`
(the treatment was not the pre-registered one), named.

**Acceptance sanity flags (report-only, pre-registered expectations):**
- A slots (33k, rows=4, draft2): expected `accepted == 0` with measured `proposed > 0`
  (W9-A: 0/2032 per slot). Any A slot with accepted > 0 ⇒ flag `A_NONZERO_ACCEPTANCE` reported
  prominently as a contradiction of W16-C §4 at rows=4 (it does not void the speed verdict —
  the window measures cost — but it changes the interpretation and is reported first).
- Arm C (rows=1, 33K prompt, draft2): outcome `CONFIRMED_ROWS1_ALIVE` iff accepted > 0 and
  proposed > 0; `REFUTED_ROWS1_AT_33K` iff accepted == 0 with proposed > 0; `NOT_EVALUABLE`
  otherwise. Confirmation record for W16-C's "rows==1 accepts" claim at 33K depth (W9-A G1b
  measured it at ~102 tokens only). No bar; either outcome is reported verbatim.

**Falsifiers / window-level outcomes (analyzer-computed):**
1. **CARD_FAULT**: any run (timing, arm C, c4) with GPU-1 page-fault delta > 0 → window void,
   restore once, NO retry (trap 46). Baseline cumulative count recorded at setup (85 at §0).
2. **DRIFT**: |median(decode_time_sum A, cycles 14..17)/median(A, cycles 2..5) − 1| > 0.05 →
   INCONCLUSIVE-DRIFT.
3. **UNDERPOWERED-NO-DECISION**: fewer than 16 complete measured pairs → no decision (fail
   closed; the dispatch acceptance requires the full 16); descriptive subset stats reported.
4. Refusals (prompts-sha / shape / cache / token-count) → incomplete slot; **3 cumulative failed
   slots → halt**, restore, UNDERPOWERED path.
5. **HARD CAP**: 240 min from driver start, 15 min stop buffer; projection after each cycle
   (W9-A `check_cap` pattern); on breach: stop, restore, `cap_stop.json`, flag UNDERPOWERED.
   Expected usage ≈ 70–100 min (W9-A took 36.5 min for 50 short/timing slots; this window adds
   arm C + 11 c4 passes + restores).
6. NOT falsifiers: 33k cross-arm text-sha differences (W6-B: at ≥ one prefill epoch the service
   draws from per-session repertoires; within-arm restart flips ≥ cross-arm) — forensics only.
7. Deck-swap mechanics: a slot whose installed drop-in sha ≠ the arm pin fails the slot (refusal
   path, not CARD_FAULT).

## 4. Workload and phases

**Primary (timing): 17 cycles**, each = 2 adjacent slots; **every slot starts from a fresh
service** (drop-in install + `stop` → `reset-failed` → `start` + bounded wait-ready: empty pool,
empty prefix cache, cold page tables — the W9-A method; the deck is the treatment, so the
restart is per slot, not per arm switch). Cycle order alternates: odd cycle (A,B), even cycle
(B,A); cycle 1 = (A,B) warm-up, discarded; cycles 2..17 = the 16 measured pairs.
Per slot: install arm drop-in (staged file → `10-variant.conf`, sha verify after copy) →
daemon-reload → stop/reset-failed/start → wait ready (bounded 900 s) → verify (program sha on
disk `534f6e73…` ANTI-TAMPER — the program is never touched; prepare sha; unit active; drop-in
sha == arm pin; production deck file sha `ab5de9d3…` unchanged; arm-B deck file sha `7581042b…`
when installed; model id `inkling-4x192k-agent` — SAME for both arms since the deck name is
kept; one real completion) → `/metrics` before → run the 4×33k workload (4 token-disjoint
33,390-token prompts, sha `9beebe04…`, distinct salt at the FRONT, `max_tokens 256`,
`temperature 0.0`, `seed 7`, streaming, 4 concurrent sessions, `w6a_workload.py` refusal gates:
prompts-sha / shape [30000,34000] / cached_tokens==0 / exactly-256-completion-tokens) →
`/metrics` after → acceptance record (`acceptance.py`, A: `--depth 2` measured counters;
B: `--depth 0` → acceptance null + note, the undrafted-payload confirmation at the metrics
level, W4-A pattern) → GPU state before/after (mclk, junction temp, VRAM, cumulative page
faults; per-slot `page_fault_delta`) → context record. Serialized: the two arms of a pair never
run concurrently (one loom-serve per device; kill-by-PID discipline — this driver only ever
uses systemctl on the one unit).

**Arm C (confirmation, runs once, right after preflight, on the production deck as-is):** fresh
restart on the production drop-in; single session (`nsess 1`), prompt file `prompts_33k1.json`
(sha `2405dd6a…` = the FIRST of the four pinned 33k prompts, byte-identical content),
`max_tokens 256`, T=0, seed 7; `/metrics` before/after; acceptance `--depth 2`; same gates.
Expected per W16-C §4: the gate cannot fire at `first_count = 1` ⇒ propose runs ⇒ proposed > 0;
accepted > 0 expected (W9-A G1b 0.8144 at ~102 tokens) — at 33K depth this is the measurement,
not the assumption.

**c4_steady (secondary, after the timing phase):** the exact W4-A script/flags:
`python3 /home/austinsr/refwin-20261214/c4_steady.py http://127.0.0.1:8402 4 --model inkling-4x192k-agent`
(cwd `/home/austinsr/refwin-20261214` for `bench_common`; the script's own warmup ladder —
"Say hi." + up to 6 warm-up passes until two successive agree within 10 %, min 3 — is the
"warm" of the dispatch). Fresh restart per arm (drop-in swap), **5 invocations per arm**, order
draft0 → draft2; after the final restore, **1 drift-control pass** on the restored production
service (W4-A pattern). Per invocation the script prints one JSON line (`agg_tps`, `window_s`,
`warmup_agg_tps`, `acceptance` when present); each line is saved verbatim. Report: median/min/max
per arm; spread = (max−min)/median; spread > 5 % of median ⇒ `UNDERPOWERED` flag + one-level
downgrade of the directional statement (W4-A clause); directional statement: median(d0)/median(d2)
with W4-A's +3.3 % as context. Descriptive — no PASS/FAIL bar (secondary). The drift pass bounds
card/thermal drift during the window (W4-A: −0.23 %).

**Optional phase P (profiling-vs-non-profiling, FROZEN recipe; runs ONLY IF** the timing phase
completed, no falsifier fired, ≥ 60 min remain under the cap, and the card is clean; otherwise
reported `not_attempted` with the reason**): the W16-C §6 confirm-window shape, on the current
program `534f6e73…`, arm-A deck. Two slots, each a fresh restart: (1) service started with an
ADDED drop-in `/etc/systemd/system/loom-serve-gfx12.service.d/99-profile.conf` (profwin pattern:
full ExecStart override = the live production ExecStart line +
`--device_profiling_mode=dispatch-events --device_profiling_output=/home/austinsr/wt/w17a-draft-ab/work/prof/step.irpf --device_profiling_flush_interval_ms=100`;
`10-variant.conf` untouched), workload = the pinned 33k prompts at `max_new 16` (the profwin
capture's shape, so its gap structure is comparable); (2) plain production drop-in, same
workload. Compare per-slot `wall_s` and, if the bundle is parseable with the profwin tooling,
the gap structure at the drafted-step boundary. The `99-profile.conf` is deleted and the unit
restarted (production state) inside the phase, before the window's final restore runs. This
phase cannot change the primary decision (separate slots, separate records); it answers
"profiling artefact vs real host-side latency" for the 45–67 ms gap on today's program.

## 5. No equivalence gate — and why (pre-registered deviation from W9-A)

W9-A's gate compared two PROGRAMS (113c95b7 vs 534f6e73) and existed because the candidate
rewrote `@llm_verify`. Here both arms run the SAME program bytes (`534f6e73…`, sha-verified on
disk at every slot, never modified): there is no build equivalence to gate. The deck swap is
the treatment itself. What the gate would have caught — a wiring error serving the wrong deck —
is instead caught fail-closed by the per-slot deck-identity checks (§3 clause + §4 verify:
drop-in sha, deck file shas, model id, completion, and the arm-B undraftedness record). The
33k full-text equality is NOT a gate here either (W5-A `EQUIV_UNSTABLE`, W6-B) — and unlike
W9-A, cross-arm text differences are EXPECTED even within one arm across restarts, so they are
forensics only.

## 6. Restore contract (mandatory, every exit path — normal, refusal, cap, ERR, SIGINT/TERM)

1. Drop-in: re-install the saved production `10-variant.conf` byte-identical (sha `7c5804bf…`
   verified after copy); remove any staged `99-profile.conf` if phase P ran (it is removed
   inside the phase; the contract re-checks its absence).
2. Program: re-install the production backup `534f6e73…` via `.new` + sha verify + atomic `mv`
   + read-back (a no-op re-copy in the normal path — the program is never swapped — kept so the
   contract is identical on every exit path).
3. `daemon-reload`; `stop` → `reset-failed` → `start loom-serve-gfx12`.
4. Verify: unit active; `/v1/status` registration ready (bounded 900 s); program sha `534f6e73…`;
   `prepare.loom` sha `3a111c8a…`; `/v1/models` id `inkling-4x192k-agent`; one real completion;
   deck read-back (drop-in `--model=` line points at `deploy-inkling-4x192k-agent.json`, deck
   file sha `ab5de9d3…`); production deck file untouched; page-fault delta recorded;
   `restore_receipt.json` written. Independent re-read from venus after the window
   (`lean-kernel/scripts/casper-serve-ready.sh` → READY + sha read-backs).
5. Any restore failure = CRITICAL, manual intervention named in the report. A window that ends
   without the restore receipt is reported as such, not as a clean finish. Production is never
   left down: the driver's worst case is a slot-level halt that runs this same contract.

## 7. Boundaries

GPU 1 only (`GPU-df296ae94fa9916a`, BDF `0000:64:00.0`). Never GPU 0 (`0000:05:00.0`), never
`loom-serve-qwen35`/radiance/`:8081`/`casper-gpu-api`. One loom-serve on GPU 1 at all times; the
unit is managed only through `systemctl` on `loom-serve-gfx12` (no pkill, no manual PID kills —
a stale instance can bind :8405 while production holds the device). `/opt/loom` is never
modified (no program swap in this window); the drop-in is swapped only between the two sha-pinned
staged files and restored byte-verified (§6); the production deck file is never modified; the new
arm-B deck file is additive in `/home/austinsr/draft195/arm-docs/`. `timeout` on every
ssh/request/wait. Never `find /`. Scratch on casper: `/home/austinsr/wt/w17a-draft-ab/`. Local
writes confined to this directory; no git commit (controller commits). Fail closed on any sha
mismatch, refusal or HTTP failure: stop, restore, report. This lane is the only one touching
casper this round (dispatch fact).

## 8. What this window does NOT claim

- No campaign benchmark number (T=0 paired comparison; `BENCHMARK-METHOD.md §0`).
- No kernel attribution: per `docs/45-PROFILING-STACK.md`, external profilers cannot see a Loom
  dispatch; the primary result is end-to-end. W16-C's dispatch-record facts are re-cited, not
  re-done; phase P (if run) adds dispatch-events captures on the CURRENT program.
- No claim about draft_depth at rows=1 production behaviour beyond arm C's single measurement.
- Content equivalence: not tested here (same program both arms; the deck changes generation only
  through accepted draft tokens, and at rows=4 acceptance is expected 0 — the 33k text
  forensics are recorded, not gated). Logprob-level: unsupported (service computes none).
- Whether the result replicates on another day/window (single window; W7-A precedent shows
  ±1-pair replication variance).
- Deployment: this window produces a recommendation + the required deployment steps; it does
  NOT install a deck change (controller decides; if PASS_DRAFT0, the deployment rule is: copy
  `7581042b…` deck semantics into the production drop-in's `--model=` target via a W10-A-style
  deploy with backup + rollback, then a `soak_w10a.sh`-class soak — stated, not executed).

## 9. Rule provenance (quoted)

Dispatch: "PRE-REGISTER the window (w17a-draft-ab/PLAN.md) with a script-computed decision rule
(as in W8-A/W9-A plans …): primary A/B at 4×33K/256 tokens, T=0, seed 7, 16 adjacent pairs, arm
A = production deck draft_depth 2, arm B = same deck with draft_depth 0 (same program 534f6e73,
all other bytes identical — record every sha), salted distinct prompts at the front so
cached_tokens=0 both arms; endpoints: aggregate tok/s, per-session decode time, TTFT; decision:
median ratio B/A and sign count, pre-registered bar; also capture whether acceptance is nonzero
at rows=1 with draft2 (arm C …). Secondary: c4_steady shape (4 streams × 400 tokens, warm, 5
passes each arm) draft0 vs draft2 → expected +~3% for draft0 per W4-A; and a profiling-vs-
non-profiling check of the 45-67 ms gap (optional if time permits …)."

## 10. Artifact set and frozen shas

This directory: `PLAN.md` (this file, frozen 2026-12-16T17:27:18Z), `bin/` (`w6a_workload.py`
`6b142a9675ad94fd0ea64d321108633a167e00186d15730a5db72e0af892643d` — byte-identical W6-A/W8-A/W9-A
reuse; `acceptance.py`
`8dfac17b15a761220392e8020670f9f64d0404e41b06ff00ef352f221c88066b` — byte-identical `tools/c2/acceptance.py`;
`setup_casper.sh`, `run_window.sh` — W17-A drivers (W9-A adaptations); `analyze_w17a.py` — the
frozen decision engine, derived from `analyze_w9a.py` `7e137ec0…` with exactly the changes §3/§5
pre-register), `records/` (pins, per-slot records, c4 passes, arm-C record, restore receipt,
analyzer output — copied back from casper), `evidence/` (driver log, window meta, analyzer
output, local receipts), `REPORT.md`.

Casper pins (staged 17:26Z, re-verified by `setup_casper.sh` preflight, fail closed):

| artifact | path | sha256 |
|---|---|---|
| program (constant, both arms) | `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` | `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` |
| prepare | `.../program/prepare.loom` | `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54` |
| production drop-in | `/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf` | `7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302` |
| production deck (untouched) | `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json` | `ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed` |
| arm-B deck (new) | `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.draft0.json` | `7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e` |
| arm-B drop-in (staged) | `$W/dropins/dropin_d0.conf` | `b4cc82ed7bddcacd3fc97120f2acce98752e72284635df1c8d49e579537013d5` |
| 33k prompts (4) | `$W/prompts.json` (copied from W9-A work dir, sha-verified) | `9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c` |
| 33k single prompt (arm C) | `$W/prompts_33k1.json` | `2405dd6a529855181edbf8987542c68a565b010ce7c893819f8e23f12d8ab937` |
| c4_steady script | `/home/austinsr/refwin-20261214/c4_steady.py` | recorded at setup |
| page-fault baseline (cum) | dmesg `0000:64:00.0.*page fault` | 85 (§0; ring rotates — deltas are the falsifier) |

`$W` = `/home/austinsr/wt/w17a-draft-ab/work`. The analyzer's own sha is recorded in
`evidence/pins.json` at staging and re-verified by the driver preflight.