# smoke-fp4 — arm-fp4 card smoke on the APU

**verdict: FAIL — registration hang (stop condition). Lane stopped per the task's
step-5 rule; production restored and verified.**

**windows:** 2026-12-10 (APU local, -05:00)
- smoke window: 10:51:02–10:56:04 (300 s bound, `work/smoke_arm_fp4.sh`)
- diagnostic window: 10:57:42–11:07:58 (600 s observation, `work/diag_arm_fp4.sh`)
**device:** gfx1151 Strix Halo iGPU, APU 192.168.6.143, loom-serve 0.3.0

Arm staged: `/home/austinsr/models/Inkling-apu-smoke-arm-fp4/` (18 G, rsync -a from
`work/arm-fp4`; staged sha readback: llm.loom `e13ed2b8fed77bdd0b9f…`,
storage.loom `a12a4001ae3dc72a5f46…` — byte-identical to local).
Smoke deck: `/home/austinsr/loom-decks/inkling-apu-smoke-arm-fp4.json`
(sha256 `cfc140456b1131d406b2af747d92e76cbb5c2e411170c494010495b1330fc9d4`) —
production deck `inkling-apu-pool64-d3-rebased` with only `name` + `model.path`
changed; capacity fields identical (rows 4, context 196,608, draft_depth 3,
64 GiB elastic pool). The deck geometry (pool kv=4,194,304 at 64 GiB) is the one
statically verified by the committed fp4v gate
(`tools/c2/apu-kv-fp4-deck-20261209/records/gate-fp4v-own-vs-pair-storage.json`,
verdict pass).

## Smoke window (verbatim tail)

```
[10:51:02] PHASE 0 preflight
e13ed2b8fed77bdd0b9f452d001b132c308a151be450f5dcd50eddaaf3fad235  .../program/llm.loom
a12a4001ae3dc72a5f46593a69cde903df3ff7f3f0a881dd67fcf032ec1117a5  .../program/storage.loom
[10:51:02] preflight ok (prod active, health ok, arm staged)
[10:51:02] PHASE 1 stop unit
[10:51:02] unit stopped, no loom-serve process
[10:51:02] PHASE 2 start smoke serve
smoke serve pid 1212361 (launch 2026-12-10T10:51:02-05:00)
[10:51:02] PHASE 3 wait for health (<=300s)
[10:56:04] STOP no health within 300s (registration)
{"event":"ready","address":"0.0.0.0:8402","models":1}
```

(The smoke script's health probe used `curl -f`, which counts the server's
in-registration `503` as a failure — see the diagnostic window for what the
endpoint actually returned.)

## Diagnostic window (bounded 600 s re-observation, `work/diag_arm_fp4.sh`)

The server was up, listening, and explicitly reporting in-registration state the
whole time:

- `/health` for every 20 s sample: **HTTP 503**
  `{"error":{"message":"No model is ready for HTTP inference. See /v1/status.","type":"loom_route_error"}}`
- listener on :8402 = 1 (bound at startup; the `ready` event fires at bind,
  `models:1` in the log line — registration runs on workers afterwards)
- **process CPU: 82 CPU-seconds consumed in the first ~20 s, then completely flat
  at 00:01:22 for the remaining 9.7 minutes** (ps `time=` column: `00:01:22` at
  t=20 s and at t=601 s; `%cpu` decays 411 → 13.7 purely as the lifetime average).
  A compilation in progress spends CPU; this registration is blocked, not slow.
- serve log: single line `{"event":"ready","address":"0.0.0.0:8402","models":1}`,
  zero error/warning lines.
- no health by window end → smoke killed, production restored within 14 s,
  verify generate rc=0 on `inkling-apu-pool64-d3-rebased`.

### Ruled out

- **Stale cache/lock from the killed smoke instances:** `/home/austinsr/.cache/loom`
  holds 3 files (24 K), all dated Dec 2–3, none modified after 10:40; no `*.lock`
  under the home tree modified today. The killed first-smoke instance left no
  artifact.
- **Device held by another instance:** phase-1 check (no `loom-serve` process
  after unit stop) passed in both windows; the production (fp8) unit restarted
  healthy immediately after each fp4 window.
- **Toolchain/deck:** the control arm (same toolchain, same deck geometry, same
  procedure) registered in 12 s and generated (smoke-fp8.md).

## Interpretation

Two independent bounded windows, same deterministic signature: the fp4 arm's
serve-time registration burns ~82 CPU-s (consistent with compiling/linking the
module) and then blocks at zero CPU before the model reports ready. The hang is
specific to the fp4 program (`54d9c836…` + capture patch) at serve time: the
identical procedure registers the fp8 control arm in 12 s and production
re-registers cleanly between the fp4 windows. This is the first serve-time
registration of this program — the fp4v lane compiled four of its kernels
root-only and ran static L1 gates, never a full serve registration.

Per the task's step-5 rule ("The smoke is 3 min bounded; a failure is a stop —
a compile failure, a registration failure, a hang — paste it"), the lane stops
here. The 184k KL arm is not run, per the task's opening rule.

## Post-stop state (verified)

`loom-serve-apu` active (MainPID 1219275, started 11:07:44, NRestarts=0),
`loom-pool-guard-apu` active, `/health` ok, no loose `loom-serve` process,
no gpu/amdgpu/kfd lines in dmesg, 16-token verify generate rc=0 on the
production model.

Staged artifacts kept on the APU for follow-up investigation:
`/home/austinsr/models/Inkling-apu-smoke-arm-fp4/` (incl. `diag-arm-fp4.log`,
`smoke-serve.log`), `/home/austinsr/models/Inkling-apu-smoke-arm-fp8/`,
`/home/austinsr/loom-decks/inkling-apu-smoke-arm-fp{4,8}.json`.
