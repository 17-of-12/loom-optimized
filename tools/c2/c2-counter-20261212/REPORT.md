# C2 counter — portable form for the per-command-zero counter (2026-12-12)

Task (L3): C2's counter has no portable form. Either find one, or close the direction with the
evidence. ~4 h, NO card.

## Verdict

**A portable form exists and is already built, rehearsed, and load-proven: a zero-init kernel
launch (mechanism b2, the dispatch-boundary form of d). C2 is runnable again; the speed question
reopens.** The v1 failure was a property of the chosen op (`buffer.alloca.init`), not of the
question. No card time was spent by this lane: build + all five compile checks re-run on the repo
host, rehearsal receipts verified by read-only SSH readback of strix-play, handoff prepared in
`HANDOFF.md` on top of the committed pre-registration `tools/c2/c2-register-20261211/
APU-WINDOW-PREREG-v2.md` (e8cd317).

**Arm-B program sha256 (the pin): `3e9165f75fe23f0aa59e6163df7a2d80f5b66d0563bc93adb23bab2dd56002dc`**
(107,477 lines; supersedes v1 `b3690433…`, which the 2026-12-12 window served and that failed).

## The constraint (pasted)

Live failure (window record, `work/results-window/rounds.jsonl`, arm-B serve):

```
"loom": {"registration": "failed",
         "error": {"code": 12,
                   "message": "source operation `buffer.alloca.init` is not representable in a portable command schedule"}}
```

Engine source (v0.3.0 = `/home/austinsr/prefix-src/hrx` @ tag v0.3.0, the box's SDK). The portable
command schedule admits exactly these command-level ops (`schedule.c`,
`loom_cmd_schedule_source_action`): `command.timestamp`, `kernel.launch` (pipeline launch),
`kernel.dispatch` (for external `kernel.entry.decl` — in-program defs use `kernel.launch`),
`buffer.alloca` (allocation — transient slab, no payload), serial/concurrent composition,
terminators, and regionless PURE|TERMINATOR leaves (metadata feeders only). Anything else returns
`IREE_STATUS_UNIMPLEMENTED` with the text above. `buffer.alloca.init` has no op-table case, and
the command-program pipeline (`program_plan.c`: canonicalize, cse, unroll-scf-for,
inline-callables, canonicalize, licm, cse, symbol-dce) never runs `materialize-buffer-constants`
— that pass exists and runs in the **kernel** pipeline only (`pipeline.c:820`), which is why v1
compiled (0 errors, 948 kernels) and still failed to load. The command allocation ABI
(`transients.c`) carries ranges/alignment only — no initializer payload — and the runtime command
program never memsets the transient slab, so the host cannot zero it either.

## Mechanism table (every form the schedule supports for a per-command-zero counter)

| # | mechanism | representable? | cost |
|---|-----------|----------------|------|
| a | host-zeroed buffer per command (ABI) | **No.** `alloca.init` unrepresentable (code 12, the v1 error); no payload field in `transients.c`; no runtime slab init. Needs a new command ABI + cmd-pipeline materialize + runtime init → engine rebuild + SDK redeploy while the window is pinned to the box's 0.3.0 | engine change; out of scope |
| b1 | counter in the region the program already resets, zeroed at command entry by an inline `view.store`/`buffer.fill`/`buffer.store_i8` | **No.** Those are impure memory ops (`LOOM_TRAIT_PURE` requires no memory effects; `view.store` carries memory flags); the regionless-leaf escape hatch admits only PURE leaves → same UNIMPLEMENTED path | — |
| **b2** | **same counter, zeroed at command entry by a `kernel.launch` of a tiny zero kernel (unconditional, before the first merged launch)** | **Yes.** `kernel.launch` is a first-class schedule op; program order on the same queue → completes before the first merged dispatch; the dispatch boundary gives the visibility the merged kernel's own end-of-run self-reset already relies on. Runs on every execution, so it covers the first execution after registration (the self-reset has no prior run to lean on) | +1 kernel def (1 WG × 64 thr, 0 B scratch), +2 launches per command execution (one each in `@llm_advance`/`@llm_verify`, a 256-B write); **zero new allocations** — the per-execution scratch set is byte-identical to base (stronger than v1) |
| c | generation/epoch tag compared against a value the command carries, no reset | **No (in this program, without an SDK change).** The command launch args carry no per-execution sequence number (they are the same SSA values every execution; `command.timestamp` is wall-clock, not a run counter) — a host-injected epoch is an ABI change. The only in-kernel variant (aggregator reads a base at spin start) races: the aggregator WG runs concurrently with the token WGs, so its base read can land mid-increment and the spin (`!= tokens`) never terminates. Any non-racing base read at command start degenerates into b2. It would also replace the L1-verified merged kernel (new sha + new L1 bridge) | SDK/host change, or b2 in disguise + re-verification |
| d | two-phase kernel where the dispatch boundary itself resets state | **Only as the leading form of b2.** The only dispatch-boundary reset is one at the END of a preceding dispatch; that misses the first execution (fresh slab, no prior run) and duplicates the reset the merged kernel already performs at end-of-run, so it still needs b2's leading zero launch. An intra-dispatch reset phase is impossible (WGs of one dispatch are concurrent). | ≥ b2, weaker alone |

Cheapest representable mechanism: **b2** — which is what arm-B v2 is.

## Build of the chosen candidate (re-verified by this lane, repo host)

- `build_armb_v2.py` re-run: all post-build checks PASS; **reproduced sha
  `3e9165f7…` byte-identical** to the committed program (`cmp` clean).
- SDK 0.3.0 `loom-compile --target=amdgpu:gfx1151`: merged root RC=0 / 13,304 B; zero-kernel root
  RC=0 / 9,176 B; base control RC=0 / 9,192 B; negative control A (zero-launch annotation
  broken) RC=1 `TYPE/001` at 65003:57+84419:57; negative control B (undefined SSA in the zero
  body) RC=1 `PARSE/001` at 63473:22 — every value matches `records/armB-v2-build.json`.
- Content audit: 0 `alloca.init`; 2 plain `%cnt256` allocas byte-identical to base (lines 65002/
  84418); zero-init launches at 65003/84419, each after its allocation, `%c1` in scope, each
  before the first merged launch (65406/84804; 48 merged launches per command); v1→v2 diff is
  exactly the documented delta (+13-line zero def, 2× alloca.init→plain, +2 launches).
  Details: `records/verify-v2-20261212.json`.

## Load proof (rehearsal receipts, read-only readback)

The treatment-deck rehearsal ran on strix-play 2026-12-12 02:54Z–03:00Z (before any re-
registration): v2 staged, `serve_deck.sh … c2v2-rehearsal` → **registration ready in 12 s,
0 compile errors**, completion probe `391`, one full-size round (192,011-token prefill + 64
decode at the window's measurement size, 0 errors, pool peak 27.3 GiB < 64 GiB), production
restored to `c8ab834b…` and ready. Verified against the box by readback: v2 sha in place, v1
backup sha in place, both deploy-backup sets present (02:54:53Z serve / 03:00:32Z restore),
burst artifacts on the box field-for-field equal to `records/armB-v2-rehearsal-burst.json`,
both units active, production `registration: ready`. `records/box-rehearsal-readback-20261212.txt`.

## Handoff (what the bench lane runs)

`HANDOFF.md`: **Step 0 — probe-only rehearsal** (~5 min: pre-checks, serve the treatment deck,
read `/v1/status` expecting `ready` + 0 compile errors, probe `391`, restore + verify) as the
formal load proof, then **Step 1 — the window** with `plan.json` arms.B updated to the v2 census
(96/0/48/96 + `g_cnt256_zero` 2 launches; defs 1/1/1; the 14 dead defs; kernel `8b9a7cba`
verbatim). Gates G1–G4, 16 paired rounds, median ratio ≤ 1.0, restore-on-every-exit: unchanged
from the base pre-registration.

## Friction

- The dispatch arrived while the v2 follow-up (investigation fafa7fcc) was still in flight: its
  four files sat untracked in the main checkout when this lane started, and its commit
  (e8cd317) landed ~2 min after this lane's worktree was cut from HEAD. A dispatch that says
  "build the best candidate" should first check `git log`/the investigation ledger for the
  in-flight candidate, or the two lanes redo the same work (here: partially, and the re-run
  mattered — it independently reproduced the sha and all five compile results).
- `records/armB-v2-build.json` (21:59) references `records/armB-v2-rehearsal-burst.json`
  (22:02) before the latter exists; records should cite only already-committed evidence.
- `serve_deck.sh`'s 900 s poll treats `registration: failed` as "not yet ready" (burns 15 min to
  learn a 5-second fact) — pre-existing, already filed by the window lane; the probe step above
  says to watch the status at ~15 s.

## Pre-existing findings

- The C2 window (2026-12-12) burned 49 min of card time discovering a load failure that a 5-min
  probe-only rehearsal would have caught pre-registration (the window lane's own Friction §7).
  The v2 lane did exactly that before re-registering; this lane's Step 0 re-confirms it.
- c1 never measured an arm B either (`GATE-window-20261211.txt`: FAIL, arm B 0 valid rounds) —
  C2's arm-B deploy failure was the second consecutive unmeasured arm B; an on-device load gate
  is now a standing pre-registration requirement.
- The investigation DB carries the window lane's throwaway row `d04f187b-…` (`probe-delete-me`):
  DELETE needs the live admin key and the repo copy is rejected (401); still outstanding.
- The register's pool-arithmetic formula row (64 GiB/(plane+draft) → 3,355,440) disagrees with
  the live divisor (hybrid-attention 196,608) — already a c2-register panel item; the window used
  the live number.
