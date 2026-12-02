# APU KVINT8 CLEAN — does the int8 KV cache help on gfx1151, measured on a clean box

Date: 2026-12-02. Host: **strix-play (192.168.6.143)** — the clean gfx1151 host (single-KFD-client,
sclk 2.76–2.90 GHz under load, no co-tenants; balthasar explicitly excluded — its non-ROCm co-tenant
moves the power budget). venv `/home/austinsr/loom03/` (hrx-loom 0.3.0), model
`/home/austinsr/models/Inkling-2-Mini-fp8kv` (17 GB), int8 package `~/models/Inkling-int8v3`
(program `e5395f7bc5b6307c…`, published facts: 14/14 compile roots, dispatch-level emulator PASS,
pairing assertion PASS, needle recovered at 127,402 tokens, no GCVM_L2 faults). Harness
`~/apuprof/` (`arm.sh`/`runarm.sh`/`driver.py`/`apuproc`/`regime.sh`), identical server flags to the
clean-host anchors.

## Answer

**Yes — int8 helps at long context, and the help is real but smaller than the balthasar number.**
Clean, at the "127K" workload (385,000 chars → 139,761 prompt tokens, verified by the usage probes of
all eight perf arms): **fp8 18.17 tok/s vs int8 20.29 tok/s → int8 +11.7 % e2e** (kernel: decode
attention `g_ink_attn_split` −18.0 %, store +10.1 %, prefill attention −18.8 %, first-prefill TTFT
165.1 s → 152.4 s). At 10K (30,000 chars → 10,936 tokens) it is a **tie-to-slight-win: 37.65 vs 38.21
(+1.5 %)** — the "known short-context cost" does not reproduce on a clean box. The balthasar
comparison (11.44 vs 7.06, ratio 1.62) was doubly void: both absolutes were suppressed by
co-tenancy (fp8 7.06 → 18.17 clean, ×2.57) **and** the ratio itself was inflated by the contended
regime (clean ratio is 1.12). On bytes: int8 has **no savings vs fp8 — it is 6.25 % larger**
(+1 KiB/position scale side-arena); its savings vs the f16 KV baseline (46.6 %) only matter as
capacity, which is not binding at 127K here. The int8+V2 composition, by measured kernel time, is
worth at most ~+1.7 tok/s (+7 %) over V2 alone.

## Setup and provenance

- **int8 package**: `sshpass`-free SSH copy of the 10-file package from balthasar
  `~/models/Inkling-int8v3` to strix-play `~/models/Inkling-int8v3`; all 10 shas verified identical
  (program `e5395f7bc5b6307c…` both sides; storage `02d7ffbb8b9d6ac0…` = the sidecar storage,
  `tools/c2/kvint8-sidecar-20261201/work/storage-sc17.loom` in the repo).
- **weights**: all parameter files under `/home/austinsr/models/Inkling-2-Mini-fp8kv/parameter/`
  byte-identical across the two boxes (sha256, both boxes, 2026-12-02); tokenizer
  `a45fdc4e…` identical.
- **int8 deck**: `~/i-r8-p4096.json` — the stock deck `~/k-r8-p4096.json` with the program path
  swapped to `i-r8-p4096` (model id `i-r8-p4096`). fp8 arm reuses `~/k-r8-p4096.json`.
- **driver args** (identical to the anchors): `--mode run --chars 385000 --new 4 --cached 0` for the
  long arm; `--chars 30000 --new 4 --cached 0` for the short arm (via a chars-parameterized copy
  `runarmN.sh`; originals untouched). 2 pings + 4 new requests; first new request pays the ~165 s
  prefill, the rest hit the prefix cache. Fresh server per arm (ABBA order), `regime.sh` sampler per
  arm (2 s cadence, loadavg/kfd_clients/sclk/gpu_busy).
- **regime**: every arm ran with exactly 1 KFD client (its own loom-serve), sclk 2.76–2.90 GHz,
  loadavg 1.7–3.7, no co-tenants. No serve log shows a fault, error, or "no profiling records".
- **127K label**: 385,000 chars of the driver's log-shaped prompt tokenize to **139,761 prompt
  tokens** (usage probes of all four `sp*` anchor arms and all four `i8c*` arms agree); 10K arm =
  30,000 chars = 10,936 tokens. Context capacity 147,456 tokens.

## Results — 127K arm (139,761 prompt tokens, 254-token generations)

Order ABBA: A = fp8 stock, B = int8. Per-arm numbers are the four "new" requests.

| arm | tok/s (4 new) | mean | first TTFT s | cached TTFT s | `attn_split` ms | store dyn ms | commit ms |
|---|---|---|---|---|---|---|---|
| i8c1-f (fp8) | 18.070 / 18.090 / 18.276 / 18.243 | 18.170 | 165.198 | 1.466–1.481 | 31,855.8 | 76.543 | 1.291 |
| i8c1-i (int8) | 20.070 / 20.179 / 20.359 / 20.347 | 20.239 | 151.941 | 1.245–1.262 | 26,124.0 | 83.886 | 1.170 |
| i8c2-i (int8) | 20.368 / 20.341 / 20.354 / 20.316 | 20.345 | 152.850 | 1.247–1.262 | 26,063.5 | 84.393 | 1.285 |
| i8c2-f (fp8) | 18.059 / 18.176 / 18.243 / 18.228 | 18.177 | 165.074 | 1.464–1.470 | 31,825.0 | 76.348 | 1.293 |

- **e2e: fp8 18.173 vs int8 20.292 tok/s → ratio 1.117 (+11.7 %)**. Within-pair ratios: 1.114, 1.119.
  Within-arm spread <1 %; the fp8 arms sit at the low end of the clean-host anchor range
  (18.18–18.36 tok/s; kernel anchor 31,742–31,766 ms vs 31,825–31,856 ms here, ≤0.5 %).
- Kernel totals are whole-run (9,032 `attn_split` launches = 1,124 decode steps × 8 layers,
  identical count in every arm, so totals are directly comparable):

| kernel (whole run, ms) | fp8 mean | int8 mean | Δ |
|---|---|---|---|
| `g_ink_attn_split` (decode attention) | 31,840.4 | 26,093.8 | **−5,746.6 (−18.0 %)** |
| `g_ink_sconv1_dyn_kv_prep_store` (K/V store) | 76.45 | 84.14 | **+7.69 (+10.1 %)** |
| `g_ink_sconv_commit_kv_c1024` (SWA long-ctx commit) | 1.29 | 1.23 | −0.06 (noise) |
| `g_ink_attn_split_swa` | 1,549.2 | 1,494.6 | −3.5 % |
| `g_ink_attention_flash2_ts2` (prefill attention) | 3,797.2 | 3,083.5 | **−713.8 (−18.8 %)** |
| first-prefill TTFT (wall, s) | 165.1 | 152.4 | **−12.7 (−7.7 %)** |

The int8 win is the decode-attention read path (int8 codes × d16 scale beats e4m3→f32 in the
latency-bound loop, as found for V2), and it is **not** a store win: the int8 K quant (max-reduce
over 8×32 blocks + scale store) costs +10 % on the store kernel. Prefill is also faster
(−18.8 % in the flash2 kernel), so the first-prefill TTFT drops 7.7 % — the opposite of balthasar's
contended window, where int8 prefill looked slower.

## Results — 10K arm (10,936 prompt tokens)

| arm | tok/s (4 new) | mean | first TTFT s | cached TTFT s | `attn_split` ms | store dyn ms |
|---|---|---|---|---|---|---|
| i8s-f (fp8) | 37.802 / 37.627 / 37.614 / 37.572 | 37.654 | 7.101 | 1.983–1.986 | 2,575.3 (285.1 µs/l) | 75.67 |
| i8s-i (int8) | 38.245 / 38.212 / 38.216 / 38.178 | 38.213 | 7.041 | 1.962–1.963 | 2,178.9 (241.2 µs/l) | 84.05 |

**e2e: 37.654 vs 38.213 → int8 +1.5 % (tie-to-slight-win).** Kernel: `attn_split` −15.4 %
(−396.3 ms over 1,124 steps = −0.35 ms/step), store +11.1 % (+8.4 ms = +0.008 ms/step — depth-
independent), prefill flash2 −11.0 %. At 10K the attention saving almost offsets the store cost,
netting +1.5 % e2e, so **no short-context cost exists on a clean box** — balthasar's −31 %
(17.78 vs 25.80) was the contended window.

## Byte arithmetic (from the storage programs, exact)

- **fp8kv storage** (`5133094f…`): 16 planes (8 global layers × K+V; SWA layers ride the fixed ring)
  × pool × **1,024 B/position** → 16,384 B/position.
- **int8v3 storage** (`02d7ffbb…`, sidecar): same 16,384 B/position in-pool (int8 K codes / e4m3 V,
  same stride), **plus a scale side-arena of pool × 1,024 B** (16 planes × 64 B f16 per-32-element
  K block scales; V planes zero-padded) at byte pool×16384, i.e. immediately after the pool.
  → **17,408 B/position, +6.25 % vs fp8.**
- At the full 147,456-position pool: fp8 2,304.0 MiB (2.25 GiB) vs int8 2,448.0 MiB (2.39 GiB),
  Δ **+144.0 MiB**; at the 139,761 resident positions of the 127K arm: 2,183.7 vs 2,320.2 MiB,
  Δ +136.5 MiB.
- Vs the f16 KV baseline (32,768 B/position, 4,608 MiB full pool): fp8 −50.0 %, int8 −46.6 %.
  **Int8's "byte savings" exist only against f16 KV; against the fp8 it is being A/B'd, int8 is the
  larger cache.** The KV pool is not capacity-binding here (28 GiB elastic pool; 147,456 positions
  is the context ceiling), so the byte delta is invisible to throughput — what int8 buys at 127K is
  the cheaper dequant in the attention read, measured above.

## Quality (int8 arm, fresh server per probe, 127K)

| probe | prompt tokens | result |
|---|---|---|
| needle (line 3100 of 5,589, 55 % depth; `GOLDEN-HERON-4471`), mt 512, content+reasoning | 139,773 | **PASS** — answer `GOLDEN-HERON-4471` verbatim in content (253 completion) |
| same needle, original mt-128 content-only protocol | 139,773 | 128 reasoning tokens, content empty — the model's reasoning runs ≥3 tokens past the 128 budget; the reasoning dump shows the needle explicitly recognized. Same probe on the fp8 stock arm passes at 126/128. → protocol-ceiling artifact, not a quality gap |
| 17 × 23 | 139,758 | **PASS** — `391` (67 completion) |

No GCVM L2 faults, no "no profiling records", no errors in any int8 serve log.

## Composition arithmetic — what int8+V2 would be worth (measured kernel time)

Measured `g_ink_attn_split` whole-run at 127K: stock S = 31,840.4 ms (sp arms: 31,754.0),
int8 I = 26,093.8, V2 V = 16,354.2 (sp1b 16,363.3 / sp2a 16,345.1).

- Int8 read-path ratio in the stock structure: r = I/S = **0.8195** (−18.0 %).
- Composed attention ∈ **[V·r, V] = [13,403, 16,354] ms** — the lower bound assumes the int8 read
  advantage carries fully into V2's staged-to-LDS structure (the per-token op is the same, only the
  stage differs); the upper bound assumes the LDS structure erases the read-op difference.
- The composed store is forced to be the int8 store: +7.63 ms vs fp8 (whole run).
- Composed attention+store ∈ **[13,490, 16,441] ms** vs stock 31,918 ms → per decode step
  (1,124 steps) **[12.0, 14.6] ms vs 28.4 ms** — a saving of 13.8–16.4 ms/step (48–58 % of the
  stock attention+store time).
- Wall (derived from measured V2 decode wall 10.267 s + measured kernel deltas over 254 steps):
  **T ∈ [9.60, 10.27] s → 24.7–26.5 tok/s** (derived, not measured) vs measured stock 18.17,
  V2 24.58–24.90, int8 20.29. **Composition is worth at most ~+1.7 tok/s (+7 %) over V2 alone and
  +36 %…+46 % over stock.**

## Why the balthasar 11.44-vs-7.06 was void (now quantified)

| depth | balthasar (contended) | strix-play (clean) | absolute shift fp8 / int8 |
|---|---|---|---|
| 127K | fp8 7.06 vs int8 11.44 (ratio 1.62) | fp8 18.17 vs int8 20.29 (ratio 1.12) | ×2.57 / ×1.77 |
| 10K | fp8 25.80 vs int8 17.78 (int8 −31 %) | fp8 37.65 vs int8 38.21 (int8 +1.5 %) | ×1.46 / ×2.15 |

The co-tenant compressed both arms and **the ratio too**: under GPU contention the fp8 e4m3→f32
decode loop (the latency-bound per-token conversion) loses disproportionately at long context
(+62 % apparent int8 advantage), while at short context int8's fixed +10 % store cost dominates
the small attention fraction (−31 % apparent). Clean, the two effects are the measured −18.0 % /
+10.1 % split above. Both published balthasar deltas are regime artifacts; neither the absolute
values nor the ratio held.

## Final state read-back (pasted, 2026-12-02)

```
halogen: inactive
loom-serve: []
port8402: 0
artifacts: 32
```

Box left as found: no loom-serve process, port 8402 unbound, halogen.service still inactive,
`pgrep -x loom-serve` empty. All measurement artifacts remain in `~/apuprof/` on strix-play
(`serve-i8*.log`, `driver-i8*.jsonl`, `quality-i8q*.jsonl`, `regime-i8*.log`, `usage-i8*.jsonl`,
`arms.log`) — the harness's established record location; the temporary sha-verification files were
removed.

## Deliverables

- This document (`docs/APU-KVINT8-CLEAN-20261202.md`).
- On-box records: the 32 files above in `/home/austinsr/apuprof/`; int8 deck
  `~/i-r8-p4096.json`; int8 package `~/models/Inkling-int8v3` (provenance-verified copy).
