# apu-deployed-d3-decode-20261207 — the DEPLOYED program at `draft_depth 0` vs the SAME program at `draft_depth 3`, decode only, strix-play

| | |
|---|---|
| question · protocol | does drafting help or hurt the **deployed** program (our −9 % figure predates the rebase and may measure a program that no longer exists), at D32/D132 — and is any gain outside the MDE? `PROTOCOL.md` + `analyze.py` + `window.py` + `mkdeck.py` + the arm-B deck + `deck-vs-arm-a.diff` + `stage.sh` committed **before measurement** at `dc28a9e`; arms (A = live d0 deck, B = the same package rendered at d3), legs, MDE (7.0 %/depth, 3.5 % composite), the four-rule verdict and the `BLOCK_PLAN` all carried over from `apu-ref-d0-decode-20261207`. Prefill not measured (identical by construction: both arms ARE one program; P12 1.0263 IND / P78 0.9928 IND imported) |
| window · arms · verdict · restore | run `20261207T180901Z` (`window.json.protocol_commit = e0ef0b20cfc303c5e1da8e18a2a9edaaa28fcfb3`), 18:09:01Z→18:14:54Z (353 s), 4/4 blocks, **8/8 records, 0 voids**, executed `1=A 2=B 3=B 4=A`. A = `/home/austinsr/models/Inkling-attnv2-pool64` llm.loom `c8ab834b…`, deck `inkling-apu-pool64.json` `890fbb84…`, `draft_depth 0`; B = **the same package**, deck `inkling-apu-pool64-d3-rebased.json` `6db07d0a…` (3 changed lines), `draft_depth 3` — served rc 0 in 14.5 s, `ready t=12s`, ctx 196608, 4642 kernels, **0 compile errors**, its probe answered `391`. **D32 WIN 1.1979, D132 WIN 1.3542, composite 1.2737 → SHIP.** Arm A restored and verified (§4); only `loom-serve-apu`/`loom-pool-guard-apu` touched. Git: `dc28a9e` (pre-registration) → `e0ef0b2` (amendments 1+2) → this report |
| attempt 1 | `results/20261207T180212Z` — blocks 1–3 measured clean, aborted in restore *verification* on a driver defect (§9b Amend 1: the gate was handed the record shape `after_gib` where it reads `cached_gib`; every other restore check passed, incl. `391`). Its pair ratios r(B2,A1) **1.2874** / **1.3306** vs attempt 2's **1.2746** / **1.3420** — the abort cost nothing: the ratios replicate to 1.0 % / 0.9 %, and the fix is now `window.py:after_snapshot` with a selftest case |

## 2. The deck the two prior windows' Friction asked for, and the render proof

`deck-inkling-apu-pool64-d3.json` (sha `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07`)
is rendered **from arm A's exact bytes** by `mkdeck.py` (which asserts the source hashes to the pinned
`890fbb84…` and that `json.dumps(indent=1)` round-trips it), so `deck-vs-arm-a.diff` is **three lines**:
`name` → `inkling-apu-pool64-d3-rebased` (the deck name *is* the served model id — precedent
`inkling-apu-pool64-d3.json`, `inkling-2-mini-swift-loom-d0.json`), `definition.draft_depth: 0 → 3`, and
`options.notes` (non-executed) = the original text plus this render's provenance. `rows 4`,
`context_capacity 196608`, `prefill_capacity 4096`, `max_tokens 16384`, `continuation_epochs 1`,
`prefix_cache_capacity 16`, `admission_overtakes 0`, `memory_bytes 64gib`, `model.path/preset/programs`
byte-identical. The pre-existing `-d3` deck (`eb7ac164…`) is **not** reused: it carries
`prefix_cache_capacity: 8` vs the live 16, so it would move two executed fields at once and destroy
`apu-draft-recheck-20261203`'s artifact (§2a). `stage.sh` stages it and refuses on any sha mismatch.


## 3. Analyzer output (`analyze.py` @ `e0ef0b2` over `results/20261207T180901Z/runs.jsonl`, lines 1-14
verbatim in the fence) and the 8 records as a table
```
apu-deployed-d3-decode-20261207 — analyzer output (protocol §5; 2 depth rows, decode only)
arms: A=deployed Inkling-attnv2-pool64 @ draft_depth 0  (live service at window start)
      B=deployed Inkling-attnv2-pool64 @ draft_depth 3  (this window's deck render)
      one program, both arms: llm.loom c8ab834bde52a74f  (/home/austinsr/models/Inkling-attnv2-pool64)
blocks: 1=A 4=A 2=B 3=B  pairs=r(B2,A1),r(B3,A4)  ratio = metric_B / metric_A (r>1 => d3 faster than d0)

depth metric          A(b1)    A(b4)    B(b2)    B(b3)  r(B2,A1)  r(B3,A4)   median verdict
-------------------------------------------------------------------------------------------
D32   decode_tps      35.98    35.98    45.86    40.34    1.2746    1.1212   1.1979 WIN   
D132  decode_tps      25.91    25.76    34.77    35.20    1.3420    1.3665   1.3542 WIN   

per-pair spread (raw repeatability, %): D32=13.684, D132=1.793
composite (geometric mean over depths): 1.2737   [MDE depth 0.070 / composite 0.035]
VERDICT: SHIP  (rule 2: composite 1.2737 >= 1.035 and no depth LOSS -> drafting helps, adopt draft_depth 3)
```
| block | D32 (pt 38,450, cached 36,864) | D132 (pt 132,050, cached 131,072) |
|---|---|---|
| 1 A |   35.98 / 135 tok / 1.23→4.76 s / 0/0 / pool 0.049→0.049 |   25.91 / 93 tok / 1.53→4.81 s / 0/0 / pool 0.049→0.062 |
| 4 A |   35.98 / 135 tok / 1.24→4.77 s / 0/0 / pool 0.049→0.049 |   25.76 / 93 tok / 1.53→4.83 s / 0/0 / pool 0.049→0.062 |
| 2 B |   45.86 / 91 tok / 1.19→3.0 s / 70 accepted, proposed absent / pool 0.014→0.058 |   34.77 / 121 tok / 1.45→4.7 s / 132 accepted, proposed absent / pool 0.058→0.062 |
| 3 B |   40.34 / 102 tok / 1.2→3.53 s / 170 accepted, proposed absent / pool 0.073→0.027 |   35.20 / 140 tok / 1.51→5.26 s / 240 accepted, proposed absent / pool 0.027→0.073 |

## 4. Acceptance, pool, and the live service (task step 2 and 4)

`draft_accepted_inputs` on the d3 arm, read on both sides of every probe (raw scrapes kept, 19
`metrics-*.txt`): 29 (deploy) → 70 → 132 → 170 → 240. Arm A reads 0/0 at both its blocks, which
independently confirms blocks 1 and 4 ran a drafterless serve. `draft_proposed_tokens` is **absent** from a
drafter-enabled scrape (`schema="2"`) but present as 0 on a d0 scrape (`schema="1"`), so the accepted/proposed
*rate* is not computable here — the −9 % record's 46.3 % came from a scrape that carried both fields; the
driver reports an absent denominator as absent instead of folding it into 0 (§9b Amend 2). Pool: `cached`
max 0.073 GiB against the 10 GiB stop rule (0 breaches, no `pool-stop.json`), `committed` 16.90 → 19.53 →
23.85 → 26.28 GiB across the d3 arm and back to 16.90 after restore — same direction and order as the
+7.1 GiB `apu-draft-recheck-20261203` recorded, far from trap 45's 21.4 GiB; **no 4×192K shape was run**, so
trap 45's terminal `error.code 8` is untested and SHIP is scoped to 32K/132K decode.

Live service, read back off the box: `ExecStart=/home/austinsr/loom03/bin/loom-serve
--device=amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295
--model=/home/austinsr/loom-decks/inkling-apu-pool64.json --pool_backing=elastic --parameter_idle_ms=0
--memory_bytes=64gib --listen=0.0.0.0:8402` · `llm.loom c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3`
· deck declares `draft_depth 0` · units `active active` · 1 serve process · `/v1/models ["inkling-apu-pool64"]`
· `registration ready`, 0 compile errors, `17 x 23 → 391` · dmesg GPU events 0 · pool-return gate
`post 0.049 GiB vs ceiling 0.299 GiB (pre 0.049, arm-A block-1 0.049, tol 0.25) -> OK` (`verify-live.json`).
Nothing else on the box or in either repository changed; nothing was deployed to casper.

## 5. Messages

* **Mainline reference owner** — your `draft_depth 3` transfers to our rebased program intact (+19.8 % at
  32K, +35.4 % at 132K over our own d0), and our d0 (35.98/35.98, 25.91/25.76) matches your d0
  (34.65/35.33, 23.55/23.57): the earlier decode gap was the drafter, as you concluded.
* **Owner of the −9 % record (`apu-test-tiers-20261206/records/d2_fixed.json`)** — stop quoting it against
  `c8ab834b…`: same package, d3 is **+19.8 % / +35.4 %**, and the 46.3 % acceptance it prints cannot be
  produced by the current SDK's scrape. Cite it with its program sha (trap 41's pattern).
* **Deployment ledger (`docs/34`) owner** — nothing was deployed here. If the fleet adopts d3 on the APU the
  validated artifact is `tools/c2/apu-deployed-d3-decode-20261207/deck-inkling-apu-pool64-d3.json` (staged as
  `/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json`); adopt it as a **deck** change and run trap
  45's 4×60K pool-`cached` burst gate before any 4×192K deployment.

## Friction

Unclear directions: the reused plan names arms by role, not letter, and the brief never said which arm is
block 1 — I kept the reused rule (live arm ⇒ blocks 1 and 4 ⇒ A B B A, PROTOCOL §4); and "record
acceptance" is unsatisfiable as a rate on this SDK, so I recorded counters + raw scrapes and said so instead
of printing a fabricated 0 %.
Surprising defaults: `/metrics` `schema="1"` (no drafter) vs `schema="2"` (drafter) export different field
sets, so a counter check silently loses its denominator once a drafter is enabled; `serve_deck.sh` writes a
new unit backup per invocation with no rotation, so "the backup" is a growing directory.
Missing tooling: no shared pool/metrics reader in the repo — the parse lives only in
`tools/c2/apu192k-20261203/snap192k.py`, so every window re-implements it; attempt 1 died on exactly that
re-implementation, and a shared `pool_metrics.py` would have prevented it outright.

## Pre-existing findings

* `apu-draft-recheck-20261203/decks/inkling-apu-pool64-d3.json` carries `prefix_cache_capacity: 8` vs the live deck's 16 — reusing it changes two executed fields at once.
* `/metrics` schema asymmetry: a drafter-enabled serve omits `draft_proposed_tokens`, so acceptance *rate* is unobtainable from the SDK at d>0.
* `serve_deck.sh` accumulates one unit backup per invocation under `/home/austinsr/deploy-backups/`, no rotation, no doc naming the rollback file.
* `analyze.py` (this window and the reused one) takes the runs path positionally only; `--run <dir>` resolves to a directory and raises `IsADirectoryError`.
