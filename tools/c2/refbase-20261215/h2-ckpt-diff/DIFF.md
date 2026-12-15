# Lane H2 — checkpoint diff: `Mainline_Support` (new) vs `Old_Support` (deployed)

Lane: **H2 — checkpoint diff** (`/home/user/projects/loom-optimized/tools/c2/refbase-20261215/h2-ckpt-diff/`)
Date: 2026-12-15. Host: **casper** (192.168.4.15). Both GGUFs read in place; nothing was copied off.
Status: **complete** — Task 1 (per-tensor tables), Task 2 (a–d), Task 3 (verdict) all answered from runs.

**Verdict in one line:** the two checkpoints hold **exactly the same weights** — 732 of the 734 old
tensors are byte-for-byte identical to a named tensor in the new file, and the last two were split in
two with every one of their 48 columns reproduced byte-identically. The only real changes are the
architecture namespace rename (`inkling2.*` → `inkling2_loop.*`), 12 renamed loop-controller tensors,
the `loop_res_query`/`loop_kv_res_query` → per-block `loop_msg_query` split, and `block_count` 48→24.
**Nothing was retrained or requantised.**

---

## 1. Inputs, and what was actually run

| | OLD (deployed / `Old_Support`) | NEW (current / `Mainline_Support`, pinned by `model.json.lock`) |
|---|---|---|
| path | `/opt/loom/Inkling-2-Mini-fp8kv/parameter/Inkling-2-Mini-UD-Q4_K_XL.gguf` | `/home/austinsr/ref9700-gguf3/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf_file` |
| size (B) | 17,629,759,456 | 17,629,760,736 |
| sha256 (controller-published) | `e62d463c135ffe283df8d94b279a96ca145ac128b52ce854478613045bf4de15` | `e64276656f072e9b2197a61723667cbdb71da66a716ffd966e572c21088f3cd3` |
| sha256 (computed here, one read pass) | `e62d463c…4bf4de15` — **match True** | `e6427665…088f3cd3` — **match True** |
| tensors | 734 | 744 |
| metadata kv | 62 | 63 |
| header bytes | 11,978,691 | 11,979,984 |
| data section starts at | 11,978,720 | 11,980,000 |
| data bytes | 17,617,780,736 | 17,617,780,736 |

Both whole-file hashes were recomputed from a single sequential read and match the published values,
so the two files analysed are provably the two files the controller describes (no transcription risk).

Tooling in this directory (all run on casper, all read-only on the GGUFs):

| file | role |
|---|---|
| `gguf_head.py` | GGUF v3 header reader (metadata kv keys/values + tensor name/dims/type/offset → JSON). Read first, then extended — see §3. |
| `h2_diff.py` | the lane: parses both headers, derives every byte span, diffs metadata + tensor sets, builds the rename map, hashes all 1,478 tensor ranges and both files, writes `old_head.json`, `new_head.json`, `spans.json`, `hashes.json`, `diff.json`. |
| `h2_bytes.py` | byte-level follow-up: re-reads **only** the 114 MB of loop-tensor bytes and verifies the rename map byte-for-byte plus the res-query split column-by-column; writes `bytes_check.json`. |
| `out_casper/` | the six JSON artefacts, copied back from casper (`old_head.json`, `new_head.json`, `spans.json`, `hashes.json`, `diff.json`, `bytes_check.json`). |
| `run.log`, `bytes.log` | verbatim console output of the two scripts (the numbers in this document are those runs). |

Reproduce:
`python3 h2_diff.py <old.gguf> <new.gguf> out && python3 h2_bytes.py <old.gguf> <new.gguf> out`

## 2. Byte spans — derived, then checked (Task: "do not guess block sizes")

Method: sort tensors by `offset`; a tensor's span is `next_offset − offset`, and the last tensor's end
is the file size. The data section start is `header_bytes` rounded up to `general.alignment` (32;
neither file sets the key, so the default applies). The check is then mechanical, and it closes:

```
old  header=11978691 data_start=11978720 sum_spans=17617780736 data_bytes=17617780736 covers_file=True
new  header=11979984 data_start=11980000 sum_spans=17617780736 data_bytes=17617780736 covers_file=True
```

* spans agree with type/dims for **734/734** (old) and **744/744** (new) tensors — zero disagreements;
* the **+1,280 B** file-size difference is **entirely header**: header grows by 1,293 B and the
  alignment padding shrinks by 13 B (29 → 16), while the data sections are **exactly equal**
  (17,617,780,736). Ten extra tensor names cost 1,293 B of header and nothing of data — which is
  already the shape of the answer: bytes were re-labelled and moved, not added.

## 3. Dtypes (this also settles the ids the project table did not cover)

| dtype id | name | old n | new n | geometry (elems / bytes) | span check |
|---|---|---|---|---|---|
| 0 | `f32` | 508 | 518 | 1 / 4 | 508/508, 518/518 exact |
| 8 | `q8_0` | 154 | 154 | 32 / 34 | 154/154 exact (both files) |
| 30 | `bf16` | 32 | 32 | 1 / 2 | 32/32 exact (both files) |
| 40 | `nvfp4` | 40 | 40 | 16 / 9 (4.5 bit/elem) | 40/40 exact (both files) |

`gguf_head.py` originally stopped at id 28 (the table in
`tools/c2/apu-rebase-batch-20261206/preflight.py`) and printed `? unknown` for ids 30 and 40, which
are the ids these two files actually use. They are now resolved **from evidence, not guessed**:

* **id 30 = bf16** — measured geometry is exactly 2 B/element on all 32 instances, and the r9700
  reference program `tmp/ref-r9700/ref_full.loom` declares
  `"blk.{}.attn_sink_proj.weight"[%layer] : view<24x2304xbf16>`;
* **id 40 = nvfp4** — measured geometry is exactly 9 B per 16 elements (144 B per 256: 128 B of 4-bit
  codes + 16 B of fp8 block scales), and the reference program declares
  `"blk.{}.ffn_down_exps.weight"[%layer] : view<191102976xi8>` (191,102,976 = the exact span);
* **id 8** — `preflight.py` spells id 8 `q8_1 (64,68)` and id 7 `q8_0 (32,33)`; the reference program
  reads every id-8 tensor of *these* files as 34-byte blocks of 32 elements
  (`"token_embd.weight" : view<201024x72x34xi8>`), i.e. `q8_0` geometry. Every id-8 tensor here has an
  element count divisible by 64, so (32,34) and (64,68) compute byte-identical sizes and the span check
  cannot separate the two spellings; the table now carries (32,34)/`q8_0` with that reason recorded
  inline rather than silently picking one.

Observation worth keeping: the `f32`-typed loop tensors hold **bf16-exact** values — the low 16
mantissa bits are zero. Measured on the loop tensors re-read by `h2_bytes.py`: `old_is_bf16_upcast`
and `new_is_bf16_upcast` are both true for **144 of 144** renamed pairs (`out_casper/bytes_check.json`),
i.e. bf16 data stored in an f32 container — the same trick the reference program uses, which declares
both `view<64x4608xf32>` and `view<64x4608xbf16>` for `blk.{}.loop_q_ctrl_down.weight`.

## 4. Metadata: the 62 → 63 difference (Task 2a)

The two files share only **27 keys literally**; 35 old keys and 36 new keys differ in *name*, and the
whole difference is one namespace rename plus three intra-namespace renames:

* `general.architecture`: **`inkling2` → `inkling2_loop`** (the one shared key whose value changed);
* 32 keys renamed by prefix only: `inkling2.X` → `inkling2_loop.X`, values identical;
* 3 keys renamed inside the namespace, **values identical** (checked, not assumed):
  `inkling2.num_loops` (3) → `inkling2_loop.loop.count` (3);
  `inkling2.loop.core_start` (6) → `inkling2_loop.loop.start` (6);
  `inkling2.loop.core_end` (18) → `inkling2_loop.loop.end` (18);
* **the extra key (62 → 63) is `inkling2_loop.loop.varying = false`** (bool). It has no counterpart in
  the old file; every other new key is accounted for by the two rules above
  (`h2_diff.py: metadata.new_only_unexplained == ['inkling2_loop.loop.varying']`, and
  `old_only_unexplained == []`).

Four values changed. Three of them are the same structural fact — per-layer arrays were de-duplicated
from *one entry per visit* to *one entry per physical layer*, verified by `old == new * 2`:

| key | old | new | relation (computed) |
|---|---|---|---|
| `block_count` | 48 | 24 | 48 = 6 pre-loop + 12 core × 3 loops + 6 post-loop = **visits**; 24 = **physical layers** |
| `attention.head_count` | `[24]*48` | `[24]*24` | old is exactly the new list twice |
| `attention.head_count_kv` | `[8]*48` | `[8]*24` | old is exactly the new list twice |
| `attention.sliding_window_pattern` | `[T,T,T,T,T,F]×8` (48) | `[T,T,T,T,T,F]×4` (24) | old is exactly the new list twice |

So the old file described the model as 48 *visits* of a 24-layer net with `num_loops = 3`; the new one
says what the tensor table always said — 24 physical layers, with the loop described by
`loop.count/start/end/varying`. The tensor name sets (§5) match the 24-layer reading exactly: the loop
tensors exist only for `blk.6 … blk.17`, i.e. exactly `loop.start=6 … loop.end=18`.

## 5. Tensor name sets and the rename map (Task 2b, 2c)

```
common 588   old-only 146   new-only 156     (734 = 588 + 146 ; 744 = 588 + 156)
```

* **all 588 common names have identical dtype *and* dims** (`common_identical_dtype_and_dims = 588`);
* 144 of the 146 old-only tensors and 144 of the 156 new-only tensors are the same 12 tensors renamed,
  present in each of the 12 loop layers `blk.6 … blk.17`:

| old name | → new name | blocks | dims | dtype |
|---|---|---|---|---|
| `blk.N.loop_attn_down.weight` | `blk.N.loop_q_ctrl_down.weight` | 6–17 | [4608, 64] | f32 |
| `blk.N.loop_attn_forget.weight` | `blk.N.loop_q_ctrl_forget.weight` | 6–17 | [64, 2304] | f32 |
| `blk.N.loop_attn_gain.weight` | `blk.N.loop_q_ctrl_gain.weight` | 6–17 | [64, 2304] | f32 |
| `blk.N.loop_k_down.weight` | `blk.N.loop_k_ctrl_down.weight` | 6–17 | [4608, 64] | f32 |
| `blk.N.loop_k_forget.weight` | `blk.N.loop_k_ctrl_forget.weight` | 6–17 | [64, 2304] | f32 |
| `blk.N.loop_k_gain.weight` | `blk.N.loop_k_ctrl_gain.weight` | 6–17 | [64, 2304] | f32 |
| `blk.N.loop_mlp_down.weight` | `blk.N.loop_ffn_ctrl_down.weight` | 6–17 | [4608, 64] | f32 |
| `blk.N.loop_mlp_forget.weight` | `blk.N.loop_ffn_ctrl_forget.weight` | 6–17 | [64, 2304] | f32 |
| `blk.N.loop_mlp_gain.weight` | `blk.N.loop_ffn_ctrl_gain.weight` | 6–17 | [64, 2304] | f32 |
| `blk.N.loop_v_down.weight` | `blk.N.loop_v_ctrl_down.weight` | 6–17 | [4608, 64] | f32 |
| `blk.N.loop_v_forget.weight` | `blk.N.loop_v_ctrl_forget.weight` | 6–17 | [64, 2304] | f32 |
| `blk.N.loop_v_gain.weight` | `blk.N.loop_v_ctrl_gain.weight` | 6–17 | [64, 2304] | f32 |

  (`attn → q_ctrl`, `mlp → ffn_ctrl`, `k`/`v` unchanged; the old `mlp`/new `ffn` and old `attn`/new `q`
  spellings confirm the controller names the four branches q/k/v/ffn.)
* the remaining 2 old-only and 12 new-only names are **not renames but a replacement** (§6):
  `loop_res_query.weight` + `loop_kv_res_query.weight` (both `[2304,24]`, 442,368 B) →
  `blk.6…17.loop_msg_query.weight` (twelve `[2304,4]`, 442,368 B).

**How the pairing was made provable, not guessed.** A block contains four tensors of shape [4608,64]
and eight of [64,2304], so shape alone is ambiguous. An earlier nearest-offset rule paired
`blk.6.loop_attn_forget` with `blk.6.loop_q_ctrl_gain` and reported only 48/144 pairs identical — that
was an artefact of the rule, not of the checkpoints (the new file moved 442,368 B out of every block, so
the *next* tensor was closer than the true partner). `rename_map()` now groups by
`(block, dims, dtype)` and zips the two sides in byte order — one unambiguous pairing per shape class —
and the hashes are the referee: **144/144 pairs come out byte-identical**, which is only possible if the
pairing is the right one. `h2_bytes.py` then re-reads the same ranges directly (seek+read) and reports
`read-equal=144, read-differ=0, hash/pass disagreement=0`.

## 6. Byte identity (Task 2d)

| comparison | result |
|---|---|
| 588 common-name tensors | **588/588 byte-identical** |
| 144 renamed pairs | **144/144 byte-identical** (hash pass; re-read independently: 144 equal, 0 disagreements) |
| `loop_res_query` + `loop_kv_res_query` (48 f32 columns of 2304) vs the twelve `blk.N.loop_msg_query` (48 columns) | **48/48 new columns are byte-identical to an old column** (48 old columns, 48 distinct hashes, no ambiguity) |
| total | every byte of the old data section is present in the new file; both data sections are 17,617,780,736 B |

The column map is exact and simple (verified for 12 of 12 new tensors):

```
blk.N.loop_msg_query.weight  ==  [ res[2(N−6)], kv[2(N−6)], kv[2(N−6)+1], res[2(N−6)+1] ]
   res = loop_res_query.weight      (columns 0…23)
   kv  = loop_kv_res_query.weight   (columns 0…23)
   e.g. blk.10.loop_msg_query.weight = [res[8], kv[8], kv[9], res[9]]
        blk.11.loop_msg_query.weight = [res[10], kv[10], kv[11], res[11]]
```

i.e. the two global 24-row query matrices were paired up and re-issued as one 4-row query per loop
layer. The `f32` values behind the 144 renamed tensors are bf16-exact on both sides (144/144, §3), so
the header's f32 type carries bf16 data — exactly what the reference program's paired
`view<…xf32>`/`view<…xbf16>` declarations imply.

## 7. Verdict (Task 3)

> Are the two checkpoints the same weights with renamed loop tensors?

**Yes.** 100 % of the old file's weight bytes reappear in the new file, with only these changes:

1. **12 tensor names renamed** (`loop_attn_* → loop_q_ctrl_*`, `loop_mlp_* → loop_ffn_ctrl_*`,
   `loop_k_*`/`loop_v_*` → `loop_k_ctrl_*`/`loop_v_ctrl_*`) across `blk.6…17` — bytes unchanged;
2. **two global query matrices replaced by twelve per-block ones** (`loop_res_query` +
   `loop_kv_res_query` → `blk.6…17.loop_msg_query`) — all 48 columns unchanged, order
   `[res[2k], kv[2k], kv[2k+1], res[2k+1]]` for block `6+k`;
3. **architecture namespace rename** `inkling2.* → inkling2_loop.*` (35 keys), `general.architecture`
   `inkling2 → inkling2_loop`, three keys renamed inside the namespace (`num_loops → loop.count`,
   `loop.core_start → loop.start`, `loop.core_end → loop.end`, values identical) and **one genuinely
   new key** `loop.varying = false`;
4. **`block_count` 48 → 24** and the three per-layer arrays de-duplicated from visit-length (48) to
   layer-length (24) — a metadata correction that matches the tensor table, which always had 24 layers;
5. **tensor order changed** (the two query matrices moved from the front of the data section to the
   end, so every other tensor's offset shifts by −442,368 B) and the header grew 1,293 B.

No weight was retrained, requantised or re-rounded: every tensor compares byte-for-byte.

## 8. Why this matters for the refbase / H-series

* The deployed APU card's parameter set is addressed by tensor **name**. The pinned reference
  (`model.json.lock` → `Mainline_Support`) names `blk.N.loop_q_ctrl_*` and `blk.N.loop_msg_query`,
  which the deployed file spells `blk.N.loop_attn_*` etc. — the already-recorded failure
  *"the published reference package cannot register on its pinned checkpoint (`loop_msg_query.weight`
  missing)"* is the same name-space break seen from the other side. Since the bytes are identical,
  that gap is a **naming fix, not a weight change**: the reference can be pointed at the deployed file
  by name mapping, or the deployed file can be relabelled, with zero numerical risk.
* The f32-carries-bf16 fact for the loop tensors matches the reference program's dual
  `view<…xf32>`/`view<…xbf16>` declarations, so a bf16 view of those tensors is legitimate rather than
  a precision gamble.
* `block_count` 48 vs 24 explains any config that sized per-visit arrays.

## 9. Artefacts

`gguf_head.py`, `h2_diff.py`, `h2_bytes.py` (scripts) + `out_casper/{old_head,new_head,spans,hashes,diff,bytes_check}.json`
(evidence) + `run.log`, `bytes.log` (verbatim output). Written only inside the lane directory; **no git
commit** (per task instruction — the files are untracked).

## Friction

1. **`preflight.py`'s dtype table is not the enum these files use.** It stops at id 28 and mis-spells
   id 8 (`q8_1 (64,68)` where the reference program reads 34-byte/32-element `q8_0` blocks), so a
   parser written from it prints `? unknown` for 72 of 734 tensors. Fixing it belongs in the project
   table (`tools/c2/apu-rebase-batch-20261206/preflight.py`), not only in this lane's copy — filed as
   noted here rather than edited, since the task scoped writes to the lane directory.
2. **Shape-only pairing is a trap.** The earlier "48/144 byte-identical" number came from a
   nearest-offset pairing rule, and it took the full hash pass to disprove it. `rename_map()` now
   documents the rule and *why* (ambiguity inside a block + a 442,368-byte hole opened in every block),
   and the 144/144 result is the check that the rule is right. Any future lane that renames tensors
   should reuse that function instead of writing a fourth variant.
3. **No single-file answer for "which keys are the 63rd".** Old and new use different key namespaces, so
   "62 vs 63" cannot be answered by set difference alone; it needs the prefix+alias model now in
   `metadata_diff()`. The answer is `inkling2_loop.loop.varying`.
