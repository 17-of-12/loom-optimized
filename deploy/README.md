# deploy/ — working decks, checked in as reviewed

Each deck below is a working configuration paired with a specific program sha. Verify the program sha
before serving: every number in this repo was measured against those bytes.

**Hygiene:** `model.path` uses a `$HOME` placeholder — the directory holding the model package on the
target host (e.g. `/opt/loom` on the card, `~/models` on the APU hosts). Replace the whole `model.path`
with the real absolute path before serving, and do not commit host-specific paths back into the tree.

**All decks are `draft_depth 0`.** Enabling speculative decoding on a deployment sized for full context
silently retains tens of GiB of pool KV and fails as a terminal code 8 that reads like capacity
exhaustion: depth 2 retained 21.406 GiB of pool `cached` per 4×60K burst vs 0.010 GiB at depth 0, and the
SDK escalated the refusal into a `registration: failed` that only a restart clears
(`docs/POSTMORTEM-DSPARK-POOL-20261202.md`). The valid `draft_depth` range is 0..7, not the 0..15 the old
docs printed (`prepare.loom:95`).

| file | host | device | what it is for | program sha it pairs with (llm sha256) |
|---|---|---|---|---|
| `deploy-fp8-4x192k-big.draft0.json` | casper | R9700, gfx1201 (RDNA4) | the card's 4×192K fp8 deck with the 2026-12-02 pool fix — `draft_depth 0`; swaps in for the loaded `…draft2.json` (the root cause) | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` (prepare `3a111c8a…`, control `ebe653e0…`, service `a390abcfc00a…`) |
| `k-r8-p4096.json` | strix-play (also balthasar) | gfx1151 Strix Halo | many-shallow-agent deck (rows 8, ctx 147,456, p4096, prefix 8); the anchor deck for the clean-box measurements | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` (stock fp8) |
| `k-r8-p4096-attnv2.json` | strix-play | gfx1151 Strix Halo | same geometry as `k-r8-p4096`, paired to the attnv2 program (V2 attention, 4 KB LDS page staging; −48.6 % `g_ink_attn_split` at 127K) | `9f9f0426a1bd3ea4…` (llm, byte-identical to the deployed `Inkling-attnv2`) |
| `i-r8-p4096.json` | strix-play | gfx1151 Strix Halo | int8 KV variant (Inkling-int8v3) of `k-r8-p4096`; +11.7 % e2e at 127K on the clean box | `e5395f7bc5b6307c…` (llm), storage `02d7ffbb8b9d6ac0…` (sidecar) |
| `inkling-apu-pool64.json` | strix-play | gfx1151 Strix Halo | the `Inkling-attnv2` program with its pool assumption widened to 4,194,304 positions (`pool64`), served at `--memory_bytes=48gib` — the deck that moves the pool from 32 GiB to 48 GiB | `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef` (llm, patched from `9f9f0426…`; prepare `3a111c8a…`, control `ebe653e0…`, storage `5133094f…`, service `a390abcf…` all unchanged) |

Serve (elastic pool, 28 GiB): `loom-serve --device=amdgpu://GPU-[serial] --model=<deck>
--pool_backing=elastic --memory_bytes=28gib --listen=0.0.0.0:8402`

Provenance: `docs/APU-KNOBS-20261202.md` (deck JSON verbatim), `docs/APU-KVINT8-CLEAN-20261202.md`
(int8 deck + package shas), `docs/APU-KVINT8-ATTNV2-20261202.md` (attnv2 program sha),
`docs/CARD-DEPLOY-CONFIG.md` (card pins), `evidence/deploy-fp8-4x192k-big.json` (card base deck).

Pool-retention test helpers (the gate that would have caught the 2026-12-02 incident in hours):
`tools/c2/burst4.py` — four concurrent fresh sessions at ~60K prompt tokens; `tools/c2/mkdecks.py` —
builds the `k-draft{0,2,8}` arm decks for depth A/B runs.
