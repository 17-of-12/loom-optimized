# NemoChonk prefix-cache / draft-depth card window — run plan

Host: **strix-play (192.168.6.143, gfx1151)** — the card. Production there is
`loom-serve-apu` + `loom-pool-guard-apu` running Inkling `inkling-apu-pool64-d3-rebased`
(pins: llm `7f5aefe6…`, storage `8d386b65…`, deck `6db07d0a…`).
Model under test: NemoChonk `chat-1m` (`/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom/model.json`:
rows 4, context 1,048,576, prefill_capacity 4,096, draft_depth 7, continuation_epochs 1,
checkpoint_capacity 16, max_tokens 65,536, **prefix_cache_capacity 16**), served with
`/home/austinsr/loom03/bin/loom-serve`, `LD_LIBRARY_PATH=/home/austinsr/loom03/lib`,
device `amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295`,
listener `127.0.0.1:8402`.

## 1. The two questions this window answers

| lever | hypothesis on record | arm pair | what settles it |
|---|---|---|---|
| `prefix_cache_capacity` | the earlier session plateaued at **151,552 = 37 × 4,096** cached tokens after ~13 requests because the 16-slot table filled (`docs/PREFIX-CACHE-1151.md`, `prefix_cache.c:135-140`, `service.c:650-655`) | `nemochonk-p16-d7` vs `nemochonk-p64-d7` | on identical prompts: cap 64 keeps extending and answers every re-sent probe at its recorded depth, while cap 16 has replaced them |
| `draft_depth` | the in-model MTP drafter at depth 7 is worth its cost on short completions | `nemochonk-p16-d7` vs `nemochonk-p16-d0` | one warm-up + two measured `max_tokens 64` requests per arm, `temperature 0`, on **distinct** ~2,048-token prompts (a 2,048-token prompt is below the 4,096 capture point, so no arm can be flattered by a prefix hit); decode and wall tok/s both reported |

## 2. Kit

| file | role |
|---|---|
| `window.sh` | the card window: preflight → snapshot → stop Inkling → serve deck → measure → stop by exact PID → restore Inkling → verify. `trap … EXIT INT TERM` + idempotent `restore_window`/`stop_serve` (exact pid from `<run>/serve.pid`, **no `pkill`**), `--dry-run` and `--selftest` |
| `client.py` | stdlib SSE client: `--mode prefix` (11-step growing chain + 12 distinct fan prompts + 3 re-sent probes, 26 requests) and `--mode draft` (warm-up + 2 measured); records `usage.prompt_tokens/cached_tokens`, TTFT, wall, decode/prefill tok/s and a paired `/logz/stream` telemetry sample |
| `analyze.py` | per-deck tables (chain curve, plateau point, cached ratio, probe verdicts, telemetry counters) + one verdict per lever, with the falsifying condition stated |
| `check-decks.py` | deck schema/sanity checker against the live `chat-1m` preset (`ref/card-preset-20261219.json`) |
| `decks/*.json` | the five arms (see §3) |
| `tests/e2e-stub-server.py` | integration test: drives `client.py` + `analyze.py` against a stub loom-serve that implements the documented capture/eviction rule |
| `logs / results on strix` | `/home/austinsr/nemochonk-prefix-test-20261219/` (created at run time; the kit is copied, never built there) |

Deck arms (sha256 prefixes, `sha256sum decks/*.json`):

| deck | prefix_cache_capacity | draft_depth | sha256 |
|---|---|---|---|
| `nemochonk-p16-d7` | 16 | 7 | `9b1f144ac7d2` |
| `nemochonk-p64-d7` | 64 | 7 | `52e654611711` |
| `nemochonk-p16-d0` | 16 | 0 | `f6e660316c5e` |
| `nemochonk-p64-d0` | 64 | 0 | `6a06087bfadf` |
| `nemochonk-p128-d7` | 128 | 7 | `6ee4b3fe1ff9` (optional third point) |

## 3. Exact run commands

```bash
# 0. always first, from anywhere (prints the plan; touches nothing)
ssh austinsr@192.168.6.143 'ls /home/austinsr/loom03/bin/loom-serve'   # binary present
./window.sh --decks all --dry-run

# 1. put the kit where the window runs it (the kit is plain files; nothing is built on strix)
scp -r . austinsr@192.168.6.143:/home/austinsr/nemochonk-prefix-test-20261219/

# 2. one arm, non-interactive (the reviewed first step)
ssh austinsr@192.168.6.143 \
  '/home/austinsr/nemochonk-prefix-test-20261219/window.sh --deck nemochonk-p16-d7 --yes'

# 3. the rest, in order (or all three at once, which serialises and stops on the first failure)
ssh austinsr@192.168.6.143 \
  '/home/austinsr/nemochonk-prefix-test-20261219/window.sh --decks nemochonk-p64-d7,nemochonk-p16-d0 --yes'

# 4. a fast smoke run before the full sequence (3 requests per prefix phase, draft still full)
./window.sh --decks nemochonk-p16-d7 --limit 3 --dry-run     # then drop --dry-run

# 5. results (window.sh runs this itself at the end and also writes analysis.json)
ssh austinsr@192.168.6.143 \
  'python3 /home/austinsr/nemochonk-prefix-test-20261219/analyze.py --run-dir /home/austinsr/nemochonk-prefix-test-20261219'
```

Per-arm work and why it is bounded: 26 prefix requests (prompts 4,096 → 45,072 tokens,
270k prompt tokens in total) + 3 draft requests (`max_tokens` 32 and 64 × 2). At the measured
NemoChonk rates for the same package — prefill 2.17k tok/s at 2k and 2.60k tok/s at 32k,
decode 60.7 / 60.5 tok/s, cold first request 4.57 s wall
(`../nemochonk-20261218/PERF-RESULTS-20261219.md`) — the prefix phase costs ≈ 2 min on a
cap-64 arm (everything after the first request is a prefix hit) and ≈ 3 min on a cap-16 arm
(evictions force the 270k tokens to be re-prefilled), the draft A/B ≈ 20 s, the deck swap
6.2–6.3 s and the Inkling restore probe 1.5 s (`../apu-test-tiers-20261206/NOTES.md`:
2K probe 1.5 s, service restart 6.2–6.3 s). **≈ 4–6 min per window, ≈ 15 min for the three
arms** — inside the 30-minute budget, and no single step is unbounded: the ready poll is
capped at 300 s for NemoChonk, 180 s (2 s per poll) for the Inkling restore and 60 s for the
port-free wait. If more depth is wanted later, run `--decks all` (adds `p64-d0`, `p128-d7`) —
~25 min total, still bounded.

## 4. Restore criteria (checked on every exit, written to `<run>/restore.txt`)

1. the NemoChonk pid from `<run>/serve.pid` is gone (SIGTERM, then SIGKILL after 60 s) and
   nothing else was signalled — one `loom-serve` per device is the rule (`AGENTS.md` §4);
2. `systemctl is-active loom-serve-apu loom-pool-guard-apu` both `active`;
3. `GET http://127.0.0.1:8402/v1/models` answers and lists `inkling-apu-pool64-d3-rebased`;
4. the restore probe `{"model":"inkling-apu-pool64-d3-rebased","messages":[{"role":"user",
   "content":"What is 17 x 23? Reply with only the number."}],"max_tokens":128,"temperature":0}`
   returns a completion containing **391** — the recorded production probe. The raw body is kept
   in `<run>/restore-probe.json`; `probe_verdict: ok …` in `restore.txt`;
5. the unit files and the three production hashes were snapshotted to `$WORK/preflight/` before
   anything was stopped and the hashes match the recorded pins — a mismatch aborts the run before
   Inkling is stopped (`--allow-sha-mismatch` overrides), and the window never rewrites them;
6. if any step fails, the remaining decks are not run (`window.sh` stops the cohort) and the run
   exits 1 with `status=…` / `restore.txt` naming the step.

## 5. Acceptance

Kit-level (already met here, no strix side effects):

* `bash -n window.sh` and `shellcheck -S warning window.sh` clean; `window.sh --selftest`
  10/10 checks (JSON writer typing, unwritable `--work` exits non-zero, `is_number`,
  `deck_fields` vs the deck file, the whole argument surface → exit 2);
* `python3 -m py_compile` clean for `client.py`, `analyze.py`, `check-decks.py`;
  `client.py --selftest` 15/15, `analyze.py --selftest` 22/22,
  `check-decks.py` accepts all five decks, `tests/e2e-stub-server.py` 41/41 checks;
* deck JSONs parse and match the documented schema (`name`, `model{path,preset,programs}`,
  `definition{…}`) and cross-check against the live `chat-1m` preset copy in `ref/`.

Measurement-level (what the cohort's report must show):

* `analysis.txt` has one section per deck with the chain curve, the plateau index, the mean
  cached/prompt ratio, per-request rows with expected-vs-actual columns, the probe verdicts and
  the paired `prefix_cache.capacity/endpoints`;
* a `prefix_cache_capacity` verdict that is not `UNTESTED` — `CONFIRMED` requires cap 64 to
  report a deeper cached prefix **and/or** more retained records and retained probes against
  evicted probes at cap 16; `NO_EFFECT` is a valid, reportable answer (it would mean the earlier
  plateau was the epoch/capture rule, not the table size);
* a `draft_depth` verdict derived from both arms' recorded decode numbers (`DRAFT7_FASTER`,
  `DRAFT0_FASTER` or `NO_SIGNAL`), always reported with the n=2 caveat;
* each `run-<deck>/meta.json` present with `deck_sha256`, `prefix_cache_capacity`,
  `draft_depth`, `status`, `ready_seconds`, `model_id`, and a `serve.log` for the window.

## 6. Risks and mitigations

| risk | mitigation |
|---|---|
| NemoChonk cold activation (~4.5 s to first token; the deck swap itself measured 6.2–6.3 s for Inkling) | 300 s ready budget, ready poll on `/v1/models`, and `kill -0 $pid` on every poll so a crash is reported as `status=not_ready` with `serve.tail.log` (last 120 lines) instead of hanging |
| the launch dies with the port still held | `wait_port_free` (60 s) after stopping Inkling and before launching; if the port never frees, `status=port_busy` and nothing is launched |
| two `loom-serve` on the device | Inkling is stopped first, NemoChonk is started with `setsid nohup` and its pid recorded; the only stop path kills that pid, never `pkill -f` |
| elastic pool / a 1 MiB-context deck at capacity 128 | the p128 arm is optional and run last; the three core arms are 16/64 at rows 4, the same pool shape as the profile window that already ran |
| production left down | the `EXIT INT TERM` trap calls the idempotent `restore_window()` from every path (including a failed client or a killed shell); a failed restore sets `status=restore_unverified` and aborts the cohort |
| a prompt's real token count differs from the client's estimate | every expectation in `analyze.py` is computed from the **server-reported** `usage.prompt_tokens` (`floor(n/4096)*4096`), never from the character estimate; a ≤ 4,096-token prompt is reported as "never captured" instead of a false miss |
| the arms differ in more than the lever | all five decks come from the same `chat-1m` preset and change only `prefix_cache_capacity` / `draft_depth`; `check-decks.py` rejects any other drift; each arm's deck sha is recorded in its `meta.json` |
| the cohort re-runs a window and overwrites evidence | one `run-<deck>/` per deck plus one `window-<utc>.log` per invocation; re-running the same deck replaces that deck's evidence (git-commit the tree afterwards, per `AGENTS.md` — not done here) |
| profiling | not needed for these two levers (counters come from `/v1/models`, usage and `/logz/stream`); for a kernel-grade profile use `../nemochonk-profile-20261219/run_profile.sh`, which adds the dispatch-event flags |

## 7. Not done in this task

The window was **not** executed (no service on strix was stopped, started or restarted), nothing
was committed, and no existing campaign was edited. Everything above was verified by
syntax checks, the four self-tests and the stub-server integration test in `tests/`.
