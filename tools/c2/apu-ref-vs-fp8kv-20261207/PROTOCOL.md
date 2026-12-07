# PROTOCOL — apu-ref-vs-fp8kv-20261207 (pre-registered: the mainline reference vs the deployed fp8-KV program)

Pre-registered **before the box is touched**: this file, `analyze.py` and `window.py` are committed
together (see *Provenance*) and no measurement in this window uses a depth, a threshold or a pairing
that is not written here. Per `lean-kernel/AGENTS.md` trap 20 the decision is computed by
`analyze.py`, never by hand, and the report pastes that script's output.

## 1. Question and what is reused

One question: **is the deployed APU program (arm B) faster than the mainline reference package
(arm A), on the same box, at the same protocol?**

The protocol is the one registered by `../apu-rebase-batch-20261206/PROTOCOL.md`, carried over
**unchanged** — the four depths of §3 (incl. its amendment 1 byte counts), the record-before-enforce
rule of its amendment 2, the per-depth median / geometric-mean composite of its §5, the ±7 % per-depth
and ±3.5 % composite MDE of its §5, the WIN/LOSS/IND thresholds and the four-rule window verdict of
its §6, the 3× tier budgets, and the 1 % `prompt_tokens` tolerance (trap 44). `analyze.py` in this
directory is that file with only three things changed: the arms (now the reference and the deployed
program instead of two pool64 candidates), the block plan of §4 (the pair executed here is `B A A B`),
and the header. The **depths, the statistic and the thresholds are identical**, and `analyze.py
--selftest` passes 11/11 on the committed cases.

The measurement isolates what our program brings: arm B is arm A's program plus the fp8-KV conversion
and the `index.assume` narrowing, from the same weights (`weights.loom` and `control.loom` are
byte-identical between the two packages — verified in
`../apu-determinism-defect-20261206/results/20261207T123516Z/preflight.json`), so the difference in
wall time is the difference in the program, not the model.

## 2. Arms, host, serve route (all pins read from the box, not from a document)

| | arm A — the reference | arm B — production, the restore target |
|---|---|---|
| package | `/home/austinsr/models/Inkling-2-Mini-Swift-loom` | `/home/austinsr/models/Inkling-attnv2-pool64` |
| `program/llm.loom` | `a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5` | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` |
| `program/storage.loom` | `d1b75d6420b892c6b297ed3f73331faa349f0f0f4f514e7a450d8f9327ebc666` — `%kv_position_bytes 2048` (`:51`), `%block_bytes 32768` (`:191`) | `5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f` — `%kv_position_bytes 1024` (`:51`), `%block_bytes 16384` (`:191`) |
| KV geometry | **f16 KV: 2,048 B/plane × 2 planes = 32,768 B/token** | **fp8 KV: 1,024 B/plane × 2 planes = 16,384 B/token** (half) |
| deck | `/home/austinsr/loom-decks/inkling-2-mini-swift-loom.json` sha `6859f22595d135b1dbf9c53cbd7d2ee37cba9291ea0f789dc67781be502a7573` | `/home/austinsr/loom-decks/inkling-apu-pool64.json` sha `890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d` |
| served model id | `inkling-2-mini-swift-loom` | `inkling-apu-pool64` |
| host | strix-play (192.168.6.143), gfx1151, **one GPU, one `loom-serve` at a time** | same |
| serve route | `/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh` sha `b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10`, `--memory_bytes=64gib` for both arms, `PROBE_TIMEOUT=900` | same |
| units | **only** `loom-serve-apu` + `loom-pool-guard-apu`; no other unit is started, stopped, enabled or disabled | same |
| readiness | a **non-empty `/v1/models` data list**, never HTTP 200 (`apu-test-tiers-20261206/NOTES.md` defect 1: the list is empty ~6 s after the journal says ready) | same |

**Deck deviation (declared, not fixed).** The brief says *do not change the deck*, so each arm is
served from its **own** committed deck and no deck is rendered for this window. The two decks are not
identical, and the differences are recorded here as part of the comparison's scope:

| field | arm A deck | arm B deck | effect on this measurement |
|---|---|---|---|
| `rows` | 4 | 4 | none |
| `context_capacity` | 262,144 | 196,608 | none at the registered depths (max 132,026 + 256) |
| `max_tokens` | 8,192 | 16,384 | none (probes ask 1 / 8 / 256) |
| `draft_depth` | **3** | **0** | arm A decodes with the in-model drafter active, arm B does not — a known asymmetric term in the two decode depths, recorded in `../apu-determinism-defect-20261206/DAB-PREREG-20261207.md` §3 (the cap0/d0 render of the reference was forbidden) and in `loom-optimized:docs/OFFICIAL-BENCH-COMPARISON-20261206.md`; AGENTS trap 45/48 — depth 3 is not free |
| `prefix_cache_capacity` | 8 | 16 | the cold-prefill depths are forced cold by a nonce, so only decode is affected, and both arms' decode blocks warm their own prefix |

So: the **prefill depths (P12, P78) are the clean arm-vs-arm comparison**; the **decode depths carry
the drafting confound**, and the report must say so rather than attribute a decode delta to KV width
alone. The `ss` snapshots of §7.5 and the per-block `ss` records cover the other confound (a
co-tenant on :8402).

## 3. Depths and request shapes (unchanged from the reused protocol)

`FILLER = "The quick brown fox jumps over the lazy dog. "` (45 B = 12 tokens), `temperature 1.0` for
every request. A prefill probe's content is `"[<nonce>] " + FILLER*N + "\n\nReply with OK."` with a
fresh nonce per trial, so `usage.prompt_tokens_details.cached_tokens` must be 0. A decode probe is
two `max_tokens 1` warm-ups plus the (`max_tokens 8`, `max_tokens 256`) pair;
`decode_tps = (ct256 − ct8) / (wall256 − wall8)`.

| id | depth | FILLER×N | expected `prompt_tokens` | tier wall | abort budget (3×) | cache policy |
|---|---|---|---|---|---|---|
| `P12` | prefill 12K | 1,002 | 12,023 | 9.8 s | 30 s | cold: fresh nonce, `cached_tokens` must be 0 |
| `P78` | prefill 78K | 6,502 | 78,020 | 63.3 s | 195 s | cold: as above |
| `D32` | decode at 32K | 3,202 | 38,426 | 30.0 s | 90 s | warm: same content in both of the arm's blocks; measured legs need `cached ≥ 0.95 × prompt_tokens` |
| `D132` | decode at 132K | 11,002 | 132,026 | 114.0 s | 345 s | as D32 |

A run whose reported `prompt_tokens` is > 1 % from the expectation is **void** (never quietly kept);
a void run does **not** abort the window (amendment 2), only a block with all four depths void does.

**`/v1/pools/trim` is not called by this window.** The reused driver called it with an empty body and
it has never succeeded — `HTTP 400: Bad Request` on all 16 prefill records of the reused window
(`../apu-rebase-batch-20261206/trim-error-investigation.md`, `lean-kernel:docs/50` row 12: the SDK
requires `{"pool": <known key>, "target_bytes": <nonzero>}`). The correct body is still not
registered for either arm's deck, and the property the trim protects — `cached_tokens == 0` on a
prefill probe — is produced here by the fresh nonce, which the driver still enforces. Rather than
guess a body that behaves differently for a 32,768 B/token pool and a 16,384 B/token pool, the call
is dropped **symmetrically for both arms** and recorded here.

## 4. Design: the block plan (executed order `B A A B`)

| block | arm | why |
|---|---|---|
| 1 | **B** | arm B is the live service at window start — measured with no restart |
| 2 | **A** | deploy the reference package (its own deck), then measure |
| 3 | **A** | arm A still live, no restart |
| 4 | **B** | restore arm B through `serve_deck.sh`, then measure the second arm-B block |

Pairs are **(B block 1, A block 2)** and **(B block 4, A block 3)** — one per arm, adjacent in the
execution order, as trap 20 requires. No arm is measured at a depth twice in a row, and the two
measurements of each arm are separated by the other arm's two blocks, so within-session drift cannot
inflate one arm's number at a depth. Every block runs the four depths in the fixed order `P12, P78,
D32, D132`, so depth position is identical in every block and cannot interact with the arm. The plan
costs two arm switches (deploy arm A, restore arm B) instead of four, and block 4 **is** the post-
restore arm-B measurement — the restore proof and the second arm-B datapoint come from the same
service incarnation.

## 5. Statistic and MDE (unchanged)

* Per pair (one B, one A at the same depth): `r = metric_B / metric_A`; metric is `prefill_tps` for
  P12/P78 and `decode_tps` for D32/D132 (higher is better in both). `r > 1` ⇒ arm B is faster.
* Per depth: `median` of that depth's two pair ratios (n = 2 ⇒ their mean; `analyze.py` prints the
  raw pair ratios and the spread alongside it rather than hiding it).
* Composite: geometric mean of the four per-depth ratios. **Never a mean of means.**
* **MDE** (derived, not asserted, carried over verbatim): single-measurement repeatability on this
  box is σ = 2.5 % (trap 21) ⇒ paired sd σ√2 = 3.54 % ⇒ n = 2 pairs per depth ⇒ SE 2.5 % ⇒
  **MDE(α = 0.05, power 0.8) = 7.0 % per depth**; four pairs ⇒ SE 1.25 % ⇒ **MDE 3.5 % composite**.
  Effects smaller than these are reported as **indeterminate**, not "no difference".
* Block spread is reported per depth as `|r1 − r2| / r2` — the raw within-depth repeatability of this
  window, not the documented σ.

## 6. Decision rule (fixed here, implemented in `analyze.py`)

Per depth, with `r` the per-depth ratio and `d = 0.07`: `r ≥ 1 + d` → **WIN**; `r ≤ 1 − d` → **LOSS**;
otherwise **IND**. Window verdict, in precedence order: (1) any depth `LOSS` → **REGRESS** (the depths
are named; a win elsewhere does not buy back a loss); (2) else composite ≥ 1.035 → **SHIP**; (3) else
composite ≤ 0.965 → **REGRESS**; (4) else **HOLD**.

The reused `ts2_signal` rule is kept and means the following here: the `flash2_*` family (incl.
`g_ink_attention_flash2_ts2`) sits behind `scf.if %gemm` with `%gemm = t ≥ 64`, i.e. it runs on the
**prefill** path in both arms, so a prefill-only regression points at the prefill path while a clean
prefill rules it out; the printed string is generated by the same expression as in the reused
analyzer and the report reproduces it.

## 7. Stop rules (every one of them ends in a restore)

1. **Hold/preflight** — refuse to start unless: the ssh target's hostname is `strix-play`;
   `loom-serve-apu` and `loom-pool-guard-apu` are both `active`; `pgrep -af '[l]oom-serve --device'`
   returns **exactly one** process; the live unit's `--model=` deck resolves to the arm-B deck (so
   block 1 really measures arm B); both arms' `llm.loom` and deck shas equal the §2 pins; the
   `serve_deck.sh` sha equals the §2 pin; `/v1/models` is non-empty and lists the arm-B model. Any
   mismatch stops before anything is touched — no measurement, no partial window.
2. **Readiness** — an arm-A (or restore) serve that fails to produce a non-empty `/v1/models` with
   `registration=ready` within `PROBE_TIMEOUT=900 s` counts as one attempt; **two** failed attempts
   abort the window and restore arm B.
3. **Run budget** — a probe over 3× its registered tier is recorded **void** (amendment 2: record
   first, enforce second); a block aborts only when all four depths are void. `analyze.py` refuses
   records carrying a `void_reason`.
4. **Deadline** — the driver stops at 150 min from start; the `atexit`/signal backstop runs
   `restore_and_verify()` so the box is never left on a non-production program (trap 29).
5. **No tuning** — deck values, thresholds and depths are never edited to improve a number. Every
   serve backs both unit files up with sha sidecars (done by `serve_deck.sh` itself), and the arm-B
   package is byte-restored by that route (block 4 verifies the on-disk sha).
6. **Lease** — there is no lease on `:8402`, so the window records
   `sudo -n ss -tn state established '( sport = :8402 )'` **immediately before** and **immediately
   after**, plus one snapshot at each block boundary (`ss-block-<n>-<arm>.json`) so foreign traffic
   can be attributed to specific depths. `serve_deck.sh`'s own `flock`
   (`~/.serve-deck-loom-serve-apu.lock`) is taken by every serve this window performs.

## 8. Artifacts

`window.py` (the driver, run from the repo host over ssh), `analyze.py`,
`results/<runid>/runs.jsonl` (every raw run), `preflight.json`, `ss-before/after/block-*.json`,
`deploy-arm-a.json`, `block-{1,2,3,4}-*.json`, `restore.json`, `verify-live.json`, `window.json`,
`REPORT.md` — all committed in this directory. `window.json` records the protocol commit sha
(`protocol_commit`), read from `git rev-parse HEAD` at run start, which is the commit that contains
this file.

## 9. Out of scope

No correctness/numerics sampling beyond the `391` completion the restore requires (arm B's correctness
surface is the L1/L2/L3 chain in `../apu-rebase-l2-20261207/` and the DAB separator result); no
per-kernel or per-dispatch timing (`--device_profiling_mode` changes what is measured); no
concurrency (every probe is single-row); no deck change; no `draft_depth` change; no casper. If the
reference cannot serve at one of the registered depths, the window reports the depths it got and the
depth is voided, **not** substituted.

## Provenance

`PROTOCOL.md`, `analyze.py` and `window.py` are committed in one commit before any probe is sent; that
commit sha is recorded by the driver in `results/<runid>/window.json` (`protocol_commit`) and quoted
in `REPORT.md`. Both `--selftest` suites (`analyze.py --selftest` 11/11, `window.py --selftest` 14/14)
pass on the committed files.
