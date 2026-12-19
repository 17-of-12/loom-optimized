---
base_model: unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF
license: mit
tags:
- loom
- loom-serve
- gguf
- strix-halo
- speculative-decoding
- mtp
- vision
- image-text-to-text
---

# NemoChonk-Nano-95B-A7B-Preview (UD-Q4_K_XL) for AMD Loom

A [Loom](https://github.com/ROCm/hrx-system) package (`.loom` programs and a `model.json` card) for the unmodified GGUF checkpoint [unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF](https://huggingface.co/unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF) (`UD-Q4_K_XL/NemoChonk-Nano-95B-A7B-Preview-UD-Q4_K_XL-00001-of-00002.gguf`), generated on an AMD Ryzen AI Max+ 395 "Strix Halo" with the [loom-skills](https://github.com/loom-fun/loom-skills) workflow. Learn more on the [Loom ecosystem website](https://loom-fun.github.io/loom-dev/).

## Quick start

With [Lemonade](https://lemonade-server.ai/docs/guide/install/):

```bash
lemonade pull loom-fun/NemoChonk-Nano-95B-A7B-Preview-loom
```

To run with `loom-serve` directly:

```bash
pipx install "hrx-loom[hf]==0.3.0"
loom-fetch huggingface:loom-fun/NemoChonk-Nano-95B-A7B-Preview-loom:chat-1m --output=NemoChonk-Nano-95B-A7B-Preview-loom
loom-serve --model=NemoChonk-Nano-95B-A7B-Preview-loom '--device=amdgpu://?completion_spin_ns=4294967295'
```

- `completion_spin_ns=4294967295` enables active waiting for GPU completions (uses CPU while GPU work is in flight); the card's performance measurements use this setting.
- Elastic memory backing is the default; `--pool_backing=fixed` is an optional Linux setting that commits the pool up front, and is not supported for `chat-1m` on Windows 64/64 (see Memory, Presets & Windows 64/64 Fit).

## Send a request

In another terminal (`reasoning_effort` is set to `low`):

```bash
curl http://127.0.0.1:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model": "mistralai/NemoChonk-Nano-95B-A7B-Preview", "messages": [{"role": "user", "content": "Hello"}], "reasoning_effort": "low"}'
```

## Performance vs llama.cpp

Benchmark setup: GMKtec EVO-X2 (a local machine), Strix Halo at the 123 W power limit (the DevLab Strix Halo runners run at 85 W):

| metric | Loom | margin vs best llama.cpp | Loom % of roofline |
|---|---|---|---|
| decode tok/s, short prompt, recommended sampling | 50.8 | — | — |
| decode tok/s, short prompt, greedy | 56.9 | +100 % | 80 % |
| decode tok/s, 2k context, recommended sampling | 58.7 | — | — |
| decode tok/s, 2k context, greedy | 61.0 | +99 % | 73 % |
| decode tok/s, 32k context | 54.8 | — | 81 % |
| prefill tok/s, 1k document | 2075.1 | — | 44 % |
| prefill tok/s, 2k document | 2393.5 | +279 % | 52 % |
| prefill tok/s, 8k document | 2546.8 | — | 57 % |
| prefill tok/s, 16k document | 2582.6 | — | 61 % |
| prefill tok/s, 32k document | 2556.7 | — | 65 % |
| 4 streams, aggregate decode tok/s | 108.2 | — | 76 % |
| speculative decoding, drafted tokens accepted | 66 % | n/a | n/a |


**Decode on structured prompts (adaptive MTP)**

| workload | Loom greedy | Loom recommended sampling | llama.cpp Vulkan (MTP n=3) |
|---|---:|---:|---:|
| code generation (4 prompts) | 62.5 | 54.8 | 31.4 (greedy) / 28.0 (sampled) |
| math worked solutions (4 prompts) | 69.5 | 70.6 | 35.4 (greedy) / 35.6 (sampled) |
| tool calling (4 OpenAI schemas) | 71.8 | 64.5 | 35.4 (greedy) / 29.7 (sampled) |
| copy / edit (prompt-lookup + MTP) | 83.2 | 83.1 | 43.0 (greedy) / 38.8 (sampled) |

Measured on Strix Halo (Ryzen AI MAX+ 395, Radeon 8060S) at 123 W on Unsloth `UD-Q4_K_XL` (greedy at temperature 0; recommended sampling `temperature=1.0`, `top_p=1.0`, `top_k=0`, `min_p=0.005`; Vulkan baseline `llama.cpp` PR #35028 `14e7c7ad`).

**Concurrent decode responsiveness during long prompts**

With ITL-bounded mixed scheduling (`decode-itl-v3`), active decode streams stay responsive while a long prompt prefills: on Strix Halo (Ryzen AI MAX+ 395, 123 W, `chat-1m`), 3 concurrent decode streams alongside a 128K prefill (`3dec+pf128k`, 137.6K tokens) measured median inter-token latency **250 ms** (max **276 ms**) vs **2,328 ms** on Main #3 (**8.3x lower ITL**), while sustaining **2,144 tok/s** prefill throughput.

**Long-context performance (`chat-1m`, native 1M context, median of 3 runs)**

| context depth | Loom prefill tok/s | Loom decode tok/s | notes |
|---|---:|---:|---|
| 128K | 2362.7 | 58.5 | median of 3 runs, Unsloth `UD-Q4_K_XL`, `chat-1m` (`--pool_backing=elastic`) |
| 256K | 2129.3 | 53.6 | median of 3 runs, Unsloth `UD-Q4_K_XL`, `chat-1m` (`--pool_backing=elastic`) |
| 1M admission | — | — | Admitted `1048495` tokens cleanly |

**Methodology**

- Compared: Loom against llama.cpp ROCm (build not recorded), llama.cpp Vulkan `llamacpp-vulkan/pr35028-14e7c7ad`; the same GGUF, the same machine, power mode and job, the same prompts; Loom served with the active wait. Values are the median of 1 sessions (4 streams: median of 3); Loom is timed by the client, llama.cpp by its server.
- Out of the box on both engines: Loom serves the preset shipped in this package; llama.cpp runs its build defaults plus only the server arguments listed below (offload, context and slots, and on the 1-stream rows the drafting flags that match Loom's drafting). No tuning sweep on either engine.
- Drafting, 1-stream rows (decode, decode_2k, decode_32k, prefill): MTP (unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF / mtp-NemoChonk-Nano-95B-A7B-Preview-Q8_0.gguf) on both engines; draft depth: Loom 7, llama.cpp --spec-draft-n-max 3 (each engine its own). Each engine is loaded once for all these rows.
- 4 streams: both engines loaded with drafting off, 4 parallel requests, aggregate tokens per second.
- Rows: decode = short-context decode; decode_2k / decode_32k = decode after a ~2k / ~32k-token context; prefill_Nk = prompt processing of an N k-token prompt; streams4 = 4-stream aggregate decode. A margin within +-3 % (the measured same-runner noise) is a tie.
- llama.cpp ROCm server arguments: `not supported on ROCm 7.2; see Vulkan column (--spec-type draft-mtp --spec-draft-n-max 3, commit 14e7c7ad)`.
- llama.cpp Vulkan server arguments: `llama-server --spec-type draft-mtp --spec-draft-n-max 3 on Unsloth UD-Q4_K_XL (perf.py p4 greedy & T=1 min_p=0.005) + llama-bench pp2048 d=0 (Vulkan PR #35028, 14e7c7ad)`.
- Not supported / not measured: llama.cpp ROCm: ROCm/HIP build not supported on ROCm 7.2 (clang compiler bug); margins use llama.cpp Vulkan commit 14e7c7ad on Strix Halo (123 W) on Unsloth UD-Q4_K_XL; llama.cpp ROCm: Weights: unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF @ 25d0e957 (2-shard UD-Q4_K_XL + MTP Q8_0 + Pixtral mmproj-BF16); default chat-1m (--pool_backing=elastic); llama.cpp ROCm: Windows 128 GB (64/64 WDDM): chat-1m runs with default elastic pool (52.2 GiB, 11.8 GiB headroom); leaves 0.2 GiB and is not supported for chat-1m on Windows; llama.cpp ROCm: Includes hrx-system#4101 fix (nc_chat.loom @text_render_tool_v2 multi-turn assistant tool-call history rendering; thanks to reporter); llama.cpp Vulkan: llama-server Vulkan MTP n=3 on Strix Halo (123 W) on Unsloth UD-Q4_K_XL (commit 14e7c7ad, perf.py p4) for decode/code/math/tool/2k + sampled (t1_p1_k0_m0.005); llama-bench cold d=0 for prefill_2k (630.9); llama.cpp Vulkan: 32k/128k margins omitted as not like-for-like (llama-bench is undrafted & append-only: d=32K pp2048 521.4 / tg128 30.8; d=128K pp2048 354.3 / tg128 27.7 tok/s); llama.cpp Vulkan: ROCm/HIP llama.cpp build not supported (ROCm 7.2 clang bug); Vulkan commit 14e7c7ad is the only GPU llama.cpp baseline on Strix Halo.
- Measured on AMD RYZEN AI MAX+ 395 w/ Radeon 8060S (GMKtec EVO-X2, 123 W), AMD Radeon 8060S Graphics (gfx1151), Ubuntu 24.04, a local machine (not an AMD DevLab Dispatch runner), in its 123 W power mode (BIOS performance mode); the DevLab Strix Halo runners run at 85 W. Every engine in this table was measured in the same job, interleaved, at the same power: Loom 120 W / 2.85 GHz (median package power and GPU clock while busy, amdgpu hwmon samples every 0.2 s).
- Rows marked recommended sampling: the model's recommended sampling (`temperature 1.0, top_p 1.0, top_k 0, min_p 0.005`), fixed seeds, the same request fields on every engine and the same sessions rule as the greedy rows: what a user gets by default. Rows marked greedy decode with temperature 0; prefill does not depend on sampling.
- Margin vs best llama.cpp: (Loom / max(ROCm, Vulkan) - 1) × 100 %, using the available measured tokens/s for each row on this GPU. With only one valid backend, that backend is used.
- Raw throughput, roofline ceilings and measurement sources are in [info.json](info.json).
- Measured 2026-12-18; device AMD RYZEN AI MAX+ 395 w/ Radeon 8060S (GMKtec EVO-X2, 123 W), AMD Radeon 8060S Graphics (gfx1151), Ubuntu 24.04; hrx-loom `0.3.0` (hrx-system `e2c41a7`); source: local run evox2-123w-nemochonk-94d60f3-20261218.
- llama.cpp Vulkan: measured 2026-12-18; source: local run evox2-123w-nemochonk-94d60f3-20261218.
- Drafted tokens accepted: the share of the drafter's proposed tokens the model accepted during the `spec` gate's requests.
- Roofline: the hardware ceiling for this GGUF on AMD Ryzen AI Max+ 395 "Strix Halo" (gfx1151) at 228 GB/s and 48 TFLOP/s sustained at 123 W (spec 59), from loom-roofline `roofline.py` (loom-skills `0d4b46e`); decode rows with speculative decoding: verify passes × (1 + acceptance × depth 3) tokens per pass, the drafter's cost not counted, with the acceptance measured in the row's own session: decode 54 %, decode at 2k 65 %, decode at 32k 53 %; 4 streams run without drafting, so its ceiling is single-pass; the 4-stream ceiling of this mixture-of-experts model assumes the four streams route to the same experts (the bound a run may not exceed).
- — not measured; n/a not applicable.


## Memory, Presets & Windows 64/64 Fit

- **Linux (128 GB Strix Halo)**: default preset `chat-1m` (native 1M context, `rows=4`, `prefill_capacity=4096`, `draft_depth=3`, Pixtral Vision) runs at `~52.9 GiB` under the default `--pool_backing=elastic`.
- **Windows 128 GB (64/64 WDDM)**: `chat-1m` runs with the **default elastic pool** (`52.2 GiB` committed post-warmup, **`11.8 GiB` dedicated VRAM headroom**, growing cleanly up to the `63.6 GiB` cap with `0.7 GiB` shared and zero WDDM TDR up to `4K` / `1540x1540` images). `--pool_backing=fixed` leaves `0.2 GiB` on 64 GiB dedicated VRAM and is **not supported for `chat-1m` on Windows**.

| preset | context | rows | prefill_capacity | draft_depth | headline decode / c4 tok/s |
|---|---:|---:|---:|---:|---|
| `chat-1m` | 1,048,576 | 4 | 4096 | 7 | default; dec 56.9, c4 108.2 |
| `chat-128k` | 131,072 | 1 | 2048 | 7 | opt-in preset |
| `chat-32k` | 32,768 | 1 | 4096 | 7 | opt-in preset |
| `chat-4x8k` | 8,192 | 4 | 2048 | 0 | opt-in preset |

## Features

| feature | status | detail |
|---|---|---|
| API | ✅ | OpenAI-style `/v1/chat/completions` |
| tool calling | ✅ | OpenAI-style `tools` and `tool_calls` |
| reasoning / thinking | ✅ | always on |
| reasoning effort | ✅ | `reasoning_effort`: high, low, max (default high) |
| speculative decoding | ✅ | MTP, depth 7, on by default; drafter [unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF](https://huggingface.co/unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF) |
| image input | ✅ | OpenAI-style `image_url` parts; projector `mmproj-BF16.gguf` |
| audio input / output | — | not applicable |
| sampling | ✅ | on by default (temperature 1.0, top_p 1.0, top_k 0, min_p 0.005); request fields `temperature`, `top_p`, `top_k`, `seed` |
| context size | ✅ | 1,048,576 tokens per request |
| concurrency | ✅ | 4 concurrent requests |
| max output tokens | ✅ | 65,536 (preset `max_tokens`) |

## Correctness

| gate | description | result |
|---|---|---|
| `kernel_tests` | Unit tests of the generated kernels against reference implementations | ✅ pass (16/16 GPU + 25/25 num3 (0 page faults)) ¹ |
| `golden` | llama.cpp reference recorded on the same GGUF: greedy tokens and top-5 log-probs, short prompts and 1k-32k documents | ✅ pass (llama.cpp CPU 14e7c7ad on Unsloth UD-Q4_K_XL) ¹ |
| `compare` | Greedy output vs the llama.cpp reference, token by token; every divergence is a near-tie | ✅ pass (0/10 bad, 10/10 pos0, 12 stage-bands PASS) ¹ |
| `kl` | How close Loom's next-word probabilities are to the model's exact math (an f32 run of the same GGUF), on thousands of next-word predictions in 1-2k-token documents and in short chat prompts: no further from it than llama.cpp, allowing llama.cpp's own variation across its settings. When it passes, a reply word where Loom picks a different word than llama.cpp, 1-2k tokens in and in a close call no wider than llama.cpp's own, is a note, not a failure (never in a tool call) | ❌ no evidence |
| `vision` | Image input vs llama.cpp with the same projector: identical prompt tokens, replies equal up to near-ties | ✅ pass (220&640 exact + 4K/1540p + cache iso) ¹ |
| `consistency` | Concurrent requests give the same output as the same requests run alone | ✅ pass (concurrent differs from solo only at logged near-ties) ¹ |
| `spec` | Speculative decoding on gives exactly the output of speculative decoding off | ✅ pass (chat-1m 26/26 exact) ¹ |
| `agent` | Multi-turn tool-calling loop: exact prompt rendering, history reuse, valid tool calls, output vs llama.cpp | ✅ pass (3-turn tools, T1 NEAR_TIE) ¹ |
| `agent_think_off` | The tool-calling loop with thinking off | — not applicable |
| `sampling` | temperature, top_k and seed behave as specified (and min_p and the presence / frequency / repeat penalties, in packages that have them); first-token distribution matches llama.cpp | ✅ pass (sampling_check + min_p 0.005) ¹ |
| `logits` | Host logits readback (llm.logits on): at T=0 every returned row's argmax is the device's token, the top-k matches llama.cpp, greedy text is unchanged | — not applicable |
| `decision` | Decision answers (choice, score, noul probabilities) vs llama.cpp on the same prompts | — not applicable |

- ¹ local run evox2-123w-nemochonk-94d60f3-20261218-gates, LEVEL=full, 2026-12-18; device AMD RYZEN AI MAX+ 395 w/ Radeon 8060S (GMKtec EVO-X2, 123 W), AMD Radeon 8060S Graphics (gfx1151), Ubuntu 24.04; hrx-loom `0.3.0` (hrx-system `e2c41a7`).
- Gates are the loom-benchmark correctness gates (`gates.sh`); a gate without a recorded run shows no evidence.

- **Multi-turn tool-call history fix (`ROCm/hrx-system#4101`)**: fixed `@text_render_tool_v2` in `nc_chat.loom` so assistant tool calls in multi-turn conversation history render in full (verified against `llama.cpp` CPU across 53 B / 2 KB / 20 KB args, multi-call turns, and empty/null/text/absent content; thanks to `pscTheOne` for the report and `benvanik` for the fix).

## Files

- `model.json` / `model.json.lock`: the card and the pinned source files (sha256 checked by `loom-fetch`).
- `program/*.loom`, `weights.loom`: the generated Loom programs.
- `tokenizer.json`: the tokenizer.
- `llm_config.json`: the configuration the programs were generated from.
- `info.json`: the measurements, gate evidence and versions this card shows; everything else comes from the files above.
- `REPORT.md`: how the values above were measured: setup, commands and the value of every run.

Versions: card schema `loom-card/3`; loom-skills `0d4b46e`; hrx-loom `0.3.0` (hrx-system `e2c41a7`); card generator `f47044f`.

Source files, fetched by `loom-fetch` from their own repositories:

- checkpoint: [unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF](https://huggingface.co/unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF) @ `25d0e95`, `UD-Q4_K_XL/NemoChonk-Nano-95B-A7B-Preview-UD-Q4_K_XL-00001-of-00002.gguf`
- drafter: [unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF](https://huggingface.co/unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF) @ `25d0e95`, `mtp-NemoChonk-Nano-95B-A7B-Preview-Q8_0.gguf`
- projector: [unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF](https://huggingface.co/unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF) @ `25d0e95`, `mmproj-BF16.gguf`
