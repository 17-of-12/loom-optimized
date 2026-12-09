# VERIFY — the four claims in STATUS.md (apu-kv-fp4b3-20261209, commit d02af03)

Read-only verification of `STATUS.md`'s four substantive claims, from the committed artifacts
themselves (not from the orchestrator's table). No lane files were edited. Scratch files are in
`worktree/tmp/` (gitignored).

Sources: `work/out/llm.fp4b3-far2v.loom` (sha256 `565b74dee4640d227a2b279c7b84ab27dde6261bc30d7517f8ec50194f451a85`),
the inherited `tools/c2/apu-kv-fp4q-20261209/work/out/llm.fp4f-final.loom` (sha256
`dc22eaf78f55c354145f5422353a2135e0b067e90e3ad20c36be450e84d85206`),
`records/sites.{md,json}`, `records/far2v-compile.md`,
`work/l1/runs/chain3/{fp4b3-own,fp4b3-own-L7-identity-r2,fp4b3-far2v,fp4q2}-L7-identity/chain3_results.json`.

---

## Claim 1 — the far2v change is address-identical to base for each arm

**AGREE.**

Both programs were diffed (`difflib.SequenceMatcher` over all lines): the only differing region is
the far kernel (lines ~1224–1465) — everything else is byte-identical (110,334 lines → 110,352 lines,
the +18 lines being the extra unselected-arm loads and value select).

Base (`llm.fp4f-final.loom`, `g_ink_attention_flash2_far`, kernel.def at line 1043):

```
1224: %ld_plane_off = scf.select %is_k, %k_plane_off, %v_plane_off : offset
1225: %ld_use_p1 = scf.select %is_k, %k_use_p1, %v_use_p1 : i1
1226: %ld_bo0 = scf.select %is_k, %k_bo0, %v_bo0 : offset
1227: %ld_base0 = index.add %ld_plane_off, %ld_bo0 : offset
1228: %ld_d1 = scf.select %is_k, %c128_o, %pos_bytes : offset
1312: %psel_pro = scf.select %ld_use_p1, %po1_pro, %po0_pro : offset
1313: %la0_pro = index.add %ld_base0, %psel_pro : offset
1314: %la1_pro = index.add %la0_pro, %ld_d1 : offset
1315: %lv0_pro = buffer.view %arena[%la0_pro] : buffer -> view<8xf8E4M3>
1316: %lv1_pro = buffer.view %arena[%la1_pro] : buffer -> view<8xf8E4M3>
1317: %pr0_8 = vector.load %lv0_pro[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>
...
1441: %la0_nxt = index.add %ld_base0, %psel_nxt : offset
1442: %la1_nxt = index.add %la0_nxt, %ld_d1 : offset
```

`llm.fp4b3-far2v.loom` (same kernel.def, line 1043):

```
1224: %ld_use_p1 = scf.select %is_k, %k_use_p1, %v_use_p1 : i1
1225: %ldk_base0 = index.add %k_plane_off, %k_bo0 : offset
1226: %ldv_base0 = index.add %v_plane_off, %v_bo0 : offset
1310: %psel_pro = scf.select %ld_use_p1, %po1_pro, %po0_pro : offset
1311: %la0k_pro = index.add %ldk_base0, %psel_pro : offset
1312: %la1k_pro = index.add %la0k_pro, %c128_o : offset
1313: %la0v_pro = index.add %ldv_base0, %psel_pro : offset
1314: %la1v_pro = index.add %la0v_pro, %pos_bytes : offset
1315: %lv0k_pro = buffer.view %arena[%la0k_pro] : buffer -> view<8xi8>
1316: %lv1k_pro = buffer.view %arena[%la1k_pro] : buffer -> view<8xi8>
1317: %lv0v_pro = buffer.view %arena[%la0v_pro] : buffer -> view<8xi8>
1318: %lv1v_pro = buffer.view %arena[%la1v_pro] : buffer -> view<8xi8>
1319: %pr0k = vector.load %lv0k_pro[%c0] : view<8xi8> -> vector<8 x i8>
...
1449: %la0k_nxt = index.add %ldk_base0, %psel_nxt : offset
1450: %la1k_nxt = index.add %la0k_nxt, %c128_o : offset
1451: %la0v_nxt = index.add %ldv_base0, %psel_nxt : offset
1452: %la1v_nxt = index.add %la0v_nxt, %pos_bytes : offset
```

Both arms, both blocks (pro and the `nxt` load inside the `scf.for`):

- `is_k` true (K wave): base `%ld_base0` = `%k_plane_off + %k_bo0`, `%ld_d1` = `%c128_o` (64) →
  `la0 = k_plane_off + k_bo0 + psel`, `la1 = la0 + 64`. far2v K arm: `ldk_base0 = k_plane_off + k_bo0`,
  `la0k = ldk_base0 + psel`, `la1k = la0k + %c128_o` (64). Identical.
- `is_k` false (V wave): base `%ld_base0` = `%v_plane_off + %v_bo0`, `%ld_d1` = `%pos_bytes` (1104) →
  `la0 = v_plane_off + v_bo0 + psel`, `la1 = la0 + 1104`. far2v V arm: `ldv_base0 = v_plane_off + v_bo0`,
  `la0v = ldv_base0 + psel`, `la1v = la0v + %pos_bytes` (1104). Identical.

`%psel_pro`/`%psel_nxt` and `%ld_use_p1` are unchanged in both programs. The value is the same 8 bytes:
far2v loads `view<8xi8>` (8 bytes) and `vector.bitcast %pr0c : vector<8 x i8> to vector<8xf8E4M3>`; the base
loads `view<8xf8E4M3>` directly. The far2v K and V arms are both computed and loaded for every wave and the
value is `scf.select %is_k, %pr0k, %pr0v` — the unselected arm's loads are discarded. The `%ld_d1` select is
replaced by the two explicit adds; the `%ld_plane_off`/`%ld_bo0`/`%ld_base0` selects are replaced by the two
direct `ldk_base0`/`ldv_base0` adds. The ts2 kernel is untouched (byte-identical def), and only
`g_ink_attention_flash2_far` differs (compile record: base 2,285 → far2v 2,666 instructions, SGPR 62 → 58,
VGPR 238 → 232, OK).

The measured scores agree with the by-construction claim. Across own r1, own r2, far2v (and the fp4q2
inherited arm) the far stage is `240,020` exact, `49,152` NaN, `sha256 d69d83674d43808f37fd045e7255d4da67f79b22a700df01f06129a2d042f13c`,
and the ts2 stage is `155,815` exact / `49,152` NaN / `sha256 00fb69f0c20dfd303d544a17cd292c3989bac3fde5fd3e9dc7569d384850e0ef`.

One caveat (not a contradiction): identical far scores hold because far only *reads* 8 bytes per site, so the
writer race in claim 3 does not necessarily show up in the far score. It also does not refute the both-plane
hypothesis — the change is a null control, which is what STATUS.md says it is.

## Claim 2 — the 1,104 B record / two 1,024 B carriers → 944 B written twice (85.5 %)

**AGREE.**

Extents quoted from the same program (`llm.fp4b3-far2v.loom`):

```
48:  %position_bytes = index.constant 1104 : offset     // pair record (K 528 + V 576)
42:  // plane (528 B = 512 payload + 8 e8m0 + 8 pad) and the V plane (576 B
44:  // (pair = plane/2, slot) with a constant K->V gap of 528 B inside it.
114:   %pos_bytes = index.constant 1104 : offset
117:   %pair_half = index.constant 552 : offset
118:   %kv_gap = index.constant 528 : offset
114-120:  %page_bytes = index.constant 17664 : offset     // 16 x 1,104
44368:   %pos_bytes = index.constant 1104 : offset
44369:   %kv_gap = index.constant 528 : offset
44383:   %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xi8>
44396:   %vc = buffer.view %arena[%vo] : buffer -> view<8x32x4xi8>
```

`view<8x32x4xi8>` = 8 × 32 × 4 i8 = **1,024 B** per plane (records/sites.json: K carrier 1024 B at record+0,
V carrier 1024 B at record+528; sites.md: K half 528, V half 576, record 1,104, K spill 496 B past the K
half, V ends 448 B past the record). The K store reaches `record+1,024` and the V store reaches
`record+528+1,024 = record+1,552` (sites.md: far's V second load at record+528+1,104 = 1,632).

Arithmetic, checked by hand:

```
2 x 1,024 - 1,104 = 2,048 - 1,104 = 944 B
944 / 1,104 = 85.51 % (STATUS.md says 85.5 %)
```

The 944 B is not just total-bytes-written minus record: in per-record position terms it is exactly
448 B (the V carrier of the *previous* record spilling into this record's K half, [0,448)) +
496 B (this record's own K carrier [0,1024) overlapping its own V carrier [528,1024)) = 944 B of
positions written twice. 944/1104 = 85.51 %.

## Claim 3 — the writer's arena differs across runs of the same object

**AGREE on the recorded facts, with one hash mis-assigned in the claim's own list — plus a caveat
that the "same inputs" premise is UNVERIFIABLE from the committed records.**

Committed records (`chain3_results.json`, `stages.writer.score`, `hsaco_sha256`):

| run | sha256_writeback | n_exact / n | n_diff | slots | writer hsaco |
|---|---|---|---|---|---|
| fp4b3-own (r1) | `63e0eb41…` | 11,258,600 / 11,305,408 | 46,808 | 107/256 | `50a52677…` |
| fp4b3-own (r2) | `c0b67346…` | 11,261,547 / 11,305,408 | 43,861 | 100/256 | `50a52677…` |
| fp4b3-far2v | `5a9c1ebc…` | 11,255,043 / 11,305,408 | 50,365 | 115/256 | `50a52677…` |
| fp4q2 (inherited) | `3cbcbcd1…` | 11,258,587 / 11,305,408 | 46,821 | 107/256 | `50a52677…` |

- The n_diff values 46,808 / 43,861 / 50,365 are exactly the own r1 / own r2 / far2v triple, and the
  three writeback shas are `63e0eb41…` / `c0b67346…` / `5a9c1ebc…`.
- **What is wrong in the claim's list:** `3cbcbcd1` is not the own r1 sha — it is the *fp4q2* run's
  writeback sha (n_diff 46,821), a different run. The parenthetical "(or 63e0eb41)" is the correct
  sha for own r1. As written ("3cbcbcd1 / c0b67346 / 5a9c1ebc") the claim mis-assigns the first sha;
  with "63e0eb41" in place of "3cbcbcd1" the triple is exact.
- "Same object": verified — own r1 and own r2 carry the same program sha256 (`dc22eaf78f55…`), the same
  writer hsaco sha256 (`50a5267756374b84…`), the same shape (tokens 128, context 1280, pool 1280, layer 7,
  blocks 80, page_map identity) and the same `sha256_expected` (`cb1399ea…`). The only differences between
  r1 and r2 are `sha256_writeback`, `n_exact`, `n_diff` and `slots_exact` — the arena genuinely differs
  across runs of the same object.
- **"Same inputs" is UNVERIFIABLE from the committed records.** None of the committed records (the three
  `chain3_results.json`, the run logs, `records/l1-arms.json`, `records/l1-arms-fp4q2.json`) carry
  `k_in` / `v_in` / `origins` / `info` shas. The only place those shas appear is `STATUS.md` itself
  ("k_in `12c99ef6`, v_in `74eb4ee6`, origins `1a2169d2`, info `021b7080`"), asserted, not committed or
  derived. Additionally the `kernel-map.fp4b3-own.json` referenced by both own-run records is not committed
  (only `kernel-map.fp4b3-far2v.json` is). The shared writer hsaco + identical expected output is
  *consistent with* identical inputs, but does not prove it.
- The three arms' writer outputs differing in `n_diff`/`slots_exact`/writeback sha is the observable
  signature of the race the geometry claim predicts (944 B per record overlapping, two different
  workgroups' K/V carriers in no fixed order), and it is exactly what STATUS.md §3 says.

## Claim 4 — the retyped writer's store geometry

**AGREE.**

Quoted from `g_ink_kv_prep_store` (kernel.def at line 44332 of the far2v program; the base program is
identical here — the diff touched only `g_ink_attention_flash2_far`):

```
44368:    %pos_bytes = index.constant 1104 : offset
44369:    %kv_gap = index.constant 528 : offset
44370:    %ko = func.call @g_kv_offset8(%origins, %row, %pos, %blocks, %k_plane, %pool) : ...
44371:    %vo = index.add %ko, %kv_gap : offset
44383:    %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xi8>
44384:    %k8_f8e4m3 = vector.bitcast %k8 : vector<4xf8E4M3> to vector<4 x i8>
44385:    vector.store %k8_f8e4m3, %kc[%kh, %lane, %c0] : vector<4 x i8>, view<8x32x4xi8>
44396:    %vc = buffer.view %arena[%vo] : buffer -> view<8x32x4xi8>
44397:    %v8_f8e4m3 = vector.bitcast %v8 : vector<4xf8E4M3> to vector<4 x i8>
44398:    vector.store %v8_f8e4m3, %vc[%kh, %lane, %c0] : vector<4 x i8>, view<8x32x4xi8>
```

At the `g_kv_offset8` inline addresser (program lines 37–62): `%pair = index.div %bounded_plane, %c2`
(plane/2, even plane for K), `%isv = index.rem %bounded_plane, %c2` (0 for K, 1 for V),
`%pair_slot = index.madd %pair, %pool, %slot`, `%bytes_k = index.scale %pair_slot, %position_bytes : offset`
(1104), `%bytes_v = index.scale %isv, %kv_gap : offset` (528), `%bytes = index.add %bytes_k, %bytes_v`.

With `%k_plane = index.mul %layer, %c2` (even) the writer calls it with `isv = 0`, so
`%ko = (pair*pool + slot) * 1104 + 0` and `%vo = %ko + 528` — the K carrier at **pair+0**, the V carrier
at **pair+528**. ✓

Lane-count arithmetic (the claim's "retyped writer"): `view<8x32x4xi8>` = 8 × 32 × 4 i8 =
**1,024 B** per plane. The grid is `%tokens` workgroups (one per token) of 256 threads
(`kernel.launch.config workgroups(%tokens, %c1, %c1) workgroup_size(%c256, %c1, %c1)`); inside the body,
`%kh` comes from `kernel.subgroup.id` (0..7) and `%lane` from `kernel.subgroup.lane.id` (0..31), with
`8 kh × 32 lanes = 256` = workgroup_size, and each thread stores `vector<4 x i8>` (4 B) at
`[%kh, %lane, %c0]` with `%c0 = 0` — `256 × 4 = 1,024` B. ✓ The `%k_plane = index.mul %layer, %c2` line
and the `%kv_gap = 528` constant are unchanged in base and far2v (only the far kernel moved).

Note for the record: the writer still stores `vector<4 x i8>` — i.e. the **e4m3-byte carrier view**, not
the f4e2m1 retype the patch REPORT §6.1 names as the missing step ("halve the **intra-record** ...
`%kv_off = %kv * 128`, `%kc_off = %l_d4 * 8`, `%c128_o = 64`"). The claim checks out as a description of
the *current* writer (fp4b-patch §6.1's own "views are still e4m3" state), not of a retyped one.

---

## Bottom line

| # | claim | verdict |
|---|---|---|
| 1 | far2v address-identical per arm | **AGREE** |
| 2 | 944 B written twice / 85.5 % | **AGREE** |
| 3 | writer arena differs across runs | **AGREE on the recorded facts** — correct shas are `63e0eb41…` / `c0b67346…` / `5a9c1ebc…` (n_diff 46,808 / 43,861 / 50,365); `3cbcbcd1…` is the fp4q2 run's sha, and the same-inputs premise is UNVERIFIABLE from the committed records |
| 4 | writer stores vector<4 x i8> into view<8x32x4xi8> at pair+0/+528 | **AGREE** |
