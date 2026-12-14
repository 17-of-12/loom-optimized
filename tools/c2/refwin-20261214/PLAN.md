---
status: reference
owner: engine
---

# The reference R9700 program on casper: like-for-like 4x33K + dispatch capture (2026-12-14)

## Question

The reference's 235.1 is a short-prompt c4_steady number; ours at the same condition is 220.6
(0.938). At 4x33,390 tokens we have 164.36 (draft 0) / 199.09 (draft 2) and the reference has
never been measured at that shape. This window serves the reference package (loom-fun-staging
unsloth-Inkling-2-Mini-loom-r9700, program 540ca170, f16 KV 32,768 B/pos vs our fp8 16,384) on
casper GPU 1 under its own invocation (pool_backing=fixed, workers=8, completion_spin_ns active
wait, preset chat-r9700) and measures:

1. c4_steady.py (their harness) -> does the reference reproduce ~235 on our box?
2. the attnvar-window 4x33,390-token workload (max_new 16, temp 0, seed 7) + a
   --device_profiling_mode=dispatch-events bundle -> per-dispatch profile at the same shape as
   casper-profwin-20261214's capture of 113c95b7.

## Staging

`/home/austinsr/ref9700-scratch` = the reference package files + `parameter/` symlinked to
`/opt/loom/Inkling-2-Mini-fp8kv/parameter` (same GGUF), tokenizer.json and llm_config.json from the
deployed package. A task-device preflight (`--device=task`) passed the parse and died on an x86
compilation (sampling.loom:109 workgroup.reduce, TARGET/032) - the GPU device does not compile that
target.

## Shape (fixed before the run)

- Reference: --device=amdgpu://GPU-df296ae94fa9916a?completion_spin_ns=4294967295
  --model=/home/austinsr/ref9700-scratch/model.json --preset=chat-r9700
  --pool_backing=fixed --workers=8 --listen=127.0.0.1:8402
  --device_profiling_mode=dispatch-events --device_profiling_output=.../ref-step.irpf
- Workload 1: c4_steady.py http://127.0.0.1:8402 4 --model thinkingmachines/Inkling-2-Mini
  (max-tokens 400, default).
- Workload 2: attnvar-window workload.py with pinned prompts (sha 9beebe04...), 4 sessions,
  --max-new 16, temperature 0, seed 7, --model thinkingmachines/Inkling-2-Mini.
- Restore every exit path: prod drop-in back, daemon-reload, reset-failed, start,
  model inkling-4x192k-agent, program 113c95b7 verified.

## Acceptance

- reference registers on the GPU and serves; c4_steady prints a JSON line;
- the 4x33K summary is written; the IRPF bundle opens with dispatch records;
- production restored and verified.
