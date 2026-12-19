# Credits & Acknowledgments

- **Tool-call history rendering length fix (`@text_render_tool_v2` in `program/nc_chat.loom`)**:
  Reported by **pscTheOne** and diagnosed/fixed by **benvanik** in `ROCm/hrx-system#4101`
  (returning actual byte length via `buffer.length %rendered` instead of hard-coded `1`, which
  truncated assistant tool calls in multi-turn chat history to `[`).
- **Incomplete tool-call marker & parser edge-case repro (`@text_output_next_v2`, `@text_parse_tools_v2` in `program/nc_chat.loom`)**:
  Repro and failure reports (`content: "["`, failed/truncated tool parses) by **gurnben** and **jaberrio** in `ROCm/hrx-system#4099`.
- **Quote/escape-aware brace-balanced JSON tool-call scanner (`@nc_scan_json_obj` in `program/nc_chat_util.loom`)**:
  Adapted from `boomskats/gufochonk` (MIT License).
- **Exact suffix-match prompt-lookup speculation (`lookup=7` on single-pass `s_dec8`, `program/kernel/nc_mtp_lookup.loom` & `program/kernel/nc_linear_t8.loom`)**:
  Adapted in Loom IR from `jaedync/crucible-strix-halo` (Jaedyn / `jaedync`, commit `d7ab941b`, Apache-2.0): https://github.com/jaedync/crucible-strix-halo
- **Exact WMMA Q4_G32 Cauchy-Schwarz `lm_head` screen (`program/kernel/nc_head_screen_q4.loom`)**:
  Adapted in Loom IR from `jaedync/crucible-strix-halo` (Jaedyn / `jaedync`, commit `d7ab941b`, `v0.46.8`, Apache-2.0): https://github.com/jaedync/crucible-strix-halo
- **Prefill Panel-A K=64 + per-shape hybrid dense WMMA** (`program/kernel/nc_{linear_wmma,hc_fused,gdp_prefill_f16,dsa_attn}.loom`): K=64 Panel-A activation layout & per-shape hybrid dense prefill inspired by `jaedync/crucible-strix-halo @ d7ab941b` (Apache-2.0); engineered in Loom IR by `nc-batch` & `nc-prefill`.
- **Mega-grid T8-D/T8-E3 decode fusion (`program/kernel/nc_linear_t8de.loom`)**: Fused decode MoE/FFN projections inspired by `jaedync/crucible-strix-halo @ d7ab941b` (Apache-2.0); engineered in Loom IR by `nc-decode`.
- **Streaming UTF-8 multi-byte split (`@text_output_next_v2`, `@nc_until_marker` in `program/nc_chat{,_util}.loom`, `ROCm/hrx-system#4116`)**:
  **@ikwihad** reported and root-caused the UTF-8 streaming split, with a proposed package diff (our Main #4 fix addressed the same root cause).
- **Direct `[TOOL_CALLS]` inside unclosed `[THINK]` state-invariant corner case & fix (`@text_output_next_v2` in `program/nc_chat.loom`, `ROCm/hrx-system#4116`)**:
  Reported and fixed by **@benvanik** (preserving `next = 1` when `end == previous` to satisfy `loom-serve` `chat.c` non-advancing cursor invariant).
- **Exact ReLU^2 zero-skipping routed-expert W2 decode on unified K-major MXFP4 layout (`program/kernel/nc_moe_mxfp4_dn_km.loom`, `program/nc_weights.loom`)**:
  Idea from **@ilintar** and **Astra** (2026-12-18); prior art on predictor-free exact zero-skipping down-projections from **ProSparse** (Song et al., arXiv:2402.13516); gfx11 `v_perm_b32` MXFP4 LUT decode adapted from `inkling2-moe`; unified K-major W2 layout co-designed with `nc-kernels` for both decode and prefill; 0-scratch in-place `768x128 = (6x128)x128` block-square + cycle-following transpose decomposition adapted from **Catanzaro, Keller, and Garland** (PPoPP 2014, arXiv:1401.7662).
- **Lossless in-place 2-bit UE8M0 expert-scale packing on trunk `ffn_up_exps` + blocked-16 decode grid swizzle (`program/kernel/nc_moe_mxfp4_{dec,pf}.loom`, `program/nc_weights.loom`)**:
  2-bit delta-encoded UE8M0 scale packing idea adapted from `jaedync/crucible-strix-halo` (Jaedyn / `jaedync`, commit `d7ab941b`, Apache-2.0, Technique T6): https://github.com/jaedync/crucible-strix-halo ; 0-scratch in-place compactor, blocked-16 decode swizzle & fused `TM=64` reader by `nc-kernels`; `@nc_moe_pf_up_tm128_t6` reader by `nc-batch`.
- **Dynamic 4-row sampled speculative verification tree (`program/kernel/nc_mtp_tree.loom`, `program/kernel/nc_mtp_coupled_gumbel.loom`, `program/kernel/nc_gdp_spec.loom`, `program/kernel/nc_dsa_{attn,idx,idx_dec_mq,topk_mwg}.loom`)**:
  Dynamic speculative tree concept inspired by `jaedync/crucible-strix-halo` (Jaedyn / `jaedync`, commit `d7ab941b`, Apache-2.0, Technique T2): https://github.com/jaedync/crucible-strix-halo ; 0-byte-VRAM 1-snapshot depth-first 4-row tree (mode 1: [a,d0,d1,d0_alt] & mode 2: [a,d0,d1,d1_alt]) with 75%-occupancy 41,488 B LDS GDP verify + accept-mask commit co-engineered in Loom IR by `nc-gdp` and `nc-mtp` (exact keyed Philox top-2 Gumbel-max planner, `skip`-encoded DSA tree masking, and conditional KV/residual fixup).
