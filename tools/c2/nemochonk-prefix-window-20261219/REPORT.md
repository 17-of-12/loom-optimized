# NemoChonk prefix-cache / draft-depth card window — REPORT (2026-12-19)

Host: **strix-play 192.168.6.143 (gfx1151)** · kit `tools/c2/nemochonk-prefix-test-20261219`
(run as `/home/austinsr/nemochonk-prefix-test-20261219` on strix) · model NemoChonk-Nano-95B-A7B
(UD-Q4_K_XL GGUF, `model.json` sha `db8c3ef4a4c1…`) · production Inkling `inkling-apu-pool64-d3-rebased`.
Evidence: `results-20261219/` (all files below). Cohort 04:49:00–04:54:49Z UTC (~1.5 min/arm),
retry 04:58:44–05:00:28Z.

## Preflight (before anything stopped)
units `loom-serve-apu`/`loom-pool-guard-apu` active; pins matched (llm `7f5aefe6f9d1…`, storage
`8d386b65e7f3…`, deck `6db07d0a50da…`); probe `17 x 23 -> 391` (`preflight.txt`, `preflight-probe.json`).
Kit verified locally first: window selftest 10/10, client 15/15, analyze 22/22, check-decks 5 decks
0 errors, stub E2E 41/41; script/deck shas re-verified byte-identical on strix; dry-run clean.

## Kit fixes made during the run (this task's own kit, both defects proven before re-running)
1. **preflight unit check**: systemd 261 treats `systemctl list-unit-files <arg>` as a glob; the bare
   unit name matches 0 files, so preflight would `exit 2` on a healthy production. Fixed to
   `list-unit-files "$unit.service"` (nonexistent units still list 0 — check still fails loudly).
2. **ready gate (trap-50 class)**: `wait_ready` grepped `'"ready"\|"data"'` and matched the `"data"`
   key of the **empty** list `{"object":"list","data":[]}` 1 s after bind — before registration.
   First real run (04:44:41Z, `window-20261219T044441Z.log`): all 4 arms "ready in 1s", clients died
   with `/v1/models returned no models`, **zero data** (restores all 391-ok). Replaced with a
   non-empty-`data` JSON gate, unit-tested against empty-list / 503-body / populated / garbage.
   A `--limit 3` smoke arm (04:47:59Z) then proved the full path end-to-end before the cohort.

## Arms measured (all `status=ok`, `ready in 2s`, 26/26 prefix + 3 draft requests each)
deck_sha: p16-d7 `9b1f144a…`, p64-d7 `52e65461…`, p16-d0 `f6e66031…`, p64-d0 `6a06087b…`.
**Failed arm, stated honestly:** `nemochonk-p64-d0` first attempt (cohort, 04:54:28Z) produced **no
data**: first request `RemoteDisconnected`, then all HTTP 503; `serve.log` full of `IREE HAL
driver_failure status=UNAVAILABLE(14) [memory_reservation_update] libamdf ERRNO 0xB` — a transient
fabric memory-reservation refusal ~2 s after the previous window's Inkling restore. No kernel errors
in dmesg for the window; production restored+probed after it. **One retry with a 30 s settle
succeeded** (04:58:44Z); failed evidence kept at `run-nemochonk-p64-d0-FAILED-0454Z/`.

## Per-arm chain curve / plateau (11-step growing chain, identical prompts on all arms)
step: 1 2 3 4 5 6 7 8 9 10 11
prompt: 6379 12743 19107 25471 31835 38199 44563 50927 57291 63655 70019
cached: 0 4096 12288 16384 24576 28672 36864 40960 49152 53248 61440
All four arms: expected_matches **11/11**, `plateau_index=None`, `complete=True`,
mean_cached_ratio **0.6667** (identical prompts ⇒ identical curve; capacity acts via eviction, not
via the curve). 12 fan prompts (6379 tokens each) cached 0 on all arms (distinct, below no shared
record). 11-step chain is the kit's design (PLAN §3: 26 requests); the selftest's 38-step curve is
synthetic fixture data, not the on-card plan.

## Re-sent probe verdicts (the H1/H2 discriminator) and `/logz/stream` telemetry
probe = re-send of an earlier prompt; `expected_if_retained` from the record that covered it:

| arm | cap | chain#1 (6379) | fan#1 (6379) | chain#2 (12743) | telemetry (post-run text_memory) |
|---|---|---|---|---|---|
| p16-d7 | 16 | cached 0 → **evicted** (exp 4096) | 4096 → retained | 4096 → **shallow** (exp 12288) | `prefix_cache {capacity:16, endpoints:16}` |
| p16-d0 | 16 | cached 0 → **evicted** (exp 4096) | 4096 → retained | 4096 → **shallow** (exp 12288) | `prefix_cache {capacity:16, endpoints:16}` |
| p64-d7 | 64 | 4096 → **retained** | 4096 → retained | **12288 → retained** (full depth) | `prefix_cache {capacity:64, endpoints:21}` |
| p64-d0 | 64 | 4096 → **retained** | 4096 → retained | **12288 → retained** (full depth) | `prefix_cache {capacity:64, endpoints:22}` |

Pool context per sample: `capacity_tokens` 11.6M (d7 arms) / 13.05M (d0 arms),
`cache_target_bytes 2147483648`, `session_cache {capacity:66, endpoints:0}`. Raw per-request
`text_memory` samples: `run-<deck>/prefix.json` `requests[].telemetry`.

**Verdict — `prefix_cache_capacity`: CONFIRMED** (analyzer: "more retained records (22 vs 16);
cap-16 probes evicted (1) while cap-64 retained (3)"). **H1 (the 16-slot table is the binding
constraint behind the earlier 151,552-token plateau) holds**: cap 16 filled the table exactly
(16/16 endpoints) and evicted the oldest records — the re-sent chain#1 lost its 4096 cache and the
chain#2 re-send fell back to 4096 of 12288; cap 64 stayed under half full (21–22/64) and answered
every re-send at its recorded depth. **H2 (epoch/capture rule caps it ⇒ NO_EFFECT) is falsified**:
cap 64 did not reproduce the cap-16 evictions on identical prompts. Scope: this chain peaked at
70,019 tokens, below the prior session's 151,552 depth; the discriminator measured is re-send
retention + table occupancy, per PLAN §1 "what settles it".

## Draft-depth A/B (max_tokens 64, temp 0, distinct ~3,189-token prompts, n=2 measured/arm)
decode / wall tok/s (wall = whole-request rate incl. TTFT ~1.26 s + prefill ~2.5k tok/s):

| arm | m1 decode | m2 decode | mean decode | mean wall |
|---|---|---|---|---|
| p16-d7 | 56.977 | 56.497 | **56.737** | 26.957 |
| p16-d0 | 38.021 | 37.968 | **37.995** | 21.934 |
| p64-d7 | 52.728 | 57.440 | 55.084 | 26.535 |
| p64-d0 | 39.172 | 39.223 | 39.197 | 22.580 |

**Verdict — `draft_depth`: DRAFT7_FASTER: +49.33 %** (56.737 vs 37.995, the cap-16 pair; the cap-64
pair agrees at +40.5 %; wall rate +23 %). The in-model drafter at depth 7 is worth its cost on short
completions of this model on gfx1151 — unlike the rows=4 gate story on Inkling casper, where
drafting is off at depth. **Caveat: n=2/2 measured requests at max_tokens 64, temp 0 — a bounded
screening number, not a decode benchmark** (p64-d7 m1 ran 8 % below its m2).

## Restore evidence (every window, incl. the failed arm's)
Each window's `restore.txt`: `units: active active`, `probe_verdict: ok 391`, restore ready 14–16 s.
Windows: first run ×4 (04:44:59/45:16/45:32/45:49), smoke ×1 (04:48:47), cohort ×4
(04:50:51/52:34/54:28/54:49), retry ×1 (05:00:28) — 10/10 probe 391. **Final independent
verification 05:01:52Z**: units active; full sha256 `7f5aefe6f9d12452…/8d386b65e7f3…/6db07d0a50da…`
match the pins; probe `391`; exactly 1 `loom-serve` process (production). No production left down.
No casper changes; no builds on strix; nothing committed; no existing campaign edited (the two
`window.sh` fixes are to this task's own kit, copied to strix with sha-verified identity).

## Artifacts (`results-20261219/`)
`analysis.txt` + `analysis.json` (final, all 4 arms) · `run-nemochonk-{p16-d7,p64-d7,p16-d0,p64-d0}/`
(`meta.json`, `prefix.json`, `draft.json`, `client.log`, `serve.log`, `serve.pid`, `models.json`,
`restore.txt`, `restore-probe.json`) · `run-nemochonk-p64-d0-FAILED-0454Z/` (failed-attempt evidence)
· `preflight/` (unit files, snapshot shas/units) · `window-20261219T{044441,044759,044900,045844}Z.log`
· here: `preflight.txt`, `preflight-probe.json`, `remote-run-output.log` (first run),
`smoke-run-output.log`, `cohort-run-output.log`, `p64d0-retry-output.log`.

## Friction
Unclear directions: PLAN §3 advertises "~4-6 min per window"; measured ~1.5 min/arm — the budget
table is right but 3× conservative; nothing to change.
Surprising defaults: `systemctl list-unit-files <name>` glob semantics on systemd 261 silently
changed a liveness check into a unit-existence check (cost one investigation loop); `wait_ready`'s
grep matched its own empty-list response (cost one full 4-arm no-data run, ~40 s of card time).
Missing tooling: no per-request 503-body capture in `client.py` (rows show `HTTP 503` without the
body); the p64-d0 root cause came from `serve.log`, not the client log — a 2-line change would make
the next failure self-explaining in one file.

## Pre-existing findings
- `/v1/models` answers `{"object":"list","data":[]}` (200) while a model is still registering — any
  ready-gate that greps the body for `"data"`/`"ready"` false-positives; the SDK's `event:ready`
  line is emitted at bind with `models:1` before registration (strix loom03, SDK 0.3.0).
- Elastic-pool re-serve within ~2 s of an Inkling stop can hit `libamdf ERRNO 0xB`
  `memory_reservation_update` UNAVAILABLE (p64-d0 first attempt); a 30 s settle recovered it —
  undocumented, unexplained at the driver level, no dmesg entry.
- `session_cache.capacity` reports 66 for these text decks (plan/kit docs do not mention the
  field); endpoints stayed 0 throughout — unknown whether session caching is inert on this path.
- The 95B model's pool `capacity_tokens` (11.6M–13.05M) varies between identical deck families
  (d7 vs d0) on the same 124.5 GiB box — elastic sizing not documented in the card.
- `pool.reserved_tokens`/`resident_tokens` drift (2304 vs 6400) across arms without an obvious
  lever; fine for this window, but a future pool-accounting claim must pin the sample time.
