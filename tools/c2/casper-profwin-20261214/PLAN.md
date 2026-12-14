---
status: reference
owner: engine
---

# casper per-dispatch IRPF capture — pre-registration (2026-12-14)

## Question

Where does the device time of a real 4 x 33,390-token decode step on the R9700 go,
per dispatch and per kernel family, and how many dispatches does a decode step issue?
This is the per-card per-dispatch measurement `docs/45-PROFILING-STACK.md` records the
programme as never having taken on casper ("Open items" 1-2).

## Shape (fixed before the run)

- Program: deployed `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`
  (unchanged since 2026-11-28), deck
  `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json`
  (sha `ab5de9d3...`), device `amdgpu://GPU-df296ae94fa9916a` (GPU 1 only).
- Window: the production unit `loom-serve-gfx12` is stopped; a temporary drop-in
  `/etc/systemd/system/loom-serve-gfx12.service.d/99-profile.conf` overrides `ExecStart` to add:
  `--device_profiling_mode=executable-traces`
  `--device_profiling_output=/home/austinsr/profwin-20261214/step.irpf`
  `--device_profiling_flush_interval_ms=100`
  and the unit is restarted. Pool flags, deck, device and listen address are the production values.
- Workload: `attnvar-window-20261213`'s `workload.py` with its pinned `prompts.json`
  (sha `9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c`, 4 prompts of
  197,430 chars = ~33,390 tokens), 4 concurrent sessions, `--max-new 16`,
  temperature 0.0, seed 7.
- Restore (every exit path): stop the profiled unit, remove the drop-in, `daemon-reload`,
  `reset-failed`, `start` the production unit, wait for the model, verify program sha,
  a real completion; `loom-pool-guard` left untouched.

## What is recorded

- `driver.log` — every step, timestamps; `summary.json` — the workload's own summary;
  `step.irpf` — the IRPF bundle (sha256 + size in the log and REPORT).
- The bundle is copied to the tree and analysed with ROCprofGUI MCP (`capture_open` /
  `capture_query` / `capture_analyze`), not by hand.

## Acceptance

- the bundle opens in ROCprofGUI and `capture_query` returns dispatch records with device
  timestamps covering both the prefill and the decode phase;
- at least one decode step's dispatch list and per-family device time can be read from it.

## What this cannot give (docs/45)

Cycles per dispatch, L2/TCC hit rates, per-wave stalls: those need the non-upstream
`profiling/counters` libhrx build and are NOT claimed from an `executable-traces` bundle.
