# KVINT8 APU A/B — 2026-11-30

**Verdict: INCONCLUSIVE.** The silicon never ran the program: every int8-chain load on the
Strix Halo APU (192.168.4.14, loom-serve 0.3.0, 7 independent runs) fails at registration
with the same GPU protection fault in the parameter phase. The program chain itself compiles
clean and passes all fail-closed gates; the blocker is host-side elastic-pool commit behavior,
a reason outside the listed patch-chain scope — per task boundary, stopped, no hand edits.

## Chain (each patched constant, file:line)

| file | line | constant | sha256 (before → after) |
|---|---|---|---|
| `program/storage.loom` | 51 | `%kv_position_bytes = scalar.constant 1088 : i64` (was 1024) | `5133094f…` → `5ac46be5…` |
| `program/storage.loom` | 53 | `%plane_bytes = pool × 1088` (unchanged op, new value) | — |
| `program/llm.loom` | `@g_kv_offset8i` (new inline fn, inserted pre-Q4_K anchor) | `%position_bytes = index.constant 1088 : offset`, `%record_stride = 40` | via `patch_store.py` `113c95b7…` → `da937059…` |
| `program/llm.loom` | `g_ink_kv_prep_store`, `g_ink_kv_prep_store_lv` | `%pos_bytes = index.constant 1088 : offset`; scale store at `%ko + 1024` | same step |
| `program/llm.loom` | 8 reader kernels (`g_ink_attn_split{,_span,_span_l1}`, `g16_ink_attn_split_listed`, `g_ink_attention_flash2_ts2{,_rdna4}`, `g_ink_attention_flash2_partial{,_rdna4}`) | `%pos_bytes 1024→1088` + scale preamble each; 20× `g_kv_offset8→g_kv_offset8i` calls; 27× K-dequant units (i8 load, f16 scale view, `sitofp×mulf`) | via `patch_read.py` `da937059…` → `37dd1ea0…` |

Final APU package `~/models/Inkling-int8kv/program/`: llm `37dd1ea08f2026ac53e5cd51ccdc918cb04df7cfd164464d404bc11de06dd38f`,
storage `5ac46be5bcf9941e627d0c182737a860e9f86bdb986565bae9b990192ca32865`, prepare `3a111c8a…`, service `a390abcf…`,
control `ebe653e0…` (unchanged from fp8); `parameter` symlinks the fp8 package. Chain order: store → read → storage;
all three patchers selftest-clean, every site fail-closed.

## Arena arithmetic (rows=4, context 147,456 — context not lowered)

- pool positions = 4 × 147,456 = 589,824
- 1088 arena = 589,824 × 1088 × 16 = **10,267,656,192 B = 9.5625 GiB** (641,728,512 B/plane)
- 1024 arena (fp8) = 589,824 × 1024 × 16 = 9,663,676,416 B = 9.0 GiB; **Δ +603,979,776 B (+6.25 %)**
- + private rows 696,945,664 B → pool 10,964,601,856 B (10.22 GiB) vs limit 30,064,771,072 B (28 GiB): **fits**, ~17.8 GiB headroom
- pool_capacity = 28 GiB / 17,408 B = 1,727,099 tokens ≥ 589,824 rows; 127K row + pin (253,678) fits (f16's 917,504-token budget did not fit row+pin — int8 does)

## Smoke result — FAILED to register (result, not crash-during-use)

```
{"event":"ready","address":"0.0.0.0:8402","models":1}
IREE HAL device event: type=driver_failure severity=error sequence=0
  driver_failure: status=DATA_LOSS(15) backend_result=0x0000000000000009 message="gpu.event_wait"
```
`/v1/status`: `registration:"failed"`, `error.code:15`, `parameters.primary.phase:"failed"`, **compilation: 1,587 kernels, 2,858 reused, 0 errors / 0 warnings / 0 notes**, preparation 7.28 s, pool `committed 19,528,679,424 / peak 19,733,762,048` (18.4 GiB) at fault, `/v1/models` → `{"data":[]}`.

### dmesg (all 7 runs, `GCVM_L2_PROTECTION_FAULT_STATUS 0x00841051`)

`PERMISSION_FAULTS: 0x5`, `MAPPING_ERROR: 0x0`, `WALKER_ERROR: 0x0`, `RW: 0x1` — the page **is mapped**
in the GPU page table but not writable: a write to a pool page the elastic backing had not committed.
Not a bounds fault, not a missing PTE.

### strace of run 4 (pid 418707; full trace: APU `/tmp/int8-strace.log`, 686 KB)

Zero failed syscalls. Protocol: 16 × [1.002 GiB `PROT_NONE` reserve + 1.000 GiB `RW MAP_SHARED MAP_FIXED` commit]
= 16 GiB committed shards; 1.826 GiB tail; **33.971 GiB `PROT_NONE MAP_NORESERVE` window**;
GGUF files mmap'd `PROT_READ MAP_SHARED` (16.419 + 16.193 GiB) then munmapped.
First fault page `0x7c5f45a01000` = window + 1.61 GiB = pool-absolute ≈ 21.6 GiB — the GPU writer
ran **3.2 GiB past the host's 18.4 GiB committed peak**. fp8 control (same host/day) uses the same
protocol and completes; its window is 48.3 GiB vs int8's 33.97 GiB.

### Combination matrix (which int8 file triggers it — each is sufficient)

| llm.loom | storage.loom | result |
|---|---|---|
| fp8 `113c95b7` (1024) | fp8 `5133094f` (1024) | **LOAD OK** (2 control runs; ping + deep run OK) |
| int8 `37dd1ea0` (1088) | int8 `5ac46be5` (1088) | FAIL ×5 (rows 4 ×4, rows 3 ×1 — arena 7.17 GiB, *smaller* than working fp8's 9.0 GiB) |
| int8 `37dd1ea0` (1088) | fp8 `5133094f` (1024) | FAIL ×1 |
| fp8 `113c95b7` (1024) | int8 `5ac46be5` (1088) | FAIL ×1 |

f16 package (`storage.loom:54` = 2048) loaded and ran the same day (9.22 tok/s @127K). The trigger
correlates with the int8 chain as a whole — not with arena size (rows-3 disproves that) and not with
overcommit (window is `MAP_NORESERVE`).

## A/B at depth — NOT MEASURED

| depth | decode (tok/s) | TTFT | needle@mid |
|---|---|---|---|
| 10K | n/a | n/a | n/a |
| ~127K | n/a | n/a | n/a |

Model never registered; no prompt was admitted on any int8 load. Baselines stand unchallenged: 25.80 tok/s @10K, 7.06 tok/s @126,839 (fp8), 9.22 tok/s @127K (f16, 2× KV bytes).

## Retrieval comparison — NOT RUN

12 instrument retrieval tasks require a registered model: n/a against the fp8 12/12 baseline.

## Restore proof (final state)

`~/pc-p4096-c8.json` on `~/models/Inkling-2-Mini-fp8kv`, pid 422290:
`/v1/models` → `pc-p4096-c8 … "registration":"ready"`; completion of "Reply with exactly one word: hello"
→ `"content":"hello"`, `finish_reason:"stop"`, usage 22/54 (full JSON in `apu-run/apu-run-evidence.txt`).

## Next step (host-side, outside this chain)

loom-serve 0.3.0 elastic-pool commit scheduling: under the int8 program (either file present) the GPU
parameter-phase writer outruns the host's 1 GiB-shard commits by ~3 GiB and the amdgpu driver treats the
write-to-uncommitted page as fatal. Candidates: commit lookahead derived from pool geometry (1088 stride /
1,727,099 pool_capacity / 33.97 vs 48.3 GiB window) or a 16-shard cap on >16 GiB weight streams. Needs the
SDK/host source; no program knob (rows, context) changes it — rows-3 tested. Int8 package left on the APU
(`~/models/Inkling-int8kv`, shas above) for the next round.

Raw evidence: `tools/c2/kvint8-read-20261130/apu-run/` (NOTES.md, evidence + dmesg + status + strace excerpts).
