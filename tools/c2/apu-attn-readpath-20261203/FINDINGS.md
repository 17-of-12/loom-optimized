# g_ink_attn_split read path, and three ranked causes for 68.5 GB/s

Source: `strix-play:/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom` (83,682 lines, read-only). Kernel body = **llm.loom:23419–23713**; all line numbers below are that file.

**Verdict.** The read path is already coalesced and 128-B-line clean, the page map is read once per 16 positions, K and V share one pass, and no barrier sits inside the position loop; workgroups are not scarce either. It is short of **outstanding bytes per resident workgroup**: one warp of three issues a dependent `load → ds_write` chain into a 4 KiB buffer that is exactly one page, so a workgroup holds ≈1 × 128 B in flight. 68.5 GB/s ≈ 640 resident WGs × 128 B / ~1.2 µs; 205 GB/s needs ~3–4 requests in flight per WG.

## Loop structure

- **`%cS = 256` is the split-K span count**, not a block split, and it is adaptive (:23492–23495): `%s_need = index.div %nk7_b, %c8` … `%s_eff0 = index.min %s_need, %cS` … `%sp_active = index.cmp ult, %sp, %s_eff`. Grid `workgroups(%tokens, %cKH, %cS) workgroup_size(%lanes, %c1, %c1)`, `%cKH = 8`, `%lanes = 96` (:23421–23424).
- Each active span takes a contiguous key range (:23500–23504): `%chunk = index.div %chunk1, %s_eff` … `%en = index.min %en0, %n_keys`. At 192K `s_eff = 256`, `chunk = 750` → **one workgroup covers ~750 positions of one KV-head group, for one layer**.
- The position loop is a **page loop over 16-position pages**: `%pg0 = index.div %st_pos, %c16` … `scf.for %pg = [%pg0 to %pg1 step %c1]` (:23521–23526). Inside: a 16-position staged loop (`scf.for %i = [%c0 to %c16 step %c1] pipeline(%c16)`, :23541/23555, :23634/23648) or a per-position loop `scf.for %j = [%c0 to %n_in_pg step %c1]` for the ≤2 boundary pages (:23589, :23670).
- **There is no loop over the 16 planes.** Plane is per-launch: `%k_plane = index.mul %layer, %c2` (:23505) picks the K half, V is the same slot at `+ %plane_stride` (:23507, :23547). The 16 planes are 8 full-attention slots (`%fslot_5 = index.constant 0`, :52602) × (K,V) = 8 dispatches; the text has 16 `kernel.launch @g_ink_attn_split[` sites because each slot appears in two code paths.

## Loads per position per plane

**One global load per (position, plane)**: 32 lanes × 4 B = 128 contiguous bytes, type `vector<4xf8E4M3>` — **fp8 E4M3, 4 B per lane per instruction, not 16 B**:

```
23542:                   %i_off = index.scale %i, %pos_bytes : index, offset -> offset
23543:                   %ko = index.add %ko_base, %i_off : offset
23544:                   %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>
23545:                   %k8 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>
23547:                   %vo = index.add %ko, %plane_stride : offset
23549:                   %v8 = vector.load %vc[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>
```

`%pos_bytes = 1024`, `%plane_stride = index.scale %pool, %pos_bytes` (:23506–23507). Per (position, both planes) = 2 loads / 256 B; the staged path re-reads from LDS (:23556, :23581), not from global. Boundary pages load straight to registers, still 2 per position (:23593–23598, :23673–23678). Near path only: 4 extra 16 B-per-lane loads per position on a 64 KiB table whose index contains no `%lane` (:23565, :23606): `%bv = vector.load %rbv[%db, %c0] : view<1024x16xf32> -> vector<16xf32>`.

## Page map

**Once per page (16 positions), never per position** — the kernel's only call site (:23532); positions then use `%ko_base + j*1024` (:23591–23592). Inside `@g_kv_offset8` (:37–61) that is one origins record plus one map entry, with **no bound tying `slot` to `pool`**:

```
23532:           %ko_base = func.call @g_kv_offset8(%origins, %row, %lo_pos, %blocks, %k_plane, %pool)
53:   %physical32 = view.load %map[%page] : view<[%blocks]xi32> -> i32
56:   %page_base = index.mul %physical, %c16 : index
58:   %slot = index.add %page_base, %within : index
59:   %plane_slot = index.madd %plane, %pool, %slot : index
```

(The four `53/56/58/59` lines are inside the helper, i.e. **not** in the 23419–23713 body — they are quoted at their own line numbers on purpose. :46 is `%map64 = view.load %records[4] : view<5xi64> -> i64`; :52 is `%map = buffer.view %origins[%map_origin] : buffer -> view<[%blocks]xi32>`.)

## K/V passes, LDS, barriers

**One pass, K and V in the same iteration**: staged together (:23545 then :23549, same `%i`), consumed together (:23556 K, :23581 V, same `%j`). No second walk, no second map read, no re-read locality loss:

```
23554:               kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)
23556:                 %k8 = vector.load %ldsv[%c0, %j, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>
23581:                 %v8 = vector.load %ldsv[%c1, %j, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>
```

`%cLDS = index.constant 4096` (:23427) as `view<2x16x32x4xf8E4M3>` (:23429) = 2 planes × 16 positions × 32 lanes × 4 B = **exactly one page**. Per lane: 4096/96 = 42.7 B average, but **128 B per participating lane** — the whole 4 KiB is written by wave 0's 32 lanes, the other 64 write nothing (`%v2nw0 = index.cmp eq, %wave, %c0` … `scf.if %v2nw0`, :23539–23540; twin :23632–23633). **Two barriers in the whole kernel** (:23554, :23647), both outside the `%j` loop: **one per 16 positions, not one per position — that concern is ruled out.** What exists instead is a **single buffer, no ping-pong**: the next page overwrites the same 4 KiB at :23546/:23550, so page N+1's loads cannot issue until consume N is finished everywhere (:23587).

## Transaction-level picture

- **Run length per request = 128 B.** 32 lanes × 4 consecutive bytes = one 128 B line, 4 × 32 B sectors, nothing wasted; consecutive lanes read consecutive bytes (fully coalesced).
- **Stride = 1024 B.** Page slots are contiguous (:58) but each request covers only `[kh*128,+128)`, so a workgroup walks 16 lines at 1024 B stride inside one contiguous 16 KiB run per plane.
- **Independent streams per workgroup = 2** (K at `%ko_base`, V at `%ko_base + pool*1024`), plus the 64 KiB bias table and one scalar map read per page.
- The other seven 128 B lines of each 1024 B position belong to the seven `kh` siblings, whose dispatch ids are adjacent (`y` is the middle grid dim — :23424, :23436–23437): a position is covered machine-wide but by 8 different workgroups, only **one warp of three** of which issues loads.
- Residency is occupancy-capped (`max_waves`, 100 %), so 4 rows adds *dispatched* workgroups, not *resident* ones: constant resident-WG count × constant in-flight bytes per WG reproduces the measured signature — same ~65 GB/s at 1 and 4 rows, 4.2× the time.

## Three ranked hypotheses

**H1 (rank 1, expect 2–3×). The staging loop is a dependent `load → ds_write` chain issued by 1 of 3 warps, and `pipeline(%c16)` is unexercised.** Evidence :23541–23550: the body loads K, stores K, loads V, stores V per `%i`, so an `s_waitcnt` must precede each `ds_write` while no other warp can fetch (:23540). `pipeline(%c16)` occurs **exactly twice in 83,682 lines, both here** (:23541, :23634) — its lowering has no other instance to have been validated by. Experiment: (a) free — dump the ISA of `g_ink_attn_split` (17,376 B hsaco, `apu-pool64-20261203/hsaco-compare.txt:8`) and count `global_load*` before the first dependent `s_waitcnt`/`ds_write` in the staging loop; ≥8 loads in flight kills H1. (b) Else unroll 4× — four K loads + four V loads into VGPRs, then eight `ds_writes` — change :23541–23552 and its twin :23634–23645, measure Σdt for this kernel at 192K/1 row. Kill rule <10 %.

**H2 (rank 2, expect 1.3–2×, needed to pass H1). One 4 KiB buffer ⇒ no cross-page prefetch, and 2 of 3 warps park at the barrier for the whole fetch.** Evidence :23427–23429 (4096 B is exactly one page), :23539–23555 (wave 0 stages, all three sync, all three read the same buffer), :23587 (no second buffer). Experiment: `cLDS 4096 → 8192` (:23427), `ldsv` → `view<2x2x16x32x4xf8E4M3>` (:23429), ping-pong so page N+1 stages into B while N is consumed from A, one barrier at the swap — sections :23426–23429, :23536–23555, :23629–23648. Honest trade: 8 KiB halves resident WGs (16 → 8 per CU), so it can *lose* unless H1 already raised in-flight bytes per WG; run H2 after H1, not instead. Kill rule: no gain over H1.

**H3 (rank 3, expect ≤1.2× alone). 4 B per lane ⇒ 128 B per request, so 32 requests per 4 KiB page.** Evidence :23545/:23549 (`vector<4xf8E4M3>`) against the 1024 B position stride (:23506) and 16 positions per page. Experiment: widen to 16 B per lane — view `<8x8x16xf8E4M3>`, lane covers position `lane/8` and bytes `(lane%8)*16`, so one instruction spans 4 positions = 512 B over 4 lines — change :23544–23550 and twin :23637–23643, LDS layout and consumers (:23556/:23581) unchanged, no new op (`vector.load.stride` does **not** exist in this program, 0 occurrences). Line count is unchanged, so it pays only once H1/H2 fixed the in-flight budget and the limiter is instruction/MSHR count. Kill rule: <5 % after H1+H2.

## Gaps found while looking

1. **No barrier between consume and the next page's staging**: :23555–23586 reads the 4 KiB; the next iteration writes it at :23546/:23550 with no intervening `kernel.barrier`. Wave 0 can overwrite LDS that waves 1–2 still read; benign only if the three warps stay in lockstep.
2. **Given fact absent from this program**: no `pool*16384 + (plane*pool+slot)*64` int8 K-scale sidecar. KV here is fp8 E4M3 at 1024 B/position/plane (:23506, :41) and this kernel reads no scales — every arena view in the body is `view<8x32x4xf8E4M3>` (:23544, :23548, :23593, :23597, :23637, :23641, :23673, :23677). Verified absence: only `@g_kv_offset` (f16, 2048 B/pos, :14) and `@g_kv_offset8` (fp8, :41) exist; `grep 16384` hits only conv/weight view sizes.
3. **4-row runs never execute this kernel**: `%single = index.cmp eq, %t, %c1` (:50969), so at t=4 the `else` branch dispatches `g_ink_attn_split_span_l1`/`_span` (:52625/:52627). "4.2× for 4× KV at the same 65 GB/s" is a statement about a *sibling* kernel.
4. `%layer` is assumed `range(%layer_arg, 0, 47)` (:23433) but the argument is the slot 0..7 (:52602); plane = slot*2 ≤ 15 is what matches the 16-plane arena. `%pool` bounds also disagree: `range(%pool_arg, 16, 4194304)` here (:23432) vs `range(%pool_arg, 1, 2147483584)` (:24551).

## Friction

- **Unclear directions:** "the loop nest over positions and over the 16 planes" presumes a plane loop; there is none. The supplied int8-sidecar addressing is not in this program (gap 2), which cost a pass to establish as an absence.
- **Surprising defaults:** `pipeline(%c16)` is used exactly twice in 83,682 lines — a one-off hint. A 4 KiB LDS allocation that is *precisely* one page suggests the block size was chosen by the buffer.
- **Missing tooling:** no ISA dump or `--compile-report` artifact exists on `strix-play` for the deployed program (`find ~ -maxdepth 2` for `*.report.json`/`*.hsaco`/`*.asm`: nothing) and the read-only boundary forbids generating one. H1's free check needs a build window and a disassembly of a copy.

**CORRECTION (same day, second dispatch) — every H1/H2 mechanism above belongs to a kernel the four-row workload never launches.** `@g_ink_attn_split_span_l1` (`llm.loom:24541`) is what runs at `t = spans = 4` (`:52623–52625`): 0 B LDS, 0 barriers, no wave gate (all 3 waves issue the same 128 B line), K and V in one pass, page map once per 16 positions — and `s_waitcnt vmcnt(0)` 1–4 instructions after each of its 8 KV loads, so MLP is 1 per wave, not 8. Evidence, full gfx1151 ISA and addresses: **`SPAN_L1.md`** + `span_l1.gfx1151.lst` (hsaco 17,392 B, 1,571 instructions).
