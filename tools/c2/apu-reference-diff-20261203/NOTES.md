# APU reference-diff window — 2026-12-03/04

One window sequence on `strix-play` (128 GB Strix Halo, hrx-loom 0.3.0, one
`loom-serve` resident at a time, port 8402): preflight, fetch the published
reference package, five workloads on it, the identical five on our package
(arm A, unchanged deck), a 4 × ~261k capacity test at 262,144 context on our
package, then production restored. All switches via `serve_deck.sh` (verifies
registration + a `391` completion). Raw artifacts in `results/`; drivers
`five.py`, `prefill_cold.py`, `cap262.py`.

## Preflight
- `df -h $HOME`: `/dev/root 1.8T, 557G used, 1.3T avail (31%)` — above the 45 GiB floor.
- RAM: 124 GiB total, 89 GiB available. Both units active before the window.
- Download plan: reference package 18.6 GiB (text 17,617,827,840 B + dspark drafter 390,348,672 B + mmproj 639,347,520 B) plus program files, into `$HOME/models/Inkling-2-Mini-Swift-loom`; nothing of the user's deleted.

## Reference package (`datayoda/Inkling-2-Mini-Swift-loom`)
Fetched 16/16 with `loom-fetch` into `$HOME/models/` (first pip-installing
`huggingface_hub` into the `$HOME/loom03` venv — provider wheel only, `loom-serve` binary untouched). Verified against the card:
- `program/llm.loom` sha256 `a0c2d09a893c…dc1fc5`; `model.json` sha256 `9d53380e…d11411`;
  weight sizes exactly as the card states (17,617,827,840 / 390,348,672 / 639,347,520 B).
- Preset (`model.json` chat): rows 4, context_capacity 262144, prefill_capacity 4096,
  max_tokens 8192, draft_depth 3 (adaptive DSpark).
- Registered and served on our box: ready 12 s, ctx 262144, 0 compile errors
  (289 commands / 4642 kernels), 64 GiB pool, `391` probe passed.

## Five workloads (same window, same box, same prompts and sampling)
Method: prompts fitted to measured `/tokenize` counts (±0.1 %); sampling T=1.0
top_p=1.0 top_k=20 min_p=0; 3 reps (medians) short rows, one-shot deep; thinking
off via `reasoning_effort=none` (a short reasoning preamble is still emitted:
ref 81 chars, armA 129 in the probe). Prefill rows re-measured cold: the deck's
prefix cache served later reps of a repeated prompt (8,192 tokens cached at 11.5k,
TTFT 4.88 s → 1.50 s), so `prefill_cold.py` re-ran each size with three unique
prompt texts (unique seeds; all reps `cached_tokens: 0`). Card column = the card's
own published numbers (its box).

| Workload (measured tokens) | Card (theirs) | Reference, our box | arm A (ours) |
|---|---|---|---|
| warm decode, 192 gen (prompt 496; usage 536/192/728) | 89.9 tok/s | **60.4** tok/s, TTFT 0.34 s | **41.4** tok/s, TTFT 0.45 s |
| decode @ 2.9k (2,896; usage 2911/192/3103) | 57.9 tok/s | **62.5** tok/s, TTFT 1.25 s | **39.6** tok/s, TTFT 1.80 s |
| prefill 2.9k, cold (2,896; usage 2911/8/2919) | 2,059 tok/s | **2,354** tok/s, TTFT 1.24 s | **1,622** tok/s, TTFT 1.80 s |
| prefill 11.5k, cold (11,496; usage 11511/8/11519) | 2,114 tok/s | **2,360** tok/s, TTFT 4.88 s | **1,591** tok/s, TTFT 7.24 s |
| deep 126,852 (126,846; usage 126859/128/126987) | 1,434 prefill / 31.3 dec / 88.5 s TTFT | **1,599** prefill / **37.0** dec / **79.3 s** TTFT | **907** prefill / **27.4** dec / **139.8 s** TTFT |

Server-reported draft acceptance: **not exposed** on this 0.3.0 build — no
draft/spec/accept keys in `/v1/status`, no draft counters among the 72 `/metrics`
families; `usage` carries only prompt/completion/total/cached.

## Capacity test (our package, 262,144 context, 4 rows, 64 GiB pool)
Deck `inkling-apu-cap262` (context_capacity 262144, rows 4, max_tokens 64,
`--memory_bytes=64gib`) served our package: ready 6 s, ctx 262144, 0 compile
errors (92 commands / 1587 kernels), `391` passed — the patched program compiles
at 262k. Four concurrent requests at measured 260,986–261,011 prompt tokens:
- **Admission: 4/4, zero refusals, zero queued** (all four active simultaneously).
- Per-request: TTFT 2142.35 / 2142.58 / 2142.81 / 2142.81 s;
  walls **2156.88 / 2157.08 / 2157.21 / 2157.21 s** (~35 min 57 s each,
  near-serialized); usage 261011/64 and 260986/64 per row.
- Pool at peak (2 s sampler in `results/samples-peak.csv`, 1079 samples):
  retained committed/peak **41,745,469,440 B (38.9 GiB)**, cached 41,115,648 B,
  reserved 96,109,682,688 B, limit 68,719,476,736 B (64 GiB); components
  parameters 17,384,951,808 B, storage 151,445,504 B, workspace 4,965,941,248 B,
  retained 41,745,469,440 B — 60 GiB of 64 committed. Admission charge
  41,007,271,936 B (38.2 GiB for 1,043,994 input tokens ≈ 39,278 B/token — ~2×
  the 19.2 KiB fp8-KV figure; matches the pool64 window's finding that the
  elastic pool charge is not KV bytes). Their card's 30.89 GiB committed
  matches 4×262,144×~30.9 KiB f16 KV.

## Restore
`serve_deck.sh` back to `$HOME/loom-decks/inkling-apu-pool64.json` (inkling-apu-pool64,
64 GiB, tag refdiff-restore): ready 6 s, `391` passed, then verified:
- program sha256 `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef` (5,855,509 B)
  matches; `/v1/models`: `inkling-apu-pool64`, context_length 196608, registration `ready`.
- `/dev/kfd` held only by the unit's MainPID (434712, `loom-serve`); both units
  active; ExecStart byte-identical to the pre-window snapshot
  (`results/unit-snapshot-pre.txt`).
- Left in place (inert): reference package in
  `$HOME/models/Inkling-2-Mini-Swift-loom` (~18 GiB) and the two test decks in
  `$HOME/loom-decks/`.

## What this tells us
1. **The card is reproducible on this box.** Served here, the reference lands
   within ~10–15 % of its published numbers (prefill 2,059/2,114 → 2,354/2,360;
   deep TTFT 88.5 → 79.3 s; deep decode 31.3 → 37.0). Outlier: headline warm
   decode 60.4 here vs 89.9 on the card — the reference's own effective rate on
   our prompt distribution, not a box gap (its 2.9k column beats the card:
   62.5 vs 57.9). Draft acceptance (37.6–51.8 % per the card) varies with text
   and the server does not expose the counter.
2. **Package gap, same box, same window: ~1.45–1.58×.** Reference vs arm A:
   warm decode 60.4/41.4 = 1.46×, 2.9k decode 62.5/39.6 = 1.58×, deep decode
   37.0/27.4 = 1.35×, prefill 2,354/1,622 = 1.45× and 2,360/1,591 = 1.48×,
   deep prefill 1,599/907 = 1.76×. Theirs: nvfp4-q8 text, f16 KV, DSpark draft
   depth 3; ours: fp8 KV, draft_depth 0. Draft acceptance accounts for part of
   the decode gap; the prefill gap is engine/quant.
3. **262k is solved on our package.** 4 × ~261k fits the 64 GiB pool (38.9 +
   16.2 + 4.6 + 0.15 GiB = 60 GiB committed at peak), the patched program
   compiles at 262,144 with zero errors, all four rows are admitted and finish.
   The constraint at 262k is time, not memory: ~36 min per row of prefill.
4. The 126k row on our box (139.8 s TTFT, 907 tok/s) is the first short-of-192k
   context measurement for arm A, filling the gap noted in the task facts.

## Friction
Unclear directions: none.
Surprising defaults: the deck's `prefix_cache_capacity: 8` silently cached
repeated prompt text (8,192 tokens at 11.5k) — a "3-rep median" must re-measure
cold; loom-serve kept four rows active 300+ s after their clients were killed.
Missing tooling: `huggingface_hub` absent from the `$HOME/loom03` venv (pip
wheel only, no service touched); `rocm-smi` not installed (used
`/sys/class/drm/card*/device/gpu_busy_percent`).

Window commits: skeleton 66ca497, results 2953a2d (this file).
