---
base_model: mistralai/NemoChonk-Nano-95B-A7B-Preview
license: mit
tags:
- loom
- loom-serve
- safetensors
- strix-halo
- speculative-decoding
- mtp
- vision
- image-text-to-text
---

# NemoChonk-Nano-95B-A7B-Preview for AMD Loom

A [Loom](https://github.com/ROCm/hrx-system) package (`.loom` programs and a `model.json` card) for the unmodified safetensors checkpoint [mistralai/NemoChonk-Nano-95B-A7B-Preview](https://huggingface.co/mistralai/NemoChonk-Nano-95B-A7B-Preview) (`consolidated-00001-of-00004.safetensors`), generated on an AMD Ryzen AI Max+ 395 "Strix Halo" with the [loom-skills](https://github.com/loom-fun/loom-skills) workflow. Learn more on the [Loom ecosystem website](https://loom-fun.github.io/loom-dev/).

## Quick start

With [Lemonade](https://lemonade-server.ai/docs/guide/install/):

```bash
lemonade pull loom-fun/NemoChonk-Nano-95B-A7B-Preview-safetensors-loom
```

To run with `loom-serve` directly:

```bash
pipx install "hrx-loom[hf]==0.3.0"
loom-fetch huggingface:loom-fun/NemoChonk-Nano-95B-A7B-Preview-safetensors-loom:mtp --output=NemoChonk-Nano-95B-A7B-Preview
loom-serve --model=NemoChonk-Nano-95B-A7B-Preview '--device=amdgpu://?completion_spin_ns=4294967295' --pool_backing=fixed
```

- `completion_spin_ns=4294967295` enables active waiting for GPU completions (uses CPU while GPU work is in flight); the card's performance measurements use this setting.
- `--pool_backing=fixed` commits the preset's memory pool up front instead of growing elastic backing.

The `chat` preset serves up to 1,048,576 tokens per request with `--pool_backing=fixed`:

```bash
loom-fetch huggingface:loom-fun/NemoChonk-Nano-95B-A7B-Preview-safetensors-loom:chat --output=NemoChonk-Nano-95B-A7B-Preview
loom-serve --model=NemoChonk-Nano-95B-A7B-Preview '--device=amdgpu://?completion_spin_ns=4294967295' --preset=chat --pool_backing=fixed
```

## Send a request

In another terminal (`reasoning_effort` is set to `low`):

```bash
curl http://127.0.0.1:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model": "mistralai/NemoChonk-Nano-95B-A7B-Preview", "messages": [{"role": "user", "content": "Hello"}], "reasoning_effort": "low"}'
```

## Performance vs vLLM

Benchmark setup: AMD DevLab Dispatch Strix Halo runners at the 85 W power limit:

| metric | Loom | Loom % of roofline | margin vs vLLM |
|---|---|---|---|
| decode tok/s, short prompt | 27.8 | — | — |
| decode tok/s, 2k context | 29.4 | — | — |
| decode tok/s, 32k context | 27.5 | — | — |
| prefill tok/s, 1k document | 829.3 | — | — |
| prefill tok/s, 2k document | 1166.5 | — | — |
| prefill tok/s, 8k document | 1307.3 | — | — |
| prefill tok/s, 16k document | 1325.2 | — | — |
| prefill tok/s, 32k document | 1319.6 | — | — |
| 4 streams, aggregate decode tok/s | 53.7 | — | — |
| speculative decoding, drafted tokens accepted | 78 % | n/a | n/a |

**Methodology**

- No baseline engine is measured on this card: llama.cpp cannot read the safetensors checkpoint, and vLLM ROCm has no rows yet. The Loom column is one DevLab session on the same runner and job as the roofline; rates are timed by the client. Values are the median of 3 sessions (a session's value is the median of its samples: 4 samples for decode_2k; one sample for the others) (4 streams: median of 3).
- Rows: decode = short-context decode; decode_2k / decode_32k = decode after a ~2k / ~32k-token context; prefill_Nk = prompt processing of an N k-token prompt; streams4 = 4-stream aggregate decode.
- Not supported / not measured: vLLM ROCm: vLLM ROCm 0.18.0 cannot load mistral_large5 preview checkpoint (requires Mistral's CUDA-only fork).
- Measured on AMD RYZEN AI MAX+ 395 w/ Radeon 8060S (GMKtec EVO-X2, 85 W), AMD Radeon 8060S Graphics, Ubuntu 26.10, a named machine (this GPU has no DevLab runner); both engines ran on it.
- Other engine margins use (Loom / engine - 1) × 100 % for each row.
- Raw throughput, roofline ceilings and measurement sources are in [info.json](info.json).
- Measured 2026-12-18; device AMD RYZEN AI MAX+ 395 w/ Radeon 8060S (GMKtec EVO-X2, 85 W), AMD Radeon 8060S Graphics, Ubuntu 26.10; hrx-loom `0.3.0` (hrx-system `e2c41a7`); source: named-machine run.
- Strix Halo performance measured on programs `76c40f5`; the default path of this package (sha256 `0e9e280`) is identical after canonicalization (only program/control.loom changed (JSON \uXXXX unescaping in tool definitions and arguments); all GPU stages byte-identical; checked 2026-12-18).
- Drafted tokens accepted: the share of the drafter's proposed tokens the model accepted during the `spec` gate's requests.
- Roofline: not computed.
- — not measured; n/a not applicable.

## Features

| feature | status | detail |
|---|---|---|
| API | ✅ | OpenAI-style `/v1/chat/completions` |
| tool calling | ✅ | OpenAI-style `tools` and `tool_calls` |
| reasoning / thinking | ✅ | always on |
| reasoning effort | ✅ | `reasoning_effort`: low, high, max (default high) |
| speculative decoding | ✅ | MTP, depth 1, on by default |
| image input | ✅ | OpenAI-style `image_url` parts; projector `consolidated-00003-of-00004.safetensors` |
| audio input / output | ? | not determined |
| sampling | ✅ | `temperature`, `top_p`, `top_k`, `seed` |
| context size | ✅ | 1,048,576 tokens per request |
| concurrency | ✅ | 4 concurrent requests |
| max output tokens | ✅ | 8,192 (preset `max_tokens`) |

## Correctness

| gate | description | result |
|---|---|---|
| `kernel_tests` | Unit tests of the generated kernels against reference implementations | ✅ pass (64/64) ¹ |
| `golden` | llama.cpp reference recorded on the same GGUF: greedy tokens and top-5 log-probs, short prompts and 1k-32k documents | ❌ no evidence |
| `compare` | Greedy output vs the llama.cpp reference, token by token; every divergence is a near-tie | ❌ no evidence |
| `kl` | How close Loom's next-word probabilities are to the model's exact math (an f32 run of the same GGUF), on thousands of next-word predictions in 1-2k-token documents and in short chat prompts: no further from it than llama.cpp, allowing llama.cpp's own variation across its settings. When it passes, a reply word where Loom picks a different word than llama.cpp, 1-2k tokens in and in a close call no wider than llama.cpp's own, is a note, not a failure (never in a tool call) | ❌ no evidence |
| `vision` | Image input vs llama.cpp with the same projector: identical prompt tokens, replies equal up to near-ties | ❌ no evidence |
| `consistency` | Concurrent requests give the same output as the same requests run alone | ✅ pass ² |
| `spec` | Speculative decoding on gives exactly the output of speculative decoding off | ✅ pass (16/16 identical (incl. sampled & vision); 78% acc) ² |
| `agent` | Multi-turn tool-calling loop: exact prompt rendering, history reuse, valid tool calls, output vs llama.cpp | ✅ pass (6/6 turns + scripted non-ASCII; no reference) ² |
| `agent_think_off` | The tool-calling loop with thinking off | — not applicable |
| `sampling` | temperature, top_k and seed behave as specified (and min_p and the presence / frequency / repeat penalties, in packages that have them); first-token distribution matches llama.cpp | ✅ pass (temp 0, top_k 1, seed; no reference dist) ³ |
| `logits` | Host logits readback (llm.logits on): at T=0 every returned row's argmax is the device's token, the top-k matches llama.cpp, greedy text is unchanged | ❌ no evidence |
| `decision` | Decision answers (choice, score, noul probabilities) vs llama.cpp on the same prompts | — not applicable |

- ¹ local run, 2026-12-18; device AMD RYZEN AI MAX+ 395 w/ Radeon 8060S, AMD Radeon 8060S Graphics, Ubuntu 26.10; hrx-loom `0.3.0` (hrx-system `e2c41a7`).
- ² named-machine run, LEVEL=full, 2026-12-18; device AMD RYZEN AI MAX+ 395 w/ Radeon 8060S (GMKtec EVO-X2, 85 W), AMD Radeon 8060S Graphics, Ubuntu 26.10; hrx-loom `0.3.0` (hrx-system `e2c41a7`).
- ³ local run, LEVEL=dev, 2026-12-18; device AMD RYZEN AI MAX+ 395 w/ Radeon 8060S, AMD Radeon 8060S Graphics, Ubuntu 26.10; hrx-loom `0.3.0` (hrx-system `e2c41a7`).
- Gates are the loom-benchmark correctness gates (`gates.sh`); a gate without a recorded run shows no evidence.

## Files

- `model.json` / `model.json.lock`: the card and the pinned source files (sha256 checked by `loom-fetch`).
- `program/*.loom`, `weights.loom`: the generated Loom programs.
- `tokenizer.json`: the tokenizer.
- `llm_config.json`: the configuration the programs were generated from.
- `info.json`: the measurements, gate evidence and versions this card shows; everything else comes from the files above.
- `REPORT.md`: how the values above were measured: setup, commands and the value of every run.

Versions: card schema `loom-card/3`; loom-skills unknown; hrx-loom `0.3.0` (hrx-system `e2c41a7`); card generator `ccb275c`.

Source files, fetched by `loom-fetch` from their own repositories:

- checkpoint: [mistralai/NemoChonk-Nano-95B-A7B-Preview](https://huggingface.co/mistralai/NemoChonk-Nano-95B-A7B-Preview) @ `9cd610c`, `consolidated-00001-of-00004.safetensors`
- projector: [mistralai/NemoChonk-Nano-95B-A7B-Preview](https://huggingface.co/mistralai/NemoChonk-Nano-95B-A7B-Preview) @ `9cd610c`, `consolidated-00003-of-00004.safetensors`
