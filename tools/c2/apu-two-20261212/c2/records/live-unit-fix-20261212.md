# C2 live-unit fix — 2026-12-12T05:52:16Z (lane bench8/apu-two-20261212)

## What was wrong

The abort test run at 05:27:13Z passed every preflight check except one, and that one was enough
to refuse the window:

```
[2026-12-12T05:27:13Z] preflight: FAIL {... 'serve_has_device_profiling': true ...}  (data/rounds.jsonl, rec=preflight)
```

`/etc/systemd/system/loom-serve-apu.service` carried
`--device_profiling_mode=dispatch-events,executable-metadata --device_profiling_flush_interval_ms=5
--print_device_statistics`, i.e. a profiling cell's flags had been left in the production unit, and
`APU-WINDOW-PREREG.md` excludes those flags from this window (`serve_has_device_profiling` must be
false — the window times wall-clock, the profiler costs throughput).

Provenance, from `$HOME/deploy-backups` (each entry is a `sha256sum` I read back):

| sha256 | file | what it is |
|---|---|---|
| `7f0f25a9…` | repo `tools/c2/apu-c2-20261211/work/results-window/restore/loom-serve-apu.service` | the pre-registered production unit, no profiling flags |
| `7f0f25a9…` | `loom-serve-apu.service.pre-c2v2-rehearsal.20261212T025453Z` | the same content as it stood at 02:54Z, before the v2 rehearsal served the c2route deck |
| `b74d0f71…` | `loom-serve-apu.service.pre-c2v2-rehearsal-restore.20261212T030032Z` | the c2route-deck unit during the rehearsal (diff vs the row above: `--model` + Description only) |
| `01fbd22c…` | `loom-serve-apu.service.pre-swa1p-f2-A-restore.20261212T052648Z`, `.pre-c2-restore.20261212T052713Z` | the apu-swa1p f2-profile cell's served unit (one flag group) — the origin of the flags |
| `6ab27495…` | the live unit at 05:49Z | the same flags **three times** (the swa1p f2-profile A/A/B cells each appended another copy instead of rendering a clean unit) |

`serve_deck.sh` cannot repair this by itself: it renders the new unit from the backup it just took,
copying everything except `--model`/`--memory_bytes`, so the flags are copied forward forever.
Filed upstream as pi-dispatch investigation `916f0114fee3…` (infrastructure).

## What was done

Preconditions checked before the write: `pgrep -af "spanwin|serve_deck|run_window"` on the box at
05:50:53Z returned nothing (the `apu-swa1p` lane's f2-profile A/B cells had all exited), so no other
orchestrator held the box at the moment of the write — the single-orchestrator rule. The live unit
was the 05:49:49 `swa1p-f2-B-restore` render (`6ab27495…`, `--model=` the production d3-rebased
deck plus the stale flags), `loom-serve-apu` was `active`, and only the two production units were
touched — no inference-service unit, no provider config.

```
backup  loom-serve-apu.service.pre-bench8-unitfix.20261212T055415Z   (was 6ab27495…)
        shas.pre-bench8-unitfix.20261212T055415Z  (serve 6ab27495…, guard f874e066…)
install /tmp/loom-serve-apu.service.bench8-unitfix.20261212T0554Z  sha256 7f0f25a9…
        -> /etc/systemd/system/loom-serve-apu.service                sha256 7f0f25a9…  (verified after cp)
daemon-reload; stop loom-pool-guard-apu; restart loom-serve-apu at 05:52:16Z; start guard
```

## Verification after the fix (05:53-05:56Z)

* `systemctl is-active loom-serve-apu` → `active`; `systemctl is-active loom-pool-guard-apu` → `active`
* `/v1/models` → `['inkling-apu-pool64-d3-rebased']` — exactly one model, the arm-A model
* `/v1/status` → `inkling-apu-pool64-d3-rebased:ready`
* real completion at `temperature=0`: `{"choices":[{"message":{"content":"","reasoning_content":"The user wants a single number"…}}]}`
  (the 8-token budget went entirely to reasoning; `finish_reason=length`, `usage` present)
* live unit `ExecStart` now contains no `--device_profiling` flag; `--memory_bytes=64gib`,
  `--model=/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json`

Guard unit untouched (`f874e066…`, matches the v1 snapshot).
