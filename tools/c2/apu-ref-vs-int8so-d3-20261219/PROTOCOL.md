# PROTOCOL — apu-ref-vs-int8so-d3-20261219

Pre-registered before the box is touched: the mainline reference package **and** the current
strix-play production program **both with the model's in-model MTP drafter enabled at
`draft_depth 3`**, measured in one paired window on strix-play.

## Question

How fast is our deployed int8-KV program `7f5aefe6…` (`Inkling-attnv2-pool64`) compared with the
mainline reference package `Inkling-2-Mini-Swift-loom` `a0c2d09a…`, on the same box, same prompts,
same block design, **with the model's own MTP head enabled on both arms**? Drafting is not a
separate speculative-decoding model: both decks run the in-model MTP head at depth 3 (the reference
package's `dspark` is that head converted for engines that cannot read target activations; our
package uses its own in-model MTP head). `draft_accepted_inputs` is recorded as a raw counter per
probe; the SDK exposes no `draft_proposed_tokens` at d>0, so no acceptance rate is invented.

## Arms and pins (re-read from the box by `window.py preflight`)

| | arm A — mainline reference | arm B — current production (restore target) |
|---|---|---|
| package | `/home/austinsr/models/Inkling-2-Mini-Swift-loom` | `/home/austinsr/models/Inkling-attnv2-pool64` |
| `program/llm.loom` | `a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5` | `7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe` |
| `program/storage.loom` | `d1b75d6420b892c6b297ed3f73331faa349f0f0f4f514e7a450d8f9327ebc666` (f16 KV) | `8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce` (int8 KV + scales) |
| deck | `/home/austinsr/loom-decks/inkling-2-mini-swift-loom.json` sha `6859f22595d135b1dbf9c53cbd7d2ee37cba9291ea0f789dc67781be502a7573` | `/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json` sha `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07` |
| `draft_depth` | **3** | **3** |
| context capacity | 262,144 | 196,608 |
| model id | `inkling-2-mini-swift-loom` | `inkling-apu-pool64-d3-rebased` |

Serve route: `/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh` sha
`b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10`, `--memory_bytes=64gib`.
Only `loom-serve-apu` and `loom-pool-guard-apu` are touched. The restore target is arm B's own
d3 production deck (current live state), verified after block 4.

## Depths and statistic

`FILLER = "The quick brown fox jumps over the lazy dog. "` (12 tokens per repeat). Each probe does
two `max_tokens 1` warm-ups and a `(8, 256)` pair; `decode_tps = (ct256-ct8)/(wall256-wall8)`.
Depths: **SHORT** (`FILLER` x 41, expect 494 prompt tokens), **D32** (x 3202, expect 38,426), **D132**
(x 11002, expect 132,026). Prompt-token tolerance 1%; `cached_tokens >= 0.95 * prompt_tokens` on
measured legs. Temperature 1.0 (same as the prior reference window).

Blocks `A(1,4) B(2,3)`, executed A B B A; pairs (A1,B2) and (A4,B3); ratio
`r = decode_tps_B / decode_tps_A` (`r > 1` means ours is faster). Per-depth median of the two pair
ratios; composite geometric mean over SHORT/D32/D132; MDE per depth 7.0%, composite 3.5%; WIN
`r >= 1.07`, LOSS `r <= 0.93`, else IND; any LOSS -> REGRESS, else composite >= 1.035 -> SHIP,
composite <= 0.965 -> REGRESS, else HOLD. `analyze.py` computes the verdict; the report pastes its
output.

## Stop/restore

Preflight requires both units active, exactly one `loom-serve`, live deck == arm B's production
deck, all pins above, non-empty `/v1/models`, serve-tool sha, and pool cached below 10 GiB. Every
probe records pool and draft counters; any cached > 10 GiB aborts and restores. `serve_deck.sh`
backs up both units; `window.py` restores production on normal exit and atexit/signal, verifying
pins, deck sha, a `391` completion, units active, and pool return.
