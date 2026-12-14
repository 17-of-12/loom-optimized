---
status: reference
owner: engine
---

# Reference R9700 program cannot be served on its pinned checkpoint: registration fails on `loop_msg_query.weight` (2026-12-14)

## What was attempted

The like-for-like measurement: serve the reference package (`loom-fun-staging/unsloth-Inkling-2-Mini-loom-r9700`,
program `540ca170`, f16 KV 32,768 B/pos) on casper GPU 1 and profile it with the same
`dispatch-events` capture + the same four-stream 33,390-token workload used for our own
`casper-profwin-20261214` capture, then c4_steady.

Staging: `/home/austinsr/ref9700-scratch` = the reference files + `parameter/` symlinked to the
deployed package's GGUF (unsloth `Inkling-2-Mini-UD-Q4_K_XL.gguf`, sha256 `e62d463c…`) +
`tokenizer.json` and `llm_config.json` copied from the deployed package.

## What happened

1. **`--device=task` preflight**: parse OK, registration died compiling
   `program/lib/vendor/sampling.loom:109` for `x86-avx512`:
   `TARGET/032: target 'x86-avx512' export ...` (workgroup.reduce not supported on that target).
   The task device adds the CPU target the GPU device does not; not the real error.
2. **GPU window** (drop-in `99-refwin.conf`, `--device=amdgpu://GPU-df296ae94fa9916a?completion_spin_ns=4294967295`
   `--model=…/ref9700-scratch/model.json --preset=chat-r9700 --pool_backing=fixed --workers=8`):
   registration failed in 3 s:
   `{"code": 5, "message": "no parameter found in index with key 'blk.6.loop_msg_query.weight'"}`

## The diagnosis

The reference program's `program/dispatch/hooks_mix.loom` (lines 250-330, 379) reads parameter
names `blk.{layer}.loop_msg_query.weight`, `loop_q_ctrl_down.weight`, `loop_q_ctrl_forget.weight`,
`loop_q_ctrl_gain.weight`, `loop_k_ctrl_*`, `loop_v_ctrl_*` (view<4x2304xf32> / view<64x4608xf32>
etc.). The pinned checkpoint (and the one our deployed package uses) contains the older loop
parameter names: `blk.N.loop_attn_down/forget/gain.weight`, `loop_k_*`, `loop_v_*`, `loop_mlp_*`
(`strings` over the GGUF: zero `loop_msg` hits). The Hugging Face file at the revision the model
card names (`unsloth/Inkling-2-Mini-GGUF` @ `ea0c79b2…`) is the same content sha (`e62d463c…`).

So the reference repository **as published cannot be loaded on the checkpoint its own `model.json`
pins** (the loop-controller weight schema is a different, newer model revision's). Its 235.1 tok/s
card number therefore cannot be re-measured on our box from that package.

## Restore

02:01:31Z registration failed -> restore: drop-in removed, daemon-reload, reset-failed, unit
started; model `inkling-4x192k-agent` serving, program `113c95b7` verified; `scripts/casper-serve-ready.sh`
`READY: models=1 probe=READY`. Production was down ~9 s.

## Friction

- The reference package as published has a weight schema mismatch with the checkpoint pinned in
  its own `model.json` and REPORT.md; not discoverable until registration.
- `--device=task` compiles an `x86-avx512` target and fails on a sampling kernel first, hiding the
  real error until the GPU window.

## Second attempt: ggml-org Inkling-2-Mini-NVFP4.gguf (new naming) — type check fails

The ggml-org conversion (2026-11-25, 17,627,963,488 B) carries the new loop-controller names
(`blk.6.loop_q_ctrl_down.weight`, `loop_k_ctrl_*`, `loop_v_ctrl_*`, `loop_ffn_ctrl_*`,
`loop_msg_query.weight`) — the parameter-name error disappears. Registration then fails on a
per-tensor type check:

```
{"code": 11, "message": "weight 'blk.0.attn_sink_proj.weight' requires 110592 bytes from
 checkpoint source zero, but its entry has 58752"}
```

The reference program declares `view<24x2304xbf16>` for `attn_sink_proj` (24*2304*2 = 110,592 B;
`program/dispatch/hooks_dense.loom:239,332`). The ggml-org NVFP4 file stores that tensor as
GGML type 8 (Q8_0: 55296/256 = 216 blocks x 272 B = 58,752 B); the unsloth UD-Q4_K_XL file stores
it as type 30 (bf16). So the reference program is pinned to the unsloth-style dynamic-quant layout
per tensor while its naming is the new schema; no published GGUF observed here matches both.

Window 2 restored production the same way (9 s downtime).
