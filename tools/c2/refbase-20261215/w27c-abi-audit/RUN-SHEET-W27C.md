# RUN-SHEET — W27-C deploy/readback window (audit-staged, 2026-12-17)

Status: **STAGED, NOT READY TO RUN AS ORIGINALLY SCOPED.** The audit (REPORT.md) refutes the
readback mechanism W25-C §7 step 3 depends on. Two designs below: **A is executable now**
(no patch, no service reconfiguration beyond one workload round); **C (patch deploy +
control_state readback) is blocked** pending an SDK-side change (design B).

## 0. Serialization and authority

- **W27-B (`w27b-20261217T044924Z`) holds the card window at audit time** (ARM C deck swap +
  rounds, driver still running). Do not start until its driver is DONE **and** production
  control.loom re-reads `ebe653e0ea884177…` and drop-ins re-read `7c5804bf…`/`4aa49897…`.
  One `loom-serve` per device; a second instance on a held device exits 1 silently.
- This sheet touches only: read-only HTTP GETs to 127.0.0.1:8402 from casper, one workload
  round (design A), and (design C only, currently blocked) the control.loom swap. GPU 0,
  the qwen service, and `casper-gpu-api` are never touched.
- Every ssh/compile/wait in this sheet is `timeout`-bounded. Fail closed on any pin mismatch
  (named error, no substitution).

## 1. Preflight (both designs) — read-only

```
ssh austinsr@192.168.4.15 '
  systemctl is-active loom-serve-gfx12
  pgrep -f w27b-driver && echo BUSY || echo CLEAR
  cd /opt/loom/Inkling-2-Mini-fp8kv
  sha256sum program/control.loom program/llm.loom program/prepare.loom \
            program/service.loom program/storage.loom model.json
  sha256sum /etc/systemd/system/loom-serve-gfx12.service.d/*.conf
  sha256sum /home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
  timeout 10 curl -sS -m 8 http://127.0.0.1:8402/healthz'
```

Expected pins (task facts + audit re-read 2026-12-17T04:55Z,
`evidence/casper-readonly-1.txt` sha `de01d50fd352f936`):
llm `534f6e73…`, control `ebe653e0…`, prepare `3a111c8a…`, service `a390abcf…`,
storage `5133094f…`, model.json `00c66e64…`, drop-ins `7c5804bf…` + `4aa49897…`,
deck `7581042b…`. healthz `{"status":"ready"}`. Any mismatch: STOP.

## 2. Design A — epoch-plan measurement on the production program (executable now)

Scope: converts "overrun exists" from inference into a **measured epoch-level cause**
(requested total > granted epoch capacity), plus epoch/timing counts. Does **not** measure
the per-span shorting distribution or the granted/padding triple (no channel exists —
REPORT.md §3); for those keep using W26-A logit-row split / W27-B fingerprints.

1. Baseline capture (read-only):
   `curl -sS -H "X-Loom-Model: inkling-4x192k-agent" http://127.0.0.1:8402/logz > $W/logz-before.json`
   (the `X-Loom-Model` header is the selector; `?model=` is ignored — router.c reads the header).
2. One overrun round, same corpus as W26-A/W27-B: 4 concurrent sessions × 1025-token exact-cut
   text (stage `w6a_workload.py` or `w27b_stagger.py --stagger-ms 1000`, N=1 round is enough;
   timeout 300). No service restart, no deck change.
3. Post-round capture (read-only, before anything else touches the service):
   `curl -sS -H "X-Loom-Model: inkling-4x192k-agent" http://127.0.0.1:8402/logz > $W/logz-after.json`
   plus `/metrics` dump (W9-A pattern). Ring capacity is 128 records and the stream is
   per-incarnation: read before any restart, and if the round is large, poll with the
   returned `X-Loom-Cursor`/`Last-Event-ID` instead of one-shot.
4. Parse `text_activity` (epoch_spans, epoch_tokens, prefill_rows, decode_rows) and
   `text_work` (issued/completed_epochs, traversals, prefill/decode tokens, draft counters).
   Measurement target: for the overrun epoch, `epoch_tokens` (granted, expect 4096) <
   requested total (expect 4100+template), with `epoch_spans`=4 — the packer's truncation
   choice observed at epoch granularity; `model_ns`/`traversals` give the continuation cost.
5. Records: `$W/records/*.json` committed to
   `tools/c2/refbase-20261215/w27c-abi-audit/records/` before any document cites them.

Claim vocabulary: everything here is `tested` (epoch-level), scope = this service build
(/opt/loom/venv03, hrx_loom 0.3.0 dist-info, strings-evidenced) and this round shape only.

## 3. Design B — prerequisite for per-span readback (SDK-side, not a window)

Wire the already-defined `LOOM_SERVICE_TEXT_SPAN` record (casper 0.3.1 checkout
`service/text/telemetry.c:262`; `span_record_t.tokens` = "Planned input count including
speculative candidates") into the text-service epoch publish path — currently **zero call
sites** for SPAN/EPOCH records outside telemetry.c/h. One record() call per span per epoch;
then `/logz` (model stream) carries per-span plans over HTTP with no program swap and no
verifier risk. Requires an SDK build + deploy decision; file as its own lane.

## 4. Design C — deploy the W25-C patch (BLOCKED — do not run)

W25-C §7 step 3 ("read back [1680,1700) and confirm first_granted == 4096") has **no
window-grade channel**: control_state is host memory inside loom-serve; no SDK debug/export
API, no HTTP route, no capture channel exposes it (REPORT.md §2-§3). The "hal.buffer
readback" it cites is W16-C §6's unexecuted proposal. Only an operator-grade facility
(gdb-attach class, freezes all threads) could read it; not recommended for a live service.
If the operator still wants the swap deployed (e.g. for a future SDK that reads the slots),
the staging is verified and the procedure would be W25-C §7 with these amendments:

- Invoke `patch/patch_abi_surface.py` **with default paths only** (its PINS dict is keyed by
  the literal `sources/control.loom`; any other SRC path silently skips the content pin —
  anchor + marker guards still apply). Re-verify the production sha independently in
  preflight (step 1) regardless.
- Re-run gate 5 (`loom-check verify` on the patched file) from a 0.3.1 toolchain — the
  casper checkout `/home/austinsr/build/hrx-system` is the candidate; venus only has 0.3.0
  (W25-C §5 caveat).
- Post-deploy verification is limited to: pin read-back of the swapped file, `loom-check`
  clean, service healthy, one 2K probe completes, rollback restores `ebe653e0…`. The
  5xi32 payload stays unread — say so in the window record; do not claim a readback.

## 5. Rollback (design C only)

Restore `sources/control.loom` (`ebe653e0…`), restart, re-run preflight pins, healthz.
Precedent: W10-A paired swap; W27-B arm C restore pattern (backup drop-in, trap-guarded).