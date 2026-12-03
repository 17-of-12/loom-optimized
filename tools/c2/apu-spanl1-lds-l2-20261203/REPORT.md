# REPORT — apu-spanl1-lds-l2-20261203: L2 token-identity window for the spanl1-lds (arm B) deploy

**Host:** strix-play (192.168.6.143, gfx1151 Strix Halo), `loom-serve-apu.service` +
`loom-pool-guard-apu.service`, port 8402, `--memory_bytes=64gib`.
**Window:** 2026-12-03 21:58 → 23:25 UTC. Protocol pre-registered in `PLAN.md` before any
graded request. Data: `data/` under this directory; on the box
`$HOME/apu-spanl1-lds-l2-20261203/`.

## Verdict

- **L2 token-identity: NOT-CLEAN — 8/21 exact match.** 2k depth: 7/7 identical (content +
  reasoning, including the A-vs-A control). 32k: 0/7. 180k: 1/7 (a180k).
- **Per the pre-registered gate ("deploy only if L2 is clean") arm B was NOT deployed.**
  Production remains arm A (`4632583b…`), verified. No production program bytes were ever
  written in this window (the deploy path was never entered).
- **The soak (task item 3) is post-deploy by definition and did not run.**
- **New finding (investigation filed, id `46e5626b`):** greedy (temperature 0) decoding on
  this APU service is **not bit-reproducible at ≥32k context even for the same program and
  same prompt bytes** — demonstrated by the A-vs-A controls and a 3-replicate diagnostic.
  2k is reproducible. Only the `reasoning` channel ever diverges (always in the first
  ~35–70 reasoning tokens); the `content` channel (final answers) is **identical across
  arms on all 21/21 rows**, and all 12 standing probes pass on both arms.
- **Consequence:** greedy token identity is not a valid discriminator for this kernel
  change at long context — the within-arm noise floor is the same size and position as the
  A-vs-B difference. This does not evidence a kernel defect; L1 (emulator kernel oracle)
  already passed byte-identical for this pair (`apu-spanl1-lds-20261203/bridge-l1-4sess-diff.json`,
  `max_abs 0.0`), and the valid L2 instrument per `lean-kernel/docs/23-EQUIVALENCE-METRICS.md`
  is the full-vocab KL capture-patched sequence-package route, which this shape cannot
  provide (stated below, not substituted).

## Which rung of docs/23 this is (stated before running, per the task)

docs/23 defines: **L1** kernel oracle (byte-exact) — **already PASSED for this pair** in the
spanl1 window on the Rocjitsu emulator (134/135 kernels byte-identical; the 135th is the
patched kernel's compiled body; `max_abs 0.0`). **L2** = full-vocabulary KL via a
capture-patched *sequence* package + `kl-depth2.py` + `kl-stats.py` (teacher-forced; the
instrument itself is a program variant, so both arms must carry a verified-identical
capture patch). **L3** = perplexity (llama.cpp anchor; cannot execute a Loom package at all).

This window ran **greedy token identity of free-running generations** at 2k/32k/180K plus
the standing probes. That is **between L1 and docs/23's L2**: at temperature 0, identical
logits imply identical argmax tokens, so a token mismatch is *proof* the arms diverged —
but docs/23 explicitly says "Never compare two free-running generations" and "Do not
compare raw text outputs as a quality metric", which this window's result now shows to be
right on this platform (free-running greedy is not even self-reproducible at ≥32k). The
docs/23 **L2 KL rung is not provided by this shape**: loom-serve exposes no logits channel,
and the only route (capture-patched sequence package, per docs/23) requires building a
program variant of *both* arms with a verified-identical capture patch — out of scope
here, and docs/23 notes it has never been applied to a kernel variant. Per the task's
instruction, I state the rung rather than invent a substitute: **this pair is L1-passed,
token-identity-checked (clean at 2k, uninterpretable at 32k/180k for the reason above),
and not yet L2-KL-tested.** It is an *untested-for-bundle* change per docs/23's promotion
rule, and it was not deployed.

## L2 results (greedy, temperature 0, max_tokens 256, one request at a time)

Prompts: 12 main (pool64 generator, measured to 1,996/31,996/179,996 tokens at 2k/32k/180k)
+ 6 standing probes (needle `GOLDEN-HERON-4471` and 17×23 at each depth) + 3 A-vs-A
controls (first main prompt re-sent with exact bytes at each depth). Prompt sha256
identical across arms on all 21 rows (verified in `data/L2-DIFF.json`). Full table with
hashes: `data/L2-DIFF.txt`; machine-readable: `data/L2-DIFF.json`.

| key | depth | kind | A output sha256 | B output sha256 | match |
|---|---|---|---|---|---|
| m2k-s31 | 2k | main | `8f21054b81b1dd445131d24c1b53b7b1a48414c0…` | `8f21054b81b1dd445131d24c1b53b7b1a48414c0…` | **MATCH** |
| m2k-s32 | 2k | main | `50117f41bc2257c3cefbed172ab4c3d68f27041e…` | `50117f41bc2257c3cefbed172ab4c3d68f27041e…` | **MATCH** |
| m2k-s33 | 2k | main | `599056092102143d315be909a02111ea047ac8b0…` | `599056092102143d315be909a02111ea047ac8b0…` | **MATCH** |
| m2k-s34 | 2k | main | `5d79dfc156ce96121bc950fa4145fab4f85fc056…` | `5d79dfc156ce96121bc950fa4145fab4f85fc056…` | **MATCH** |
| n2k | 2k | needle | `9aab912e1cd7ea381f94e6c30213ac03667f6cbc…` | `9aab912e1cd7ea381f94e6c30213ac03667f6cbc…` | **MATCH** |
| a2k | 2k | arith | `aa0dc2920e605d2ebdbfc5c5bffd70c982a96f11…` | `aa0dc2920e605d2ebdbfc5c5bffd70c982a96f11…` | **MATCH** |
| c2k | 2k | A-vs-A ctrl | `8f21054b81b1dd445131d24c1b53b7b1a48414c0…` | `8f21054b81b1dd445131d24c1b53b7b1a48414c0…` | **MATCH** |
| m32k-s41 | 32k | main | `887033c8c55bd5ab490f7a2152cde62e858c63d6…` | `38f69e44012fed9d9f3eebaae142d72697791906…` | MISMATCH |
| m32k-s42 | 32k | main | `12e13ffd542813062f1820b3c91795149e7cc4a4…` | `fc52f9963fed258dfa89ef3b9484ca166746e15e…` | MISMATCH |
| m32k-s43 | 32k | main | `a1103765feff02df58f23d1e55dd7e2be00cb359…` | `7395c4db233c35ffa650d64568ad6aecc2f3c80a…` | MISMATCH |
| m32k-s44 | 32k | main | `3d8336c26c697b9ea98e1be33da7277f7591513a…` | `1d755fe760dcae76c3e54d4de30dc4cb8f56c30e…` | MISMATCH |
| n32k | 32k | needle | `d7c6027564a91fe3635ab6b891eb53ac09e18317…` | `b91bd8a6feb488d269a8d5bd53eecdf51c609d66…` | MISMATCH |
| a32k | 32k | arith | `76f14ee356f79eec79ad1aca9facd5fb5ee12423…` | `cd765dfbe9547ea639c8adb70ad400fb1451e230…` | MISMATCH |
| c32k | 32k | A-vs-A ctrl | `bb8813472d95e914ff4739326be5a174908ff239…` | `89264b91e0a50059c87a2e7191187d12dbe7e7e8…` | MISMATCH |
| m180k-s51 | 180k | main | `1fd0307ecb21d6b6a4b4d23e6fa55b7feb9f2168…` | `a06dcf307eac67ee08f4af6cb1e4ba735cf12777…` | MISMATCH |
| m180k-s52 | 180k | main | `2fde0e537016688295f906a1080756003a7fd3ab…` | `f518e231bd49921e8bf316187f6cbcfc4dcb9d00…` | MISMATCH |
| m180k-s53 | 180k | main | `f518e231bd49921e8bf316187f6cbcfc4dcb9d00…` | `3f46e66b2e9f5637fbb759014cbfd71e79d16ccf…` | MISMATCH |
| m180k-s54 | 180k | main | `f518e231bd49921e8bf316187f6cbcfc4dcb9d00…` | `78b3a9a7b25551fdd9f224caeb4bd96ee7a7d43a…` | MISMATCH |
| n180k | 180k | needle | `b22816836a644c58a32a8d6e44096fcc6769684b…` | `74a3d88afc3e79fdb3a7b282fb83cfc1c0f5a3a5…` | MISMATCH |
| a180k | 180k | arith | `932c71b76c29f4e11fbcf48db1bf1486b6fc9339…` | `932c71b76c29f4e11fbcf48db1bf1486b6fc9339…` | **MATCH** |
| c180k | 180k | A-vs-A ctrl | `56b5eb06818dab48ab070b6dc343902fd572d766…` | `b858ee0404605c899ec994b1cfebcd24745e03cd…` | MISMATCH |

(sha256 = `content + "\n===REASONING===\n" + reasoning`; full 64-char values in
`data/L2-DIFF.txt`.)

**Mismatches: first divergence and continuations.** Every one of the 13 mismatches diverges
in the **`reasoning` channel only** — the `content` channel (final answer) is byte-identical
on all 21 rows, including every counting task and every probe answer. First divergences
(reasoning char index, ≈ token position, both continuations at the split, 120-char view):

- m32k-s41 @ char 126 (~tok 37) — A: `hrough 400 in words, one per line, nothing else. This is a straightforward task. The log is irrelevant (they explicitly say ignore it)…` / B: `o 400 in words, one per line, nothing else. This is a straightforward task. I need to be careful to produce exactly 400 lines…`
- m32k-s42 @ char 367 (~tok 93) — A: `1 one\n2 two\n3 three…` (starts counting) / B: `Numbers 1-20:\n1 one\n2 two…` (counts with a header)
- m32k-s43 @ char 405 (~tok 105) — A: `carefully.\n\n1 one\n2 two…` / B: `1-400.\n\nOne per line. Nothing else.…`
- m32k-s44 @ char 228 (~tok 60) — A: ` (they explicitly say ignore it)…` / B: `; I should ignore it.…`
- n32k @ char 568 (~tok 146) — A: ` asks what was the needle. The needle string is given in the first sentence…` / B: `: "What was the needle? Reply with exactly the needle string and nothing else."…` (both answer `GOLDEN-HERON-4471`)
- a32k @ char 506 (~tok 149) — A: `" twice. The last line is the operative request. I should reply with only the number: 391.…` / B: `." twice. The last line is the actual task. I should reply with only the number: 391.…` (both answer 391)
- c32k @ char 126 (~tok 37) — same split as m32k-s41
- m180k-s51 @ char 202 (~tok 56) — A: `The log is irrelevant; I should ignore it…` / B: `I should not be distracted by the log…`
- m180k-s52 @ char 286 (~tok 77), m180k-s53 @ char 260 (~tok 71), m180k-s54 @ char 286 (~tok 77) — same character (generic preamble before the identical counting content)
- n180k @ char 591 (~tok 154) — A: `should be the needle string: GOLDEN-HERON-4471.…` / B: `is the needle string: GOLDEN-HERON-4471.…` (both answer the needle)
- c180k @ char 126 (~tok 37)

All continuations after the split are semantically the same task execution (preamble
wording, then the identical 400-word count or the identical probe answer); no row shows a
wrong answer, a truncation, or a loop on either arm. Full 200-char continuations per row:
`data/L2-DIFF.txt`.

**Standing probes (per arm, per depth):** needle found 6/6 on both arms; 17×23 → `391`
correct 6/6 on both arms (content or reasoning). 12/12 pass.

## Why the mismatches do not gate on the kernel (controls + noise floor)

The pre-registered rule (PLAN.md): if an A-vs-A control is not token-identical to its twin,
the A-vs-B verdict at that depth is **UNINTERPRETABLE**, not clean. Both long-context
controls failed, and the follow-up diagnostic pins down why:

| comparison (same program, same prompt bytes, greedy, sequential) | result |
|---|---|
| 2k: arm A m vs c (both fresh, cached=0) | **identical** |
| 2k: arm B m vs c | **identical** |
| 32k: arm A m vs c (c fresh, cached=0) | diverge @ reasoning char 207 |
| 32k: arm B m vs c (c fresh, cached=0) | diverge @ reasoning char 180 |
| 180k: arm A m vs c (c cached=4096) | diverge @ reasoning char 126 |
| 180k: arm B m vs c (c cached=4096) | diverge @ reasoning char 240 |
| 32k diagnostic: 3 fresh replicates (arm A, live) | **3 distinct outputs; all 3 pairs diverge @ chars 126–177**, incl. a pair where BOTH hit the prefix cache (cached=28672 each) |
| 180k diagnostic: 2 replicates (arm A, live; fresh vs cached=176128) | **byte-identical**; the fresh output exactly reproduces the original run's m180k-s51 (`f518e231…`) |

So the within-arm (same program) noise floor at 32k is **non-zero and robust** (3/3
divergent pairs), of the same size and position as the A-vs-B difference (chars 126–568).
Token identity at ≥32k on this service cannot distinguish "kernel-induced divergence" from
"platform non-determinism"; at 2k it is a clean instrument and the arms are identical. The
180k pair being identical in the diagnostic (after the 32k triple-divergence) shows the
non-determinism is real but not total — the content channel is stable, the early reasoning
is not. (Hypotheses on the mechanism — fp8 KV on cache-store, non-deterministic span-split
reduction, pool compaction — are in the filed investigation; not established here.)

## Deployment decision

Pre-registered gate (task item 2 + PLAN.md): deploy arm B **only if** L2 is clean
(18/18 graded match + prompt identity + 3/3 A-vs-A controls). Result: 8/21, controls
failed at 32k/180k → **gate not met → arm B not deployed; no backup/install/restart of the
production program occurred.** The deploy tooling (`deploy_b.sh`: timestamped backup with
sha256 sidecar, atomic `.new`+`mv`, serve, verify, trap rollback) is in place and
committed for a future window, but was never executed.

## Soak

Task item 3 is post-deploy ("after deploy, run the project-standard soak … on arm B").
With no deploy, **the soak did not run**; there is no arm-B production state to soak. The
soak tooling (`soak.sh`, two four-session 192K rounds, pre-registered criteria S1–S6 in
PLAN.md) is committed for the deploy window.

## Final production state (read back from the box, 2026-12-03 23:23 UTC)

```
verify[A]: PASS
  program=4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef  (arm A, unchanged)
  size=5855509  reg=ready  391=True  readyz=200
  holders=[{'pid': 424153, 'cmd': 'loom-serve'}]  main_pid=424153   (device held only by the unit)
/v1/models: non-empty — "inkling-apu-pool64" (reasoning: true, supported_reasoning_levels present)
391 probe (fresh, temp 0): '391'
sha256sum $HOME/models/Inkling-attnv2-pool64/program/llm.loom        = 4632583b… (arm A)
sha256sum $HOME/models/Inkling-attnv2-pool64-spanl1lds/program/llm.loom = bbd1589a… (arm B package, untouched)
systemctl is-active loom-serve-apu loom-pool-guard-apu: active active
```

## Files

- `PLAN.md` — pre-registered protocol (rung statement, prompt set, fit rules, gates, soak
  criteria S1–S6, rollback rule).
- `l2.py` — driver: baseline / preflight / smoke / run / diff / soak / verify.
- `run_l2.sh` — L2 window orchestration (trap restore on any failure).
- `deploy_b.sh` — arm-B deploy (backup + atomic install + verify + trap rollback). **Not executed.**
- `soak.sh` — post-deploy soak runner. **Not executed.**
- `serve_deck.sh` — byte-identical copy of the pool64 serve/restore tool (sha `2093c0f8…`).
- `noise_floor.py` — post-hoc diagnostic (32k triple + 180k pair replicates).
- `data/` — `l2-A.jsonl`, `l2-B.jsonl` (21 rows each: full text, hashes, timing, usage,
  probe results), `prompts-A.json` / `prompts-B.json` (fitted prompt texts + all tokenize
  probes), `L2-DIFF.json` / `L2-DIFF.txt` (the table above with full hashes and
  continuations), `noise-floor.json` (diagnostic), `records.jsonl` (baseline, prefights,
  verify blocks), `run.log`, `baseline.json`.

## Re-derivation

`l2.py --phase diff` recomputes `L2-DIFF.{json,txt}` from the two jsonl files only (plus
the live tokenizer for divergence token positions). The noise-floor summary is
`data/noise-floor.json`. Nothing here depends on service state except the diff's
token-position calls and the verify/preflight phases.
