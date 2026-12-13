# fp8 on gfx1151: what the hardware has, what we use, and what the configs actually mean

Written 2026-12-13 after confirming with `llvm-mc` and the published SDK documents. Every hardware
claim below is a command; every config claim cites the deployment-document contract at
`https://rocm.github.io/hrx-system/loom/serving/model-documents/` (fetched, not remembered) — `--help`
documents the server flags but **not** the deployment fields, which is how a deck can carry a value its
own notes contradict.

## 1. The hardware, by assembler

`python3 /home/user/projects/lean-kernel/scripts/isa-probe.py --formats --target gfx1151 gfx1201`

| instruction | gfx1151 (Strix Halo) | gfx1201 (R9700) |
|---|---|---|
| `v_cvt_f32_fp8` (e4m3 decode) | **no** | yes |
| `v_cvt_pk_fp8_f32` (e4m3 encode) | **no** | yes |
| `v_cvt_f32_bf8` / `v_cvt_pk_bf8_f32` | **no** | yes |
| `v_cvt_f16_i16` (int8 decode) | yes | yes |
| `v_cvt_f32_i32`, `v_cvt_pk_i16_f32` | yes | yes |
| `v_dot4_i32_i8`, `v_dot8_i32_i4` | yes | yes |

gfx1151 has no fp8 instruction of any kind. Every e4m3 conversion there is a software sequence.

## 2. What we actually use fp8 for on gfx1151

The live APU program (`bad809057596…`, `/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom`)
carries **336 `f8E4M3` occurrences across 13 kernels**, and `f8E5M2`/`f8BF8`/`f8UF` are zero:

| kernel | sites |
|---|---|
| `g_ink_attn_split_span_q1` | 68 |
| `g_ink_attn_split_span_q4` | 58 |
| `g_ink_attn_split_span_q2` | 58 |
| `g_ink_attention_flash2_partial` | 48 |
| `g_ink_attn_split_span`, `g_ink_attn_split`, `flash2_ts2`, `flash2_far` | 16 each |
| `g_ink_sconv1_dyn_kv_prep_store`, `kv_prep_store_lv`, `kv_prep_store`, `attn_direct`, `g16_ink_attn_split_listed` | 8 each |

All of it is the KV cache. Storage declares `%kv_position_bytes 1024` x `%plane_count 16` =
16,384 B/position.

**Nothing else on the APU is fp8.** The NVFP4 weight path does *not* use the fp8 type: every `moe` /
`nvfp4` kernel has **0 `f8E4M3` sites, 0 `vector.extf`, 0 `vector.fptrunc`** and decodes its scales with
integer arithmetic (`127`, `8` present as constants). So the software-emulation cost is confined to KV
reads, and it is large there because KV is read by every attention kernel at every layer visit.

## 3. What the emulation costs

`g_ink_attention_flash2_far`, 8,192-token prefill, gfx1151, 943,765,319 wave-instructions:

| mnemonic | executions | share |
|---|---|---|
| `v_bfe_u32` | 58,291,200 | 6.18 % |
| `v_cvt_f16_f32_e32` | 58,291,200 | 6.18 % |
| `v_bfi_b32` | 28,334,432 | 3.00 % |
| `v_perm_b32` | 31,488,352 | 3.34 % |
| **core (bfe+cvt+bfi)** | **144,916,832** | **15.36 %** |
| with perm | 176,405,184 | 18.69 % |
| `v_wmma_f32_16x16x16_f16` | 37,847,040 | 4.01 % |

The `v_bfe_u32` and `v_cvt_f16_f32_e32` counts are identical to the instruction, which is the signature
of a per-element bit-splice. The decode costs about four times the matmul it exists to feed.

## 4. This invalidates a load-bearing inference, not just a number

RESULTS §57 and the wall-time model read **132.75 GB/s** for global KV as *52 % of peak, 72 % of the
184 GB/s hot rate*, and RESULTS §59 concluded from it that the kernel "is memory-bound (132.75 GB/s),
not instruction-bound". The rate is correctly measured. **The inference is not supported.** A kernel
spending 15-19 % of its wave-instructions in software fp8 decode can be issue-limited; its achieved
bandwidth is then a consequence of how long the kernel takes, not a statement about the memory system.

Two explanations are now live for the same 132.75 GB/s, and the record currently asserts only one:

- **access pattern** — paged/strided gathers are less efficient than contiguous reads (dense reads reach
  177 GB/s on the same box, so the ceiling itself is not in doubt);
- **instruction issue** — the fp8 decode, 15-19 % of instructions in the ported far kernel.

They are separable by one experiment: the same kernel with fewer decode instructions and an identical
access pattern (int8 codes, or f16 views). That is what the int8 lane exists to do. Until it reports,
"the KV term is at the memory wall" must not be quoted, and neither may "not instruction-bound".
The dormant-workgroup conclusion in §59 survives on its own evidence (16 all-dormant dispatches at
~3 µs); only the premise it borrowed does not.

## 5. Per-host format decision

| host | decode cost | verdict |
|---|---|---|
| R9700 `gfx1201` | one `v_cvt_f32_fp8` per element, plus fp8 WMMA | **fp8 is right.** Do not change casper for int8: same one conversion, +6.3 % bytes at 1,088 B/pos |
| Strix Halo `gfx1151` | bfe + cvt + bfi (+perm) per element | **int8 or f16 is right**; fp8 is the expensive choice. f16 doubles bytes; int8 keeps 8-bit storage and uses `v_cvt_f16_i16` |

## 6. Config audit: every field we set, against the published contract

Deployment fields below are quoted from the model-documents page; `--help` does not document them.

| field | contract (published) | casper | APU | verdict |
|---|---|---|---|---|
| `max_sessions` | positive ceiling on resident session owners | 4 | 4 | ok |
| `rows` | initial resident capacity hint, default 4, capped by `max_sessions` | 4 | 4 | ok |
| `context_capacity` | per-row logical limit, default 16384 | 196,608 | 196,608 | ok |
| `prefill_capacity` | max tokens per submission across active rows, default 512 | 4,096 | 4,096 | ok — and identical to the reference card's 4,096, so it is not the prefill gap |
| `max_tokens` | default output limit, default 512 | 8,192 | 16,384 | ok |
| `draft_depth` | **0 through 15** per SDK; the model's own `prepare.loom` requires ≤7 | 2 | 3 | ok — AGENTS trap 45's "0..7" is the *model's* bound, not the SDK's; both are true and should be stated that way |
| `continuation_epochs` | 1 or 2; 2 requires nonzero `draft_depth` | 1 | 1 | ok |
| `prefix_cache_capacity` | automatic by default; **an explicit count is exact** | **2** | 16 | **see 6a** |
| `admission_overtakes` | default `rows`; zero selects FIFO | 0 | 0 | ok (deliberate FIFO) |
| `cache_target_bytes` | automatic: 2 GiB, reduced to 1/16 of the pool budget | unset | unset | ok — resolves to 2 GiB / 4 GiB respectively |
| `pool_backing=elastic` | shares demand-committed slabs; `fixed` backs retained storage eagerly **and supports device address sanitization** | elastic | elastic | see 6c |
| `memory_bytes` | physical-backing budget, not a VRAM cap; "can tighten" the addressable bound | 32,256 MiB | 64 GiB | ok; both are policy, not hardware (see AGENTS strix-play note) |
| `parameter_idle_ms` | unpinned parameter idle expiry; 0 disables | set 15,000 in notes / live 0 | 0 | see 6d |
| `completion_spin_ns` (device URI) | **not in `--help`**; documented as active completion waiting, default ~100 µs | absent | **4294967295 (max)** | see 6b |

### 6a. Casper's prefix cache is 2, and its own notes say 8

The deck `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json` sets
`prefix_cache_capacity: 2` while its `options.notes` argue for `prefix_cache_capacity=8` and cite
`tools/c2/cap8-deploy-20261128/` and ledger row 1. The contract says an explicit count is **exact**, and
2 is also the automatic floor ("up to two automatic prefix endpoints priority"), so the live service is
at the floor.

Measured cost of the difference, from our own probe 1c (2026-11-28, quoted in that same notes field):
**0.19 s TTFT with 99.98 % cached tokens at 60 k, versus ~15 s cold at the auto cap of 2.** Casper's
workload is the agent fleet — repeated long histories — which is precisely the case prefix reuse serves.

Why it is 2 is not recorded. The plausible reason is budget: cap8 was gated at 28 GiB and costs
4.0-4.3 GiB at four sessions; ledger rows 13-14 raised the pool to 32,256 MiB for `draft_depth 2`,
where committed already reached 30.43 GiB at 4 x 193,001. Re-enabling 8 without re-checking that budget
is how trap 45's terminal `code 8` registration failure happens. **This is the highest-value config
question on the board and it needs a measured pool-budget answer, not a guess.**

### 6b. The APU device spins for completion at the maximum, and casper does not

APU device URI: `amdgpu://id/000000e2…?completion_spin_ns=4294967295`. Not in `--help`; documented
elsewhere as active waiting (burns CPU while GPU work is in flight, default ~100 µs). On an APU where
CPU and GPU share a die and a power budget this is a real trade, and casper does not set it — so the
two hosts are not measured under the same completion policy. Any cross-host ratio carries that caveat.
Our published-reference comparisons are unaffected: loom-fun's own cards use the same
`completion_spin_ns=4294967295`.

### 6c. `fixed` backing has address sanitization; we run `elastic` everywhere

From `--help`: "fixed backs retained storage eagerly and supports device address sanitization". That is
a debugging mode we have never used, and the f16-arena wedge (AGENTS trap 46) would have been an
out-of-bounds class event that sanitization exists to catch. Not a change to make casually (fixed
allocates eagerly and would not fit these decks), but it is the missing instrument for that
investigation.

### 6d. Two idle-expiry records disagree with the host

Casper's deck notes say "The drop-in therefore keeps 28gib and adds `--parameter_idle_ms=15000`", and
the ledger's §391 ExecStart line says `--parameter_idle_ms=15000`. The live cmdline is
`--memory_bytes=32256mib` with **no `--parameter_idle_ms`**, i.e. the documented default 0 ("disables
automatic deactivation").

**This one is a real trade, not obviously a defect.** The ledger already measured both sides: at 15,000 ms,
idle weight slabs are released after 15 s quiet, and the next request pays a **6.25 s** re-activation for a
2,000-token prompt against 0.18 s warm — "inside a deep round this is noise; for interactive use it is a
real regression". At 0 ms nothing is ever released, so interactive stays warm and the automatic recovery
path from a failed registration (which depends on idle release) is gone. Which is right depends on whether
casper is serving interactive turns or deep rounds, and it is recorded here because no record states the
live value at all.

## 7. What this asks for next

1. The int8/f16 far A/B on the emulator (in flight) — it settles §4's two explanations.
2. A pool-budget answer for casper's `prefix_cache_capacity` (§6a): the one config change with a
   measured, user-visible latency effect.
3. Leave the R9700 on fp8. Its hardware has the instruction; ours does not.
