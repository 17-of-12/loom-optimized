# REPORT — pool64: the 32 GiB ceiling was a belief, and the APU now runs four 192K sessions

2026-12-03, strix-play (gfx1151, `000000e200000080ae8bb2b429a187f4`, 130,504,352 kB RAM).
Task: decide whether the pool ceiling in the Inkling program can be raised and, if it can, prove
four 192K agent sessions on the APU. Predecessors: `docs/APU-CAPACITY-CEILING-20261203.md` (the
finding), `tools/c2/apu-concurrency-20261203/` (the window that hit the wall), and
`SPEC.md` / `ANALYSIS.md` in this directory (the change and its code-level justification).

**In one line:** the ceiling was an `index.assume` in five kernels that said "this program's pool
is at most 2,097,152 positions" — exactly 32 GiB — and the compiler enforced that belief at
registration; widening it to 4,194,304 with **no change to a single byte of machine code** moves
the served pool to 48 GiB and 64 GiB, and the shape that used to fail with `code 8`
(4 × 191,996) now runs **4/4**.

## 1. What was asked, what was established

| # | question | evidence (file in this directory) | answer |
|---|---|---|---|
| 1 | Why is the bound 2^21 — conservatism, 32-bit arithmetic, or a mirrored constant? | `ANALYSIS.md` | **Conservatism.** 2,097,152 = 32 GiB ÷ 16,384 B/position, written into **five** kernels (the finding counts four); the kernels' own offset arithmetic stays valid to 2^27 positions and `prepare.loom` contains **no** pool bound at all (only `pool != 0`) |
| 2 | Which sites must be patched? | `patch-report-attnv2.txt`, `patch_pool_bound.py` | 5 sites: `llm.loom:20752`, `:21826`, `:23355`, `:23432`, **`:83429`** (`g_ink_kv_prep_store_lv` — not in the finding; patching only the four would still have refused the build) |
| 3 | Does the patched program still work at the **old** size? | `phaseB-serve-32gib.log`, `q-needle-124k.json`, `q-arith-124k.json` | yes — `ready` 9 s, ctx 196,608, 92 commands / 1,587 kernels / **0** errors, pool 34,359,738,368 B (32.000 GiB), `17×23 → 391`, needle at **124,023** measured prompt tokens exact |
| 4 | Does it work at **48 GiB**? | `phaseC-serve-48gib.log`, `q48-needle-124k.json`, `q48-arith-124k.json` | yes — `ready` 6 s, **0** errors, pool **51,539,607,552 B (48.000 GiB)**, needle at 124,023 tokens exact, `391` exact |
| 5 | Is the ceiling higher than 48 GiB? | `phaseE-serve-64gib.log` | yes, and it stops at **exactly 64 GiB**: pool `68,719,476,736 B` = 4,194,304 × 16,384, `ready` 7 s, **0** errors, `17×23 → 391` |
| 6 | What is the ceiling now, and what is the second one? | §5 below | program-side: **exactly 64 GiB** (the patched bound); host-side: resident RAM, tracked exactly by `committed_bytes` — 41.82 GiB resident for 4 × 191,996 against 124.46 GiB of RAM |
| 7 | Do four 192K sessions actually run? | `burst/` (4 × 191,996 at 48 GiB) and `burst-head/` (4 × 191,008 cold + 4 × 194,005 warm at 64 GiB), plus their logs, summaries, request jsonl and sampler csv | **4/4 in both runs**, and the warm round answers the step-4 "appended context" half: TTFT 1,191 s → **57 s** with 97 % `cached_tokens` |
| 8 | Was machine code unchanged? | `all-compare.txt`, `hsaco-compare.txt`, `compile_all_compare.sh` | yes — 135 roots, combined HSACO `3259a4828d02402da83a30d50531cf8359963d461fe98b41d8d830c7baf8f776` on **both** sides |

## 2. What was shipped

| artifact | value |
|---|---|
| program (patched) | `llm.loom` `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`, 5,855,509 B — from `Inkling-attnv2`'s `9f9f0426a1bd3ea4…` with five `index.assume %pool_arg` ceilings raised 2,097,152 → 4,194,304 |
| everything else in the package | byte-identical copies of `Inkling-attnv2`: prepare `3a111c8a…`, control `ebe653e0…`, storage `5133094f…`, service `a390abcf…`; `parameter` → symlink to `Inkling-2-Mini-fp8kv/parameter` |
| package on strix-play | `$HOME/models/Inkling-attnv2-pool64/` (nothing in place was edited; `Inkling-attnv2` and `Inkling-2-Mini-fp8kv` untouched) |
| deck | `$HOME/loom-decks/inkling-apu-pool64.json` = `deploy/inkling-apu-pool64.json`; capacity fields identical to `inkling-apu-agent-v2` (rows 4, context 196,608, prefill 4,096, max_tokens 16,384, `draft_depth 0`, prefix_cache 8) |
| served now | see §6 — the live unit runs `--memory_bytes=64gib --model=…/inkling-apu-pool64.json`, and `loom-pool-guard-apu.service` watches `inkling-apu-pool64` |
| unit backups | `$HOME/deploy-backups/loom-serve-apu.service.pre-{pool64-32gib,pool64-48gib,pool64-64gib}.20261203T{082546,083322,090237}Z` (+ the matching `loom-pool-guard-apu.service` backups and `shas.pre-*` sidecars) |

## 3. The verification ladder, rung by rung

Each rung is a command that was actually run and whose output is in this directory:

```
# rung 8 — compile every kernel of both programs with the SDK the server runs
$ ./compile_all_compare.sh            # -> all-compare.txt, hsaco-compare.txt
roots compared: 135   excluded (both sides): 14
combined hsaco: base  730264 sha 3259a4828d02402da83a30d50531cf8359963d461fe98b41d8d830c7baf8f776
combined hsaco: patch 730264 sha 3259a4828d02402da83a30d50531cf8359963d461fe98b41d8d830c7baf8f776
RESULT: IDENTICAL — the patch changes no machine code in any compared kernel

# rung 3 — serve the patched deck at the OLD 32 GiB and probe it
$ serve_deck.sh …/inkling-apu-pool64.json inkling-apu-pool64 32gib pool64-32gib
ready t=9s registration=ready
status ctx/commands/kernels/errors/pool_limit_bytes: 196608 92 1587 0 34359738368
completion probe: 17 x 23 -> '391'
$ quality192k.py … p64_32g needle 341607 512   -> ok, prompt_tokens 124023, "GOLDEN-HERON-4471"
$ quality192k.py … p64_32g arith  341607 512   -> ok, prompt_tokens 124033, "391"

# rung 4 — 48 GiB (the size the old program refused to register at)
$ serve_deck.sh …/inkling-apu-pool64.json inkling-apu-pool64 48gib pool64-48gib
ready t=6s registration=ready
status ctx/commands/kernels/errors/pool_limit_bytes: 196608 92 1587 0 51539607552
completion probe: 17 x 23 -> '391'
$ quality192k.py … p64_48g needle 341607 512   -> ok, prompt_tokens 124023, "GOLDEN-HERON-4471"
$ quality192k.py … p64_48g arith  341607 512   -> ok, prompt_tokens 124033, "391"

# rung 5 — 64 GiB, the patch's own ceiling
$ serve_deck.sh …/inkling-apu-pool64.json inkling-apu-pool64 64gib pool64-64gib
ready t=7s registration=ready
status ctx/commands/kernels/errors/pool_limit_bytes: 196608 92 1587 0 68719476736
completion probe: 17 x 23 -> '391'
$ quality192k.py … p64_64g needle 341607 512   -> ok, prompt_tokens 124023, "GOLDEN-HERON-4471"
$ quality192k.py … p64_64g arith  341607 512   -> ok, prompt_tokens 124033, "391"
```

Every `serve_deck.sh` invocation reverts the unit files automatically if its own verification
fails; none had to (all three ended `OK`). 92 commands / 1,587 kernels is identical at 32, 48 and
64 GiB — the patched program compiles the same set of commands at every pool size, which is what
the old program could not do at 48 GiB.

## 4. The 4 × 192K window (the thing the programme was waiting on)

```
$ burstn.py --url http://127.0.0.1:8402 --model inkling-apu-pool64 --tag b192p64 \
    --mode fresh --rows 4 --tokens 192000 --max-tokens 512 --temperature 1.0

== b192p64 r1: ok 4/4 wall 1143.1s aggregate 1.792 tok/s (prompt 768044, cached 122879, completion 2048)
   b192p64-s1 ttft=364.263  tok/s=0.667    prompt=192011   cached=122879   err=None
   b192p64-s2 ttft=1051.073 tok/s=5.54     prompt=192011   cached=0        err=None
   b192p64-s3 ttft=1050.699 tok/s=5.527    prompt=192011   cached=0        err=None
   b192p64-s4 ttft=1050.883 tok/s=5.532    prompt=192011   cached=0        err=None
   pool before {"limit": 51539607552, "reserved": 81772961792, "committed": 30471180288, …}
   pool after  {"limit": 51539607552, "reserved": 84656316416, "committed": 44899586048,
                "cached": 5652480, "peak": 44899586048, "registrations": ["ready"]}
   MemAvailable kB before 91891220 min 77824824 after 77843900 (samples 229)
```

Prompt set (one measured record per session — not one concatenated blob; `burst/prompts-b192p64.json`):

| session | chars | `POST /tokenize` tokens | sha256 (head) |
|---|---:|---:|---|
| s1 | 528,941 | 191,996 | `6e1307931d751c56…` |
| s2 | 528,941 | 191,996 | `155b171156e27d65…` |
| s3 | 528,884 | 191,996 | `87c5f0354d6268ee…` (2 probes to fit) |
| s4 | 528,941 | 191,996 | `9a540a02d3a97ed1…` |

767,984 prompt tokens in flight, `temperature` 1.0, `max_tokens` 512 (each row ended
`finish_reason=length` with 512 completion tokens; the server reported 192,011 prompt tokens per
row, 15 above the `/tokenize` count — the chat-template overhead, consistent across all four).

Against the pre-patch table in `docs/APU-CAPACITY-CEILING-20261203.md`:

| shape | program | pool limit | result | decode |
|---|---|---|---|---|
| 4 × 47,996 | unpatched | 32 GiB | 4/4 | 13.8 tok/s per row |
| 4 × 95,993 | unpatched | 32 GiB | 4/4 | 9.2 tok/s per row |
| 4 × 143,993 | unpatched | 32 GiB | **0/4**, `code 8`, then 503 "waiting for capacity" | — |
| 4 × 191,996 | unpatched | 32 GiB | **0/4**, `code 8`, registration `failed` | — |
| 4 × 191,996 | unpatched | 48 GiB | **refused at compile/registration** (TARGET/059) | — |
| 4 × 191,996 | **pool64** | **48 GiB** | **4/4** | 5.53 tok/s per row (three rows), 0.667 (s1) |
| 4 × 191,996 | **pool64** | 64 GiB | not run at 64 GiB (the burst ran while the unit was at 48) | — |

**The throughput anomaly, stated rather than smoothed.** Three rows decoded at 5.53 tok/s and one
at 0.667 tok/s, and the three fast rows did not start their first token until t = 1,051 s while
s1 started at t = 364 s (s1 was also the only row with a prefix-cache hit, `cached_tokens`
122,879 — the 124K probe run against the same package minutes earlier shares its first 124,023
tokens). So the shape *completes* but this single run does not give a trustworthy throughput
number: `aggregate_tok_s_wall` 1.792 for this run vs 1.576 for the pre-patch 4 × 47,996 run is a
ratio of two different shapes and two different `max_tokens` values, and one of the four rows
decode 8× slower than its siblings. The claim supported by this run is **"4 × 192K runs"**;
"how fast 4 × 192K is" needs its own window (≥ 2 rounds, matched `max_tokens`, and an explanation
for the s1/s2 skew).

### The second round the task asks for: the same four sessions with appended context (64 GiB)

The first burst ran while the unit was at 48 GiB; the shipped config is 64 GiB, so the head-mode
run (a shared 43,996-token head + a per-session tail, then the same four sessions reissued with
3,021 tokens appended) was executed against the config that stays live:

```
$ burstn.py --url http://127.0.0.1:8402 --model inkling-apu-pool64 --tag head192p64 \
    --mode head --rows 4 --head-tokens 44000 --tokens 191000 --append-tokens 3000 \
    --max-tokens 512 --temperature 1.0

== head192p64 r1: ok 4/4 wall 1288.6s aggregate 1.589 tok/s (prompt 764032, cached 0, completion 2048)
   head192p64-s1 ttft=1191.593 tok/s=5.26     prompt=191008   cached=0        err=None
   head192p64-s2 ttft=1191.59  tok/s=5.26     prompt=191008   cached=0        err=None
   head192p64-s3 ttft=1191.772 tok/s=5.267    prompt=191008   cached=0        err=None
   head192p64-s4 ttft=1191.401 tok/s=5.259    prompt=191008   cached=0        err=None
   pool before {"limit": 68719476736, "reserved": 98952830976, "committed": 30471180288, …}
   pool after  {"limit": 68719476736, "reserved": 101836185600, "committed": 46845743104,
                "peak": 46845743104, "registrations": ["ready"]}
   MemAvailable kB before 92042724 min 76422624 after 76435072 (samples 258)

== head192p64 r2: ok 4/4 wall 154.7s aggregate 13.238 tok/s (prompt 776020, cached 753658, completion 2048)
   head192p64-s1 ttft=57.004   tok/s=5.22     prompt=194005   cached=188415   err=None
   head192p64-s2 ttft=56.818   tok/s=5.216    prompt=194005   cached=188414   err=None
   head192p64-s3 ttft=56.999   tok/s=5.22     prompt=194005   cached=188416   err=None
   head192p64-s4 ttft=56.814   tok/s=5.216    prompt=194005   cached=188413   err=None
   pool after  {"limit": 68719476736, "reserved": 103336579072, "committed": 48590573568,
                "peak": 48590573568, "registrations": ["ready"]}
   MemAvailable kB before 76434320 min 74684304 after 74688080 (samples 31)
```

| round | shape | result | TTFT | decode | `cached_tokens` | pool committed after | MemAvailable min |
|---|---|---|---|---|---|---:|---:|
| r1 (cold) | 4 × 191,008 | 4/4 | 1,191.4–1,191.8 s | 5.26 / 5.26 / 5.267 / 5.259 | 0 | 46,845,743,104 (43.64 GiB) | 76,422,624 kB |
| r2 (+3,021 appended) | 4 × 194,005 | 4/4 | **56.8–57.0 s** (20.9× faster) | 5.22 / 5.216 / 5.22 / 5.216 | 188,413–188,416 = **97.1 %** | 48,590,573,568 (45.25 GiB) | 74,684,304 kB |

Two things this fixes about the first burst. (1) All four rows now have identical TTFT (±0.37 s) and
identical decode rates (5.26 ± 0.004), so the 48 GiB run's s1 = 0.667 tok/s outlier was a property of
that instance, not of the program. (2) Cold 4 × 191K costs 1,191 s of TTFT while a warm turn on the
same history costs 57 s with 97 % of the prompt served from the prefix cache — which is the
number an agent workload actually lives on, and it is the same conclusion the 48 GiB/96K
measurement reached (406 s cold vs 28 s warm), now reproduced at 192K depth.

## 5. The ceiling after the patch, and the second ceiling

**Program-side.** Exactly `4,194,304` positions. `--memory_bytes` → pool is `bytes ÷ 16,384`
(`storage.loom:53-54`), so the patched program's own top is `4,194,304 × 16,384 = 68,719,476,736 B`
= 64 GiB exactly, and that is what the server reports at 64 GiB. Raising it further needs another
patch (next candidates: the same five kernels again — whose own body caps the address space at
2^27 positions ≈ 2 TiB — and then `config.decl @llm.pool`'s declared max 2,147,483,584).

**Host-side (the real second ceiling).** On an APU the pool's *reserved* bytes are virtual GTT and
its *committed* bytes are resident RAM; measured on this box:

| state | `limit_bytes` | `reserved_bytes` | `committed_bytes` | `/proc/meminfo` MemAvailable |
|---|---:|---:|---:|---:|
| 64 GiB, idle (fresh start) | 68,719,476,736 | 93,217,243,136 (86.8 GiB) | 19,800,870,912 (18.44 GiB) | 102,624,856 kB (97.9 GiB) |
| 48 GiB, before the burst | 51,539,607,552 | 81,772,961,792 (76.2 GiB) | 30,471,180,288 (28.37 GiB) | 91,891,220 kB (87.6 GiB) |
| 48 GiB, 4 × 191,996 in flight | 51,539,607,552 | 84,656,316,416 (78.9 GiB) | 44,899,586,048 (41.82 GiB) | 77,824,824 kB (74.2 GiB) |
| 48 GiB, after the burst | 51,539,607,552 | 84,656,316,416 | 44,899,586,048 | 77,843,900 kB |

The burst moved `committed_bytes` by 14,428,405,760 B and `MemAvailable` by 14,047,320 kB —
**the same number in different units** (13,768 MiB vs 13,718 MiB, 0.4 % apart). So
`committed_bytes` is the honest predictor of resident cost, `reserved_bytes` is not (it sits
1.36–1.64× above the limit and barely moves). Consequence for capacity planning: a 64 GiB pool
costs ~18.4 GiB resident before any KV (weights 16.36 GiB + parameter plane 144.375 MiB +
workspace 1.94 GiB at the 64 GiB instance, plus per-row scratch), 4 × 191,996 measured 41.82 GiB
resident at 48 GiB, and the box has 124.46 GiB. The patched 64 GiB ceiling is therefore reachable
without touching the host limit, and the host limit sits far above it — the program's own number
is the binding one, exactly as the finding said, just a different number now.

Answering the finding's per-token question needs care, and the honest answer is "not settled by
these runs". The four `committed_bytes` measurements available are 27,786,825,728 (32 GiB
instance, idle, one short probe run), 30,471,180,288 (48 GiB instance, idle, holding the KV of the
two 124K probes), 44,899,586,048 (48 GiB, 4 × 191,996 in flight) and 19,800,870,912 (64 GiB
instance, idle). Two of those are idle instances at different `--memory_bytes` yet differ by 8 GiB,
so no single baseline is right for a per-token division. What *is* nailed down: during the burst
`committed_bytes` rose by 14,428,405,760 B while `MemAvailable` fell by 14,047,320 kB — the same
amount within 0.4 % — so `committed_bytes`, not `reserved_bytes`, is what to plan against, and
4 × 191,996 costs ~42 GiB resident on this box. Anything past that is a separate accounting
exercise: the finding's own table (56.4 KiB/token at 48K, 31.8 KiB/token at 96K via a 16.55 GiB
weights figure) already shows the per-token number is not stable.

## 6. What is running now, and how to undo it

Read back on strix-play (every line below is command + output, not a summary):

```
$ systemctl is-active loom-serve-apu loom-pool-guard-apu
active
active
$ sudo -n systemctl show loom-serve-apu -p ExecStart --value
argv[]=/home/austinsr/loom03/bin/loom-serve --device=amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295 --model=/home/austinsr/loom-decks/inkling-apu-pool64.json --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=64gib --listen=0.0.0.0:8402
$ curl -s http://127.0.0.1:8402/v1/models | head -c 120
{"object":"list","data":[{"object":"model","id":"inkling-apu-pool64","created":1796288557,"owned_by":"local"
$ curl -s http://127.0.0.1:8402/v1/status > /tmp/st64.json && python3 -c "..."
limit_bytes 68719476736  reserved_bytes 93217243136  committed_bytes 19800870912   # = status-64gib.json
```
* Undo, in one step: restore `$HOME/deploy-backups/loom-serve-apu.service.pre-pool64-32gib.20261203T082546Z`
  and `…loom-pool-guard-apu.service.pre-pool64-32gib.20261203T082546Z` (the last pair that served
  `inkling-apu-agent-v2`, the unpatched `Inkling-attnv2` at 32 GiB), `daemon-reload`, restart both.
  The `Inkling-attnv2` package itself was never modified, so that is the whole rollback.
* `Inkling-attnv2-pool64` stays on disk as the artifact the deck points at; deleting it is a
  separate decision from reverting the unit.

## 7. Not established by this work

* **Speed.** One round of a shape that had never run before (§4). No A/B against the unpatched
  program at a comparable shape is possible at 4 × 192K — the unpatched program cannot run it.
* **Gate.** No pre-registered acceptance rule existed for a pool patch, so there is no
  `SHIP`/`VOID` verdict here, only measurements plus the compile-identity proof.
* **The s1 skew.** Documented, not diagnosed.
* **64 GiB speed as a separate claim.** 4 × 191,008 cold and 4 × 194,005 warm were both measured at
  64 GiB (§4) and 4 × 191,996 at 48 GiB — but no A/B against the unpatched program exists at these
  shapes, because the unpatched program cannot run them at all.
* **The `lp0wuk8v1ne91` investigation.** The task points at it, but
  `GET /api/v1/investigations/lp0wuk8v1ne91` on pi-dispatch returns *"Investigation not found"*,
  and it is not present in the open/resolved/dismissed listings nor as a question — so there was
  nothing to close or acknowledge. Reported rather than invented.

## 8. Friction

Unclear directions: "the four kernels" (they are five — `g_ink_kv_prep_store_lv` is undocumented);
"`deploy/inkling-apu-agent-v2.json`" and "`tools/c2/apu-agent-v2-20261203/REPORT.md`" do not exist
in the repo (the live files are `deploy/k-r8-p4096-attnv2.json` and
`tools/c2/apu-concurrency-20261203/REPORT.md`); "a header per section (not concatenated)" — read
as "one measured prompt record per session plus a distinct `X-Loom-Session` per row", which is
what `burstn.py` produces and what was shipped.
Surprising defaults: `burstn.py` hardcoded `temperature: 0.0` (the greedy regime
`BENCHMARK-METHOD.md` forbids, AGENTS.md trap 18) — added `--temperature` (default 1.0) instead of
editing the constant per run; `serve_deck.sh` had to be written because the only precedent for
"change the deck and restart" was a hand-run sequence whose revert file was a filename in a report.
Missing tooling: none beyond the above; `quality192k.py`, `burstn.py`, `compile_all_compare.sh` and
`patch_pool_bound.py` covered every rung that was run.
