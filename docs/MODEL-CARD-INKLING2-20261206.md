# Inkling 2 Mini: the model card facts a kernel port needs

Written 2026-12-06 after two days of kernel work without having read the model card. That is the
failure this document exists to prevent: every fact below was needed to reason about the kernels,
several were being inferred from disassembly, and one of them (the in-model drafter) was the
single largest decode lever on the box and nobody had noticed it.

Provenance: `https://huggingface.co/thinkingmachines/Inkling-2-Mini/raw/main/config.json`,
fetched 2026-12-06; drafter format from `unsloth/Inkling-2-Mini-GGUF/dspark/README.md`; card and
blog from Thinking Machines. Quote these, not memory, when a number here is disputed.

## Text model (`text_config`)

| field | value | why it matters to a kernel |
|---|---|---|
| `architectures` | `Inkling2LoopForConditionalGeneration`, `model_type` `inkling2_loop` | it is a **looped** transformer; a port that assumes 24 straight passes is wrong by 2x on 12 of them |
| `hidden_size` | 2304 | matches the 2304-wide GEMV/GEMV paths |
| `num_hidden_layers` | 24 | physical layers; 48 visits after the loop |
| `loop_config` | `core_start 6`, `core_end 18`, `num_passes 3` | layers 6-17 run three times: 12 x 3 = 36, plus 12 outer = **48 visits**. Our "24 layers, 12-12 looped x3" note is this, and the DRAM traffic of the middle 12 is paid three times per token |
| `num_attention_heads` / `_kv` / `head_dim` | 24 / 8 / 128 | GQA 3:1, 128-wide heads |
| `local_layer_ids` | 20 ids: 0-4, 6-10, 12-16, 18-22 | **20 of 24 layers are sliding-window**; the globals are 5, 11, 17, 23 |
| derived | 40 SWA visits, 8 global visits | layer 5 (1) + 11 (3) + 17 (3) + 23 (1) = 8 global visits. Our notes say "40 sliding-window visits" and "8 global attention layers" -- those cardinalities are correct and now have a source |
| `sliding_window_size` | 1024 | matches `%cWIN 1024` in the SWA kernels |
| `rel_extent` / `d_rel` | 1024 / 16 | relative-position bias tables; the span kernel's bias path |
| `qk_l2_clip_threshold` | 22.627416997969522 (= 16*sqrt2) | an L2 clip on q/k; a port that drops it diverges at depth, and the constant is not guessable |
| `rel_l2_clip_threshold` | 8.0 | same, on the relative term |
| `log_scaling_n_floor` / `log_scaling_alpha` | 8192 / 0.1 | **attention log-scaling above 8192 tokens**. Check explicitly that the deployed kernels apply it; a port without it looks fine at 8K and degrades at 126K |
| `sconv_kernel_size` | 4 | the short-conv path |
| `n_routed_experts` / `num_experts_per_tok` | 128 / 8 | matches the MoE kernels' top-8 of 128 |
| `intermediate_size` | 1152 | the `k1152` in the dn kernel name |
| `n_shared_experts` | 0 | there is no shared expert; a kernel that adds one is adding a phantom |
| `route_scale` | 8.0 | post-top-k routing scale |
| `mlp_gate_softcap` / `mlp_up_softcap` | 4.0 / 25.0 | tanh-style softcaps inside the MoE activation |
| `final_logit_softcapping` | 30.0 | final softcap before sampling |
| `use_value_norm_no_gamma` | true | value norm without a learned gamma |
| `log_scaling` + `qk_l2_clip` together | | these two are exactly the class of thing that is invisible in a 2K probe and wrong at depth |
| `quantization_config` | `modelopt` / `NVFP4` | the checkpoint is NVFP4; our APU program runs fp8 KV with NVFP4 experts, which is why the KV is ours and the experts follow the card |

## The drafter is IN the model, not a separate download

`mtp_config`: 3 hidden layers, hidden 2304, 24 heads / 8 KV, head_dim 128, `intermediate_size`
9216, `sliding_window_size` 1024, **`block_size` 8**, `markov_rank` 256,
`markov_head_type` `rnn_hidden`, **`target_layer_ids` [5, 23, 41, 48]**.

Those target ids are *visit* indices across the 48 visits -- that is why the drafter needs
looped-layer support and why it is shipped as its own GGUF for engines that cannot reach into the
target's activations. Per the Unsloth drafter README: the files are "converted from Inkling 2
Mini's own 3-layer block drafter (`mtp.safetensors`, block size 8)", they are optional add-ons,
and **"the token embeddings and the LM head are not in the files: the drafter borrows the
target's."** It is a head of this model, not a separately trained draft model.

Consequences:

- The file we serve (`dspark-Inkling-2-Mini-Q8_0.gguf`, 54 tensors, `architecture = dflash`,
  sha256 `2ec78510da837e8fc3be54a14757a0c5fbd2d8d9e85a0d92853fafdf674f3773`) is correct and is the
  same file casper serves.
- Depth is bounded by the trained block: llama.cpp clamps `--spec-draft-n-max` to 7, defaults to
  3, and Unsloth measured **2** fastest for this model. **Live 2026-12-18:** casper runs
  `draft_depth 0` since ledger row 21 (rows>1 draft gate makes d>0 pure cost at rows=4); strix-play
  runs `draft_depth 3` since ledger row 18 on the rebased program (`docs/DRAFTING-RECORD-20261206.md`).

## Measured on the APU (2026-12-06, production program BF, 38,426-token prompt, T=1.0)

| setting | decode tok/s | acceptance | notes |
|---|---|---|---|
| `draft_depth 0` (live deck) | **29.45** | none | draft metrics 0/0 |
| `draft_depth 2` + cache 2 (casper's settings) | **26.79** | **46.3 %** (62 accepted / 134 proposed) | ready in 9.7 s; no pool error |

So on the APU at 32K the head **accepts at 46 % and still costs 9 % of decode** -- the drafter's
own per-step cost is not repaid by 1.46 tokens per step. This is consistent with the Nov 30
measurement (+12 % at 2.9K, -4 % at 4x192K): the head pays only at short context here. It does
**not** explain the gap to the official benchmark, which was the claim it was supposed to support.
That claim is withdrawn in `docs/OFFICIAL-BENCH-COMPARISON-20261206.md`.

**2026-12-18 correction:** the table above is the old pre-rebase BF program `854354a3…`; under trap
47b do not carry its -9 % to the rebased program `c8ab834b…`, where d3 measured **+19.8 % at 32K
and +35.4 % at 132K** over d0 (`tools/c2/apu-deployed-d3-decode-20261207/REPORT.md`). The in-model
head's measured cost is ~0.36 GiB weights + ~0.7-1.7 GiB draft region/state; the old 21.4 GiB
"retained state" figure was deactivated primary weights and is retracted (`docs/POSTMORTEM-DSPARK-POOL-20261202.md`).

Open question worth one window: is the deficit in the drafter kernels (`@g_dsp_*`, 45 of them) or
in the verify step's batching? A 2.9K A/B and a 32K A/B with acceptance counters on both sides
would separate them, and this is the one place where reading the card changed the priority order.

## Rule

Before writing or optimising a kernel for a model: fetch its `config.json` and its card, and write
the table above into the project. Inferring `d_rel`, `qk_l2_clip_threshold`, `log_scaling_*`,
`route_scale`, the softcaps or the drafter's block size from disassembly is both slower and less
reliable than reading six fields.
