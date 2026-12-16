# Window load rehearsal: the contract every treatment arm now passes through (2026-12-12, L4)

Written after two consecutive card windows lost their treatment arm to a **load-time** failure and spent
card time discovering it. C1's arm (`bbdd8e01`, rel-bias hoist) wedged the iGPU on a launch-ABI drift at
its first real completion; C2's arm (`b3690433`, merged route kernel) was rejected by the command-schedule
check with `error code 12: source operation 'buffer.alloca.init' is not representable in a portable command
schedule` — and the window's poll waited the full 900 s for that rejection, which the status object already
stated after ~4.6 s (`preparation_duration_ns: 4600189689`). C2 lost **921.7 s** to a poll that ignored
`registration == "failed"`. Both failures were invisible to compile and to L1: the program compiled
(`errors: 0`, 948 kernels) and the emulator was clean. docs/50 row 116 (lean-kernel tree) is the open-item
record; this file is the contract that closes it.

**Update 2026-12-12 (evening):** a third failure class arrived the same day. The REPAIRED C1 program
`e47eac5e` (rel-bias slab merged into `%rel_bias` at offset 65536) compiled clean (0 errors), passed
allocation-check (0 findings) and the L1 matrix (12/12, pm/pl/po EXACT), and was **pre-registered** as the
card window's treatment arm — and only then, at the handoff's probe-only rehearsal, answered the 17 x 23
completion probe as ` User: 23 level: 23 ...` instead of 391 (registration reached `ready` with
289 commands / 4642 kernels / 0 errors, the same compiled surface as its predecessor). The window stopped
with 0 measured rounds as designed, but the pre-registration had already committed a program that is not
servable. Compile and L1 demonstrably do not detect this class; only a served completion does. That gap is
rule **C0** below: the probe-only serve must pass BEFORE the program is pre-registered.

## 1. The three defects, stated so they are not reinvented

1. **No load rehearsal.** The treatment arm's first-ever load happened inside the measured window. A
   probe-only serve — serve the arm's deck, read `/v1/status`, run one completion, restore (~5 min) —
   catches both failure shapes without spending a measured round.
2. **The poll waits for a failure it can see immediately.** The readiness loop polls for
   `registration == "ready"` and ignores `registration == "failed"`, so a terminal rejection costs the full
   probe timeout. `/health` cannot substitute: it answers 503 for every pre-ready state and says nothing
   about why (trap 50). `/v1/status` is the only endpoint carrying the registration state and the error
   block.
3. **Pre-registration ran ahead of serve-correctness (2026-12-12).** The lane's local gates (compile,
   allocation-check, L1 matrix, sha pins) are all *offline* properties. The program was pre-registered
   before it was ever served, so the pre-registration — the artifact that commits the lane to a card
   window — certified a program that was numerically wrong at serve time (`e47eac5e`). The L1 fixture
   cannot catch this class: it wires the producer's output file directly as the reader's input, so a
   spec-level producer→reader buffer-binding mismatch is invisible to it. Only a served completion is
   the oracle.

## 2. The contract

**C0. Serve-correct before pre-register (2026-12-12).** A pre-registration record that pins a
treatment program for a card window is not usable unless a serve-correctness record exists for that
exact program sha: a probe-only serve on the NPU (`serve_deck.sh --probe-only`: registration ready +
the 17 x 23 completion answers 391 + production restored and verified) run BEFORE the pre-registration
is written. The lane stages the package (files only), runs the probe (~5 min, no measured rounds — the
same budget class as the rehearsal), and writes the pre-registration only after the probe passes; the
record cites the probe record. The mechanical gate is
`tools/c2/windowlib/verify_pre_registration.py` (selftest included): every handoff's local-gate step
runs it first and fails closed with NEVER-PROBED (exit 1) or KNOWN-NOT-SERVABLE (exit 2) when the
evidence is missing or the newest probe for the pinned sha failed. A failing probe record stays in the
records dir (evidence); a fixed program produces a fresh PASS record for the same sha (or a re-pin of a
new sha with a passing probe), which supersedes it by timestamp.

**C1. Fail fast.** Every readiness poll a window driver performs goes through the ONE shared poller,
`tools/c2/windowlib/registration_poll.py`. It reads `/v1/status`, stops the instant the registration is
terminal (`failed` or `refused`), pastes the model's `error` block verbatim, and exits 10. It never waits
out the timeout for a state the server has already decided. Exit codes: 0 ready, 10 terminal rejection,
1 timeout/unreachable, 2 usage. `--model-any` covers single-model services; `--status-file` replays a
saved status body offline (the synthetic-proof path).

**C2. Rehearse.** Every window driver that serves a treatment arm runs a probe-only serve BEFORE the
measured block: serve the arm's deck, poll through the shared poller, run one real completion, restore
production, write a record. The arm's first-ever load must never happen inside measured rounds.

**C3. One implementation.** The poller is stdlib-only and dependency-free; drivers call it, they do not
re-implement it. The serve/restore mechanics genuinely cannot be shared — the three driver families differ
(deck swap by unit rewrite on strix-play; in-place program swap + unit restart on strix-play; program-file
install over ssh on casper) and each driver's restore trap is pre-registered — but the *readiness verdict*
is one code path. A driver whose poller is missing aborts by design (fail closed); the stage scripts copy
the canonical `tools/serve_deck.sh` + `tools/c2/windowlib/` fresh at every stage.

**C4. Warm-probe before you measure, and record which state you measured (2026-12-17, W20-C).** C1 and C2
prove the service answers; neither says whether the model's parameters are resident. `registration ==
"ready"` only means the model is bound — the primary parameter set is activated by the first admitted
request, and W19-C measured that one-time activation at 5.95 s (TTFT 37.209 s cold vs 30.77–31.24 s warm on
the same 4x33,390 prompts; the decomposition is `loom-optimized:tools/c2/windowlib/WARM-PROBE.md` §1 and
lean-kernel docs/50 rows 282/284). So a timing window's preflight calls `tools/c2/windowlib/warm_probe.py`
after the C1 poller says `ready`: it sends one deterministic minimal completion (`"Reply with exactly:
READY"`, `max_tokens 8`, `temperature 0`), captures `/v1/status` on both sides of it, and the window's
records carry `warm: true|false` (plus `activation_forced` and the receipt path). A number whose window has
no `warm` field is **unqualified** — a cold TTFT is not comparable to a warm TTFT, so it may not be pooled
with warm numbers, averaged into a headline, or compared to a published warm reference. Measured rounds
start after the probe, and the probe's own latency is recorded separately (`probe.elapsed_s`). The rule
text, the field table and the receipt schema (`warm-probe/1`) are `tools/c2/windowlib/WARM-PROBE.md`; the
helper delegates the readiness verdict to the C1 poller rather than re-implementing it, so C3 still holds.
The first window that adopts C4 supplies the live receipt W20-C could not produce (no card, no service).

## 3. Where the contract is wired (2026-12-12)

| driver | family | fail-fast | probe-only phase |
|---|---|---|---|
| `tools/c2/windowlib/verify_pre_registration.py` (C0 gate, repo-side) | pre-registration auditor | — (audits records, serves nothing) | requires a PASSING `serve-correctness` record for the pinned treatment sha before any handoff spends card time; `--selftest` 10/10 |
| `tools/c2/windowlib/warm_probe.py` (C4 probe, repo-side; 2026-12-17) | every family's preflight | delegates — live mode runs the C1 poller and inherits its rc and its verbatim error block; `--mode status-json` replays a saved body through the poller's own `--status-file` path | one 8-token completion after `ready`, `/v1/status` captured on both sides, receipt schema `warm-probe/1` with `warm`/`activation_forced`; `--selftest` 17 CLI cases + 22 field checks |
| `tools/serve_deck.sh` (canonical shared) | deck swap, strix-play | poller replaces the inline ready-only loop; rc 10 pastes the error block | `--probe-only`: serve, poll, completion, restore, verify production healthy, `OK-PROBE:` / exit 5 if the restore did not come back |
| `spanwin_c1.py` + `run_window_c1.sh` | deck swap via serve_deck.sh | via serve_deck.sh | `--phase probe --what B`, run after snapshot, before serve A; records `rec=probe` |
| `spanwin_c2.py` + `run_window_c2.sh` | deck swap via serve_deck.sh | via serve_deck.sh | same |
| `apu-night-20261210/work/jobB/window.sh` | in-place program swap | shared poller in the background during the /health wait; terminal rejection breaks the wait and pastes the error; `health_s` unchanged on the success path | one variant cycle before the measured pairs, record diverted to `probe-variant.jsonl` |
| `apu-bench-20261210/work/partB/window.sh` | in-place program swap | same (`--model-any`: the script carries no served id) | one cycle per variant before the measured pairs, record diverted to `probe-<variant>.jsonl` |
| `nt-hint-20261210/work/harness/deploy_program.py` | program install over ssh, casper | `wait_ready()` IS the shared poller now (`--model-any`) | `harness/window.sh` deploys nt once, verifies, restores before block A1; `deploys.jsonl` is the record |
| `nt-hint-20261210/.../nq3win/window-nq3.sh` | serve-variant drop-in swaps | shared poller after the /v1/models loop in `wait_ready` | the burn-in restart + serve-variant swaps are the rehearsal; the poller makes each one fail-fast |
| `tools/serve-variant.sh` | drop-in swap (shared tool) | shared poller ends `wait_ready()` (`SV_REGISTRATION_POLL` override) | — (the tool; its windows rehearse via their own drivers) |
| `kl-c1-20261211/kl_arm_c1.sh` | drop-in on :8405 | shared poller after the :8405 ready loop AND after the post-restore :8402 ready loop | the bounded capture probe (30 x 20 s) is the arm's own rehearsal |
| `apu-night-20261210/work/jobA/arm_cell.sh`, `apu-bench-20261210/work/partA/cell.sh` | bounded serve cells | already broke on `failed\|ready\|refused`; gained the error-block paste into the cell log | the cells ARE the rehearsal (registration-only, or one short generation) |

## 4. What is proved and what is not

* **proved_concrete (offline, synthetic):** the fail-fast poll against a synthetic `/v1/status` carrying
  the C2 arm-B error block verbatim (code 12, `buffer.alloca.init`, `preparation_duration_ns` 4600189689):
  the real `serve_deck.sh` and the real poller stop in seconds with the error pasted, where the old loop
  waited out 900 s. The arm-B package exists offline: `tools/c2/c2-register-20261211/work/armB/llm.armB.loom`
  sha256 `b3690433fabb6219f15bac49d9c5a23e708588d0b18aa95183a4d93359591f36`. Serving it for real would
  cost card time, so the status response is synthetic and labelled as such.
* **proved_concrete (offline, simulated):** the probe-only phase against a known-good arm (the production
  program `c8ab834b`, which the C2 window served in 14.4 s): a fake service answering `registration: ready`
  + a real 391 completion; the real `serve_deck.sh --probe-only` and the real `spanwin_c2.py --phase probe`
  both pass and write the record. The bench was owned by a sibling lane, so no card was touched.
* **not_attempted:** a live card run of any fixed driver tonight (no card, no service — boundary). The
  first real window that uses the contract is the proof that the staging paths resolve on the box.

## 5. Traps this leaves behind

* **A pre-registration without a serve-correctness record is not a pre-registration (C0).** If a future
  lane templates an older window (one whose pre-registration predates 2026-12-12), the handoff's C0
  gate refuses it: run the probe-only serve first, write the record, then re-run. A serve-correctness
  record for a DIFFERENT sha does not count — the pin must match the pre-registration exactly.
* Do not re-add a readiness loop that reads `/v1/models` or `/health` alone. `/v1/models` non-empty does
  not mean registration succeeded; `/health` cannot say why a model is not ready. Read `/v1/status`.
* `rec=probe` records are ignored by the gates (they filter by rec type). They exist for the window log
  and post-mortems, not for the verdict.
* The jobB/partB probe cycles divert their record to a separate jsonl; the measurement file never sees a
  probe round. If you fold the probe into the measurement file, the paired analysis gains a phantom round.
* A backup is never overwritten and a lock is never shared: two `serve_deck.sh` invocations in the same
  second tripped a GPU reset once (apu-l2-bisect-20261204). The probe phase takes the same lock as the
  measured serve; run them serially.