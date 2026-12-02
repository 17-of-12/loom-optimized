# MCP Tooling Audit — AMD/Lean (venus, 2026-12-01)

Host `austinsr-Venus-series` (Strix Halo APU, x86_64, glibc 2.43): no ROCm/GPU toolchain
(`rocm-smi`/`rocminfo`/`hipcc` absent); casper/balthasar untouched. Installs: isolated venvs
`/home/austinsr/mcp/<tool>/venv` (Python 3.12 via uv), clones `/home/austinsr/mcp-src/`; nothing auto-starts,
every server terminated after handshake.

## Existence (git ls-remote HEAD — all repos exist, all cloned OK)

`AMDResearch/intellikit 1502212987e9` · `pwilkin/ROCprofGUI b9e5b8cf7761` (no release tags — source build only) · `AMD-AGI/Magpie 7f80410b9f20` · `project-numina/lean-lsp-mcp 5c0eddf0a678` (fork of oOo0oOo/lean-lsp-mcp) · `optsuite/lean-tools-mcp f18fc1b1b0b5`

## Summary table

| Tool | Licence | Install | Local GPU needed | gfx1151 support | Verdict |
|---|---|---|---|---|---|
| intellikit: metrix | MIT | pip/uv from git subdir | **Yes** — runs target app locally under rocprofv3; arch from local `rocminfo`; no ssh/remote mode in source | Yes: `GFX1151Backend`, "validated against Strix Halo" (AGENTS.md:361) | INSTALLED; unusable here (no ROCm) — box *is* gfx1151, deploy where ROCm exists |
| intellikit: rocm_mcp (hip-compiler, hip-docs, amd-smi, rocminfo) | MIT | pip/uv from git subdir | 3 of 4 need local ROCm; **hip-docs = pure docs, no GPU** | rocminfo/amd-smi report local device; docs GPU-agnostic | INSTALLED; hip-docs usable here; others only on GPU host |
| intellikit: uprof_mcp | MIT | pip/uv from git subdir | **No** — CPU-only x86 profiler; needs AMDuProfCLI binary (AMD x86 download) | N/A (CPU side) | INSTALLED; usable here once uProf CLI downloaded |
| ROCprofGUI | MIT | source: cargo/Tauri + node + system GTK3 & WebKitGTK4.1 | import/analysis of `.irpf`/rocprofv3 artifacts = **no GPU** (README:29 "The import path itself is read-only"); `profile_run`/tuning need local GPU+ROCm | Yes: tuning "qualification host was gfx1151" (README:263,287); hrx waves "about 2% of waves on gfx1151" (README:245); gfx1201/R9700 report (README:271) | NOT INSTALLED: GTK3/WebKitGTK4.1 absent (headless still needs them); no prebuilt release — build on GPU host |
| Magpie | MIT | pip from git (`magpie-eval[all]`) | **Yes** — compiles+runs kernels on local ROCm/CUDA; remote path = Ray cluster only (README:9) | none documented | INSTALLED + handshake; GPU-bound → unusable here |
| lean-lsp-mcp (project-numina fork) | MIT | pip/uvx `lean-lsp-mcp`, PyPI | No | N/A | INSTALLED + functional; fork adds Gemini/GPT "informal prover" tools |
| lean-tools-mcp | MIT | pip from clone (`.[sse]`); **requires `mcp<2`** (mcp 2.x crash: `Server` has no `list_tools`) | No | N/A | INSTALLED + handshake on **both** toolchains |

## Capability claims (quoted, with line)

- intellikit README:61 — "GPU | **MI300+** for the full GPU experience; some pieces vary by tool".
- metrix README:78 — "`compute.gpu_utilization` … *RDNA only (gfx1030/gfx1100/gfx1150/gfx1151/gfx1201)*"; README:114/115 — "`memory.lds_bank_conflicts` — LDS bank conflicts per access"; "`memory.lds_bank_conflict_percent` … *gfx1100 and gfx1201 only*" (gfx1151 gets raw conflicts, **not** the % form).
- metrix `device_info.py:150` — "Validated: gfx1151 Strix Halo, 1000 MHz x 8 x 256-bit / 8 = 256 GB/s" (peak for `memory.hbm_bandwidth_utilization`; on APU the `hbm_*` metrics count L2→fabric/system-memory traffic).
- Definitive gfx1151 metric list (extracted from installed code, 22): `memory.hbm_read_bandwidth`, `memory.hbm_write_bandwidth`, `memory.hbm_bandwidth_utilization`, `memory.bytes_transferred_hbm/l2`, `memory.l2_hit_rate`, `memory.l2_bandwidth`, `memory.lds_bank_conflicts`, `compute.gpu_utilization`, `OccupancyPercent`, `MeanOccupancyPerCU/PerActiveCU`, `VALUInsts`, `SALUInsts`, `Wavefronts`, `GPUBusy`, `MemUnitBusy`, `TA_BUSY_avr`, `LdsLatency`, `ALUStalledByLDS`, `WriteUnitStalled`, `L2CacheHit`. Missing: l1/coalescing/efficiency/atomic/flops families, `lds_bank_conflict_percent`.
- ROCprofGUI README:240 — `rocprof-studio --headless  # serve MCP without a window`; README:29 — "The import path itself is read-only" (capture on GPU host, analyze anywhere); MCP = loopback 127.0.0.1:8765, 31 tools, bearer token.
- Magpie README:9 — "Execution Environments: Local, Sandbox Container, and Remote Ray Cluster".
- lean-lsp-mcp README — "will run `lake serve` in the project root"; out-of-the-box; `LEAN_PROJECT_PATH` env; Mathlib only touched by the external *search* tools, LSP tools work on any Lake project. lean-tools-mcp README:14 — "High-concurrency LSP dispatch with pooled `lean --server` workers"; README:264-265 — inprocess mode needs a **patched Lean, families v4.27.x–v4.29.x** matching the project toolchain → memory-optimization claim does **not** apply to our 4.36.0 tree; README:325 — in-process reuses imported Lean env (Mathlib cost paid once); core pool mode is Mathlib-agnostic.

## Installs actually run (all succeeded)

```
uv venv /home/austinsr/mcp/<t>/venv -p 3.12      # t ∈ {metrix,rocm-mcp,magpie,uprof-mcp,lean-lsp-mcp,lean-tools-mcp}
uv pip install -p …/metrix/venv/bin/python      /home/austinsr/mcp-src/intellikit/metrix
uv pip install -p …/rocm-mcp/venv/bin/python    /home/austinsr/mcp-src/intellikit/rocm_mcp
uv pip install -p …/uprof-mcp/venv/bin/python   /home/austinsr/mcp-src/intellikit/uprof_mcp
uv pip install -p …/magpie/venv/bin/python      "/home/austinsr/mcp-src/Magpie[all]"
uv pip install -p …/lean-lsp-mcp/venv/bin/python /home/austinsr/mcp-src/lean-lsp-mcp
uv pip install -p …/lean-tools-mcp/venv/bin/python "/home/austinsr/mcp-src/lean-tools-mcp[sse]"
uv pip install -p …/lean-tools-mcp/venv/bin/python "mcp>=1.0,<2"  # compat fix (mcp 2.x breaks it)
```

`uv pip list` per venv: metrix 66 pkgs (metrix 0.1.1.post1, fastmcp 4.2.6, mcp 2.3.0, pandas 3.1.2); rocm-mcp 67
(rocm-mcp 0.1.1, amdsmi 27.2.0, beautifulsoup4, fastmcp 4.2.6); magpie 32 (magpie-eval 0.3.0, mcp 1.30.0, numpy);
uprof-mcp 62 (uprof-mcp 0.1.1, fastmcp 4.2.6); lean-lsp-mcp 102 (lean-lsp-mcp 0.14.1, leanclient 0.5.5, mcp 1.21.2);
lean-tools-mcp 38 (lean-tools-mcp 0.1.0, mcp 1.30.0, openai). Full lists: `uv pip list -p /home/austinsr/mcp/<t>/venv`.

## Handshake proof (initialize → tools/list, stdio NDJSON — not Content-Length framing; probe `/home/austinsr/mcp/handshake.py`)

```
metrix-mcp        SERVER: IntelliKit Metrix 4.2.6   TOOLS(2): profile_metrics, list_available_metrics
hip-docs-mcp      SERVER: hip_docs 4.2.6            TOOLS(2): search_hip_api, get_hip_api_reference
rocminfo-mcp      SERVER: rocminfo 4.2.6            TOOLS(2): get_gpu_architecture, get_all_agents
amd-smi-mcp       SERVER: amd-smi 4.2.6             TOOLS(7): get_driver_information, list_gpus, get_gpu_static_info, get_gpu_metrics, get_gpu_firmware_info, get_gpu_process_info, get_gpu_bad_pages
hip-compiler-mcp  SERVER: hip_compiler 4.2.6        TOOLS(2): compile_hip_source_file, compile_hip_source_string
uprof-profiler-mcp SERVER: uprof_profiler 4.2.6     TOOLS(1): profile_for_hotspots
python -m Magpie.mcp  SERVER: magpie 1.30.0  TOOLS(18): hardware_spec, analyze, compare, configure_gpu,
  discover_kernels, suggest_optimizations, create_kernel_config, benchmark, gap_analysis, list_benchmark_images,
  list_benchmark_results, get_benchmark_result, compare_benchmark_reports, ray_task_status, ray_task_result,
  ray_task_cancel, ray_task_list, benchmark_batch
lean-lsp-mcp      SERVER: Lean LSP 1.21.2  TOOLS(21): lean_build, lean_file_contents, lean_file_outline,
  lean_diagnostic_messages, lean_goal, lean_term_goal, lean_hover_info, lean_completions, lean_declaration_file,
  lean_multi_attempt, lean_run_code, lean_local_search, lean_leandex, lean_loogle, lean_leanfinder,
  lean_state_search, lean_hammer_premise, gemini_code_golf, gemini_informal_prover, gpt_informal_prover,
  discussion_partner
lean-tools-mcp --project-root <4.36.0 tree>  SERVER: lean-tools-mcp 1.30.0  TOOLS(24): lean_goal,
  lean_term_goal, lean_diagnostic_messages, lean_hover_info, lean_completions, lean_code_actions,
  lean_file_outline, lean_file_contents, lean_declaration_file, lean_local_search, lean_build, lean_run_code,
  lean_multi_attempt, lean_apply_patch, lean_leansearch, lean_loogle, lean_leanfinder, lean_state_search,
  lean_hammer_premise, lean_unified_search, lean_llm_query, lean_havelet_extract, lean_analyze_deps,
  lean_export_decls
```

Functional probes: `lean_goal` on `WaveTheorem/Core/Expr.lean:105` (core-only, no Mathlib, 4.36.0) returned the
real goal state ("no goals" at the `simp` position) via lean-lsp-mcp; lean-tools-mcp booted its `lean --server` pool
against **both** `/home/user/projects/lean-kernel` (v4.36.0) and `…/tmp/lark` (v4.19.0) — elan picks each toolchain.

## What this buys us for APU timing

1. **uprof-profiler-mcp (wire into pi config now)** — host-side CPU hotspots on the APU, no GPU: which *CPU*
   functions (tokenizer, scheduler, Python glue, staging copies) eat host time in prefill/decode, per-function µs —
   unanswerable by our current harness. Needs the AMDuProfCLI x86 binary (`INTELLIKIT_UPROF_CLI`); pip part in place.
2. **hip-docs-mcp (wire in)** — offline HIP API reference for the agent writing/porting kernels; zero hardware.
3. **metrix-mcp (deploy on the ROCm host, not here)** — the only tool with *validated* gfx1151 counters: achieved
   DRAM bandwidth (GB/s and % of the 256 GB/s LPDDR5X peak, per dispatch), LDS bank conflicts/access, occupancy,
   utilization, N-run aggregation. Our IRPF harness gives device-tick durations + sparse window-sum counters; metrix
   answers "is kernel X bandwidth-bound, at what % of peak" — today unanswerable. Needs ROCm where it runs
   (this host once ROCm is installed; R9700 → balthasar); no remote-device mode (local subprocess).
Not worth wiring: Magpie (GPU-bound, Ray-only remote), ROCprofGUI here (GTK/WebKit system libs; its IRPF/wave/
compile-report analysis is realized on a GPU host), metrix/rocminfo/amd-smi/hip-compiler from this host.

## Start commands (all stopped; nothing auto-starts)

```
/home/austinsr/mcp/metrix/venv/bin/metrix-mcp
/home/austinsr/mcp/rocm-mcp/venv/bin/{hip-docs-mcp,amd-smi-mcp,rocminfo-mcp,hip-compiler-mcp}
INTELLIKIT_UPROF_CLI=/opt/AMDuProf_x/bin/AMDuProfCLI /home/austinsr/mcp/uprof-mcp/venv/bin/uprof-profiler-mcp
/home/austinsr/mcp/magpie/venv/bin/python -m Magpie.mcp
LEAN_PROJECT_PATH=/home/user/projects/lean-kernel /home/austinsr/mcp/lean-lsp-mcp/venv/bin/lean-lsp-mcp
/home/austinsr/mcp/lean-tools-mcp/venv/bin/lean-tools-mcp --project-root /home/user/projects/lean-kernel
# lean-tools-mcp: --project-root /home/user/projects/lean-kernel/tmp/lark for the 4.19.0 verifier tree
```
