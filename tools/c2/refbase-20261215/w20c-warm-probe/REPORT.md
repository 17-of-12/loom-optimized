# W20-C (implement-halogen) — warm-probe readiness helper + warm/cold record field

Date 2026-12-17. No card, no service (lane boundary). Files are on disk; no git commit (controller
commits). Supersedes nothing; extends the readiness contract of
`docs/WINDOW-LOAD-REHEARSAL.md` (C0–C3) with **C4** and gives every window a `warm`/`cold` field.

## Helper

`tools/c2/windowlib/warm_probe.py` (813 lines, stdlib-only, python3 — same discipline as
`registration_poll.py` / `verify_pre_registration.py`, so it runs on strix-play, casper or a
worktree with the system interpreter).

What it does, in order:

1. **Waits for registration by delegating**, never re-implementing the verdict (C3). Live mode runs
   `registration_poll.py --url … [--model M | --model-any] --timeout … --interval …` as a
   subprocess and captures its rc **and** its stdout, so the fail-fast contract, the terminal
   rejection exit 10 and the verbatim error block all come from the one poller; the poll output is
   preserved in the receipt (`registration_output_head`, `error_block`). `--mode status-json` uses
   the poller's own offline replay path (`--status-file`), so a dry run exercises the real call
   path rather than a parallel copy — and imports `model_entry`/`verdict`/`paste_error_block` from
   it (an import failure is `MISSING-POLLER`, exit 6: a driver whose poller is gone aborts instead
   of inventing a verdict).
2. **Snapshots `/v1/status`** (`status_before`) — every activation field, not just the two the task
   named: `registration`, `parameters.primary.{phase,active,pinned,backing,activations,
   deactivations,pins,admission.{waiting,count,duration_seconds,age_seconds},reserved_bytes,
   committed_bytes,pending_bytes,releasing_bytes}`, `parameter_operation`,
   `preparation_duration_ns`, `status.{phase,queued_requests,active_requests,admission,
   held_requests,tokenizer_requests}` and `server.held_requests`, plus `raw_sha256` of the body it
   came from. A field the build doesn't publish is recorded as **null**, never defaulted to false.
3. **Sends the deterministic minimal completion** that forces activation —
   `"Reply with exactly: READY"`, `max_tokens 8`, `temperature 0` — deliberately the same prompt
   `lean-kernel/scripts/casper-serve-ready.sh` uses, so "this service answers" means one thing in
   both trees. The endpoint is the model entry's own `loom.endpoint` (`--endpoint` overrides), with
   the `/v1/embeddings` body shape handled; `probe_rc`, `probe.elapsed_s` and a 200-char content
   preview are recorded, so the probe itself is never silently counted in a measured number.
4. **Snapshots `/v1/status` again** (`status_after`) and classifies.

Verdicts / exit codes — every failure is named, so a driver can branch on the reason (and so
`0` can never mean "we don't know"):

| rc | verdict | when |
|---|---|---|
| 0 | `WARM` | ready + probe served + `parameters.primary.active == true` |
| 0 | `WARM-VIA-PROBE` | probe served but the build publishes no `parameters` block — residency proven, activation **not** claimed |
| 0 | `NOT-WARM-ALLOWED` | `--allow-cold`: a window that knowingly measured cold still gets the artifact |
| 1 | `REGISTRATION-TIMEOUT` | poller timed out on a non-terminal state (rc inherited) |
| 2 | `USAGE` | bad argument combination |
| 3 | `PROBE-FAILED` | ready but the completion failed (non-2xx or empty content) |
| 4 | `NOT-WARM` | the probe served yet the parameters are still inactive |
| 5 | `BAD-STATUS` | status body unreadable/unparsable or names no such model |
| 6 | `MISSING-POLLER` | `registration_poll.py` not found — fail closed |
| 10 | `REGISTRATION-TERMINAL` | `failed`/`refused` (rc inherited); the error block is preserved |

Precedence is explicit in `classify()`: the status body's own `registration` word wins over the
poller's rc when a body exists (so a body that names no such model is `BAD-STATUS` 5, not a
timeout), and only a service that answered nothing at all is judged by the poller's rc.

Two judgement calls, made rather than asked: (a) `activation_forced` is true **only** when the
params block exists on both sides and `active` went false→true — the case W19-C cares about — so a
second window on an already-warm serve honestly reports `warm:true, activation_forced:false`;
(b) live-only flags (`--prompt/--max-tokens/--endpoint/--probe-timeout`) are rejected in
`--mode status-json` instead of being silently ignored, so a typo cannot change a dry run's meaning.

## Selftest

```
$ python3 -m py_compile tools/c2/windowlib/warm_probe.py   → ok
$ python3 tools/c2/windowlib/warm_probe.py --selftest
ALL EXPECTATIONS MET (17 CLI cases, 22 field checks)         (exit 0)
```

No network in the selftest, and that is now checked rather than asserted: the run also passes with
`http_proxy`/`https_proxy`/`ALL_PROXY` set to `http://127.0.0.1:1` (exit 0), so any accidental
socket use would have failed. Every case runs the real CLI in a subprocess and reads the receipt
back from `--out` (the artifact is what is asserted, and stdout is compared to the file).

Cases: `inactive-then-active` (the W19-C pair → `WARM`, `activation_forced true`),
`active-then-active` (`WARM`, forced false), `inactive-then-inactive` (`NOT-WARM` 4), the same pair
with `--allow-cold` (`NOT-WARM-ALLOWED` 0), `registration-failed` (synthetic `failed` + the C2
`buffer.alloca.init` error block → 10, block preserved), `probe-failed` (`--probe-rc 500` → 3),
`probe-empty-content` → 3, `probe-body-parsed` (chat body → `content "READY"`),
`probe-body-parsed-explicit-model`, `probe-body-embeddings` (`<embedding>`), `model-mismatch` → 5,
`unparsable-status` → 5, `missing-status-after` → 2, `live-flags-in-status-json` → 2,
`model-and-model-any` → 2, `missing-poller` → 6, plus `no-params-block` → `WARM-VIA-PROBE`.
The 22 field checks assert the parsed values of the two real fixtures
(`committed_bytes` 0→17 384 951 808, `activations` 0→1, `pinned` false→true,
`preparation_duration_ns` 6139698975 / 4863984167, `held_requests`/`tokenizer_requests`/
`server.held_requests` 0, `admission` all-zero) — not merely the classification.

The live branch, which a network-free selftest cannot reach, is covered by
`bin/live_check.py` in this lane dir: it stands up a stub HTTP service (127.0.0.1) serving the
saved `/v1/status` bodies and a canned completion, runs `--mode live`, and writes
`records/live-*.json`:

```
$ python3 tools/c2/refbase-20261215/w20c-warm-probe/bin/live_check.py
warm                   rc=0   verdict=WARM                   ready=True  warm=True  forced=False probe_rc=0
cold                   rc=4   verdict=NOT-WARM               ready=True  warm=False forced=False probe_rc=0
probe-failed           rc=3   verdict=PROBE-FAILED           ready=True  warm=False forced=False probe_rc=500
registration-failed    rc=10  verdict=REGISTRATION-TERMINAL  ready=False warm=False forced=False probe_rc=None
unreachable            rc=1   verdict=REGISTRATION-TIMEOUT   ready=False warm=False forced=False probe_rc=None
```

**Honest note: no live call was made to a real service.** W20-C had no card and no service, so the
live path was proven against a stub service and a closed port, not against `loom-serve`. In
particular nothing here demonstrates that a real 8-token completion flips
`parameters.primary.active` false→true in ~5.95 s — W19-C asserts that; the first window that adopts
C4 provides the receipt.

Also recorded: `records/dryrun-inactive-to-active.json` — the receipt produced by the two real saved
statuses (`verdict WARM`, `activation_forced true`, `probe_rc 0`, `elapsed 0.054`).

## Doc

`tools/c2/windowlib/WARM-PROBE.md` (169 lines) states the rule and the evidence behind it:

* **C4. Warm-probe before you measure, and record which state you measured.** A timing window's
  preflight calls `warm_probe.py`, and the window's records carry `warm: true|false` (plus
  `activation_forced` and the receipt path). **A cold TTFT is not comparable to a warm TTFT** —
  6.6 s of the difference is activation, not host latency — so a number without the field may not
  be pooled with warm numbers, averaged into a headline, or compared to a published warm reference.
  Measured rounds start after the probe.
* Section 1 carries W19-C's decomposition (5.95 s activation / 0.53 s in-capture host idle / 0
  queueing; 30.77–31.24 s vs 30.555 s device busy; ref 29.84 s warm 3-session, 4th session 40.10 s,
  fair pool 45.99 s), plus the host citations (`warmup.h:17,29-31`, `registry.c:843-856`).
* Section 2 lists what each existing helper already does and the part it leaves undone —
  `registration_poll.py` (no activation), `casper-serve-ready.sh` (records nothing, ssh/casper-only),
  `serve_deck.sh --probe-only` / `spanwin_*.py --phase probe` (no activation parse; `profwin` in the
  casper family omitted the completion), `w6a_workload.py` and the W10-A/W18-A soak drivers
  (driver-local, no comparable receipt) — and why a new helper keeps C3 intact instead of adding a
  fifth copy.
* Sections 3–4: the field table with host meanings, the parser rules (null vs false,
  no-`parameters`-block → `WARM-VIA-PROBE`), the receipt schema `warm-probe/1`, the driver wiring
  snippet, the exit-code table, `--allow-cold`, and the `--mode status-json` audit invocation.
* Section 5: proof status (proved offline / tested against a stub / not attempted against a real
  service / not asserted).
* Section 6 holds the **suggested** `lean-kernel` row ("`ready` is not warm"). `lean-kernel/AGENTS.md`
  was **not** edited — its gates weren't checked from here, and the task says a docs lane files it
  later. The suggested text is in the doc, ready to paste.

`docs/WINDOW-LOAD-REHEARSAL.md` is not edited either (it owns C0–C3 and is itself a
`gate/check.sh` input); adding C4 there is a one-line insert the controller or the docs-50 lane can
make from WARM-PROBE.md §2.

## Friction

**Unclear directions**
- The task says "extend the existing windowlib pattern" *or* build a new file, but the two existing
  windowlib tools are pure verifiers (no HTTP except `registration_poll`'s poll) while W20-C needs
  to POST. There was no precedent for a *probe* in windowlib, so "pattern" only settled file
  layout, stdlib-only, `--selftest`, and named exit codes — not the shape.
- "capture /v1/status before/after" didn't say whether the receipt stores the full body or the
  extracted fields. Full bodies are ~5 KB/model (up to 32 models per serve), so the receipt stores
  extracted fields + `raw_sha256`; the full body stays available via that digest. Noted rather than
  guessed the other way.
- The task lists "warm/cold record field" without naming the field or where the record lives. I used
  `warm: true|false` + `activation_forced` in the receipt, plus a `warm_probe` path reference for
  per-round records (documented in WARM-PROBE.md §4).

**Surprising defaults**
- `registration_poll.py` requires `--model MODEL` **or** `--model-any`; it has no default, while
  `casper-serve-ready.sh` and `w18a`-style drivers effectively assume "the first model". `warm_probe`
  defaults to `--model-any` to match the single-model services, which means the caller must ask for
  a specific model to describe a specific model in the receipt.
- The two provided example statuses are for **different model ids** (`b192-int8` vs
  `inkling-4x192k-agent`) with different `preparation_duration_ns` (6139698975 vs 4863984167) and
  different kernel counts (1587 vs 1585) and different `pinned` (false vs true). A dry run on them
  compares two different models' states — fine for proving the parser, but it is why the field
  checks in the selftest are written per-side rather than as "same model, changed fields".
- `/v1/status` reports `held_requests` in two places (`server.held_requests` and
  `data[].loom.status.held_requests`); the docstring originally read the model-level one only, which
  silently returned `null` for the active fixture. Both are now captured explicitly and named apart.
- `--probe-rc` has no meaning without a probe; in `--mode status-json` it is a *replay* input (the
  dry run trusts it when no `--probe-response` is given, and says so via `probe.source`), otherwise
  a saved response with empty content overrides an rc of 0. That precedence isn't in the task.

**Missing tooling**
- No way to test the **live** branch offline. The selftest can only replay statuses, so the
  POST path needed a stub HTTP service; I wrote `/tmp/w20c_live_check.py` ad hoc and then promoted a
  generalised version to `w20c-warm-probe/bin/live_check.py`. windowlib has no fixture-server helper,
  and `registration_poll.py`'s `--status-file` only covers GET, not POST.
- No receipt convention to import: `verify_pre_registration.py` defines `serve-correctness` records,
  but there is no schema for a readiness/warm-probe record, so `warm-probe/1` is newly minted here.
- No lint available (`python3 -m pyflakes` not installed; `pip install` blocked by PEP 668 on this
  host), so dead-code cleanup was by eye after several edits, and syntax checking is
  `python3 -m py_compile` only.
- `gate/derive.py --check` passes (registries and rendering match), but it only governs the bench
  record — nothing gates `tools/**` python quality, and nothing would have caught the wrong-field
  bug or the unused `poll_rc` argument in the first revision.

## Pre-existing findings (max 5)

1. **W19-C's figures have no records.** `tools/c2/refbase-20261215/w19c-prefill-gap/` contains only
   `REPORT.md` (read back via `ls`) — no `records/*.json`, despite AGENTS.md §3 requiring the record
   before the document. Filed as investigation `6c3db927-4d64-4fe9-8f2e-37f22a110731`
   (category `documentation`).
2. **`gate/derive.py --check` is green while `tools/**` python is ungated.** It passed before and
   after this change (2026-12-17), so any class of defect inside `tools/c2/windowlib/*.py` — wrong
   field path, unused variable, duplicated function — is invisible to the repo's only quality gate.
   (`gate/check.sh`'s research-gate leg resolves `RESEARCH_GATE_DIR` outside this tree.)
3. **The readiness contract has a blind spot by construction.** `docs/WINDOW-LOAD-REHEARSAL.md` C1
   says "read `/v1/status`" and C2 says "run one real completion", but no listed driver parses the
   activation state, and the casper in-place-swap family (`profwin`) omitted the completion entirely —
   that omission is the direct cause of W19-C's cold window. The contract text is unchanged by this
   lane (C4 lives in WARM-PROBE.md until the docs lane folds it in).
4. **Two saved statuses in the repo disagree about the same model's parameters.** The only
   registered-but-inactive example is model `b192-int8` (`compilation.kernels 1587`,
   `preparation_duration_ns 6139698975`, `pinned false`); the only active example is
   `inkling-4x192k-agent` (1585 kernels, 4863984167 ns, `pinned true`) — same
   `reserved_bytes 17384951808`. Nothing in the repo says whether these are the same program under
   two names or two builds, so a before/after pair drawn from them is not strictly one model's
   transition (the selftest therefore asserts each side's values separately).
5. **Two sibling W20 lane dirs are untracked** in the shared NFS tree (`w20a-ablation-window/`,
   `w20d-twin-kl-window/` per `git status --porcelain`), so `git status` for this repo currently
   mixes their work with mine; consistent with the NFS-shared-tree warning, and the reason this lane
   commits nothing.
