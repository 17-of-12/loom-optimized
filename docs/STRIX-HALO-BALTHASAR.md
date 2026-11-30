# Strix Halo bring-up: balthasar (192.168.4.14) — reconnaissance + plan

Recon 2026-11-30 ~10:00 UTC, read-only via `ssh -o BatchMode=yes austinsr@192.168.4.14`. Nothing on that
host was started, stopped, restarted, or edited. Arm context: `docs/STRIX-HALO.md`.

## 0. Disagreements with the task brief (report, do not "fix" silently)

1. **No 120B Nemotron on balthasar.** `pi-dispatch/DEPLOYMENT.md:86`: "Balthasar's `Nemotron-3-Super-120B`
   was retired; `:8888` is closed". Confirmed directly: no nemotron process, no nemotron model files,
   no llama-server with a large model. Real co-tenants: two 4B llama.cpp servers (Vulkan), one NPU
   `flm-real`, the gemma4 vLLM, a game server.
2. **`docs/STRIX-HALO-DEPLOY.md` does not exist** in this tree; the arm doc is `docs/STRIX-HALO.md`
   (read in full; it carries the gfx1151 compile/emulator facts the brief attributed to the missing file).
3. **A correction to an earlier draft of this document.** It claimed the measured pool charge was
   "4,096 B/token incremental", citing `evidence/deploy-fp8-4x192k-big.json` `options.notes`. That file
   contains no such figure — its note is about `prefix_cache_capacity=8` and the 13-14 % of the pool a
   shared prefix head costs. The only 4,096 B/token number in the tree is `RESULTS.md:279`, and it is **the
   drafter's own KV** (`kv_layers 1 x 8 heads x 128 x 2 planes`), not the model's. The architectural figure
   is **16 KiB/token** (`MODEL-GEOMETRY.md:92`, `RESULTS.md:610`: 8 global visits x 2,048 B). The sizing
   arithmetic below has been redone on 16 KiB; where it disagrees with the card's measured commit, the
   card's commit wins, and §5 of `STRIX-HALO-DEPLOY.md` names the one measurement that settles it.
4. **`docker stats`/RSS undercounts hip/vllm footprints on this APU** (gemma4: cgroup 5.6 GiB vs ~34 GiB
   real — driver-allocated TTM pages are not cgroup-charged). Use KFD debugfs + the engine's own logs.

## 1. Host facts (measured 2026-11-30, with producing command)

| fact | value | command |
|---|---|---|
| CPU / iGPU | Ryzen AI MAX+ 395 (16c/32t), Radeon 8060S gfx1151, DID 0x1586 @ c5:00.0 | `lscpu`, `lspci \| grep -i display` |
| OS / kernel | Ubuntu 24.04.4, 6.17.0-1033-oem, up 41 d | `uname -r`, `/etc/os-release` |
| RAM / swap | MemTotal 124.97 GiB; SwapTotal 8 GiB (7.94 free) | `grep -E 'MemTotal\|Swap' /proc/meminfo` |
| MemFree / MemAvailable | 3.72 GiB / **40.55 GiB** (volatile: 1.25 / 37.95 in an earlier sample) | `/proc/meminfo` |
| Anon / Shmem / Slab / Cached / Unevictable | 22.57 / 2.68 / 2.10 / 36.89 / 2.50 GiB | `/proc/meminfo` |
| GTT (APU = system RAM) | total 124.03 GiB, used 55.0 GiB; `mem_info_vram_*` is a 512 MiB stub (155 MiB used) | `cat /sys/class/drm/card0/device/mem_info_gtt_*` |
| KFD device memory | **System mem used 34,982 MiB / 124,409 MiB; TTM 34,721 / 117,760 MiB** — all of it gemma4 vLLM | `sudo cat /sys/kernel/debug/kfd/mem_limit` |
| gemma4's own accounting | weights+non-torch 17.83 GiB, activation 0.61, KV 16.07 GiB (408,165 tokens); saw **114.99/115.0 GiB as "device" free** — the APU SYSTEM_BACKED trap, live | `docker logs vllm-gemma4 2>&1 \| grep -i memory` |
| dmesg (sudo) | no gtt/vram/carveout lines in ring (41 d uptime); "queue evicted" + "Fence fallback timer expired" present — iGPU under pressure | `sudo dmesg \| grep -i amdgpu` |
| KFD node 1 | device_id 5510, gfx_target_version 110501, 40 CUs, 64 KB LDS, wave32, **unique_id 0** | `cat /sys/class/kfd/kfd/topology/nodes/1/properties` |
| devices / access | /dev/kfd + /dev/dri/renderD128 (root:render); `austinsr` in render group → OK | `ls -l /dev/kfd`, `id` |
| ROCm userspace | system 7.2.1 (`/opt/rocm/.info/version`), `/opt/amdgpu` libdrm 1.125; `rocm-smi`, `rocminfo` present; rocminfo lists gfx1151 + APU memory, max eng clk 2900 MHz | `command -v`, `rocminfo` |
| llama.cpp backend | **Vulkan** (`libggml-vulkan.so`, `libvulkan_radeon.so` loaded) — its device memory is process memory, not KFD BOs | `awk '{print $NF}' /proc/<pid>/maps \| grep -i vulkan` |
| Loom | **absent**: no loom-serve/compile/fetch, no /opt/loom, no hrx_loom package, no deployment jsons. Python 3.12.3; `~/venvs/rocm` has torch 2.9.1+rocm7.2.1 (no loom) | `command -v`, `pip list`, `ls /opt` |
| GPU load at recon | rocm-smi: 65 °C, 97 W, MCLK 937 MHz, **GPU 98%** (wolf game + llama.cpp decode; no Nemotron to blame) | `rocm-smi` |
| ports | 8402 free (card's port); in use: 22, 5000/5002, 8001, 8080/8085/8086/8090/8091/8099, 39711, 48961, 52630, 4798x/48010 | `ss -tlnp` |

## 2. Memory reality and co-tenancy arithmetic (item 4)

Co-tenants (measured): llama-server **Qwen3.5-4B-64k** :48961 ctx 262144 — RSS 10.31 GiB;
llama-server **Qwen3-Reranker-4B** :39711 — RSS 9.13 GiB; `flm-real` (XDNA2 NPU, no GPU) — 4.61 GiB;
gemma4 vLLM — cgroup 5.6 GiB, real ≈ 34 GiB (KFD); misc (translate-gateway, embed servers, gpu_api, wolf)
≈ 5 GiB. **Non-reclaimable ≈ 30 GiB; reclaimable page cache ≈ 36.9 GiB.**

- Now: MemAvailable **40.6 GiB**.
- gemma4 exit frees its KFD/TTM BOs: **≈ 34 GiB → MemAvailable ≈ 75 GiB**.
- Hard floor 30 GiB + safety margin for the llama.cpp lanes and cache churn 15 GiB → theoretical max
  pool ≈ 60 GiB. But pool utility saturates earlier: card-measured commits are **25.57 GiB (4×124k)**
  and **26.57 GiB (4×190k)** = weights 16.19 + storage 0.14 + workspace 4.07–4.61 + row slabs
  (4,096 B/token; 4.63 GiB for four 124k sessions).
- **Row slabs at the measured 8.8 KiB/token** — resolved after this document's first draft; the arithmetic
  is in §5 of `STRIX-HALO-DEPLOY.md`. The card's own 4x193,140 measurement (24.91 GiB retained, less weights,
  workspace and storage) implies 8.5-8.8 KiB/token: **four full-attention layers** hold storage while the
  eight global *visits* only add traffic. So four 124,416-token sessions cost **4.17 GiB** of slab, not 8.15.
  Commit for the 4x124K shape = 16.19 + 0.14 + ~4.1 + 4.17 ≈ **24.6 GiB**, against the card's ~25.6 GiB
  measured — the corrected model reconciles with the card to within 4 %, which the earlier 16 KiB arithmetic
  (28.6 GiB, above the pool) did not.
- **Decision: `--memory_bytes=28gib`, explicit.** It is the card's proven shape, it leaves ~47 GiB of
  headroom after gemma4 exits (~15 GiB even with gemma4 still resident), and — decisively — it is the value
  the card has actually run at 4 x 124K. Do not raise it on the APU to chase depth until the per-token cost
  is measured: on an APU an over-sized pool has no partition to fall back on, which is exactly how gemma4
  came to see 115 GiB as free on a 125 GiB host.
- **One 124K session:** commit ≈ 16.19 + 0.14 + ~1.3 (workspace, 1 session) + 1.04 (slab at 8.8 KiB/token)
  ≈ **18.7 GiB < 28 GiB** — fits comfortably, and the slab budget leaves room for the 4x124K shape this pool
  is sized for without approaching the APU's free memory.
- Pre-gemma4-exit the margin is thinner (40.6 available): a 20 GiB pool (rung 0) leaves ~20 GiB —
  fine; the 28 GiB rungs are best **after** gemma4 goes.

## 2b. BRING-UP RESULT, measured 2026-11-30 (rungs 0 and 1 passed)

The plan below was executed the same day, after gemma4 exited. Everything here is measured on balthasar.

**Setup.** hrx-loom 0.3.0 into `~/loom03` (PyPI, `loom-serve 0.3.0`), model package copied from casper to
`~/models/Inkling-2-Mini-fp8kv` (17 GB, `program/llm.loom` sha256 `113c95b7…` re-verified on the copy).
`loom-serve --list-devices` on this host lists `amdgpu://id/000000e200000080ae8bb2b429a187f4` — the
`id/<32hex>` fallback, because KFD `unique_id` is zero, exactly as predicted.

**Rung 0** (`context_capacity 8192`, rows 1): model registered, `/v1/models` non-empty, real completion
correct ("17 times 23 is 391"), 18.55 GiB resident (KFD `System mem used 19003M`).

**Rung 1** (`context_capacity 147456`, rows 1): a 126,849-token log excerpt with a needle at its midpoint
was served and the needle was recovered exactly (`ZQ-4417-K`). Deep context works on the APU.

| measurement | value | method |
|---|---|---|
| decode, ~10K tokens, warm | **25.78-25.82 tok/s** (4 runs, 0.2 % spread) | streaming, first reasoning delta to last |
| decode, 126,839 tokens | **7.06 tok/s** | same |
| prefill, ~10K tokens | 9.5 s (~1,050 tok/s) | time to first delta |
| prefill, 126,849 tokens | 200.4 s (**633 tok/s**) | same |
| resident, one session at 127K | **24.8 GiB** (KFD 25,351 MiB) | `/sys/kernel/debug/kfd/mem_limit` |
| cold start | first request after launch: TTFT 27 s, decode 6.59 tok/s; second 14.6; then stable | 3 sequential runs |

**The cold-start transient is large and must be discarded.** The first request after a launch is 4x slower
in decode and 5x slower in TTFT than the warm state, and the second is still ~45 % off. My first report of
"14.04 tok/s at 8K" and the "spin flag gives +55 %" reading that followed were both this transient being
compared against a warm run — the flag measurement was repeated properly and is refuted below.

**`completion_spin_ns` does not matter on this box.** Warm-to-warm, flag off: 25.78 / 25.78 / 25.80 / 25.82.
Flag on, after two discarded warmups: 25.94 / 25.98 / 26.00 / 22.78 (last one an outlier). A ~0.7 % difference
inside a system whose stable spread is 0.2 % is not the 10-45 % our notes attribute to it. Keep the flag —
it is harmless — but do not budget it as a speedup, and the doc's earlier reason for recommending it no longer
holds.

**Where the depth cost comes from — a hypothesis the numbers point at, not yet proved.** Step time implies an
effective bandwidth of ~250 GB/s at 10K tokens (essentially the LPDDR5X ceiling) but only **~76 GB/s at 127K**.
Memory traffic does not rise enough to explain that; the attention path's work per token rises linearly with
context, and on gfx1151 the e4m3 conversion is **software** — `v_cvt_pk_f32_fp8_e32` is RDNA4-only and the
gfx1151 build substitutes ~96 `v_bfi_b32` + 72 `v_perm_b32` per conversion site. At 127K positions per layer
per token that is the only term that scales like the measurement. The prediction section of
`STRIX-HALO-DEPLOY.md` said this conversion was "extra VALU next to 18 GiB of traffic"; at depth that judgement
is wrong, and the correction is recorded there.

**Four concurrent deep sessions, measured.** `max_sessions 4`, `rows 4`, same depth (~127K each), four
streaming requests in parallel, one per session id:

| sessions | TTFT | per-session decode | aggregate |
|---|---|---|---|
| 2 (batched together) | 423.9 s | 6.49 tok/s each | 13.0 tok/s |
| 2 more (queued behind them) | 1141.8 s | 8.29 tok/s each | 16.6 tok/s |
| **all four** | - | 6.5-8.3 tok/s | **29.56 tok/s** |

Batching recovers near-linear decode (4.2x the single-session 7.06 tok/s), which is the useful shape for
several agents at once. **Prefill, not decode, is the operational cost:** the first pair took 424 s and the
second pair waited 712 s behind it before its own prefill, so bringing four 127K sessions warm costs ~20 min.
KFD held 27.7 GiB for the four.

**Prefix reuse: not a device bug — our deployment lagged the card, and the size of the lag was the whole
problem.** This section originally called prefix reuse "the open problem". It is not. Three investigations
(`PREFIX-CACHE-1151.md`, `PREFIX-CACHE-1151-MEASURE.md`, `PREFIX-CACHE-CARD-BASELINE.md`) found:

- `cached_tokens` is always a multiple of **4,096** — the prefill epoch (`prefill_capacity`), not a device
  page size. The card behaves identically (61,482-token head → 61,440 cached).
- `prefix_cache_capacity` is a **record-slot budget, not bytes**. At capacity 1 a single 4,096 leaf exists and
  any other prefix evicts it; at capacity 2 the card itself reports exactly **4,096** (probe 1c cap2: 6.6 %,
  0.75 s saved). So the APU's 4,096 was the *card's own cap-2 signature*, reproduced faithfully.
- With `prefix_cache_capacity=8` on a fresh server, the APU cached **139,264 of 139,781 tokens** and the
  repeat went **285.92 s → 3.19 s (90x)**, streaming TTFT 2.76 s, for ~2.6 GiB of pin. The 4-slot server's
  4,096 was a full table silently skipping the deep capture, not a device limit.

Two device-specific facts did fall out, both worth keeping:

- **`prefill_capacity >= 8192 does not compile for this program on gfx1151**: 8192 is rejected by a `pool_arg`
  range check (`llm.loom:20752`, 2359296 outside [16,2097152]) and 16384 by `@llm.tokens` (`:50833`). The
  boundary is **8191**, which registers; 7168 is slower than 4096. Our card-side default of 4096 is right.
- `X-Loom-Session` is inert on this build (`session_cache_endpoints` stays 0); reuse is shared-prefix, not
  session-pinned.

The winning config on balthasar is `~/pc-p4096-c8.json` (`prefill_capacity 4096`, `prefix_cache_capacity 8`,
`context_capacity 147456`, 28 GiB pool), running on :8402.

**Implication for the port.** If the diagnosis holds, the APU wants a KV format whose conversion is cheap —
int8 with a block scale (a plain `cvt`), which is already specified and emulator-verified in
`tools/c2/kvint8-spec-20261129/`. That work was commissioned for quality; on this hardware it is a
performance prerequisite as well. The cheap falsification: run the same 127K measurement on an f16-KV build
and on the int8 build; if the software-conversion hypothesis is right, both should beat e4m3 substantially at
depth and be indistinguishable from it at 10K.

## 3. Bandwidth anchor (item 5) — local measured figures exist

`/home/austinsr/strix-halo-sglang/bench/results.md` (on this host, same CPU): "**~240 GB/s peak**";
measured effective BW 165–197 GB/s (70–82% of peak: lm_head 1.02 GB → 197 GB/s; 50 MB → 182; 8.4 MB → 165).
Task's "kyuz0 ~215 GB/s community number" is consistent; the local peak is ~240 GB/s.
Decode floor for Inkling at batch 1: 16.19 GiB weights / 165–197 GB/s = 86–101 ms →
**≤ ~10–11 tok/s ceiling; expect low single digits to ~10 tok/s** before any contention.

## 4. Planned deployment (not executed — bring-up work)

Model package: rsync `/opt/loom/Inkling-2-Mini-fp8kv/` from casper (austinsr@192.168.4.15) to
balthasar `~/loom/Inkling-2-Mini-fp8kv/`; verify `llm.loom` = `113c95b7…`, `prepare.loom` = `3a111c8a…`
(`docs/REPRODUCE.md` §1) **before** starting. SDK: `install_loom.sh ~/loom-0.3.0 0.3.0` (SDK 0.3.0, as
card; balthasar has no Loom today).

```
~/loom-0.3.0/.venv/bin/loom-serve \
  --device='amdgpu://0?completion_spin_ns=4294967295' \
  --model=$HOME/loom/Inkling-2-Mini-fp8kv/deploy-apu.json \
  --pool_backing=elastic --memory_bytes=28gib
```

Device string: `unique_id` is **zero** → `amdgpu://GPU-<hex>` is rejected (given fact); fallback is
`amdgpu://0`. `completion_spin_ns=4294967295` (active wait) is the Strix-Halo-specific flag from the
loom-setup skill: firmware keys memory-fabric clocks to CPU activity; without it Loom runs 10–45% slow.
Port: default 8402 (free). Deployment json — copy of `evidence/deploy-fp8-4x192k-big.json` with only
`model.path` retargeted (keep `prefix_cache_capacity: 2`; REPRODUCE.md §2: "on a shared one, start at 2"):

```json
{ "name": "inkling-fp8-4x192k",
  "model": { "path": "/home/austinsr/loom/Inkling-2-Mini-fp8kv/model.json",
             "preset": "chat", "programs": "source" },
  "definition": { "kind": "text", "max_sessions": 4, "rows": 4,
    "context_capacity": 196608, "prefill_capacity": 4096, "max_tokens": 32768,
    "draft_depth": 0, "continuation_epochs": 1, "prefix_cache_capacity": 2 } }
```

Rung variants (same file, override `max_sessions`/`context_capacity`): rung 0 → `1` / `8192`;
rung 1 → `1` / `131072`.

## 5. Bring-up order (smallest first; each rung: gate decides, rollback = `stop loom-serve` + delete scratch)

| rung | shape | pool commit (est.) | gate that decides | rollback |
|---|---|---|---|---|
| 0 | load + one short prompt, 1 session ctx 8192, pool `--memory_bytes=20gib` | ~17.4 GiB | `/v1/models` non-empty AND a `temperature:1.0` completion returns tokens AND tenants still answer (:48961/:39711/:8085) AND MemAvailable ≥ 10 GiB | stop loom-serve; nothing else touched |
| 1 | one real session, 124k depth, pool `--memory_bytes=28gib` | ~18.8 GiB | 124k-deep completion OK; tok/s ≥ ~3 (above the 11 tok/s bandwidth ceiling only if contention-free — log it, don't pass/fail on the ceiling); MemAvailable ≥ 10 GiB; no "queue evicted" storm in `sudo dmesg` | stop loom-serve |
| 2 | 4×124k soak (the card's proven shape), pool `--memory_bytes=28gib` | 25.57 GiB (measured on card; identical program) | 4/4 sessions registered; **two consecutive** 4×124k rounds complete; no `503 waiting for capacity`; VRAM-free (MemAvailable ≥ 10 GiB) after each; tenants' tok/s within ±20% of pre-bring-up baseline | stop loom-serve; the 28 GiB returns to the system |

L1 control for any kernel-correctness question stays on the local emulator
(`/home/austinsr/strix-emu-gfx1151/run.sh`, control only) — no card measurement windows on balthasar.

## 6. The three things that could stop it, named

1. **Zero `unique_id` device selection.** If hrx-loom 0.3.0's device layer rejects `amdgpu://0` on this
   KFD driver (unique_id 0, kernel 6.17 OEM), the server will not start. First bring-up action:
   `loom-serve --list-devices`; only then the command line above.
2. **RAM co-tenancy.** 28 GiB committed pool + ~30 GiB non-reclaimable + 36.9 GiB of cache that backs
   the live llama.cpp model files. If the Vulkan-backing assumption (§1) is wrong and those weights are
   page-cache-resident, the reclaim will push the 4B-64k lane toward disk speed. That is exactly what
   the per-rung MemAvailable + tenant-availability gates watch.
3. **Shared iGPU + firmware clock gating.** GPU was 98% busy at recon (wolf + llama.cpp decode);
   dmesg already shows queue eviction and fence-fallback events. Bring-up will succeed but decode lands
   at the bottom of the §3 range; any throughput claim needs the game quiet or an interleaved A/B.
