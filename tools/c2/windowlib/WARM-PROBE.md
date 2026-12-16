# WARM-PROBE — the readiness rule every timing window's preflight now satisfies (W20-C, 2026-12-17)

One sentence: **a window's preflight calls `tools/c2/windowlib/warm_probe.py` and records
`warm`/`cold` in its receipt — because a cold TTFT and a warm TTFT are different measurements and
may never be pooled.**

This file is the rule. The tool is `tools/c2/windowlib/warm_probe.py` (stdlib-only, like every
windowlib tool). The evidence behind the rule is
`tools/c2/refbase-20261215/w19c-prefill-gap/REPORT.md`; the readiness contract it extends is
`docs/WINDOW-LOAD-REHEARSAL.md` (C0/C1/C2/C3).

## 1. Why the rule exists (W19-C, and it is not a small number)

W19-C decomposed the ~6.6 s "host gap" between our measured TTFT and the reference figure:

| component | cost | where it shows up |
|---|---|---|
| one-time first-request **parameter activation** (first touch of 17 384 951 808 B; capture record #0 = `g_prep_q8_0_q4_0`) | ~5.95 s (89% of the gap) | **only** in windows that never served a completion before measuring (profwin, W17-A phase P polled `/v1/models` / `/v1/status` or nothing) |
| in-capture host idle (of which ~0.15–0.17 s is serialised submit→drain→publish over 33 prefill epochs) | ~0.53 s | every window |
| queueing | 0 (TTFT spread 1–4 ms across 4 sessions) | — |

Windows that **do** serve a completion probe first measure TTFT 30.77–31.24 s against 30.555 s of
device busy — 98–99% device-bound — while the reference number they were compared against
(29.84 s) is itself a warm 3-session figure (its 4th session is 40.10 s; the fair pool is 45.99 s).
So the "gap" was mostly a state difference mis-read as a latency difference. Host-side work
buyable against it: ≤0.17 s (0.5%).

The host behaves exactly as documented: `warmup.h:17,29-31` — parameter loading is demand-driven,
a capacity denial withdraws the startup opportunity, and request admission owns the waiting;
`registry.c:843-856` — activation only advances while the model is idle. Nothing in the service
loads parameters at registration; **registration `ready` does not mean the model is warm.**

## 2. The rule (C4, on top of C0–C3)

**C4. Warm-probe before you measure, and record which state you measured.**

1. Every timing window's preflight calls `warm_probe.py` after `registration_poll.py` would say
   `ready`, and sends one deterministic minimal completion (`"Reply with exactly: READY"`,
   `max_tokens 8`, `temperature 0`) — the same probe `lean-kernel/scripts/casper-serve-ready.sh`
   uses, so "this service answers" means the same thing in both trees.
2. That completion is what forces activation. The helper captures `/v1/status` on both sides of it
   and the window's records carry the result as `warm: true|false` (plus `activation_forced`).
3. A number whose window has no `warm` field is **unqualified**: cold TTFT is not comparable to
   warm TTFT (6.6 s of difference is activation, not host latency), so it may not be pooled with
   warm numbers, averaged into a headline, or compared to a published warm reference.
4. Measured rounds start after the probe, never including it. The probe's own latency is recorded
   separately in the receipt (`probe.elapsed_s`), so nobody has to wonder whether the probe was
   counted.

Why a *new* helper rather than extending an existing one — what each predecessor leaves undone:

| helper | does | leaves undone |
|---|---|---|
| `tools/c2/windowlib/registration_poll.py` | the one shared readiness poll (`ready` / fail-fast on `failed`\|`refused`) | anything about parameter activation |
| `lean-kernel/scripts/casper-serve-ready.sh` | poll + list models + one real completion | records nothing, says nothing about warm/cold, is ssh-and-casper-specific |
| `tools/serve_deck.sh --probe-only`, `spanwin_c1/c2.py --phase probe` | serve → poll → completion → restore → record | parses no activation state; the casper in-place-swap driver family (`profwin`) omitted the completion entirely |
| `w6a_workload.py`, W10-A / W18-A soak drivers | a completion check inside their own driver | not shared, not comparable, no receipt shape |

`warm_probe.py` delegates the readiness verdict instead of re-implementing it (live mode runs
`registration_poll.py` and captures its rc and its verbatim error block; `--mode status-json`
replays a saved body through the poller's own `--status-file` path), so C3 ("one implementation")
still holds.

## 3. What counts as warm (the fields, and their host meanings)

`/v1/status` exposes activation directly; the helper copies all of it into the receipt instead of
deriving a guess:

| field | cold → warm |
|---|---|
| `data[].loom.parameters.primary.active` | `false` → `true` |
| `data[].loom.parameters.primary.activations` | `0` → `1` |
| `data[].loom.parameters.primary.committed_bytes` | `0` → `17384951808` (the reserve materialises) |
| `data[].loom.parameters.primary.admission.{waiting,count,duration_seconds,age_seconds}` | non-zero while the request waits for activation |
| `data[].loom.status.{held_requests,tokenizer_requests,admission,phase}` | the request-side view of the same wait |
| `server.held_requests` | server-level queue |
| `data[].loom.preparation_duration_ns` | **registration** preparation, not per-request — never use it as activation cost |

Rules the parser enforces, so a future build cannot silently fake a verdict:
- a key the build does not publish is recorded as **null**, never defaulted to `false`;
- a model entry with **no `parameters` block** cannot be called active → `WARM-VIA-PROBE` (the
  served completion is the only proof), never `WARM`;
- `warm: true` + `activation_forced: false` means it was already warm before the probe (the normal
  case for a second window on the same serve);
- `committed_bytes == 0` while `active: true` is recorded as-is, not reconciled.

## 4. The receipt (schema `warm-probe/1`)

`{ready, warm, activation_forced, status_before, status_after, probe_rc, elapsed}` plus
`tool, schema, utc, mode, url, model_requested, model_id, registration, registration_rc,
registration_output_head, verdict, exit_code, probe{rc,endpoint,prompt,max_tokens,temperature,
error,content,source}, error_block, allow_cold`.

Wired into a window driver:

```bash
python3 tools/c2/windowlib/warm_probe.py \
    --url http://127.0.0.1:8402 --model-any \
    --out "$WINDOW_DIR/evidence/warm-probe.json" || {
        echo "preflight refused to certify this window"; exit 1; }
# and in every round record the driver writes:
#   "warm": <from warm-probe.json .warm>, "warm_probe": "evidence/warm-probe.json"
```

Exit codes (named, so a driver branches on the reason and not just on 0/1):

| rc | verdict | meaning |
|---|---|---|
| 0 | `WARM` | ready, probe served, `parameters.primary.active == true` |
| 0 | `WARM-VIA-PROBE` | probe served, but this build publishes no parameters block (no activation claim) |
| 0 | `NOT-WARM-ALLOWED` | `--allow-cold`: the window knowingly measured cold |
| 1 | `REGISTRATION-TIMEOUT` | poller timed out on a non-terminal state (inherited rc 1) |
| 2 | `USAGE` | bad argument combination |
| 3 | `PROBE-FAILED` | ready, but the completion failed (non-2xx or empty content) |
| 4 | `NOT-WARM` | the probe served yet the parameters are still inactive |
| 5 | `BAD-STATUS` | a status body is unreadable/unparsable or names no such model |
| 6 | `MISSING-POLLER` | `registration_poll.py` not found — fail closed, never invent a verdict |
| 10 | `REGISTRATION-TERMINAL` | `failed`/`refused` (inherited rc 10); the error block is in the receipt |

`--allow-cold` exists so that a lane which *deliberately* measures a cold window (e.g. a cold-start
campaign) still produces the artifact and the field, instead of being blocked by the rule it is
documenting.

Rebuilding a receipt from saved evidence (no service, no network) — the path an auditor or a
re-run of a past window uses, and the path `--selftest` exercises:

```bash
python3 tools/c2/windowlib/warm_probe.py --mode status-json \
    --status-before evidence/status-before.json --status-after evidence/status-after.json \
    [--probe-rc 0 --probe-response evidence/probe.json] --out evidence/warm-probe.json
```

## 5. Proof status

- **proved (offline)**: `--selftest` — 17 CLI cases + 22 field checks, exit 0, no network. It
  parses the two real saved statuses
  (`tools/c2/apu192k-20261203/attempts/attempt2/status-SMK-B.json` = registered-but-inactive, and
  `tools/c2/refbase-20261215/w18a-deck-deploy/evidence/casper-work/status_soak_r1.json` = active),
  asserts the parsed values (`committed_bytes` 0 → 17 384 951 808, `activations` 0 → 1,
  `active` false → true), and covers every named exit code including a synthetic `registration:
  failed` body carrying the C2 error block and a build with no `parameters` block. Proof it touches
  no socket: the same selftest passes with `http_proxy`/`https_proxy`/`ALL_PROXY` pointed at a dead
  port (`http://127.0.0.1:1`) — an accidental live call would have failed instead.
- **tested against a stub service, not a real one**: the `live` path was exercised against a local
  stub HTTP server (127.0.0.1) serving saved `/v1/status` bodies and a saved completion, covering
  the live branches the dry run cannot reach — ready+active+200 → `WARM` (0); ready+inactive+200 →
  `NOT-WARM` (4); ready+active+HTTP 500 → `PROBE-FAILED` (3, `probe_rc` 500); `registration:
  failed` → `REGISTRATION-TERMINAL` (10, error block preserved); and a closed port →
  `REGISTRATION-TIMEOUT` (1). The harness is `/tmp/w20c_live_check.py` (scaffolding, not part of
  the repo tool surface).
- **not attempted**: a live call to a real `loom-serve` — W20-C had no card and no service (lane
  boundary), so **no real completion was ever sent by this lane**. The first window that adopts C4
  is the proof that the live branch works against the real service, in particular that
  `parameters.primary.active` really does flip false→true on that first request.
- **not asserted**: the correctness of the two example bodies (cited from their campaigns, not
  re-fetched), and the rule's applicability to services whose status object lacks the `parameters`
  block (handled as `WARM-VIA-PROBE`, above).

## 6. Suggested row for the other tree (NOT applied here)

For `lean-kernel`'s `docs/50-OPEN-ITEMS.md` / AGENTS traps — a lane that owns that tree should file
it; W20-C did not edit `lean-kernel/AGENTS.md` because its gates (`gate/check.sh` in that tree) were
not checked from here:

> **`ready` is not warm.** `registration == ready` only means the model is bound; the primary
> parameter set is activated by the first admitted request (~5.95 s on the APU, `warmup.h:17,29-31`,
> `registry.c:843-856`). Readiness helpers must send a completion and record warm/cold —
> `loom-optimized:tools/c2/windowlib/warm_probe.py` (rule C4 in `tools/c2/windowlib/WARM-PROBE.md`)
> generalises `scripts/casper-serve-ready.sh`, which already proves the service but records nothing.
