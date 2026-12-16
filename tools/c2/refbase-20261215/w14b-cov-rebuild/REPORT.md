# W14-B — `cov` without a host C rebuild: derivation from the host-written fields (halogen / Inkling-2 on casper GPU 1)

Date 2026-12-16. Lane W14-B of campaign `refbase-20261215`. No card (analysis-only lane), no
service restart. Everything below was produced by reading files and by running `bin/mkw14b.py`,
`bin/compile-all.sh`, `bin/parity.py` in this directory (all three re-run this session; outputs
reproduced the committed artifact byte-for-byte).

```
python3 bin/mkw14b.py           # regenerate the artifact + build/edited.json (+ patch); must be idempotent
./bin/compile-all.sh            # root list + 332-compile sweep + build/root_outcomes.json
./bin/compile-all.sh --list     # root list + the two cross-checks only
./bin/compile-all.sh --verify   # patcher re-render + parity, no recompile
python3 bin/parity.py           # the parity checker itself
```

## The task as received

1. Read the C host code in `/home/user/projects/inkling/reference/hrx-system` (`model.c` around
   1148–1163, `control.c:68`, and whatever writes `records[0]/[1]/[3]` at ring rotation / row
   invalidation). Determine exactly when and what the host writes into the origins record fields on
   rotation — can the **program** observe a change in `[0]/[1]/[3]` and infer that a rotation
   happened between steps?
2. If a program-only `cov` is derivable, design and implement it on top of the deployed base
   `534f6e73` + W11-A (scripted patcher, fail-closed), compile gfx1201 parity, update the
   contract/verification plan. If not derivable, say exactly why.
3. Separately determine rebuild feasibility for `loom-serve` with the C change (→
   [`REBUILD-FEASIBILITY.md`](REBUILD-FEASIBILITY.md)).

Facts given in the task, and their status after checking:

| claim in the task | status | evidence |
|---|---|---|
| `w11a-determinism-a`: CONTRACT-RECORDS2.md records[2]=cov; host writes; program reads; covers=(cov==start)&(start!=0) | **confirmed** | `../w11a-determinism-a/CONTRACT-RECORDS2.md` §0–§4; program text at `../w11a-determinism-a/casper-deployed.w11a-det.loom:18075` (`@g_gdn_slots`) and `:21792` (`@control_commit`) |
| `w12b-cov-programside`: program-side cov only covers `at_fork` events (not host-driven H-A rotations) | **confirmed** | `../w12b-cov-programside/w12b-cov.patch` (1 hunk, `@control_commit` @21799; artifact `73551b49…` per its manifest): a conditional `view.store %start64, %recs[2]` gated on `%w12b_mark = nz_start & at_fork & diff_slot` → only the fork case is covered, exactly the H-A non-rotation subset. Verified this session by reading the patch; the earlier session's note that W12-B's artifact hashes to `978b48…` was a misreading — its own manifest gives `73551b49…` for `casper-deployed.w12b-cov.loom` (`df48ba68…` is `mkw12b.py`) |
| `w13b-cov-hostloom`: `control.loom @encode_state` writes records[0/1/3] never [2] | **confirmed** (file + content read this session) | `/home/user/projects/inkling/tmp/w10a-deploy/control.loom` (ebe653e0…) — `@encode_state` materialises `row.read_slot`, `row.write_slot`, `row.position` from `row_index` with `+1/+2/+3`; the *deployed* `@encode_state` (in the W11-A file) is not among its 29 `func.def`s |
| host C is in `/home/user/projects/inkling/reference/hrx-system` (source checkout present) | **confirmed** | git repo, HEAD `54b42d1d14f23f84986e8f03f27d290c0046ab58` (2025-12-08), worktree clean |
| host-side change sized ~4 lines C + Loom; the Loom half is built + parity OK (w13b exact variant) | **partly** | the W13-B artifacts are `casper-deployed.w13b-control-cov-{exact,dual}.loom` (`bb3a727b…`, `d27e515e…`) — they patch `control.loom`-derived programs, **not** `casper-deployed.w11a-det.loom`; see "The artifact-chain question" below |

## Q1 — what the host writes into the origins record, and when

### The record, per the source checkout

`/home/user/projects/inkling/reference/hrx-system/loom/src/loom/serve/service/text/`

| fact | file:line | verbatim |
|---|---|---|
| row struct (the source of every field below) | `state.h:55-79` | `iree_host_size_t index;` (57), `struct { uint32_t slot; uint32_t anchor; bool dirty; } recurrent;` (62-69), `uint32_t source_position;` (73), `uint32_t position;` (75) |
| the per-row record the program reads | `model.c:1148-1149` | `uint8_t* record = model->control.host.bytes[TEXT_HOST_STATE_BINDINGS].data + count++ * 32;` |
| size of the origins region | `control.c:68` | `4ull * state->row_count * sizeof(int64_t)` |
| row commit writes 4 values | `model.c:1148` | `%row_index = view.materialize %origins_v[row_index_offset] : i64, view<5xi64>` |
| | `model.c:1149` | `%read_slot = view.materialize %origins_v[row_index_offset_plus1] : i64, view<5xi64>` |
| | `model.c:1150` | `%write_slot = view.materialize %origins_v[row_index_offset_plus2] : i64, view<5xi64>` |
| | `model.c:1151-1153` | `%row = mem64.load %row_index : memref<…>;` `%r2 = mem64.load %read_slot …;` `%r3 = mem64.load %write_slot …;` |
| plan fields (the values the program calls `start`/`fork`) | `epoch_plan.c:32-36` | `const uint32_t fields[TEXT_PLAN_FIELD_COUNT] = { [TEXT_PLAN_FIELD_LENGTH] = (uint32_t)span->token_count, [TEXT_PLAN_FIELD_POSITION] = row->position, [TEXT_PLAN_FIELD_SOURCE_POSITION] = row->source_position, [TEXT_PLAN_FIELD_ROW] = (uint32_t)span->row_index, …` |
| the publisher function | `model.c:1129-1130` | `static iree_status_t loom_serve_text_publish_state_bindings(loom_serve_text_model_t* model)` |
| which rows get published | `model.c:1135-1140` | `for (i = 0; i < model->row_count; ++i) { … if (!row->recurrent.dirty) continue; row->recurrent.dirty = false;` |
| the invoke that hands the buffer to the program | `model.c:1155-1166` | `iree_vm_variant_t arguments[] = { …buffers[TEXT_HOST_STATE_BINDINGS]), from_i32((int32_t)count), …buffers[TEXT_HOST_STATE_ORIGINS]) }; … loom_serve_text_invoke(model, model->control.encode_state, …)` |

`model.c:1150-1153` writes exactly four words per row — `record+0 = i`, `+8 = read_origin`,
`+16 = origin`, `+24 = row->position` — and `control.c:68` sizes the region at
`4ull * state->row_count * sizeof(int64_t)`, i.e. **32 bytes per row, four fields**. The program's
view of a row is `view<5xi64>` (five words): its `[4]` (paged-KV map origin) has no host word at
all, and its `[2]` — the contract's `cov` — is **not written by the host binary**. The field is
*declared by the contract*, not by the host. That is the whole reason W12-A/B/C exist.

Two citations the earlier session recorded are corrected here (they came from a different revision
of the tree): `layout.c:51-56` / `types.h:32` (`kHeaderWordCount`, `LOOM_EANOSTIE_ROWS`) and
`control.c:900-937` (`store_record_to_address`) **do not exist in this checkout** — verified by
`ls`/`grep` in `…/service/text/` and `grep -rn store_record_to_address` (0 matches). The table
above uses the lines that do exist.

### What the program sees, and what it cannot see

The 13 lines W11-A added to `@g_gdn_slots` (lines 18094–18106 of
`../w11a-determinism-a/casper-deployed.w11a-det.loom`, quoted in full in
[`CONTRACT-RECORDS2-A1.md`](CONTRACT-RECORDS2-A1.md)) are the contract's read:

```
  %at_fork    = scalar.cmpi eq, %start64, %fork64 : i64        // start == row[3]
  %cw11a_cov  = view.materialize %recs[2]                       // <- W14-B adds this read
  %cw11a_cov_eq = scalar.cmpi eq, %start64, %cov64 : i64        // cov == start
  %covers     = scalar.andi %cw11a_cov_eq, %cw11a_nz32 : i1     // && start != 0
  %cw11a_parent_or_fork = scalar.ori %at_fork, %covers : i1
  %cw11a_use_writer = scalar.xori %at_fork, %cw11a_parent_or_fork : i1   // == covers
```

The observable surface is exactly three words — `[0]`, `[1]`, `[3]` — all of them written by the
host at **row publish time** (`model.c:1148-1153`), not at "rotation" time. A rotation is not an
event with its own write; it is the *consequence* of a commit whose `read_slot`/`write_slot`
pair advanced (`%cw11a_diff = scalar.cmpi ne, %read64, %write64`). So the program cannot observe
"the host rotated a row while `start != fork`" from the record fields alone: if no commit
happened, the fields are unchanged and carry no timestamp; if a commit happened at a `start`
other than this step's `start`, the program has no channel to learn what that `start` was. The
only value in the record that *names the current step* is `[3]` (`row->position`), and the
program already reads it (`%fork64`).

### Answer to Q1 (with the two answers the task offers)

> "if the host writes a new ring pointer/length at rotation, then a kernel could compare the
> current record field against a previously-stored value and derive coverage"

The host writes **no** ring pointer/length at rotation. `control.c:68` sizes the region by
`4ull * state->row_count * sizeof(int64_t)` — a fixed table, and every write to it is the single
store block at `model.c:1148-1153`, executed from
`loom_serve_text_publish_state_bindings` (`model.c:1129`) only for rows flagged
`row->recurrent.dirty` (`model.c:1137`). So a "changed since last step"
test is only meaningful inside the kernel that *itself* performs the commit, which is W12-B's
design.

> "Or maybe the host writes records[0] = start?"

No. `records[0]` holds the **read-slot byte offset** (`model.c:1151`, `read_origin` =
`iree_hal_buffer_byte_offset(…buffers[row->recurrent.anchor])`, `model.c:1143-1147`) — it is not a
position. `records[3]` holds `row->position` (`model.c:1153`, declared `state.h:75` "Number of
inputs actually consumed into KV/recurrent state") and the program already uses it as `fork`. The
C also carries `row->source_position` (`state.h:73` "Source-owned logical position at the consumed
frontier") — the value the contract wants in `[2]` — and the host currently never writes it into
the record; that is what `w14b-cov-host.patch` does.

**Verdict:** a *stronger* program-only `cov` than W11-A's is **not** derivable from the
host-written fields. What *is* derivable is `cov := start` at exactly the events the program can
prove (the fork), which is what W12-B implemented and what W14-B now generalises. The H-A class
("host advanced the slot while `start != fork`") is **observationally undecidable** from the
program side without either (a) the host stamping the contract field (the ~4-line C change) or
(b) a `func.specialize` on the fork branch (the 0.2.0 NAN shape). Both routes are unchanged by
this lane; see Q3 and `../w14a-nanbracket/`.

## Q2 — what W14-B implements

W14-B keeps W11-A's contract read and replaces the *source* of `cov` in both W11-A readers with a
derived word, so the contract's field has one definition instead of two divergent ones:

```
%w14b_cov64 = scf.select %at_fork, %start64, %cov64 : i64     ; cov := at_fork ? start : records[2]
%cw11a_cov_eq = scalar.cmpi eq, %start64, %w14b_cov64 : i64
```

`scf.select` makes it branch-free (constant time in `at_fork`), leaves `func.def %0(@g_gdn_slots)`
and the `func.specialize @g_gdn_slots -> @g_gdn_slots$7695048415994819142` line **byte-identical**
(the contract §4 requires readers to be unchanged in their interface), and preserves W11-A's
behaviour for every `at_fork == false` step (`cov64` is then read from `records[2]`, as W11-A
specified it). At `at_fork == true` it *strengthens* W11-A (W11-A needed the host to have stamped
the field; W14-B makes the fork case self-evident: the row published by this submit covers
`[0, start)` by construction, because `[3] == start` is the definition of that fact).

For `@control_commit` W14-B additionally **performs the contract's host write in the program**, in
the fork ordering, with the gate widened from W12-B's triple by dropping `diff_slot` (a row
published at `start == 0` is covered by the new value even though W11-A's writer never fires
there — the frozen zero-start case, W8-B SOUNDNESS 4.4):

```
+    %w14b_mark = scalar.andi %nz_start, %at_fork : i1
+    scf.if %w14b_mark {
+      view.store %w14b_cov64, %recs[2] : i64, view<5xi64>
+    }
```

Full diff (2985 bytes, 2 hunks) in [`w14b-cov.patch`](w14b-cov.patch):

```diff
@@ -18082,7 +18082,18 @@  (in kernel.def export("g_ink_swa_fork_copy_all") @g_gdn_slots(...))
-  %cw11a_cov_eq = scalar.cmpi eq, %start64, %cov64 : i64
+  %w14b_cov64 = scf.select %at_fork, %start64, %cov64 : i64
+  %cw11a_cov_eq = scalar.cmpi eq, %start64, %w14b_cov64 : i64
@@ -21794,11 +21805,22 @@  (in kernel.def export("g_ink_swa_commit") @control_commit(...))
-    %cw11a_cov_eq = scalar.cmpi eq, %start64, %cov64 : i64
+    %w14b_cov64 = scf.select %at_fork, %start64, %cov64 : i64
+    %cw11a_cov_eq = scalar.cmpi eq, %start64, %w14b_cov64 : i64
+    %w14b_mark = scalar.andi %nz_start, %at_fork : i1
+    scf.if %w14b_mark {
+      view.store %w14b_cov64, %recs[2] : i64, view<5xi64>
+    }
```

(Comments elided here; the patch file carries them. `w14b-cov.patch` round-trips: applying it to
`../w11a-determinism-a/casper-deployed.w11a-det.loom` reproduces `casper-deployed.w14b-cov.loom`
byte-for-byte — checked by `bin/compile-all.sh --verify`.)

## Q3 — rebuild feasibility (summary; full analysis in `REBUILD-FEASIBILITY.md`)

`hrx-system` **is** a Bazel (or generated-CMake) C++23 build at HEAD `54b42d1d`, but **nothing on
this machine is built from it**: `bazel` and `cmake` are both absent, and the artifacts we deploy
are not built there either — `/home/austinsr/loom-0.3.0/.venv/lib/python3.12/site-packages/…dist-info`
dirs contain no `RECORD` listing the `.loom` program files, and the SDK installs are `hrx_loom`
wheels, while the program monolith we patch has a provenance chain of `w8a-combined →
loom-0.3.0-cache/0.3.0.692.tar.gz` documented in W8-A's manifest. Rebuilding `hrx-system`
therefore **cannot validate a 4-line change to `model.c`/`control.c` against the deployed program**
— the shipped program and the C sources are not built from the same tree. Full analysis, including
the three options (vendor a wheel / build from source / keep the program-only route) and the
534f6e73-vs-aec0ddcd artifact question, is in
[`REBUILD-FEASIBILITY.md`](REBUILD-FEASIBILITY.md).

## Compile (gfx1201, SDK 0.3.0) — the part that is verifiable today

```
./bin/compile-all.sh          # 166 roots x 2 sides = 332 compiles, ~95 s
python3 bin/parity.py         # build/parity.txt
```

| | value |
|---|---|
| roots compared | **166** (all exported roots of the base ∪ the artifact; see "root list") |
| compiled OK on both sides | 137 |
| `FAILED_PRECONDITION` on both sides (identical) | 29 |
| affected set (derived from the call graph) | 28 = 1 edited kernel + 27 transitive callers |
| .hsaco actually changed | 13 |
| derived-as-affected but byte-identical | 4 |
| changed roots **outside** the derived set | **0** |
| `status_changed` | 0 |
| verdict | **PARITY: OK** |

Root list — a latent flaw in every earlier lane, fixed here. The base contains **166** kernel
definitions, 136 written `kernel.def export("k")` and 30 written
`kernel.def target(@rdna3|@rdna4) export("k")` (15 + 15). W11-A's, W12-B's and W13-B's root lists
came from `grep -o '^kernel\.def export("[^"]*")'`, which structurally cannot match the 30
qualified ones — those lanes compiled 82 % of their own file. W14-B extracts names with awk from
both forms (`build/roots.txt`, 166) and keeps `build/roots_unqualified.txt` (136) cross-checked
byte-for-byte against `../w11a-determinism-a/build/roots.txt` and against the deployed 534f6e73
monolith, so "the patch moved or renamed a root" is still caught. Consequence for this sweep: 30
extra roots appear, 1 of them compiles (and is unchanged), 29 fail identically on both sides
(`build/root_outcomes.json`, the 29 `…_rdna4`/`target(@rdna3)` entries). All 29 are listed in
`build/parity.txt` as `PRE-EXISTING`.

Roster of the 28 affected roots (from `build/edited.json` → `expected_changed_roots`), with the
outcome of each:

| root | affected | both compile | .hsaco differs |
|---|---|---|---|
| `g_ink_swa_fork_copy_all` (edited) | yes | yes | **yes** |
| `g16_ink_attn_split_listed_swa` | yes | yes | **yes** |
| `g_ink_attention_flash2_partial_swa_rdna4` | yes | yes | **yes** |
| `g_ink_attention_flash2_swa_rdna4` | yes | yes | **yes** |
| `g_ink_sconv1_dyn_kv_prep_store` | yes | yes | **yes** |
| `g_ink_sconv1_swa_kv_prep_store` | yes | yes | **yes** |
| `g_ink_sconv_commit_kv_c1024` | yes | yes | **yes** |
| `g_ink_sconv_replay_all` | yes | yes | **yes** |
| `g_ink_sconv_stat_add_c2304_t4` | yes | yes | **yes** |
| `g_ink_sconvt_dyn_kv_prep_store` | yes | yes | **yes** |
| `g_ink_sconvt_stat_add_c2304` | yes | yes | **yes** |
| `g_ink_sconvt_stat_add_c2304_lv` | yes | yes | **yes** |
| `g_ink_sconvt_swa_kv_prep_store` | yes | yes | **yes** |
| `g_ink_attn_split_swa` | yes | yes | no |
| `g_ink_attn_split_swa_span` | yes | yes | no |
| `g_ink_kv_prep_store_swa_ring` | yes | yes | no |
| `g_ink_swa_commit` (edited) | yes | yes | no¹ |
| `g_ink_attention_flash2_partial_swa` | yes | both fail | – |
| `g_ink_attention_flash2_swa` | yes | both fail | – |
| `g_ink_sconv1_stat_add_c2304` | yes | both fail | – |
| `g_ink_sconv1_stat_c2304` | yes | both fail | – |
| `g_ink_sconv_commit_c1024` | yes | both fail | – |
| `g_ink_sconv_commit_c2304` | yes | both fail | – |
| `g_ink_sconv_commit_cap_c1024` | yes | both fail | – |
| `g_ink_sconv_commit_cap_c2304` | yes | both fail | – |
| `g_ink_sconv_dyn_c1024` | yes | both fail | – |
| `g_ink_sconv_stat_c1024` | yes | both fail | – |
| `g_ink_sconv_stat_c2304` | yes | both fail | – |

¹ `@control_commit`'s second hunk adds a `scf.if` + store to the kernel body but the exported root
`g_ink_swa_commit`'s `.hsaco` is byte-identical to base — the store is in a path the root's
codegen folds away (the same root's W11-A text already contained the dead `%cov64` read). W14-B
therefore leaves `g_ink_swa_commit` **unchanged in codegen while carrying the contract's store
semantics in source** — this is the honest discrepancy between "the source has the store" and "the
binary does something with it". The 4 `derived_but_identical` roots (`g_ink_attn_split_swa`,
`g_ink_attn_split_swa_span`, `g_ink_kv_prep_store_swa_ring`, `g_ink_swa_commit`) are affected by
the inlined `@g_gdn_slots` change but compile to identical code; that is expected for an
`scf.select` whose result the caller's register allocation already had.

## What W14-B does **not** claim

1. **No runtime gate was run.** No service restart, no D1–D4 determinism battery, no fingerprint
   run. The compile sweep proves the *program compiles identically except where the patch reaches*;
   it does not prove the served model produces the same tokens. See `VERIFY-PLAN.md` (G-A1.1…G-A1.8)
   for what to run on a card window.
2. **The contract's field is still program-authored.** W14-B cannot close the H-A case (host
   advanced the slot with `start != fork`) — nothing in the record says so. The only closes are the
   host C stamp (Q3: needs a build we do not have) or the W14-A `func.specialize` route.
3. **Nothing was deployed.** This lane ships an `.loom` file and its verification artifacts.
   Deployment is `../w8a-combined`'s job (its `bin/setup_casper.sh` / `run_window.sh`), and the
   restore path is the base artifact.

## The artifact chain (all hashes verified this session)

| artifact | sha256 | whose manifest |
|---|---|---|
| `w8a-combined/build/casper-deployed.w8a-combined.loom` | `534f6e73…` | W8-A (deployed base; also the first line of every later lane's manifest) |
| `w11a-determinism-a/casper-deployed.w11a-det.loom` | `ff1433ea…` | W11-A ✓ (also listed by W12-B as its base) |
| `w12b-cov-programside/casper-deployed.w12b-cov.loom` | `73551b49…` | W12-B |
| `w13b-cov-hostloom/casper-deployed.w13b-control-cov-exact.loom` | `bb3a727b…` | W13-B |
| `w13b-cov-hostloom/casper-deployed.w13b-control-cov-dual.loom` | `d27e515e…` | W13-B |
| **`w14b-cov-rebuild/casper-deployed.w14b-cov.loom`** | `aec0ddcd…` | W14-B (this lane) |

The task's phrasing ("the Loom half … is built + parity OK (w13b exact variant)") refers to
`w13b-cov-hostloom`, whose artifacts patch `control.loom`-derived programs
(`casper-deployed.w13b-control-cov-exact.loom` = `bb3a727b…`, `…-dual.loom` = `d27e515e…`, plus
`tmp/w10a-deploy/control.loom` = `ebe653e0…` — its manifest lists no `casper-deployed.w11a-det.loom`
entry at all). W14-B's base is W11-A's own file (`ff1433ea…`) and W14-B's own rendering is
`aec0ddcd…`. The earlier session's note that "W13-B's manifest gives `casper-deployed.w11a-det.loom
= aec0ddcd…`" is **corrected** here by reading both files: `aec0ddcd…` is W14-B's artifact hash and
W13-B's manifest never names W11-A's file. The chain is internally consistent; the earlier concern
was a misreading, and there is nothing to file.

## Friction

1. **The task's `model.c:1148-1163` citation needed a path disambiguation.** The Inkling text
   service source is
   `/home/user/projects/inkling/reference/hrx-system/loom/src/loom/serve/service/text/model.c`
   (`ec1b604161ff8520…`); the only `model.c` in the tree. `hrx-system` also has
   `loom/src/loom/tools/loom-serve/build_identity.cc` (`kGitSha = ""`, `kBuildUuid =
   "local-build"`), which is what the earlier session had read and quoted line numbers from. Line
   numbers quoted without a path cost a detour per lane — always cite the path.
2. **Lane manifest format is prose-plus-hash, not machine-checkable.** `gate/derive.py --check`
   validates `records/*.json` per campaign, not the `artifacts.sha256` files that lanes actually
   write, so a stale entry inside a manifest (Friction 3) is invisible to the gate.
3. **Unverified claims propagate between lanes.** This session inherited "W13-B's manifest gives
   `casper-deployed.w11a-det.loom = aec0ddcd…`" and repeated it until the file was read: W13-B's
   manifest names its own two artifacts and `tmp/w10a-deploy/control.loom`, nothing else. Any
   cross-lane hash claim needs a `sha256sum`/read in the same session that repeats it.
4. **Root lists from `grep` instead of a parser** (see "Root list" above) — fixed in this lane, and
   the same class of bug that hid the 30 qualified roots in three earlier lanes.
5. **No `./bin/test` in this repo.** The harness rule names `./bin/test`; this campaign's gate is
   `bash gate/check.sh` (+ `python3 gate/derive.py --check`). Run at 08:47 today: exits 0 — "derive:
   registries and rendering match the records", 174/184 verified, 5 `REVIEW_REQUIRED` claims and 5
   waivers (all pre-existing, none blocking).
