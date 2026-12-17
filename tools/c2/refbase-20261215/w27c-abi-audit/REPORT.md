# W27-C — audit and staging of the epoch-ABI readback patch (w25c-abi-v1-surface)

Date: 2026-12-17 (UTC). Lane: `tools/c2/refbase-20261215/w27c-abi-audit/`.
No card window was run by this lane; all casper contact was read-only (ssh + HTTP GET).
Production was not touched: control.loom re-read `ebe653e0ea884177…` at window end.

## 1. What was asked

Audit and stage the W25-C epoch-ABI patch (5xi32 at control_state[1680,1700) in
@encode_epoch) for a deploy/readback window: verify the patch, the gates, the free-offset
claim, and — load-bearing — how the 5 fields would actually be observed, so the window
RUN-SHEET is executable rather than aspirational.

## 2. Patch staging verification — tested, pass

| check | result | evidence |
|---|---|---|
| patcher rerun vs committed artifact | byte-identical, `56c8c7bad34fa527…` | `work/rerun-patched.loom` |
| negative control A: corrupted golden test | rc=1 (gate fails as required) | `records/w27c-negA-*.log` |
| negative control B: corrupted C source | rc=1 | `records/w27c-negB-*.log` |
| double-apply guard | marker `W25-C v1 epoch-ABI triple` refuses | `work/neg2/` |
| offset sweep: [1680,1700) free | 0 collisions across all constant-offset views in control.loom + prepare.loom | `evidence/offset-sweep-w25c-sources.txt` sha `80799d1ab0bbed58` |
| 5 gates re-run on venus (direct tools) | all rc=0; 19/19 golden cases; 800/800 property sweep | `records/w27c-gate*-20261217T045041Z.*` |
| shipped `tests/run_all.sh` | **rc=127 on venus** — needs a glibc bridge that does not exist here; gates reproduced directly instead | `work/run-all-as-shipped.log` |

**Patcher weakness found (named):** `PINS` is keyed by the literal default path
`sources/control.loom` (`patch/patch_abi_surface.py:35-38,93-96`). Invoking with any other
SRC path silently skips the content pin; anchor + marker guards still apply, but a modified
file at a different path would be patched unpinned. Run-sheet mandates default-path
invocation + independent sha preflight.

Patch payload confirmed by source read: `[1680]=first requested total, [1681]=granted
(first packet capacity), [1682]=first padding (granted − requested; negative ⇒ requested >
granted — the overflow signal), [1683]=next requested, [1684]=next granted`.

## 3. Readback path — the audit's core finding

**W25-C's claimed channel does not exist.** W25-C REPORT §6-§7 says the fields are read
"via the same hal.buffer readback the pending 3-arm window already plans for" control_state
offsets. That traces to W16-C REPORT §6 — an unexecuted proposal with no window record —
and the mechanism class is wrong anyway: control_state is **host memory** inside loom-serve,
not a device hal.buffer. Verified absence:

- No SDK debug/export/introspection API for control_state (grep of the serve tree: 0 hits).
- No HTTP route, log line, or capture channel carries it. The residual capture channel
  (`capture.c`) copies **device** residual ranges (`[span index, offset, length]` triples);
  payload is residual bytes, not the host-side plan. `/v1/observe` is a WebSocket for
  request completion; no plan payload.
- Therefore W25-C §7 step 3 ("read back [1680,1700) and confirm first_granted == 4096")
  is **refuted as written**: no window-grade observer exists. Only gdb-attach-class
  operator tooling could read it (freezes all threads; not recommended on a live service).

**What the deployed service DOES expose — tested live.** The deployed binary
(`/opt/loom/venv03/bin/loom-serve`, `hrx_loom-0.3.0.dist-info`, Nov 21 build) serves:

- `/logz` (server stream) and `/logz` with header `X-Loom-Model: inkling-4x192k-agent`
  (model stream; note: the selector is the **header**, `?model=` is ignored — router.c
  reads `X-Loom-Model`). Routes/records confirmed by binary strings
  (`evidence/casper-binary-strings-2.txt` sha `6940d04895e01015`) and live 200-responses
  (`evidence/casper-endpoints-1.txt` sha `ff630c891eca010a`).
- Model-stream record vocabulary observed during live W27-B rounds
  (`evidence/casper-logz-modelheader-1.txt` sha `30205f8126035cc1`): `snapshot`,
  `prepared`, `request_begin`, `text_activity` (epoch_spans, epoch_tokens, prefill_rows,
  decode_rows, backpressured_rows), `text_work` (issued/completed epochs, traversals,
  prefill/decode tokens, draft counters), `text_memory`, `text_backing`,
  `parameter_activity`, `shared_pool_memory`.
- **`span`/`epoch` per-span records are NOT emitted on the deployed build**: the record
  types exist in the matching casper 0.3.1 checkout (`service/text/telemetry.c:260-263`;
  `span_record_t.tokens` = planned input count) but have **zero call sites** outside
  telemetry.c/h (grep over .c/.cc/.h; only `SPAN_FLAG_*` symbols match). Live capture
  during 83 batches / 4 active requests: server-stream ring `head=1` (never written past
  stream_begin), model stream shows no span/epoch events. The 0.3.0 reference tree on venus
  wires an epoch-telemetry helper (`service.c:519`), but the deployed build's vocabulary
  matches the 0.3.1 checkout, which dropped the wiring.

**Consequence for the measurement goal (E3):** the per-span shorting distribution
(which span got 1021 vs 1025) and the granted/padding triple have **no direct channel** —
not with the patch, not without it. Only epoch-level aggregates are observable
(epoch_tokens=4096 vs requested 4100 proves truncation happened, not which span shorted).
Per-span data remains indirect: W26-A logit-row split, W27-B fingerprints.

## 4. Production state at audit time — tested

All task-fact pins re-read from casper 2026-12-17T04:55Z and matching
(`evidence/casper-readonly-1.txt` sha `de01d50fd352f936`): llm `534f6e73`, control
`ebe653e0`, prepare `3a111c8a`, service `a390abcf`, storage `5133094f`, model.json
`00c66e64`, drop-ins `7c5804bf`+`4aa49897`, live deck `7581042b`; unit active, :8402
listening, healthz ready.

**Parallel window:** W27-B (`w27b-20261217T044924Z`) was RUNNING through the audit
(ARM B1/B2/B3 complete, ARM C deck swap + C1/C2 rounds in progress at last check;
`evidence/casper-active-windows-1.txt` sha `8cfdeb97cc31ee76`). Any W27-C window must
serialize behind it and re-verify pins at its own preflight.

## 5. Verdicts

| claim | vocabulary | scope |
|---|---|---|
| W25-C patch reproduces byte-identically; 5 gates + 2 negative controls pass | tested | venus, 0.3.0 direct tools, this lane's rerun script |
| [1680,1700) free in control.loom + prepare.loom | tested | constant-offset views, sweep of the two production sources |
| W25-C §6/§7 readback channel exists | **refuted** | no mechanism in deployed build or SDK source; proposal-chain ends at an unexecuted plan |
| /logz + model-stream telemetry exist and serve aggregates | tested | live 200-responses + strings, this build only |
| per-span/epoch records emitted by deployed build | **refuted** | zero call sites in matching source; live capture negative |
| design A window (epoch-level overrun cause) executable | tested-as-designed | run-sheet §2; measurement itself `not_attempted` (no card) |
| design C (patch deploy + field readback) | **unsupported** | blocked pending SDK wiring (design B) or operator-grade debug facility |

## 6. What could not be determined

- Whether the deployed binary was built from the casper 0.3.1 checkout exactly: provenance
  is murky (W25-C §9 already flagged the packing-source mismatch); strings + vocabulary
  match it, but no build-id/commit link was found. Read-only; not chased further.
- Whether span/epoch emission could be enabled by a config flag in the deployed build: no
  flag found in the checkout's telemetry paths; the types are simply never called. A
  build-internal gate cannot be excluded from strings alone.
- Live positive emission of `text_activity` during an overrun epoch (epoch_spans/epoch_tokens
  > 0): W27-B's restart-per-round cadence kept wiping the per-incarnation stream between my
  read-only polls; the aggregates were observed at startup/early-round only. Design A's step
  2-3 is written to capture this properly inside a controlled window.

## 7. Lane inventory

- `RUN-SHEET-W27C.md` — window designs A (executable), B (SDK prerequisite), C (blocked).
- `records/w27c-readback-path-20261217T045846Z.json` — this audit's machine-readable verdict.
- `records/w27c-gate*-20261217T045041Z.*` — five-gate rerun + negative controls.
- `evidence/casper-*.txt` — read-only casper probes (pins, endpoints, strings, telemetry
  captures, active-window check), each sha listed above.
- `bin/w27c-gate-rerun.sh`, `bin/w27c-offset-sweep.py` — reproducible tooling.

## Friction

**Unclear directions:** none — the task's readback question ("maybe via residual tail
capture? or control readback channel?") was the right question to ask; both hypotheses are
refuted with evidence above.

**Surprising defaults:** the deployed service's telemetry schema diverged from the SDK
reference tree shipped with venus (0.3.0 reference wires per-epoch span/epoch records; the
deployed 0.3.1-generation build defines the types but never calls them). A lane reading
only the venus reference would have concluded the channel exists.

**Missing tooling:** (1) no window-grade observer for control_state — the single missing
piece between W25-C's patch and its stated purpose; design B's one-call-site wiring is the
cheapest fix. (2) `tests/run_all.sh` is host-bound to a glibc bridge that exists only on
some hosts; it should degrade to direct tools or fail with a named message instead of
rc=127. (3) The patcher's path-keyed pin check should key on basename + content.