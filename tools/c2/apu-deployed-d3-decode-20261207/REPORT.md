# apu-deployed-d3-decode-20261207 — the DEPLOYED program at `draft_depth 0` vs the SAME program at `draft_depth 3` (decode)

**Verdict SHIP** (analyzer rule 2): the deployed program gains **+19.79 % at D32** and **+35.42 % at D132**
from `draft_depth 3`; composite **1.2737**. The old **−9 %** figure does not describe this program — it
measured `854354a3` (pre-rebase fork, 16 drafter kernels). `c8ab834b…` inherits the reference's **26**
drafter kernels and behaves like the reference (+27 % there), not like the fork.

| | |
|---|---|
| pre-registered | `dc28a9e` (PROTOCOL.md, analyze.py, window.py, mkdeck.py, arm-B deck, `deck-vs-arm-a.diff`, stage.sh) — committed before the box was touched |
| amendments | `e0ef0b2` — PROTOCOL §9b Amend 1 (attempt-1 restore-gate shape bug → `window.py:after_snapshot`), Amend 2 (absent draft counter reported absent; raw scrapes kept). Arms, depths, statistic, MDE and block plan unchanged |
| executed | `results/20261207T180901Z` (attempt 2) 18:09:01Z→18:14:54Z, 353 s, **8/8 records, 0 void**, `protocol_commit e0ef0b20cfc303c5e1da8e18a2a9edaaa28fcfb3` |
| attempt 1 | `results/20261207T180212Z` — blocks 1–3 clean, aborted in restore *verification* (driver bug, §9b). Its pair ratios r(B2,A1) **1.2874** (D32) / **1.3306** (D132) vs attempt 2's **1.2746** / **1.3420** — the abort cost nothing: the ratios replicate to 1.0 % / 0.9 % |
| arms | A = `/home/austinsr/models/Inkling-attnv2-pool64` @ d0, deck `890fbb84…` (live deck; block 1 measured with no restart); B = **same package** @ d3, deck `6db07d0a…` rendered from A's bytes (3 changed lines). Plan `{"A": (1,4), "B": (2,3)}` → 1A 2B 3B 4A |
| arm B served | `serve_deck.sh` `b6e14985…`, `--memory_bytes=64gib`, rc 0 in 14.5 s → `ready t=12s`, ctx 196608, 4642 kernels, **0 compile errors**, own probe answered `391` — the deployed program accepts `draft_depth 3`, so there is no MDE-side refusal to report |

## The decision as `analyze.py` computed it (`results/20261207T180901Z/analysis.txt`, pasted not retyped)

```
depth metric          A(b1)    A(b4)    B(b2)    B(b3)  r(B2,A1)  r(B3,A4)   median verdict
-------------------------------------------------------------------------------------------
D32   decode_tps      35.98    35.98    45.86    40.34    1.2746    1.1212   1.1979 WIN
D132  decode_tps      25.91    25.76    34.77    35.20    1.3420    1.3665   1.3542 WIN
per-pair spread (raw repeatability, %): D32=13.684, D132=1.793
composite (geometric mean over depths): 1.2737   [MDE depth 0.070 / composite 0.035]
VERDICT: SHIP  (rule 2: composite 1.2737 >= 1.035 and no depth LOSS -> drafting helps, adopt draft_depth 3)
  b1 A D32  value=   35.98 pt=38450 cached=36864 ct8=8 ct256=135 new=127 w8=1.23 w256=4.76 fr=length,length,length,stop acc=n/a                             pool=0.049->0.049 ready
  b1 A D132 value=   25.91 pt=132050 cached=131072 ct8=8 ct256=93  new=85 w8=1.53 w256=4.81 fr=length,length,length,stop acc=n/a                             pool=0.049->0.062 ready
  b4 A D32  value=   35.98 pt=38450 cached=36864 ct8=8 ct256=135 new=127 w8=1.24 w256=4.77 fr=length,length,length,stop acc=n/a                             pool=0.049->0.049 ready
  b4 A D132 value=   25.76 pt=132050 cached=131072 ct8=8 ct256=93  new=85 w8=1.53 w256=4.83 fr=length,length,length,stop acc=n/a                             pool=0.049->0.062 ready
  b2 B D32  value=   45.86 pt=38450 cached=36864 ct8=8 ct256=91  new=83  w8=1.19 w256=3.00 fr=length,length,length,stop acc=70 accepted, proposed absent   pool=0.014->0.058 ready
  b2 B D132 value=   34.77 pt=132050 cached=131072 ct8=8 ct256=121 new=113 w8=1.45 w256=4.70 fr=length,length,length,stop acc=132 accepted, proposed absent pool=0.058->0.062 ready
  b3 B D32  value=   40.34 pt=38450 cached=36864 ct8=8 ct256=102 new=94  w8=1.20 w256=3.53 fr=length,length,length,stop acc=170 accepted, proposed absent  pool=0.073->0.027 ready
  b3 B D132 value=   35.20 pt=132050 cached=131072 ct8=8 ct256=140 new=132 w8=1.51 w256=5.26 fr=length,length,length,stop acc=240 accepted, proposed absent pool=0.027->0.073 ready
pool stop rule (§6.3, 10.0 GiB): max after-probe reading 0.073, breaches 0
```

## MDE answers

* **D32 +19.79 %** vs MDE 7.0 % → outside → **WIN**; **D132 +35.42 %** vs 7.0 % → outside → **WIN**;
  **composite +27.37 %** vs the 3.5 % floor → outside → **SHIP, adopt `draft_depth 3`**.
* Spread, stated not hidden: D32's 13.684 % reproduces attempt 1's 14.487 % (b2 45.86 vs b3 40.34) because
  at d3 the arm emits 91 then 102 tokens for a prompt arm A answers with 135, and `decode_tps = Δct/Δwall`
  is a tokens-per-second statistic — exactly what a drafter changes (PROTOCOL §3). D132's 1.793 % is inside
  the 2.5 % within-session figure (trap 21); arm A's own two blocks differ 0.0 % / 0.6 %.

## Acceptance and pool (per run; raw scrapes kept as `metrics-*.txt`, 20 files)

`draft_accepted_inputs` (d3 arm) 29 → 70 → 132 → 170 → 240 across deploy, b2D32, b2D132, b3D32, b3D132;
arm A reads 0/0 at both its blocks, which independently confirms blocks 1 and 4 ran drafterless.
`draft_proposed_tokens` is **absent** from a drafter-enabled scrape (`schema="2"`) but present as 0 on a d0
scrape (`schema="1"`), so the accepted/proposed *rate* is not computable here (the −9 % record's 46.3 %
came from a scrape that carried both) — reported as absent, never folded into 0 (§9b Amend 2).
Pool `cached` max 0.073 GiB vs the 10 GiB stop rule (0 breaches, so no `pool-stop.json`); `committed`
16.90 → 19.53 → 23.85 → 26.28 GiB across the d3 arm, back to 16.90 after restore — same direction and order
as the +7.1 GiB `apu-draft-recheck-20261203` recorded, far from trap 45's 21.4 GiB. **No 4×192K shape was
run**, so trap 45's terminal `error.code 8` is untested here and SHIP is scoped to 32K/132K decode.

## Live service now (read back off strix-play; the d3 serve was transient)

`ExecStart=/home/austinsr/loom03/bin/loom-serve --device=amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295
--model=/home/austinsr/loom-decks/inkling-apu-pool64.json --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=64gib --listen=0.0.0.0:8402`
· `llm.loom c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` · deck declares
`draft_depth 0` · units `active active` · 1 serve process · `/v1/models ["inkling-apu-pool64"]` ·
`registration ready`, 0 compile errors, `17 x 23 → 391` · dmesg GPU events 0 · pool gate
`post 0.049 GiB vs ceiling 0.299 GiB (pre 0.049, arm-A block-1 0.049, tol 0.25) -> OK` (`verify-live.json`).
Nothing else on the box or in either repository changed; nothing was deployed to casper.

## Messages

* **Mainline reference owner** — your `draft_depth 3` transfers to our rebased program intact (+19.8 % at
  32K, +35.4 % at 132K over our own d0), and our d0 (35.98/35.98, 25.91/25.76) matches your d0
  (34.65/35.33, 23.55/23.57): the earlier decode gap was the drafter, as you concluded.
* **Owner of the −9 % record (`apu-test-tiers-20261206/records/d2_fixed.json`)** — stop quoting it against
  `c8ab834b…`: same package, d3 is **+19.8 % / +35.4 %**, and the 46.3 % acceptance it prints cannot be
  produced by the current SDK's scrape. Cite it with its program sha (trap 41's pattern).
* **Deployment ledger (`docs/34`) owner** — nothing was deployed here. If the fleet adopts d3 on the APU,
  the validated artifact is `tools/c2/apu-deployed-d3-decode-20261207/deck-inkling-apu-pool64-d3.json`
  (staged as `/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json`); adopt it as a deck change and
  run trap 45's 4×60K pool-`cached` burst gate before any 4×192K deployment.

## Friction

Unclear directions: the reused block-plan rule names arms by role, not letter, and the brief never said
which arm is block 1 — I kept the reused rule (live arm ⇒ blocks 1 and 4 ⇒ A B B A, PROTOCOL §4); and
"record acceptance" is unsatisfiable as a rate on this SDK, so I recorded counters + raw scrapes and said so
instead of printing a fabricated 0 %.
Surprising defaults: `/metrics` `schema="1"` (no drafter) vs `schema="2"` (drafter) export different field
sets, so a counter check silently loses its denominator when a drafter is enabled; `serve_deck.sh` writes a
new unit backup per invocation with no rotation, so "the backup" is a growing directory.
Missing tooling: no shared pool/metrics reader in the repo — the parse lives only in
`tools/c2/apu192k-20261203/snap192k.py`, so every window re-implements it; this window's attempt 1 died on
exactly that re-implementation, and a shared `pool_metrics.py` would have prevented it outright.

## Pre-existing findings

* `apu-draft-recheck-20261203/decks/inkling-apu-pool64-d3.json` carries `prefix_cache_capacity: 8` vs the live deck's 16 — reusing it changes two executed fields at once.
* `/metrics` schema asymmetry: a drafter-enabled serve omits `draft_proposed_tokens`, so acceptance *rate* is unobtainable from the SDK at d>0.
* `serve_deck.sh` accumulates one unit backup per invocation under `/home/austinsr/deploy-backups/`, no rotation, no doc naming the rollback file.
* `analyze.py` (this window and the reused one) takes the runs path positionally only; `--run <dir>` resolves to a directory and raises `IsADirectoryError`.
