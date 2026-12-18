# apu-profile-deep-20261218 — current-program 4x192K HAL dispatch capture

Card window; only after the draft-deep-20261218 window has restored production.

Reuses the proven `apu-profile-20261212` window machinery (`window.sh`, `capture.py`,
`windowlib/registration_poll.py`), copied under `/home/austinsr/apu-profile-deep-20261218/`.
`run_profile.sh` pins the current deployed program:
- program `7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe`
- storage `8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce`
- deck `inkling-apu-pool64-d3-rebased.json` sha `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07`

Profiling flags: `--device_profiling_mode=dispatch-events,executable-metadata,queue-events
--device_profiling_flush_interval_ms=200 --device_profiling_output=<D>/step4x192k.irpf`.
Workload: one bounded 4x192K round (the reused `capture.py` uses the pinned
`/home/austinsr/apu-4x192k-20261203/prompts.json`, max_tokens=32, BENCHMARK-METHOD sampling).
This is a per-dispatch profile, NOT a throughput measurement. Restore is the reused EXIT
trap plus verify (unit byte-identical, zero profiling flags left, program sha, registration
ready, 391 probe). Outputs: `$D/records/`, `$D/logs/`, `$D/bundle/step4x192k.irpf`.
Analysis: `irpf-peek` (SDK 0.3.0 reader) + an int8-aware `step_report.py`; do not reuse the
fp8-era byte constants unmodified.
