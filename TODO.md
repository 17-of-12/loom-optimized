# TODO — loom-optimized

> Superseded for active optimization planning by `/home/user/projects/loom-optimized/TODO_CAMPAIGN.md`.
> Keep this file as historical context only; do not add active bundles here.

Ordered by what unblocks the most, not by size. Every item names its evidence so the next session does
not re-derive it. Anything not on this list is in `ROADMAP.md` (direction) or `docs/` (findings).

## Now — no card needed

**1. Outcome instrument (`docs/INSTRUMENT.md`) — SKELETON BUILT 2026-11-29.** `instrument/` now holds a
scorer with named errors and a `--selftest`, 16 seed tasks (6 repair, 6 lean, 4 retrieval), known-good
references kept out of the prompts, base-ignorance screening with a stop rule, and a paired bootstrap
with a pre-registered margin. `python3 instrument/score.py --selftest` → 10 pass, 6 skip
(`LEAN_BINARY_MISSING`), 0 fail. Remaining: grow to 60-100 tasks, add the depth axis (32K/124K), and a
runner that drives the deployed service. The lean family has never executed against a real binary. Design borrowed from the engram-transplant project's
PopQA probe: base-ignorance screening, several prompt templates per item, whole-string exact match,
frequency terciles, paired bootstrap with a frozen analyzer, margins pre-registered before the run.
Until this exists, int8 KV, LoopCD and any table swap are unfalsifiable — the current instrument is 12
coding tasks at 11/12 on both arms (`docs/FP8-RESULTS.md:220` says so). **Blocking for items 4 and 5.**

**2. Probe harness with separation built in.** Three measurement artifacts on 2026-11-29 came from the
same defect: a probe that could not demonstrate the thing it claimed.
`tools/c2/capwin-20261129/NOTES.md` records all three — HTTP 200 accepted as residency, four
"concurrent" requests with different prefixes, and a 15 s threshold that could not separate a 12.6 s
cold prefill from a hit. The harness must (a) confirm residency by model count, (b) prove warm-versus-
cold separation in the same run before reporting either, (c) print the configuration in the output.

**3. Session residency test** — the item most likely to change how the deployment feels. My probes never
sent `X-Loom-Session`; our own `tools/c2/engine-probes/probe_prefix_reuse.py:108` does. One session,
two turns, confirm the warm path; then two, then four, watching `/v1/models` after each. The earlier
four-session attempt knocked the model out of residency and nobody knows why.

**4. `X-Loom-Session` in the serving client** — server needs nothing; the harness that drives
loom-serve must send a stable per-agent id. Code change now, test with item 3 when the card is free.

**5. int8 KV economics, offline.** Model the 8-bit exponent block scale at 4 × 196,608 and 4 ×
393,216 (16,896 B/token against 17,408 for an f16 scale). Write the acceptance criterion *before*
measuring: int8 replaces e4m3 only if the instrument shows fp8 degradation at depth greater than X.

## Next — needs the card

**6. Prefix-cache ladder under load** — the earlier rollback claimed cap 8 could not become resident;
it becomes resident and serves in 5 s, so that rollback needs re-testing under load, not under a probe.

**7. Long-context instrument run** — the same suite at 32K and 124K, to answer whether fp8 costs anything
at depth. If it does not, item 5 ships nothing, which is the outcome most likely to save a week.

## Strix Halo arm (`docs/STRIX-HALO.md`)

**8. ~~Resolve the arch-scoped twins~~ — DONE 2026-11-29.** `@rdna3` = `gfx11-generic`, gfx1151 is a
member, and the rdna3 kernels are *unsuffixed* (`@g_ink_attention_flash2_ts2`), which is why my
`_rdna3`-suffixed root failed. All 15 compile for gfx1151 (260,456 B), `.text` byte-identical across
gfx1151/gfx11-generic/gfx1100. No new twins needed; see `docs/STRIX-HALO.md`.

**9. ~~gfx1151 emulator config~~ — DONE 2026-11-29.** rocjitsu ships `configs/gfx1151.json` and models RDNA 3.5
with a full execution backend. A plugin preset plus a mirrored run script ran two kernels byte-exactly
(`arch=gfx1151`, outputs identical across reruns). Caveat: Loom emits ELF MACH `0x4a`, absent from
rocjitsu's tables, which is irrelevant on the standalone path because ROCR enforces MACH. The Strix Halo
arm is now L1-capable without hardware. Detail in `docs/STRIX-HALO.md`. `rocjitsu` ships only a gfx1201 preset. Without a gfx1151 config the L1
rung of the ladder is unavailable and the arm stops at compile.

**10. Roofline prediction** before any machine is touched: 17 GB of weights against ~256 GB/s is ~66 ms
per token at batch 1, so the Strix proposition is capacity, not speed.

## Investigate before spending a week

**11. ~~Why is speculation off?~~ — answered 2026-11-29.** It was measured, not overlooked:
`docs/FP8-RESULTS.md:622-643` — acceptance 0.53 (depth 1) → 1.15 (depth 4), decode +5 % at depth 1,
+3.6 % at 2, **regression at 4**, and `draft_depth=2 + continuation_epochs=2` crashes the server with no
log line. The drafter ships inline (~0.65 GB of weights) and its KV is f16 at 4 KiB/token pre-committed
against the pool. Verdict on record: leave it at 0. Residual question for a future arm: whether ~5 %
still holds under the current sampler (top_k 20), one clean arm at depth 1 reading
`/metrics draft_accepted_inputs`.

**12. LoopCD — read the other engines first.** `arXiv:2610.02185`, official `byeonghoyu/LoopCD`, oMLX PR
#5640 merged **off by default**. The question is not "can we implement it" (the loop is unrolled IR and
`h2`/`h3` are adjacent SSA values) but "why is it off by default in the engine that shipped it".

**0. Record findings in `FINDINGS.md` as they are made.** One entry per fact, newest first, with provenance
and a pointer to the document holding the detail. Corrections are appended, never edited away — three entries
there exist only because an earlier one was wrong.

## Method rules earned the hard way (2026-11-29)

- A variant deploy doc must exist before the drop-in points at it; a missing doc crash-loops the service.
- Trap `EXIT INT TERM`, not `EXIT`. An outer `timeout` kills the script before an EXIT-only handler runs,
  which is how production was left down for seven minutes.
- Generate `SHA256SUMS` from the filesystem only after checking every entry is tracked by git: a
  `.gitignore` hid a 6 MB program from v0.2.0 while every local check passed.
- A historical patcher gets its own path and hash assertion. A warning in prose is not a pin.
- Before quoting any figure, name the arm it came from. Three of today's errors were labels, not numbers.
