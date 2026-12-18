#!/bin/bash
# Wrapper for the existing apu-profile-20261212 window.sh, retargeted to the current
# deployed program 7f5aefe6 (scale_out int8 KV) on strix-play. Card window; restores
# production from the reused script's EXIT trap and verify.
set -euo pipefail
export D=/home/austinsr/apu-profile-deep-20261218
export WD=/home/austinsr/apu-profile-deep-20261218  # window.sh uses WD for its D
export MODEL=inkling-apu-pool64-d3-rebased
export DECK=/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json
export DECK_SHA=6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07
export PROGRAM=/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom
export PROGRAM_SHA=7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe
export PROFILE_MODE='dispatch-events,executable-metadata,queue-events'
export PROFILE_FLUSH_MS=200
export PROBE_OUTPUT=/home/austinsr/apu-profile-deep-20261218/probe.irpf
export MEASURE_OUTPUT=/home/austinsr/apu-profile-deep-20261218/step4x192k.irpf
export OUTDIR=/home/austinsr/apu-profile-deep-20261218
export PROBE_TIMEOUT=900
exec bash /home/austinsr/apu-profile-deep-20261218/window.sh "$@"
