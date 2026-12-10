# Dry-run record — `apu-kv-fp4-deck-20261209` control-flow proof (CPU only, no card)

**What this is.** Six `driver.py --fake-run` invocations that exercise the window's control flow —
lease gate, stop/serve/restore, per-round statistic, the three aborts, the gpu hard-stop, the signal
trap, the verdict rules — against `BenchFake`, a stub service. **No real stop ever happens** and
**no number here is a measurement**: the fake's file shas are *declared* (the pins), its wall sleeps
are scaled by `SLEEP_SCALE`, and its pool growth is a fixture (`rate_a = 24,044 B/token`, the docs/52
cold fit; `rate_b = 16,492 B/token`, the registered derived fp4 rate `24,044 − 16,384 + 8,832`). The
purpose is to prove the driver *runs* and *restores* before a card window depends on it, so the next
window is a run and not a design.

**What it does NOT prove.** The real HTTP/serve layer (`BenchReal._http`, `serve_start`, `status_doc`
against a live `loom-serve`), the real `sha256_file` over the 17 GiB package, real `dmesg`/`journalctl`
reads, and any pool behaviour. Those need the card. The fake also cannot model the fp8-vs-fp4
*difference* — both arms' growth here is the fixture rate, so the PASS verdict below is a shape check,
not a result.

Every run binds to the final registration: each `summary.json` carries
`prereg_sha256 = e78f7a640530fbfb9ef04f03d465487bfd136ff9e5d07887081e4ba4ec7be981` (verified equal
for all six). Artifacts per run live in the sibling subdirectory (`summary.json`, `post_restore.json`,
`analysis.txt`, `calls.jsonl`, `driver.log`).

---

## 1. The six runs

| run | command (flags) | exit | verdict | post_restore.action | proves |
|---|---|---|---|---|---|
| normal | `--fake-run` | 0 | **PASS** | live-verified | full happy path: 4 blocks, 16 scored rounds, per-block fit, MDE after A1, restore |
| poolabort | `--inject pool-abort --inject-block A1 --inject-round 2` | 0 | **ABORTED_POOL** | live-verified | committed > 60 GiB aborts the block, window continues, verdict precedence |
| lease | `--inject lease` | **2** | (refused) | live-verified | foreign peer ⇒ refuse to start, **no state change** |
| sigterm | `--inject-signal-after-session 1` | **143** | (signalled) | live-verified | SIGTERM mid-round ⇒ trap restores, end state verified |
| servefail | `--inject serve-fail --inject-block B1` | 0 | **FAILURE** | live-verified | arm B does not serve ⇒ FAILURE, window halts, trap restores |
| gpufaill | `--inject gpu-fault --inject-block A1 --inject-round 2` | 0 | **FAILURE** | live-verified | dmesg fault count rises ⇒ HardwareFault hard stop, halt, restore |

Exit-code semantics: **0** = a verdict was produced and recorded (any verdict, including FAILURE —
the verdict carries the outcome); **2** = refused (lease / argument error / not the bench), no state
change; **128+N** = signal; **1** = an unexpected driver error (a bug), reserved for that.

### normal — exit 0, PASS
```
verdict: PASS
rule applied: median fill rate arm B 16492.0 B/token <= arm A 24044.0 B/token x (1 - 0.050) = 22841.8:
              the KV halving shows up in committed at 4x192K
per block (fill_rate = (final-baseline) / total served tokens, B/token):
  A1 admissible=True fill=24044.0 B/token tokens=785800 baseline=19.700 GiB final=37.296 GiB
  A2 admissible=True fill=24044.0 B/token tokens=785800 baseline=19.700 GiB final=37.296 GiB
  B1 admissible=True fill=16492.0 B/token tokens=785800 baseline=19.700 GiB final=31.769 GiB
  B2 admissible=True fill=16492.0 B/token tokens=785800 baseline=19.700 GiB final=31.769 GiB
MDE: {"base": 0.05, "cap": 0.1, "trigger": 0.02, "mad_ratio": 0.0, "mde": 0.05, "raised": false, ...}
post_restore: action=live-verified  reason="normal end of window: all 4 registered blocks ran"  verify.ok=True
```
Note the arm-A final of **37.296 GiB** lands on the prereg's registered *optimistic fp8 projection*
(≈37.3 GiB) — the fake grows at exactly the registered cold-fit rate, so this is an arithmetic
consistency check, not a prediction of the real number.

### poolabort — exit 0, ABORTED_POOL
```
2026-...Z A1: POOL ABORT — committed 61.00 GiB > 60.0 after r2
verdict: ABORTED_POOL
rule applied: pool abort (> 60.0 GiB committed) in block(s) A1 (arm(s) A); the fill did not
              complete inside the registered abort margin
  A1 admissible=False fill=n/a (fill incomplete) ...   (the aborted block is inadmissible)
post_restore: action=live-verified  (window continued through B1/B2/A2; ABORTED_POOL is a result, exit 0)
```

### lease — exit 2, refused, no state change
```
2026-...Z REFUSED: foreign peer(s) on :8402 at preflight: ['10.0.0.9:51234'] — refusing to
                   start (no state changed)
calls.jsonl: ['init', 'lease_peers', 'units_active', 'probe391', 'file_sha_declared', 'file_sha_declared']
  → stop_units / serve_start NEVER called (6 calls total, all read-only or restore-verify)
post_restore: action=live-verified  reason="no state was touched (trap not armed); units were never stopped"
```

### sigterm — exit 143, trap restored
```
2026-...Z injected SIGTERM after scored session 1 — the trap must fire
2026-...Z signal 15 — emergency restore
exit code 143 (128 + SIGTERM)
post_restore: action=live-verified  reason="emergency restore (signal 15)"  verify.ok=True
calls tail: [... serve_stop, start_units, units_active ...]  (serve stopped, units restarted, end state verified)
```

### servefail — exit 0, FAILURE, window halted
```
2026-...Z B1: registration=compile_failed compile_errors=1
2026-...Z halting the window after B1 (registered: a serve/hardware failure halts; the trap already restored)
verdict: FAILURE
rule applied: serve failure in B1: registration=compile_failed compile_errors=1
post_restore: action=live-verified  reason="window halted after B1 (serve/hardware failure);
              bench restored and verified"  verify.ok=True
```
This is the task's "the pair program does not serve" answer: a FAILURE verdict that withdraws the
run and names the signature, with the bench restored — not a silent pass, not an INCOMPLETE.

### gpufaill — exit 0, FAILURE, hardware hard stop
```
2026-...Z A1: HARDWARE FAULT — A1-r2: dmesg fault lines rose 2 -> baseline 0 — hard stop, no retry
2026-...Z halting the window after A1 (registered: a serve/hardware failure halts; the trap already restored)
verdict: FAILURE
rule applied: hardware fault in A1: A1-r2: dmesg fault lines rose 2 -> baseline 0 — hard stop, no retry
A1 hardware_fault recorded, 2 rounds preserved (r1, r2); post_restore action=live-verified verify.ok=True
```
The gpu check runs after every scored round, before the pool/cache aborts (a hardware fault outranks
an abort). It compares the dmesg fault count against the **preflight** baseline; a failed dmesg read
is logged and not treated as a fault (the serve/session/guard signatures still apply). The restore
paths it runs through are bounded (`stop_units` 120 s, `start_units` 300 s, both return rather than
hang), so a faulted GPU cannot hang the restore.

---

## 2. Defects the dry run and its selftests caught — fixed before commit

1. **Rate formula carried a spurious `× 2^30`.** `marginal_rates`/`fill_rate` multiplied a difference
   of *byte* readings by 2^30. The analyze selftest fixture caught it: expected `20000.0` B/token,
   got `21474836480000.0` (exactly 2^30×). Fixed: the committed readings are already bytes, so the
   rate is `(after − before) / served` with no unit conversion. Prereg `per_round_statistic` corrected
   to match.
2. **`cached_tokens` read from the wrong level.** The service nests it under
   `usage.prompt_tokens_details.cached_tokens`; the driver/analyze read `usage.cached_tokens`
   (always `None`). Selftest caught it (`cached_tokens None != 0`). Fixed to read the nested field.
3. **Arm-B prompts were fitted before arm B was ever served.** `fit_all` probed overhead and fitted
   against *both* arms' `model_id` up front, but `inkling-apu-pool64-fp4pair` is only served during
   arm B's block — a live run would hit a model the service does not know. The fake hid this (its
   `chat`/`tokenize` ignore the served model). Fixed: fitting moved **into `run_block`**, against the
   model actually serving, with that arm's own overhead; `fit_all` is now a named refusal. Prereg
   `fit_method` updated. (ggu gets away with a single up-front fit because it verifies the two
   tokenizers byte-identical and fits both arms against the *live* one; this window re-measures per
   arm per block anyway.)
4. **`post_restore.json` was only a summary field.** The registered restore contract names a separate
   `results/<run>/post_restore.json` canary written before the first touch. Fixed: `flush_post_restore`
   mirrors it on every `save()` and at init, so it exists (pending) before the first `stop_units` and
   is upgraded at every transition.
5. **ABORTED_POOL was unreachable.** The registered precedence put the INCOMPLETE *count* clause above
   ABORTED_POOL, but a pool-aborted block is inadmissible by construction and each arm has two blocks,
   so the count clause would always fire first. Fixed: ABORTED_POOL now sits above the count clause
   (below FAILURE and the deadline clause); prereg `precedence` text updated to say why.
6. **The registered gpu failure signature was not wired.** `HardwareFault` was defined and caught but
   never raised; the preflight recorded a dmesg baseline that nothing compared against. *Caught by
   review against the registered `failure_signatures`, not by a dry run* — the first five dry runs had
   no gpu injection, so they could not surface it. Fixed: `check_gpu_fault` runs after every scored
   round (before the pool/cache aborts), compares against the preflight baseline, and raises; a
   `--inject gpu-fault` injection now proves the path (run 6 above). The dmesg pattern was also aligned
   to the registered `host.dmesg_probe` (`page fault|GCVM|gpu reset`) — the first draft used a broader
   improvised regex that risked false-positive halts. The prereg `failure_signatures.gpu` now says
   "preflight baseline" to match the code.

---

## 3. Selftests (re-run after every fix; all green at commit)

```
analyze selftest: 6 fixtures + builder/statistic/MDE checks, 0 failures
driver  selftest: 21 checks, 0 failures
```
The analyze fixtures carry one negative control per verdict (PASS / REFUTED / INCONCLUSIVE /
ABORTED_POOL / FAILURE / INCOMPLETE), the prompt-builder collision check (16 distinct salts), the
statistic-arithmetic check, and the MDE raise-only check. The driver selftest covers argument-parsing
refusals, the lease parser, the write path, the registered receipt shas, and the registered numbers
the driver reads.

---

## 4. Reproduce

```
cd tools/c2/apu-kv-fp4-deck-20261209
python3 analyze.py --selftest
python3 driver.py  --selftest
python3 driver.py --fake-run --fake-dir /tmp/x                       # normal  → PASS,  exit 0
python3 driver.py --fake-run --fake-dir /tmp/x --inject pool-abort --inject-block A1 --inject-round 2
python3 driver.py --fake-run --fake-dir /tmp/x --inject lease        # refusal → exit 2
python3 driver.py --fake-run --fake-dir /tmp/x --inject-signal-after-session 1   # trap → exit 143
python3 driver.py --fake-run --fake-dir /tmp/x --inject serve-fail --inject-block B1  # FAILURE → exit 0
python3 driver.py --fake-run --fake-dir /tmp/x --inject gpu-fault --inject-block A1 --inject-round 2  # FAILURE → exit 0
```