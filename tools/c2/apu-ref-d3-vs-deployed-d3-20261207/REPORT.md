# apu-ref-d3-vs-deployed-d3-20261207 — the **mainline reference** at `draft_depth 3` vs **our deployed program** at `draft_depth 3`, in ONE window, decode only, strix-play

| | |
|---|---|
| question · protocol | with drafting **equal at 3**, is our program faster, slower or neutral than mainline at 32K and at 132K, and by how much against the registered MDE — the cleanest available form of "are we beating mainline", and the first time the two programs are measured in the **same session** (the two numbers the fleet held came from two different windows, which is what AGENTS trap 13 forbids). `PROTOCOL.md` + `analyze.py` + `window.py` committed **before the box was touched** at `cb3800d`; arms (A = reference package `Inkling-2-Mini-Swift-loom`/`a0c2d09a…` deck `6859f225…`, B = our deployed package `Inkling-attnv2-pool64`/`c8ab834b…` its own d3 deck `6db07d0a…`), depths D32/D132, legs, MDE (7.0 %/depth, 3.5 % composite), the four-rule verdict and the `A B B A` block plan all carried over verbatim from `../apu-deployed-d3-decode-20261207` + `../apu-ref-vs-fp8kv-20261207`. Prefill not measured (P12 1.0263 IND / P78 0.9928 IND imported; the `flash2_*` family incl. `g_ink_attention_flash2_ts2` is prefill-only, `scf.if %gemm`, `t >= 64`) |
| window · arms · verdict · restore | run `20261207T184901Z` (`window.json.protocol_commit = cc29602e35768f98b27632d7e070f5c5be552631`, pre-registration `cb3800d`), 18:49:02Z→18:55:20Z (378.9 s), **4/4 blocks, 8/8 records, 0 voids**, executed `1=A 2=B 3=B 4=A`. Four `serve_deck.sh` calls, all rc 0 in 14.6-14.9 s each (A→B→A + the production restore) — two of them are real arm *switches* because neither arm is the live d0 service. **D32 r = 1.0579 → +5.79 % → IND** (under the 7.0 % MDE), **D132 r = 1.0922 → +9.22 % → WIN**, composite **1.0749 → SHIP** (rule 2: composite ≥ 1.035 and no depth LOSS). Production deck restored and verified (§4); only `loom-serve-apu`/`loom-pool-guard-apu` touched; nothing deployed to casper |
| attempt 1 | `results/20261207T184526Z` — preflight clean, arm A served (rc 0, 11.8 s), **both** of block 1's depths recorded (D32 45.82, D132 28.47), then `main()` died on `KeyError('blocks')`: `window.json` was built without the dict its four block assignments write into. The `atexit` backstop restored the production deck and every verify check passed (`pool_return_ok`: `post 0.025 GiB vs ceiling 0.312 GiB → OK`). Fix `cc29602`. The abort cost nothing measurably: attempt 1's arm-A numbers replicate attempt 2's block-1 numbers to **0.68 % (45.82 vs 45.51)** and **0.70 % (28.47 vs 28.27)** |

## 2. Why the two existing numbers could not answer the question, and what this window had to hold constant

| arm | window that produced the fleet's number | D32 | D132 |
|---|---|---|---|
| reference `a0c2d09a…` @ d3 | `../apu-ref-vs-fp8kv-20261207` `20261207T155547Z` | 44.37 / 41.55 | 30.86 / 29.19 |
| deployed `c8ab834b…` @ d3 | `../apu-deployed-d3-decode-20261207` `20261207T180901Z` | 45.86 / 40.34 | 34.77 / 35.20 |

Subtracting those two rows is a cross-window ratio — the defect trap 13 names ("a verdict that compares
an arm measured by one session against a baseline measured by another is invalid") and the reason
`apu-ref-d0-decode-20261207` exists for the d0 cell. The prior cross-window median/median proxy was
**D32 1.0033 (+0.33 %) / D132 1.1652 (+16.52 %), composite 1.0812**; this window's **paired** answer is
**D32 1.0579 (+5.79 %) / D132 1.0922 (+9.22 %), composite 1.0749**. The composite barely moved
(1.0812 → 1.0749) while both depth rows moved a lot — cross-window arithmetic had *understated* 32K by
5.5 pts and *overstated* 132K by 7.3 pts. That is the practical cost of trap 13, measured: the proxy was
not merely imprecise, it pointed at the wrong depth.

**Deck deviation (declared in PROTOCOL §2, not fixed).** The brief names "ours d3 `6db07d0a…`" and
"reference d3 `6859f225…`" as if one deck were spelt to both packages. No such deck exists and no
package can take the other's deck: the deck name *is* the served model id and the two packages differ in
`storage.loom` geometry (f16 KV 2,048 B/plane vs fp8 KV 1,024 B/plane). The brief also forbids changing
any deck field, so **no deck was rendered for this window** — each arm is served from the deck that arm
already owns, exactly as `apu-ref-vs-fp8kv-20261207` §2 did. The executed-field difference set is
registered in PROTOCOL §2 (`context_capacity` 262,144 vs 196,608, `max_tokens` 8,192 vs 16,384,
`prefix_cache_capacity` 8 vs 16 — all inert at 32K/132K decode with warm prefixes; `rows` 4 and
`continuation_epochs` 1 identical; **`draft_depth` equal at 3, which is the confound being removed**).
Arm B's deck is the committed d3 render of the live production deck (three lines from `890fbb84…`), so
the closing restore returns arm B's package to its shipped d0 configuration byte-for-byte.

## 3. Analyzer output (`analyze.py` @ `cc29602` over `results/20261207T184901Z/runs.jsonl`; full 35-line file committed as `results/20261207T184901Z/analysis.txt`, verdict lines verbatim)

```
depth metric          A(b1)    A(b4)    B(b2)    B(b3)  r(B2,A1)  r(B3,A4)   median verdict
-------------------------------------------------------------------------------------------
D32   decode_tps      45.51    45.36    44.02    52.10    0.9673    1.1486   1.0579 IND
D132  decode_tps      28.27    28.17    32.40    29.25    1.1461    1.0383   1.0922 WIN

per-pair spread (raw repeatability, %): D32=15.787, D132=10.377
composite (geometric mean over depths): 1.0749   [MDE depth 0.070 / composite 0.035]
VERDICT: SHIP  (rule 2: composite 1.0749 >= 1.035 and no depth LOSS -> our program is faster than
        the reference at equal draft depth)
ts2_signal: not measurable in this window and not at risk: decode-only. [...] P12 1.0263 IND,
        P78 0.9928 IND -> 'no prefill regression visible'
```

| block | arm | D32 | D132 |
|---|---|---|---|
| 1 A | 45.51 / 137 tok / 1.16→4.17 s / acc 124, proposed absent / pool 0.035→0.022 | 28.27 / 80 tok / 1.34→4.17 s / acc 160, proposed absent / pool 0.022→0.075 |
| 4 A | 45.36 / 137 tok / 1.16→4.18 s / acc 124, proposed absent / pool 0.035→0.022 | 28.17 / 80 tok / 1.36→4.20 s / acc 160, proposed absent / pool 0.022→0.052 |
| 2 B | 44.02 / 103 tok / 1.21→3.55 s / acc 106, proposed absent / pool 0.038→0.060 | 32.40 / 81 tok / 1.45→3.95 s / acc 148, proposed absent / pool 0.060→0.074 |
| 3 B | 52.10 / 87 tok / 1.22→2.89 s / acc 201, proposed absent / pool 0.074→0.028 | 29.25 / 86 tok / 1.47→4.41 s / acc 239, proposed absent / pool 0.028→0.062 |

Every record carries `prompt_tokens` 38,450 (D32) / 132,050 (D132) — 0.06 % from the registered 38,426 /
132,026, inside trap 44's 1 % tolerance, so no record is void on token count; `cached_tokens` 36,864 /
131,072 ≥ 0.95 × prompt on both legs of every probe; `finish_reason` `length,length,length,stop`;
`void_reason` null on all 8. **Within-arm repeatability: A 0.33 % (D32) and 0.35 % (D132); B 15.79 %
(D32) and 10.38 % (D132)** — the two pairs at D32 straddle 1.0 (0.9673, 1.1486), so the D32 row is
correctly IND and the SHIP is carried by the D132 WIN plus the composite rule. The variance sits on the
drafter arm, not on the session (see Friction).

## 4. Acceptance counters, pool, and the live service (task steps 2 and 4)

**Acceptance — recorded as raw counters, no rate invented.** `/metrics` was scraped on both sides of
every probe, at every serve and at preflight (**21** `metrics-*.txt` files in
`results/20261207T184901Z/`: preflight + the four serves + 8 × {before, after}).
`draft_accepted_inputs` is per service **incarnation**, so each serve restarts the count:

| incarnation | at deploy | after D32 | after D132 |
|---|---|---|---|
| preflight (live d0 deck, `draft_depth 0`) | 0 (`proposed` also 0 — the d0 schema carries both fields) | — | — |
| arm A, block 1 (`metrics-refd3-block1`) | 58 | 124 | 160 |
| arm B, blocks 2+3 (`metrics-d3deployed`) | 58 | 106 (b2) · 201 (b3) | 148 (b2) · 239 (b3) |
| arm A, block 4 (`metrics-refd3-block4`) | 58 | 124 | 160 |
| restore (`metrics-d3window`) | 0 (`proposed` 0) | — | — |

`draft_proposed_tokens` is **absent** from every drafter-enabled scrape (all three d3 serves), so the
accepted/proposed *rate* is not computable for either arm and the driver reports the denominator as
absent rather than folding it into 0 (PROTOCOL §3; the same asymmetry the d3 window filed). The counters
still **move per probe on both arms** — and arm A's block-4 incarnation reproduces block 1's exact
58/124/160 triple, which independently confirms blocks 1 and 4 ran the same program in the same
configuration. Both arms therefore demonstrably ran a drafter at depth 3 (the d0 scrapes read 0/0).

**Pool.** `cached` max **0.0748 GiB** across all 8 post-probe reads against the registered
**10.0 GiB** stop rule — **0 breaches**, no `pool-stop.json`. `committed` tracked the deck and the depth
(the f16 and fp8 geometries bill differently, so the two arms' curves are not the same curve):
16.90 (preflight, d0) → 19.66 → 24.41 → 28.28 (arm A, D32 then D132, identical in both its blocks) →
19.72 → 23.85 → 26.28 (arm B, D32 then D132, plateauing at 26.28) → 16.72 (restore).
No 4×192K shape was run, so trap 45's terminal `error.code 8` remains untested and this SHIP is scoped
to 32K/132K decode.

**Live service, read back off the box after the window** (`ssh austinsr@192.168.6.143`):
`ExecStart=/home/austinsr/loom03/bin/loom-serve --device=amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295 --model=/home/austinsr/loom-decks/inkling-apu-pool64.json --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=64gib --listen=0.0.0.0:8402`
· units `active active` · **1** `loom-serve` process (pid 620853) ·
`llm.loom c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` · deck declares
`name inkling-apu-pool64`, `draft_depth 0`, `context_capacity 196608` · `/v1/models ["inkling-apu-pool64"]`,
`registration ready`, 0 compile errors, `17 x 23 → 391` (re-checked after the window) ·
pool `cached 52,375,552 B = 0.0488 GiB`, `committed 18,150,981,632 B = 16.904 GiB` — the preflight
reading, as expected for the restored deck · dmesg GPU events 0. The window's own restore proof is
`results/20261207T184901Z/restore.json` (`verify` sub-document; this window keeps per-step verifications
inside their step file rather than in a separate `verify-live.json`): `post 0.025 GiB vs ceiling
0.299 GiB (pre 0.049, tol 0.25) -> OK`, `deck_sha_matches`, `draft_depth_matches` (0),
`llm_sha_matches` (`c8ab834b…`), `storage_sha_matches`, `models_non_empty`, `served_model_matches`,
`registration_ready`, `context_length_matches` (196608), `completion_contains_391`, `units
[active, active]` — all true. Nothing else on the box and no other repository file changed; **nothing
was deployed to casper**.

## 5. Messages

* **Mainline reference owner** — at equal `draft_depth 3` our rebased program decodes **+5.8 % at 32K
  (inside your measurement agreement, so: equal)** and **+9.2 % at 132K (above the 7 % MDE)**. Your d3
  number transfers to our program intact and our program is not slower anywhere in the two depths.
* **Owner of the "are we beating mainline" question** — the answer is now one-session paired at both
  depths, and the previously quoted cross-window ratio (D32 +0.33 %) was wrong at the depth level: the
  paired number is +5.79 %. Cite this window, not the pair of windows. The remaining honest caveat is
  arm B's own spread (15.8 % at D32 across its two blocks), not the protocol.
* **Whoever re-derives the MDE** — the reused 7.0 %/3.5 % thresholds were derived for four depths and
  single-program noise; with a drafter on the arm being measured, observed within-session spread is
  10-16 %, so an MDE of 7 % on n = 2 can only ever resolve the composite. See Friction.

## Friction

Unclear directions: the brief says "ours d3 `6db07d0a…` (rendered by the d3 window) **and** reference d3
`6859f225…`" as one shared deck spelt to both packages, and separately forbids changing any deck field —
impossible to satisfy literally, since a deck cannot be shared across two packages with different model
ids. I served each arm from its own deck (PROTOCOL §2/§2a), which is what `apu-ref-vs-fp8kv-20261207`
did; and the brief's "temperature 0.0 for these legs" contradicts all three reused drivers (1.0) and
both numbers being replaced, so I kept 1.0 and reported it instead of silently moving the legs.
Surprising defaults: `main()` built its run record without the `blocks` key it writes into, so a
**completed, fully measured block** still ended attempt 1 with a `KeyError` — the record now initialises
it (`cc29602`), and the archived attempt-1 data confirmed the measurement replicated.
`serve_deck.sh` takes ~14.6 s for every serve including a d3 re-render, because the compiled artifact is
cached per program+deck; a window that switches arms four times is therefore ~60 s of serving, not
~90 min — worth knowing before budgeting 150 min of deadline.
Missing tooling: still no shared pool/metrics reader (`tools/c2/apu192k-20261203/snap192k.py`'s parse is
re-implemented per window — filed by the last two windows too), and `analyze.py` accepts the runs path
positionally only, so `analyze.py --run results/<id>` raises `IsADirectoryError` instead of reading
`runs.jsonl`; I called it positionally and filed it again.

## Pre-existing findings

* `window.py` in `apu-ref-d3-vs-deployed-d3-20261207` at `cb3800d` built `window.json` without a `blocks` dict; every block assignment after the first raise-orphaned it. Fixed in `cc29602`, proven by attempt `20261207T184526Z` (measured block 1, then died) and attempt `20261207T184901Z` (complete).
* The `draft_depth 3` arm's D32 decode rate is high-variance across two independent windows (this window 44.02/52.10 = 15.79 %; `apu-deployed-d3-decode-20261207` 45.86/40.34 = 12.61 %) while the same-deck reference arm repeats to 0.33 % — the reused 7.0 % MDE (paired sd 3.54 %, n = 2) is sized for the wrong arm.
* `/metrics` schema asymmetry persists on this SDK: a drafter-enabled serve exports `draft_accepted_inputs` but no `draft_proposed_tokens`, so acceptance *rate* is unobtainable at d > 0 (three windows have now filed it).
* `analyze.py` accepts the runs path positionally only; `--run <dir>` raises `IsADirectoryError` (filed by the two prior windows, still true of this window's copy).
