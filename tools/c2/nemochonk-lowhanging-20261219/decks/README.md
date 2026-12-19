# `decks/nemochonk-p64-d7.json` — the recommended NemoChonk deck, and how to serve it

Consolidation artifact of `tools/c2/nemochonk-lowhanging-20261219/`. Nothing here was executed by
this package: the command below is copied from the kit that ran the measurement
(`tools/c2/nemochonk-prefix-test-20261219/window.sh:381-389`) and is recorded so the next operator
does not re-derive it.

## What this file is

* **Byte-identical** (`cmp`, sha256 below) to the deck the `nemochonk-p64-d7` arm ran on
  strix-play 2026-12-19T04:50:51Z–04:52:34Z. The copy is deliberate: the recommended deploy is the
  measured artifact, not a re-rendering of it. The arm recorded the same sha in
  `tools/c2/nemochonk-prefix-window-20261219/results-20261219/run-nemochonk-p64-d7/meta.json`
  (`deck_sha256`), and `status: ok`, `ready_seconds: 2`.
* sha256 `52e6546117117374b6fa1eb98c16696bbdb0ec6f8813f7a9f73dc57d594dea82`
* source: `tools/c2/nemochonk-prefix-test-20261219/decks/nemochonk-p64-d7.json` (same sha)

`prefix_cache_capacity 64`, `draft_depth 7`, every other `chat-1m` field preserved. The only
definition field that differs from the kit's baseline arm `nemochonk-p16-d7` is
`prefix_cache_capacity` (16 → 64); against the card's own `presets.chat-1m` execution block the diff
is `prefix_cache_capacity` 16 → 64 plus `max_sessions` and `admission_overtakes`, which the card
preset does not carry (kit convention, held constant across all four measured arms — see the deck's
`options.notes`). `check-decks.py` against the kit's card excerpt: **0 errors, 0 warnings**
(`records/deck-check.txt`).

## Serving it (reference — do not run from a document)

The only supported way to put this deck on the card is the kit's window driver, which snapshots the
production units and pins first, stops Inkling, serves the deck, measures, and restores Inkling in an
`EXIT` trap:

```bash
# 1. the kit is already on strix as /home/austinsr/nemochonk-prefix-test-20261219 (sha-verified
#    2026-12-19); this deck is byte-identical to its own decks/nemochonk-p64-d7.json, so no new
#    file has to travel. If a copy is wanted, verify the sha on both sides after scp.
scp tools/c2/nemochonk-lowhanging-20261219/decks/nemochonk-p64-d7.json \
    austinsr@192.168.6.143:/home/austinsr/nemochonk-prefix-test-20261219/decks/

# 2. the window (preflight pins -> stop Inkling -> serve -> measure -> restore -> verify)
ssh austinsr@192.168.6.143 \
  '/home/austinsr/nemochonk-prefix-test-20261219/window.sh --deck nemochonk-p64-d7 --yes'
```

What that driver runs underneath (`window.sh:381-389`), for reading only:

```bash
cd /home/austinsr/loom03   # the cwd matters: a deck resolves program paths relative to it
LD_LIBRARY_PATH=/home/austinsr/loom03/lib setsid nohup /home/austinsr/loom03/bin/loom-serve \
  --device='amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295' \
  --model=/home/austinsr/nemochonk-prefix-test-20261219/decks/nemochonk-p64-d7.json \
  --pool_backing=elastic --listen=127.0.0.1:8402 > arm.log 2>&1 &
```

Ready gate: `/v1/models` must return a **non-empty** `data` array — the server answers
`{"object":"list","data":[]}` with HTTP 200 while the model is still registering, so a grep for
`"ready"` or `"data"` false-positives (`window.sh:392-401`, and the window REPORT's kit-fix #2).
Also read `arm.log`: a bad deck exits 1 silently.

### The served model id changes

Serving a deck sets the model id to the deck's `name`, not the card's id:
`results-20261219/run-nemochonk-p64-d7/models.json` → `"id":"nemochonk-p64-d7"`, while serving the
packaged `model.json` directly gives `"id":"mistralai/NemoChonk-Nano-95B-A7B-Preview"`
(`tools/c2/nemochonk-profile-20261219/status-32k.json`). Two consequences:

* the pi provider entry `strix-nemochonk` in `~/.pi/agent/models.json` names
  `mistralai/NemoChonk-Nano-95B-A7B-Preview`; with this deck live, a client must ask for
  `nemochonk-p64-d7` (add a second model entry, or the run fails as "model not found");
* the telemetry header follows the same id: `X-Loom-Model: nemochonk-p64-d7` for `/logz/stream`
  (the 68-minute session analysis used the card id because the card was served then).

## Restoring Inkling (reference — the kit does this for you)

`window.sh`'s `EXIT INT TERM` trap calls an idempotent `restore_window()` from every path. The
criteria it enforces, and the only state that counts as restored (`PLAN.md` §4):

1. the NemoChonk pid from `<run>/serve.pid` is gone (SIGTERM, SIGKILL after 60 s); nothing else is
   signalled — one `loom-serve` per device;
2. `systemctl is-active loom-serve-apu loom-pool-guard-apu` → `active active`;
3. `/v1/models` lists `inkling-apu-pool64-d3-rebased`;
4. the production probe (`"What is 17 x 23? Reply with only the number."`, `max_tokens 128`,
   `temperature 0`) returns a completion containing `391`;
5. the three production pins match what was snapshotted at preflight before anything stopped:
   llm.loom `7f5aefe6f9d12452…`, storage.loom `8d386b65e7f3d79a…`, deck `6db07d0a50da0eb1…`.

Restore was verified for every window that ran: the five `restore.txt` files the tree retains (four
arms plus the failed `p64-d0` attempt) each read `units: active active` / `probe_verdict: ok 391`
(`results-20261219/run-*/restore.txt`). The window REPORT records 10/10 windows at `391` and a final
independent re-verification at 05:01:52Z; earlier windows' directories were replaced by re-runs
(`PLAN.md` §6), which is why only five survive.