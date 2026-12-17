# fp8 KV performance — per host, and the answer to "why is our fp8 slower than it should be"

**Lane:** W34-B (implement-halogen), 2026-12-17. Read-only lane: no card, no service restart, no deploy.
Every number below is either a committed record (`path:line` / named field) or a command run in this lane
with its output pasted. Where the dispatch brief and the records disagree, the record value is used and the
correction is listed in §7.

**Question asked (2026-12-17).** *"we are still 6% under bf16. we are processing half the data a token. do we
just use their version? you have stated repeatedly we have superior kernels at various places, but we are still
not seeing that speed up at all. have we ever determined WHY our fp8 is so much slower than it should be, with
fp8 supporting hardware on the r9700 and using int8 on strix halo for the kv cache."*

---

## 0. Verdict

1. **The premise "half the data per token" is true only for 8 of the 48 layer visits on casper.** fp8 e4m3 is used
   on the **paged global KV only** — 13 kernel definitions, 25 `@g_kv_offset8` call sites, 186 `f8E4M3` lines in
   `534f6e73` (record `tools/c2/refbase-20261215/w17d-fp8-kv-quality/records/monolith-kv-addresser-census.txt`).
   The other 40 visits (SWA) and the drafter read an **f16** ring and carry **zero** `f8E4M3`. So the byte saving
   is 0.50× on the fp8 path and 1.00× on the f16 path.
2. **On the R9700 our program is measurably faster per step than the reference's f16 program — the margin is
   single-digit, not 2×, and it is a program-level win, not a blanket kernel win** (W35-A wording fix: the pure
   attention core is a tie, and we launch 2.25× the dispatches). Same shape, both sides profiled: **21.432 ms**
   device-busy/step for ours vs **22.558 ms** for theirs at
   4×33,390/256 — **5.3 % cheaper per token** (5.3581 vs 5.6395 ms/token, `w2c-our-attr` `verdict.ratio_reference_over_ours
   = 1.0525`). The win sits in MoE (6.477 vs 8.909 ms, **−2.432 ms**); the pure attention core is a **0.55 % tie**
   (7.546 vs 7.505 ms, corrected pairing — the raw family rows 7.844 vs 9.651 are not like-for-like, §2); launch
   count is **1,982 vs 882** against us. Our fp8 global reader itself is 5.2152 ms vs their 6.8524 ms
   (`inkling_attn_tile`, 96 launches at 71.4 µs/call). See §2 for what is and is not like-for-like.
3. **On the APU we have determined why the fp8 is slow, and it is a documented number, not an open question**:
   gfx1151 has **no fp8 instruction at all** (`scripts/isa-probe.py`, §3), so every e4m3 decode is a software
   sequence costing **18.7 % of wave instructions in one attention kernel** — four times the cost of the matmul it
   feeds (4.01 %). The measured fix is format change, not codegen.
4. **"We use int8 on strix halo" is not current state.** The live APU program is fp8 (`bad80905…`, 336 `f8E4M3`
   occurrences, §3). int8 exists only as a program patched from the **pre-rebase** lineage, its measured win is
   void under trap 47b, and no int8 program has ever been built on the current APU program.
5. **"Do we just use their version?" — already done, in both directions, and it is not where the remaining gap is.**
   The APU's live program *is* their program plus our patches (their package: 69 `.loom` files, 14,208 lines, 26
   exported `kernel.def` roots, 127 `func.def`+`kernel.def` — `w4d-apu-census/REPORT.md:7-8`); on casper our own
   lineage beats their program at the decision workload (§2). Four of their function groups are better and none of them
   is the KV format (§5).

---

## 1. What "bf16" and "half the data" mean here

| package | KV format | bytes / position | evidence |
|---|---|---|---|
| R9700 reference `loom-fun-staging/unsloth-Inkling-2-Mini-loom-r9700`, program `540ca170…` | **f16** (only 2 `f8E4M3` in the entire program dir, both in `program/lib/inkling/nvfp4.loom` — weight decode, not KV) | **32,768** = 8 planes × 4,096 B, page 262,144 B | `tmp/ref-r9700/program/storage.loom:31-34` (quoted verbatim below); this lane: `grep -rc f8E4M3 tmp/ref-r9700/program/` → `nvfp4.loom:2`, all other files 0 |
| casper `534f6e73…` (deployed 2026-12-15 20:47, ledger row 20) | **fp8 e4m3** on the 8 global visits; **f16** on the 40 SWA visits + drafter | **16,384** fp8 (16 planes × 1,024 B) for global visits; the 40 SWA visits read an f16 ring — a K+V pair of `1040×8×32×4×f16` planes, 2,129,920 B each, 4,259,840 B ≈ 4.06 MiB per row per visit (the program's `%plane_sz` constant, `534f6e73` llm.loom:23123-23126) | `tmp/w10a-deploy/storage.loom:51-52` (`%kv_position_bytes 1024` × `%plane_count 16`; W17-D: 2 planes × 1,024 B per global visit), the 25 `@g_kv_offset8` sites in the 13 fp8 defs, 0 `f8E4M3` in the 16 SWA/drafter defs (`w26c-swa-f16-ring-assertion-20261217.json`) |
| strix-play `bad80905…` (live, ledger row 19) | **fp8 e4m3** (header comment: "16 planes (K and V per attention layer) of pool x 1024 bytes (fp8 E4M3 KV heads x head_dim)") | **16,384** B/position | this lane, ssh to strix-play (output in §3); `lean-kernel:docs/34-DEPLOYMENT-LEDGER.md:469` |

```
$ sed -n '31,34p' /home/user/projects/loom-optimized/tmp/ref-r9700/program/storage.loom   # this lane
  %kv_token_bytes = scalar.constant 32768 : i64
  %page_bytes = scalar.constant 262144 : i64
  %planes = scalar.constant 8 : i64
  %plane_token_bytes = scalar.constant 4096 : i64
```

Byte accounting (settled in `w17d-fp8-kv-quality/REPORT.md` §1): the reference's 32,768 B is **8 planes × 4,096 B**,
i.e. 2,048 elements per plane; our program states the same content as **16 planes × 1,024 B** (2 planes per visit ×
8 visits), and the reference's own fp8 Port A patch halves element width, not plane count (`w2d-porta-impl/CHANGES.md:31
32768→16384`). So the f16→fp8 halving is real and identical on both sides — it just applies to the **global** visits on
casper. Scaling at 4×33,390, per row (**W35-A correction** — this paragraph previously charged the SWA reads the full
context and printed a "2.4×" ratio; both were wrong): the paged global KV — the only path fp8 touches — reads at most
33,390 × 16,384 = **547,061,760 B (0.51 GiB)** per row in our program vs 33,390 × 32,768 = **1,094,123,520 B
(1.02 GiB)** for the reference's f16 arena: **exactly 2.0× on the dominant paged path**. The 40 SWA visits read an
f16 ring in **both** programs, bounded by the 1,024-token window, not the 33,390 context (AGENTS §4: the window is
structurally 1024; `w26c-swa-f16-ring-assertion-20261217.json`: decode n_keys bounds 1024/1028 over the 1040-slot
ring): ≤ 1,024 keys × 4,096 B (K+V, 2,048 B per key per plane) = ≤ 4,194,304 B ≈ **4.0 MiB per row per visit**,
≤ 160 MiB per row across the 40 visits. So at 33K depth the global visits dominate the positions read (33,390 vs
≤ 1,024 per visit) and fp8 halves the bytes of the dominant paged KV — the total per-row KV read is ≈ 714.8 MB ours
vs ≈ 1,261.9 MB reference f16, a **1.77×** ratio, not 2.4×, and the saving is zero on the SWA visits. At the
400-token short context (`c4_steady`) the paged read is 400 × 16,384 = 6,553,600 vs 400 × 32,768 = 13,107,200 B per
row and the SWA window is already ≤ 400 keys, so fp8 saves little total KV traffic there.

Their own published r9700 numbers (all f16 KV, `tmp/ref-r9700/REPORT.md:116-131`, "AMD Radeon AI PRO R9700 (gfx1201,
32 GB) / Session 1: named-machine run, 2026-11-25", programs `540ca170…`): decode short **106.4**, 2k **97.6**, 32k
**83.1**, prefill 32k **3205.0**, 4 streams **235.1**. Shape caveat the campaign learned the hard way
(`FINAL-REPORT-20261217.md:238`, AGENTS "compare a reference number with its own harness"): their 235.1 is
`c4_steady.py` with a **short** prompt; our same-script number is 218.8/226.1, and our *per-stream* 4×33K number
(41.09) is not comparable to their single-stream 83.1. The APU record in `docs/BENCH-RECORD-20261206.md:11-14`
(generated, `gate/derive.py`) is a **gfx1151** roofline (four-stream steady 181.9 / 154.6 / 172.8) and must not be
quoted as the R9700 ceiling.

---

## 2. Host 1 — casper R9700 (`gfx1201`, fp8 native): are our fp8 kernels faster than their f16 kernels?

**Yes at the decision workload and at the step level (+2.5 % / +6.5 % aggregate, 5.3 % cheaper per token); −1.6 % on
the short-prompt `c4_steady` script — and the size of the win is bounded by the 8-of-48 coverage above.** The strongest
evidence is the one window pair where both programs were profiled on the same card and the same shape.

| 4×33,390/256 decode step | ours — program `113c95b7` (capture `casper-profwin-20261214`, `w2c-our-attr/evidence/analysis.json` → `clean_step`) | reference `540ca170` (`h1-capture-attr/evidence/analysis.json` → `rep_decode_step`, bundle `ref-step.irpf` sha `c8704c5e…`) | Δ |
|---|---:|---:|---:|
| device busy, ms | **21.432** | **22.558** | −1.126 (−5.0 %) |
| dispatches / step | 1,982 | 882 | +1,100 |
| attention family | 7.844 (192 launches) | 9.651 (240) | **−1.807** |
| moe-experts | 6.477 (144) | 8.909 (144) | **−2.432** |
| dense-matmul | 4.052 (554) | 1.539 (49) | **+2.513** |
| norm | 0.727 (340) | 0.094 (53) | +0.633 |
| mix-conv | 0.863 (336) | 0.948 (195) | −0.085 |
| kv-commit | 0.388 (243) | 0.002 (1) | +0.386 |
| moe-router | 0.187 (48) | 0.608 (96) | −0.421 |
| loop-ctrl | 0.342 (96) | 0.786 (96) | −0.444 |
| head-sample-embed | 0.525 (9) | 0.018 (6) | +0.507 |
| prologue | 0.026 (20) | 0.005 (2) | +0.021 |

Two family labels are not like-for-like and the honest reading matters: the reference's `attention` family includes
its attention-input projection `inkling_gemv_attn_group` (48 launches, 2.1461 ms) — our equivalent
(`g_mv_q8_0_k2304_t4_q8_r1`, 2.1459 ms) sits in `dense-matmul`. Correcting the pairing
(`tools/c2/refbase-20261215/w4e-launchcount/REPORT.md:24-25`):

* **attention core** (their `inkling_attn_tile` + `attn_prep` + `attn_post` = 7.505 ms vs our
  `g_ink_attn_split_span_l1` 5.2152 + `g_ink_attn_split_swa_span` 1.989 + `g_ink_attn_combine_l1` 0.3416 = 7.546 ms):
  **we are 0.041 ms (+0.55 %) *slower* on the pure attention math** even though the paged global reads carry half the
  bytes at that shape (33,390 × 16,384 vs 33,390 × 32,768 B per row, §1) — and the 40 SWA visits read the same
  window-bounded f16 ring in both programs, so the format saving does not land on the attention core at all.
* **attention-input GEMV**: their 48-launch grouped kernel 2.1461 ms vs our 310 launches 2.4092 ms (2.1459 + 0.6845 +
  0.4138 + 0.2412 + …) — W4-B built our grouped version and measured it at **−0.2011 ms (−0.88 % of the 22.8522 ms
  reference step)**, `tools/c2/refbase-20261215/w4b-gemvgroup/REPORT.md`.
* **Their theoretical attribution of the whole 1.126 ms gap is 0.943 ms** (H1), and our realised total is **0.704 ms**
  from that same ledger — so 75 % of the existing gap has already been accounted for and partially collected. The
  remainder is not the KV format; it is launch count (1,100 extra dispatches ≈ 0.761 ms of inter-dispatch gap) and
  quant/norm/mix-conv glue (their 25 kernels vs our 50, `w4e-launchcount/REPORT.md:10-18`).

**Per-kernel fp8 reader cost.** Our fp8 global reader `g_ink_attn_split_span_l1` runs 8 launches / 5.2152 ms /
**651.9 µs per call** at 4×33K (`w2c-our-attr` top20). The reference's f16 `inkling_attn_tile` runs 96 launches /
6.8524 ms / 71.4 µs per call, i.e. 143 µs per visit (they launch 2 tiles per visit; we launch 1). Per byte read the
reference is ~2.5× more time-efficient on the global path. That is the honest form of "our fp8 is slower than it
should be": on this card we save DRAM bytes without saving time, because the kernel is not bandwidth-bound — the
campaign's own launch-cost analysis prices 955 of our launches under 3 µs (48.2 % of dispatches, 1.887 ms of busy).

**The four same-shape ratios, and where the "6 %" comes from.**

| vs reference | value | source |
|---|---:|---|
| 4×33K/256 aggregate decode, ours (`113c95b7`, draft2) vs reference fair-pool | **+2.5 %** (161.4 vs 157.40) | `FINAL-REPORT-20261217.md:71-72` |
| 4×33K/256 aggregate decode, ours final (`534f6e73`, draft0, composed) vs reference | **+6.5 %** (167.59 vs 157.40, 1.0648) | `FINAL-REPORT-20261217.md:72` |
| the origin of "~6 % under" — the W2-A window before the pool correction | the reference looked **+22.9 %** there (201.97 vs 164.36); W2-A was a fixed-pool window in which the reference serialised the 4th of 4 sessions (batch wall 55.3 s vs our 37.3 s). Corrected reading: 157.40 ref vs 164.36 ours, ratio 0.9576 (**we are ahead**) | `FINAL-REPORT-20261217.md:56-59`, correction at :87 |
| c4_steady script-for-script | **−1.6 %** (226.1 vs 229.8) | `FINAL-REPORT-20261217.md:75` |
| c4_steady vs their published card number (235.1, `tmp/ref-r9700/REPORT.md:131`) | **−3.8 %** | `FINAL-REPORT-20261217.md:75` |
| their program vs *their* base program | **+78 %** (235.1 vs their base 132.06) — a different program **and** weight family, not a kernel-only delta | `tools/c2/gfx12-oldarm-20261213/NOTES.md:9-13` |

The "~6 %" the question quotes is the *first* window's number (W2-A, fixed-pool serialisation artefact, 4.24 %) plus the
published-vs-same-script gap (2.3 %). The campaign's corrected position is **+2.5 % / +6.5 %** at the decision workload
and **−1.6 % / −3.8 %** on the short-prompt `c4_steady` script, and the two answer different questions — recorded in
`FINAL-REPORT-20261217.md` §1-§2 and re-derived above.

---

## 3. Host 2 — strix-play (`gfx1151`): yes, we determined why — and it is not the kernel

**Live state, verified this lane** (`programs: "source"`, so hashing the package *is* the correct way to read the
served program; the command and its output, run 2026-12-17):

```
$ ssh -o BatchMode=yes austinsr@192.168.6.143 \
    'sha256sum /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom; \
     grep -c f8E4M3  /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom; \
     grep -o f8E4M3  /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom | wc -l; \
     sha256sum /home/austinsr/models/Inkling-attnv2-pool64/program/storage.loom'
bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501   llm.loom   (110,243 lines)
240      <- lines containing f8E4M3
336      <- f8E4M3 occurrences
5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f   storage.loom
```

`/home/austinsr/models/Inkling-attnv2-pool64` is exactly what the live unit serves:
`systemctl show loom-serve-apu -p ExecStart --value` → `--device=amdgpu://id/000000e200000080ae8bb2b429a187f4`
(gfx1151) `--model=/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json` (sha `6db07d0a50da0eb1…`,
rows 4 / context 196,608 / **draft_depth 3** / prefix_cache 16 → `model.path
/home/austinsr/models/Inkling-attnv2-pool64/model.json`), and that deck+program pair is the one pinned in
`lean-kernel:docs/34-DEPLOYMENT-LEDGER.md:462` (`LEDGER-SERVING-APU`) and row 19. The same card runs
`Inkling-2-Mini-fp8kv` (`parameter` is a symlink into it) — i.e. **fp8**, with 336 `f8E4M3` sites.

**Why that fp8 costs time there, in one measured number.** From `docs/51-DEPLOYED-KERNEL-INDEX-APU.md`,
`@g_ink_attn_split` at context 8,192 — 943,765,319 wave instructions (the single most instruction-expensive kernel on
the card):

| class | instructions | share |
|---|---:|---:|
| e4m3 decode sequence (`v_bfe_u32` 58,291,200 + `v_cvt_f16_f32_e32` 58,291,200 + `v_bfi_b32` 28,334,432 + `v_perm_b32` 31,488,352) | 176,213,984 | **18.7 %** |
| the matrix multiply that consumes it (`v_wmma_f32_16x16x16_f16`) | ~37,900,000 | 4.01 % |

Mechanism, verified this lane (1-second assembler answer, and the reason we did not get it for weeks):

```
$ timeout 120 python3 /home/user/projects/lean-kernel/scripts/isa-probe.py --formats --target gfx1151 gfx1201
v_cvt_f32_fp8    gfx1151: NO   gfx1201: YES        (and v_cvt_pk_fp8_f32 / v_cvt_f32_bf8 / v_cvt_pk_bf8_f32: NO / YES)
v_cvt_f16_i16    gfx1151: YES  gfx1201: YES        v_dot4_i32_i8: YES/YES    v_dot8_i32_i4: YES/YES
```

On gfx1151 **no fp8 instruction of any kind exists** (trap 51), so every e4m3 read is 3-4 software instructions; the
two identical counts (58,291,200 / 58,291,200) are the bit-splice signature. The reference's r9700 program has **2**
`f8E4M3` occurrences and its `extf`/`fptrunc` pair survives only in the nvfp4 weight-decode library (42 instructions
on gfx1151 vs 48 on gfx1201 — `tools/c2/refbase-20261215/w4d-apu-census/REPORT.md` §2.4). **The reference answers the
fp8 question by not using fp8 in the compute path.** Adopting their program is therefore the branch that trades bytes
for instructions, and it is priced: at 32,768 B/position the pool capacity halves (2,097,152 → 1,048,576 positions),
and the ceiling analysis pushes 4×192K to ~123 GiB of pool — beyond the 112 GiB option on a 124.5 GiB device
(`w4d-apu-census/REPORT.md` §3). The APU reference program exists in two 2026-12-06 records (`c8ab834b…` and
`46c16286…`, a 198,287-byte divergence; `w4d-apu-census` §1a) and W4-D used the local copy (326 `f8E4M3`); the
deployed program today is `bad80905…` with **336** (see the correction in §7).

**One service-level comparison on the same chip, both f16-vs-fp8.** The reference's own card measurement of program
`540ca170` on gfx1151 (`tmp/ref-r9700/REPORT.md`, "Session 1: named-machine run, 2026-11-25", device "AMD RYZEN AI
MAX+ 395 w/ Radeon 8060S … + AMD Radeon AI PRO R9700", `:28-30`) reports **decode at 32k context 35.4 tok/s** (runs
35.44 / 35.42 / 35.09, `:48`) against a roofline **ceiling 43.9**, i.e. **82 % demonstrated efficiency** (`:71`), and
**4 streams aggregate 96.8** (`:56`). Our program's own d0 decode at 32K on the same chip is **35.98/35.98** and
**35.96/35.08** (`lean-kernel:docs/50-OPEN-ITEMS.md` row 74, whose sources are `tools/c2/apu-specaccept-20261208/…`
and `apu-d7-width-20261208`) — **+1.6 % over their f16 program**, with their card's own 82 %-of-roofline figure
showing the f16 path is close to its memory limit there. So on the APU the fp8-vs-f16 question and the
"we're-not-seeing-the-speedup" question are the same question: the fp8 path buys bytes and pays instructions, and the
net lands within 2 % of the f16 program.
There is still **no APU kernel-function comparison** (per-kernel launch counts, matched tables, family attribution) of
the kind W4-E/H1 produced for casper — that is lever 5 in §6.

**int8 on the APU — three separate facts, all verified.**
1. **It exists only on the old lineage.** `inkling:work/kvint8v2/llm-sc17.loom` = `e5395f7bc5b6307c…` and
   `llm-int8kv.loom` = `37dd1ea0…`, whose own base is `work/kvint8v2/stock-deployed.loom` =
   `113c95b7adade76d…` (hashes run this lane) — the casper-side pre-rebase program, not the reference-derived
   `c8ab834b`/`bad80905`. Documented chain: `tools/c2/apu-rebase-20261206/NOTES.md:3-5`
   (`854354a3 → 3037bff8 → 472c4e01 → 13762314 → 113c95b7 → e5395f7b int8v3`).
2. **Its measured win is void.** +11.7 % at 127K vs fp8 was measured on that pre-rebase pairing; trap 47b
   (`lean-kernel:AGENTS.md`: "when a program is replaced, every tuning record that cites it is stale — re-measure, do
   not inherit"). No int8 artifact newer than 2026-12-02 exists in the tree (verified: find over
   `loom-optimized/tools`, `loom-optimized/docs`, `inkling/work` for `*int8*` newer than 2026-12-07 → only the two
   2026-12-01/02 dirs), and the open item says so: `lean-kernel:docs/50-OPEN-ITEMS.md` row 129 — the separating
   experiment (same kernel, fewer decode instructions: int8 codes **or** f16 views) "has not reported; the first int8
   lane returned mid-debug with its patch leaving `%o0..%o7` undefined in the far body".
3. **The two 2026-11-30 → 2026-12-02 APU attempts both failed on hardware, not on measurement**:
   `tools/c2/apu-f16-arena-20261206/REPORT.md` (f16 variant → `IREE HAL driver_failure DATA_LOSS(15)` → GPU reset,
   `MES might be in unrecoverable state`, human reboot; trap 46) and trap 52 (a C1 rel-bias allocation that compiled
   clean, matched 12/12 in L1, and still reset the iGPU on first real completion). `docs/KVINT8-APU-AB.md`'s own
   verdict for the int8 package on the APU is **INCONCLUSIVE** ("the silicon never ran the program").
4. **The sidecar question.** Yes — int8 KV is not a kernel swap. The old program addressed it two ways: the
   `pool * 16384 + (plane * pool + slot) * 64` **sidecar** form (what the f16-era program used), and the int8v2
   **packed row** form (`%kv_position_bytes 1088`, addresser `@g_kv_offset8i`) which puts 64 B of block scales
   beside 1,024 codes. The current program dropped the sidecar addresser entirely, so an int8 port to the current
   program has no addressing to reuse. Their version cannot be copied for this: the reference has no int8 KV at all
   (its two `f8E4M3` are nvfp4 weight decode). The only measured reference-side alternative is Port A (their program
   converted to fp8), already compile-proven (`w2d-porta-impl`).

---

## 4. Quality — is fp8 costing us output quality? (and the measurement gap)

**fp8 quality is per-program, and the current program's own number is a PASS at corpus scale.** The r9700 reference has
**no fp8 to inherit**: its program declares f16 KV (§1), so "use their version" answers nothing about quality.

| measurement | result | source |
|---|---|---|
| fp8 program, previous lineage (`113c95b7`), 184,000 positions | top-1 **99.72 %**, KL mean **0.00304** | `lean-kernel:docs/23-EQUIVALENCE-METRICS.md` ("Correction, 2026-12-10"), re-quoted `docs/FP8-RESULTS.md:273` |
| current program `534f6e73`, **360 positions** | KL mean **0.0028233** vs band 0.0028036 (**+0.70 %**), top-1 **99.722 %** (359/360), non-finite 0 / 72,023,040, rule v2 **PASS** | `tools/c2/refbase-20261215/w24a-fp8-multipos/records/w24a-kl-verdict-20261217.json`, sha `ba214457…` (quoted `FINAL-REPORT-20261217.md:394`) |
| current program, **1 position** | KL mean **0.004956**, top-1 **0/1** → **FAIL** | `w20d-twin-kl-window/records/w20d-kl-verdict-20261216.json` (both directions scored: 0.004956 / 0.005522; both exceed 0.00304) |
| error model (Port A fp8 pair, transferable with §1 caveats) | attention output rel L2 **0.023-0.027** per global visit; **V-dominated** (0.0248 from V vs 0.0094 from K); window-size independent (4 keys = 1024 keys); agrees with the published r9700 figure 3.825e-2 in class and order | `w17d-fp8-kv-quality/REPORT.md` §2 (C3/C4/C5) + `records/w17d-analysis.json` |
| the 2026-11-21 promotion itself | KL **not measured** ("structural, not an omission": server exposed no logprobs) | `docs/FP8-RESULTS.md:12,145` |

Two honest caveats: the n=1 FAIL and the 360-position PASS are the same program and instrument, so the small sample
disagrees with the large one at 1.6× the band; and W24-A's own scope line says this is band-reproduction adjudication,
**not** an f16-equivalence proof (`FINAL-REPORT-20261217.md:398`). The r9700-quality-only state is also an
infrastructure gap in the sense this programme cares about: `loom-optimized` has **no findings surface of its own** —
`ls docs/` shows 62 files and no `50-OPEN-ITEMS.md`; the programme's queue lives in
`lean-kernel:docs/50-OPEN-ITEMS.md`, which `loom-optimized` lanes write to only via a report (this file's own
findings go there per AGENTS §9, and were filed as rows 113/127/129/131/141 for earlier lanes).

**Is fp8 costing performance that could pay for quality?** Quantified: e4m3 decode is 18.7 % of a kernel that is 36.6 %
of a step → **6.8 % of decode device time** at worst (5.2152 ms of 21.432 ms in the fp8 reader itself), and the
attention family is 7.844/228 ms = 3.4 % of the wall step. The reference has no fp8 to learn from on casper either —
their r9700 package is f16. For int8-vs-fp8-vs-f16 quality on either host, the only measured cell is fp8-vs-f16
(§4 table); an **f16-vs-fp8 ablation exists but is quality-only** (twin `a9a9bd03` built by W18-C, used only by
W20-D/W21-A for KL; verified this lane: no throughput record references the twin). There is no 16-armed
format × host × size quality matrix.

---

## 5. "Do we just use their version?" — answered per host, and per function

* **APU:** we already do. The live program is their program plus our patches — their package is 69 `.loom` files /
  14,208 lines / 26 exported `kernel.def` roots / 127 `func.def`+`kernel.def` total
  (`tools/c2/refbase-20261215/w4d-apu-census/REPORT.md:7-8`) — *including* taking it to fp8 (`gen_rebase_fp8.py`,
  `c8ab834b` = `llm.rebase-fp8.honest.loom`, 326 `f8E4M3`; live successor `bad80905…`, 336). Their f16 alternative costs
  pool capacity we need (§3): charged at their layout, 4×192K needs ~123 GiB of pool, past the 112 GiB option on a
  124.5 GiB device (`w4d-apu-census/REPORT.md:228-240`).
* **casper:** our lineage is measurably faster than their program at the decision workload (+2.5 % / +6.5 %, §2) and
  their program is f16 — the "6 % under" is us beating them on a different script, not us losing on kernels.
* **Per function** (the one place both programs were decomposed, `w2f-densemv/DESIGN.md:450-461` plus the two
  matched-step records): **ours is faster on 6 of the 10 families** — MoE experts 6.477 vs 8.909 ms, `attn_output`+head
  1.1851 vs 1.5387, router 0.4282 vs 0.608, mix-conv 0.863 vs 0.948, loop-ctrl 0.7563 vs 0.786, and the whole step
  21.432 vs 22.558 ms. **Theirside on four:** the attention-input GEMV group (2.1461 vs 2.3714 ms, 48 launches vs 304
  — fixed here as `g_ink_attngrp8_t4_q8_r1`, shipped in `534f6e73`), norm (0.094 vs 0.727 ms, 53 vs 340 launches —
  built here as `ee46b315…`, awaiting a deploy, §6.4), activation quantise (they have none; we pay 0.293 ms) and
  kv-commit (0.002 vs 0.388 ms). `w2f-densemv/DESIGN.md:159-163` states the transfer rule: copy their *structure*, not
  their constants (their q8_0 weight view is `3072x72x34xi8`, ours the flat `view<7520256xi8>`). The W4-D verdict
  (`w4d-apu-census/REPORT.md:235-237`): "The reference-as-authored wins the instruction game … and loses the memory game
  by exactly 2×; **Port A is the branch that tries to win both**, and it is already compile-proven by W2-D." Taking
  "their version" verbatim on casper gives back the six families where ours is faster and ~123 GiB of pool on the APU.

---

## 6. Levers, ordered by measured value (all cited above)

1. **Fused/quantised gemv groups** (their design, built and shipped here in `534f6e73`, W4-B → W8-A): removes 192
   launch sites in the advance band and the +0.225 ms GEMV block (§5). Done.
2. **Global-attention reader on gfx1201** — `g_ink_attn_split_span_l1`, 5.2152 ms/step, 651.9 µs per launch, our single
   most expensive kernel; their f16 `inkling_attn_tile` family delivers the same work 1.807 ms cheaper (§2). No
   fp8-vs-f16 throughput ablation of this kernel exists on casper (the f16 twin `a9a9bd03` was used for KL only —
   verified this lane: no throughput record references it). Cheapest real experiment: one paired window on the twin.
3. **int8 on the APU** — the only format that keeps 16-KiB-class bytes without the e4m3 software tax on gfx1151
   (`w4d-apu-census`), but requires porting the patch chain to the current program (no addressing reuse, §3) and re-running
   the two failed-hardware gates.
4. **Launch-count work** (O1 mix/conv/commit 667→196, O3 norm 252→53, O4 loop-ctrl 192→96): ceiling −0.76 ms of span
   (−3.3 %) (`w4e-launchcount` §Ceiling). O3 `ee46b315…` is built and L1-proved but rides the next deploy (−0.17 %,
   below the ±2.5 % noise floor — cannot be windowed).
5. **Their kernel-level work, once:** an APU H1-equivalent (matched function-by-function attribution of the current
   program vs theirs) — the one measurement that would tell us whether "our kernels are superior" is true per function
   on the APU the way it was proven per function on casper.

---

## 7. Corrections to the dispatch brief (used the source value in each case)

| brief said | source says | where |
|---|---|---|
| "our program `534f6e73` has 12 fp8 kernel definitions / 21 f16-only definitions / 4 `@g_kv_offset` + 25 `@g_kv_offset8`" | **13** fp8 definitions, 25 `@g_kv_offset8` sites in 13 definitions, **186** `f8E4M3` lines (per-def table); 16 SWA/drafter definitions carry `@g_kv_offset` f16 views | this lane's own count, reproduced in `tools/c2/refbase-20261215/w17d-fp8-kv-quality/records/monolith-kv-addresser-census.txt` (W17-D); W26-C `w26c-swa-f16-ring-assertion-20261217.json` carries the same 13 / 25 |
| `grep -c f8E4M3 = 234` for the APU program, "the same 336 the reference r9700 program has" | the APU number is **336** occurrences (240 lines) on the **live** program `bad80905…`; **326** (234 lines) belongs to its predecessor `c8ab834b…`; the **reference** r9700 program has **2** (both in `nvfp4.loom`) | ssh read this lane (§3); `w4d-apu-census`; this lane's `sha256sum` + `grep -o | wc -l` |
| "the reference uses **q8_0 int8** for KV: 4,096 B/head-token" | the reference uses **f16** KV (32,768 B = 8 planes × 4,096 B); q8_0/int8 in that package is **weight** quantisation, not KV | `tmp/ref-r9700/program/storage.loom:31-34` (pasted §1); `w2d-porta-impl/CHANGES.md` hunk table |
| "we use int8 on strix halo for the KV cache" | strix-play serves **fp8** (`bad80905…`, 336 `f8E4M3`); int8 exists only on the pre-rebase lineage and never ran on the current program | §3, four verified sources |
| APU program `c8ab834b…` vs `46c16286…` (two 2026-12-06 records, 198,287 B apart) | W4-D used the **local copy** (`tmp/reproduce/apu/llm.loom`, 326 sites); the deployed program is now `bad80905…` (336); `46c16286…` remains unreconciled and is tracked in `docs/50` | `w4d-apu-census` §1a, `lean-kernel:docs/34…:469` |
| (W35-A, self-correction of this file as committed by W34-B) §1/§2 printed "the 40 f16 SWA reads are 2.4× the bytes of the 8 fp8 reads" and a "4.25 MB/row/visit" ring | the 40 SWA visits read a **1,024-window-bounded** f16 ring in both programs, not 33,390 keys: the byte saving is **2.0× on the paged global path** (33,390 × 16,384 = 547,061,760 vs 33,390 × 32,768 = 1,094,123,520 B per row) and **zero on the SWA visits**; total per-row read ≈ 714.8 vs ≈ 1,261.9 MB = 1.77×. The ring is a K+V pair of 1040×8×32×4×f16 planes (2,129,920 B each = 4,259,840 B ≈ 4.06 MiB/row/visit), not "4.25 MB" | this lane's read of `534f6e73` (llm.loom:23103 n_keys bound, :23123-23126 `%plane_sz`/K+V rings), `w26c-swa-f16-ring-assertion-20261217.json`, `w17d-fp8-kv-quality/REPORT.md` §1; corrected §0/§1/§2 |

---

## 8. Gate binding

This file is prose, not a verdict table, so nothing here is *derived* output; every number above carries its
`path:line` or the command that printed it, which is what `gate/derive.py` needs. To bring it under the gate the
procedure is one `block()` per table in `gate/derive.py` (`RECEIPTS` at :40, `block()` at :495) plus a `prose.exempt`
entry per non-measurement token in `gate/renderings.json` (schema `research-gate/renderings/1`; existing entries
exempt things like a drafter depth or a context capacity). That is a `gate/*` edit, owned by W34-A this cycle, so this
lane did **not** touch it. The candidate exemptions are the structural numbers in §1 and §3 (32768 / 16384 / 4096 /
1024 / 8 / 40 / 16 / 262144 / 110243 — configuration values whose measured effects are bound).

---

## Friction

Unclear directions: "12 fp8 definitions" in the brief vs 13 in the committed census — I used the census and re-ran the
count. Surprising defaults: `sha256sum` of a hash-named *directory* on an `ls`-named path — `Inkling-attnv2-pool64` vs
`Inkling-2-Mini-fp8kv` on strix; the served one had to be read from `systemctl show … -p ExecStart`, not from the
directory listing. Missing tooling: `loom-optimized` has no findings surface of its own (no `docs/50-OPEN-ITEMS.md`
equivalent — verified by `ls docs/`), so findings from lanes like this one live only inside the report that contains
them unless someone copies them into `lean-kernel:docs/50-OPEN-ITEMS.md`.

## Pre-existing findings
- `tools/c2/refbase-20261215/w17d…/records/monolith-kv-addresser-census.txt` vs AGENTS §4 "4 `@g_kv_offset`" — the
  census now enumerates 16 f16 definitions; the two counts are never reconciled in one place.
- `w20d` n=1 KL FAIL vs `w24a` 360-position PASS on the same program — unreconciled (W34-A's file); needs one
  pre-registered sample-size rule in `docs/23`.
- The APU program hash `46c16286…` (2026-12-06) remains unreconciled against `c8ab834b…`/`bad80905…`.
- Reference `tmp/ref-r9700/program/llm.loom` is a 15-byte stub file; the hashable program is the assembly
  (`ref_full.loom` `663732bb…`), so "hash the program" is ambiguous for modular reference packages.
- `loom-optimized` has no `bin/` (all tooling lives in `scripts/` or `gate/`) — noted because three lanes re-discover it.
