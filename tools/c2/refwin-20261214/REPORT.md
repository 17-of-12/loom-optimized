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

## Third attempt: the pinned checkpoint is published — unsloth `Mainline_Support` (sha `e6427665…`)

The checkpoint the reference's own `model.json.lock` pins is
`@checkpoint/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf_file`
(size 17 629 760 736, sha256 `e64276656f072e9b2197a61723667cbdb71da66a716ffd966e572c21088f3cd3`).
It is on Hugging Face under `unsloth/Inkling-2-Mini-GGUF`: the repo now carries two folders,
`Mainline_Support/` (the new-schema files, = the top-level files) and `Old_Support/` (the
old-schema files). The file deployed at `/opt/loom/Inkling-2-Mini-fp8kv/parameter/` is the
`Old_Support` one (sha256 `e62d463c…`, 17 629 759 456 B). The two differ in the loop-controller
schema: `loop_attn_*/loop_k_*/loop_v_*/loop_mlp_*` + global `loop_res_query`/`loop_kv_res_query`
(old) vs `loop_q_ctrl_*/loop_k_ctrl_*/loop_v_ctrl_*/loop_ffn_ctrl_*` + per-layer
`loop_msg_query.weight` (new); and `attn_sink_proj` is BF16 (type 30) in both.

First window with the pinned file (2026-12-15T00:13:34Z): **registration ready in ~3 s**.
The run then hit a harness defect (`ModuleNotFoundError: No module named 'shell_command'`, then
`chat_probe`); both modules were copied from the installed skills
(`~/.pi/agent/skills/loom-benchmark/scripts/shell_command.py`,
`~/.pi/agent/skills/loom-port-llm/starter/chat_probe.py`). The complete window followed at
00:14:18Z and measured the reference on casper GPU 1 (`--preset=chat-r9700`,
`completion_spin_ns=4294967295`, pool fixed, 4 streams):

- `c4_steady`: **229.8 tok/s** aggregate (4 streams, window 6.91 s, 400 tokens per stream; warmup 229.4/228.4/227.7).
- 4x33K workload (prompts sha `9beebe04…`, 4 sessions x 33,390 tokens, `--max-new 16`, temperature 0, seed 7):
  **238.72 tok/s** aggregate decode; TTFT 29.84 s on three sessions (the fourth 40.10 s, 91.45 tok/s — a scheduler outlier).
  Evidence: `summary-mainline-20261215.json` in this directory; on casper
  `/home/austinsr/refwin-20261214/{summary.json,driver.log}`.
- dispatch capture: `/home/austinsr/refwin-20261214/ref-step.irpf`, 112 510 679 B, sha256
  `c8704c5e9db52e06a6da5ed2b8ea1168503833445cfbd30db10508bf2433596e` (not yet analyzed).
- restore: production back on `113c95b7`, `READY: models=1 probe=READY`; downtime ~10 s.

Also: `hf` on casper logged `Permission denied` writing its xet log because
`~/.cache/huggingface/xet` was root-owned; chowned to austinsr (fallback to console logging was
harmless to the download).
