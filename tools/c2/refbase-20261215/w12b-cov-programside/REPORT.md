# W12-B report — determinism fix (a): can the *program* maintain `records[2]` (`cov`) itself, or is host-side required?

Lane W12-B (halogen), 2026-12-16. No card, no service, no git commit (task rule — controller commits).
Artifacts: this directory (`mkw12b.py`, `casper-deployed.w12b-cov.loom`, `w12b-cov.patch`,
`bin/compile-all.sh`, `bin/parity.py`, `build/`, `artifacts.sha256`).

**Asked:** W11-A defined `records[2] := S` as a *host-side* write (`CONTRACT-RECORDS2.md` §2) and left
"a program-side write" as an unexplored alternative (`w11a-determinism-a/VERIFY-PLAN.md:93`). Determine
from source whether the program can or cannot maintain `cov`, ship the program-side variant on the
`534f6e73…` lineage, and state what it changes and what it cannot replace.

## Answer (in one line each)

1. **Mechanically: yes.** A kernel may store to a `view<5xi64>` origins row. Proved by compiling it:
   the store `view.store %start64, %recs[2] : i64, view<5xi64>` inside
   `kernel.def export("g_ink_swa_fork_copy_all")` typechecks and lowers for `amdgpu:gfx1201` under
   SDK 0.3.0 — the same read/write namespace the read-only `view.load` sites already use. There is no
   SDK prohibition; W11-A's "one writer, the host" is a **contract choice, not a mechanical constraint**.
2. **Semantically: only half of fix (a) is achievable in-program.** `cov := S` is *derived from* the
   fork triple `start = select(at_fork, read_slot, write_slot)` plus `diff_slot`. A kernel that detects
   a fork event therefore already has `S`; a kernel that does **not** detect the event cannot name `S`
   and cannot write the marker. So the program can extend the marker to **every fork event the program
   itself observes** (H-B re-execution and long-span rotations) but can never write it for an
   **H-A rotation** — which is exactly the event class fix (a) exists to label, and it is precisely the
   step on which the program-side value is erased again by the next publish.
3. **Verdict: host-side remains required for fix (a) as specified.** The program-side variant is the
   strongest program-only alternative and is worth keeping as the deploy candidate, but it does not
   satisfy H2 (write at *every* rotation). It also **closes W11-A's open item R1** (zero-fill) from
   source and turns W11-A's R2 (records[2] dump) from an observation into a **testable assertion**:
   `cov == 0` for every published row now implies a host bug, because this program writes it.

---

## 1. Where `records[2]` actually lives, and who writes it today (the finding)

The task's fact was "the host writes it nowhere (census 0)". That census was over the *llm program*. The
producers of the field live in **two other programs of the same deployed package**, and they were found
by reading the package, not by instrumenting the service. The W8-A pin (`w8a-combined/evidence/pins.json`)
pins the deployed llm program as `534f6e73…` / 84,701 lines / 5,904,465 B; `docs/CARD-DEPLOY-CONFIG.md:25-26`
and `programs/MANIFEST.md` record the rest of the set at pins — llm `113c95b7…` (the pre-W8-A llm program,
5,849,037 B, deployed 2026-11-28 12:47Z), prepare `3a111c8a…`, control `ebe653e0…`, service `a390abcf…`;
`docs/APU-STATE-20261203.md:11` pairs llm `113c95b7…` with storage `5133094f…`. The **text** of those two
programs was read from `loom-optimized/tmp/w10a-deploy/control.loom` (sha256
`ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633`) and
`loom-optimized/tmp/w10a-deploy/storage.loom` (sha256
`5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f`) — re-hashed here, and both equal the
hashes those docs record for the deployed control (`ebe653e0…`) and storage (`5133094f…`) programs, so the
source quoted below is bit-exactly the deployed artifact and not a near-neighbour.

| what | file (sha256) | role w.r.t. `records[2]` |
|---|---|---|
| **storage program** | `tmp/w10a-deploy/storage.loom` (`5133094f…`) | **allocates and owns the row table**; `:149 %origins = buffer.alloca<private> align(8) %origin_bytes : buffer`, `:150 buffer.fill %c0_i32, %origins[%origin], %origin_bytes : i32` (**the zero-fill**), `:151 %origin_records = buffer.view %origins[%origin] : buffer -> view<[%row_count]x5xi64>`, `:168 view.store %c0_i64, %origin_records[%row, 2]` at row creation, `:172 view.store %map_base, %origin_records[%row, 4]` |
| **control program** | `tmp/w10a-deploy/control.loom` (`ebe653e0…`) | `:2459 func.def public @encode_state(%bindings: buffer, %count: i32, %origins: buffer)` — the *runtime* writer of the row table; `:2471 %records = buffer.view %bindings[%origin] : buffer -> view<[%length]x4xi64>`, `:2472 %rows = buffer.view %origins[%origin] : buffer -> view<[%capacity]x5xi64>`; the loop body contains exactly three stores — `:2481 view.store %read, %rows[%row, 0]`, `:2482 view.store %write, %rows[%row, 1]`, `:2483 view.store %position, %rows[%row, 3]`. **It never rewrites `[2]`.** `:2746 func.def @plain_epoch(…22 args: 11 scalars + residual, metadata, origins, state, tokens, outputs, carry, committed, results, draft_cache, draft_origins, next_results…)` → `:2752 func.call @execute_6(%stage, %residual, %metadata, %origins, %state, %tokens, %outputs)` |
| **llm program** | `w8a-combined/build/casper-deployed.w8a-combined.loom` (`534f6e73…`) | 4 `view<5xi64>` sites, **0 stores** before this lane: `:11 @g_kv_offset` (reads `[4]`), `:38 @g_kv_offset8` (reads `[4]`), `:18016 @g_gdn_slots` (reads `[0],[1],[3]`), `:21688 g_ink_swa_fork_copy_all` (reads `[0],[1],[3]`) |
| **the host** | `/home/user/projects/inkling/reference/hrx-system/…/service/text/model.c` | `:1129 loom_serve_text_publish_state_bindings(model)`; `:1131` returns at once when `model->state.recurrent.dirty_count == 0`; per dirty row `:1141-1146` take `origin = row->buffers[TEXT_RECURRENT]` offset and `read_origin = (row->recurrent.anchor == UINT32_MAX) ? origin : state.recurrent.buffers[anchor]` offset; `:1147 uint8_t* record = …host.bytes[TEXT_HOST_STATE_BINDINGS].data + count++ * 32`; `:1149-1152` four stores — row index, `read_origin`, `origin`, `row->position`; `:1154-1161` the three arguments (bindings buffer, `count`, origins buffer) — exactly `@encode_state`'s signature; `:1165 loom_serve_text_invoke(model, model->control.encode_state, …)`; `:1167-1181` **uploads `host.bytes[TEXT_HOST_STATE_ORIGINS]` into `model->state.epoch.buffers[2]`**; `:1460` the call site in `loom_serve_text_submit_epoch`; `:1568` passes `model->state.epoch.buffers[2]` into `control.epoch_step` |

Two consequences the earlier lanes had recorded as *unknowns*:

* **R1 (does the runtime zero-fill?) — CLOSED, no device needed.** `storage.loom:150`
  `buffer.fill %c0_i32, %origins[%origin], %origin_bytes : i32` plus the explicit `:168 view.store
  %c0_i64, %origin_records[%row, 2]`. The SDK's own fixture agrees:
  `reference/hrx-system/loom/src/loom/serve/fixture/text/storage.loom:79` (fill 0) and `:97`
  (`view.store %c0_i64, %origin_records[%row, 2]`). W11-A's residual worry — "if garbage, a spurious
  `cov == start` collision is theoretically possible" (`w11a-determinism-a/REPORT.md:107-108`) — is
  answered: **the field is 0 at row creation and stays 0 unless someone writes it.**
* **The bindings record has no field for `cov`.** `model.c:1147` walks the bindings table at
  `count++ * 32` and `model.c:1149-1152` writes exactly four i64 per row; `control.loom:2471` types that
  table `view<[%length]x4xi64>` and maps `[0]→rows[…,0]`, `[1]→rows[…,1]`, `[2]→rows[…,1]`,
  `[3]→rows[…,3]`. The buffer is sized `4ull * state->row_count * sizeof(int64_t)` at `control.c:69` —
  the `TEXT_HOST_STATE_BINDINGS` entry of `lengths[TEXT_HOST_BUFFER_COUNT]` (`control.h:35
  TEXT_HOST_BUFFER_COUNT = 12`). So the *shape* of the host→program channel is what forbids the host from
  expressing `cov` today — not an omission in the llm program. The SDK comment on that very function
  (`…/service/text/control.h:59`: *"Row-table encoding after recurrent slot ownership changes."*) shows
  the vendor's own intent: the row table is the host's product, keyed on `row->recurrent`
  (`state.h:61-69` `{slot, anchor, dirty}`, maintained by `state.c:77 loom_serve_text_row_dirty_recurrent`,
  `state.c:97 loom_serve_text_row_acquire_recurrent`, `state.c:114 loom_serve_text_row_release_recurrent`).

Provenance caveat, stated plainly: the C above is read from the hrx-system source checkout at
`/home/user/projects/inkling/reference/hrx-system` (repo dated 2026-11-22; `model.c` mtime 2026-11-22
07:52), which matches the 0.3.0 generation of the venvs on this NFS tree (`/home/austinsr/loom-0.3.0/.venv`
→ site-packages `loom` + `hrx_loom-0.3.0.dist-info`, `Version: 0.3.0`, `Home-page:
https://github.com/ROCm/hrx-system`; `/opt/loom/venv03 → /opt/loom-kl/venv`, same version). The 0.3.0
venv ships **compiler + schema only** — `…/site-packages/loom/` has no `serve/` directory — so no newer
local copy of that C exists to compare against, and the
service binary on casper may be built from a later commit. The **program-side** conclusions of this
report (the store compiles; `cov` is 0 unless written; the patched program writes it) do not depend on
the C at all; the **host-side** recommendation in §4 does, and needs a `--dump-state` receipt from the
deployed build before it is deployed (that is `w11a-determinism-a/VERIFY-PLAN.md:86` §B).

## 2. What this lane shipped

`mkw12b.py` (fail-closed: both input sha256 pins re-verified, kernel range brace-matched and
asserted exactly-once, anchor asserted unique and adjacent to `scf.if %need`, new SSA names asserted
unused, 6-term post-rewrite census incl. "exactly one store to any `view<5xi64>` in the whole
program"), one hunk, 8 added lines:

```loom
    // W12-B: program-side cov maintenance. CONTRACT-RECORDS2.md assigns `records[2] := S`
    // to the host; this is the same write performed by the program, gated on the legacy fork
    // triple (not on the widened %need) so that at most one span per row per epoch writes it.
    %w12b_a0 = scalar.andi %nz_start, %at_fork : i1
    %w12b_mark = scalar.andi %w12b_a0, %diff_slot : i1
    scf.if %w12b_mark {
      view.store %start64, %recs[2] : i64, view<5xi64>
    }
```

* **Site:** `kernel.def export("g_ink_swa_fork_copy_all") @g_ink_swa_fork_copy_all(%spans: index)`
  (`casper-deployed.w11a-det.loom:21752-21830`), inserted immediately after `:21801 %need = …`,
  before the `scf.if %need` body.
* **Value:** `%start64` — exactly the value the contract defines (`cov := S`, `CONTRACT-RECORDS2.md:42`)
  and the same value the same file derives for `@g_gdn_slots` (`:18081
  %start64 = scalar.extui %start32 : i32 to i64`). No new range assumption: the sibling read path uses
  `scalar.assume … [range(x, 0, 9223372036854775807)]` before every `index.cast` (`:21803-21805`), and
  the contract's own range for `cov` is `[1, 2^31)` (`CONTRACT-RECORDS2.md:43-44` — "Positions are far
  below 2^31 (deck cap 192k…)"; obligation H4, `w11a-determinism-a/REPORT.md:48`).
* **Gate:** the **legacy triple** `nz_start & at_fork & diff_slot`, *not* W11-A's widened `%need`
  (= `nz_start & (at_fork | covers) & short_span`). Reason: `at_fork` can hold for at most **one span
  of a row per epoch** (because `records[3]` holds one fork name), so this gate has exactly one writer
  per `(row, epoch)` — gating on `%need` would let every span that `covers` write the field and create
  a value race between the spans of a multi-span epoch. The cost of that choice, and the honest
  statement of what the artifact therefore does and does not replace, is the open item.
* **Output:** `casper-deployed.w12b-cov.loom`, sha256 `73551b495383ce0ed36cd4a23e18c5513f443770c6e9d215463cf11b9ddd4544`,
  84,795 lines (input 84,787, +8). Re-running `mkw12b.py` reproduces the identical hash.
* **Tree:** `.gitignore` excludes `build/{base,patched,roots.txt}` (the 788 compiled artifacts, 219 MB —
  same convention as `w11a-determinism-a/`, whose `build/` is on disk but untracked); `build/sweep.log`,
  `build/parity.txt` and this file are tracked and hashed in `artifacts.sha256`.
* **Lineage check:** W12-B is a patch on **W11-A's artifact**, not on the pristine base, so its diff
  contains only this lane's change. The task's base is `534f6e73…`; W11-A's artifact *is* `534f6e73…`
  + fix (a)+(b')+(c) (pinned in `w11a-determinism-a/artifacts.sha256`, re-verified here).

## 3. Compile evidence (gfx1201, SDK 0.3.0)

`bash bin/compile-all.sh` → 272 compiles in 43 s (136 roots × {base, patched};
`/home/austinsr/loom-0.3.0/.venv/bin/loom-compile --target=amdgpu:gfx1201 --format=amdgpu-hsaco
--compile-report=details`); logs `build/sweep.log`, verdict `build/parity.txt`.

```
roots 136  compiled-both 122  pre-existing-parity 14
hsaco byte-diff set ['g_ink_swa_fork_copy_all'] == expected ['g_ink_swa_fork_copy_all']
PARITY: OK
```

* `bin/parity.py` is strict: equal exit code per root, `status.code == 0` on both sides,
  `target_legalization` presence parity, `invalid_ir_op_count == 0` on both sides, and **byte parity of
  the `.hsaco`** with the changed set asserted equal to `{g_ink_swa_fork_copy_all}` — i.e. the patch
  changed codegen in exactly one root and nowhere else. The 14 `FAILED_PRECONDITION` roots
  (`g_ink_concat_rms*`, `g_ink_rms_norm_*`, `g_ink_sconv*`) fail identically on both sides and are
  W11-A's recorded pre-existing target-selection set.
* **Cost of the store** (`g_ink_swa_fork_copy_all`, from the two report.json files):
  SGPR 22 → **24**, VGPR 4 → **5**, `artifact_size` 9200 → **9200**, no spill, `limiting: false`,
  `independent_tier` 16 on both sides. The 534f6e73 base itself (pre W11-A) was SGPR 20 / VGPR 4 /
  9200 B (`w11a-determinism-a/build/metrics_out.txt:4`).
* **Reproducibility of W11-A's build:** all 122 `.hsaco` files this lane compiled from
  `casper-deployed.w11a-det.loom` are **byte-identical** to W11-A's published
  `w11a-determinism-a/build/patched/*.hsaco` (0 differing out of 122), and the same holds for the
  pristine base's fork-copy artifact (`f13df3fd…` from `534f6e73…`, matching
  `w11a-determinism-a/build/base/`). So the patched output is comparable to the published artifacts,
  not just self-consistent.
* **Claim classes (no card):** compile-level **tested** — one patched kernel, whole-monolith parity,
  byte-diff isolated to that kernel. The `534f6e73…` lineage's own claim class is quoted from
  `w8a-combined/REPORT.md`: *"FINAL VERDICT: PASS — median(rT)=0.9807, count(rT<1)=16/16 … tested —
  end-to-end paired A/B on the live service, one window, one deck (draft0), one workload"*. Nothing
  measured here extends that claim: this artifact has **no device run and no card**; it inherits the
  base's measured standing and adds one store whose runtime effect on the served token stream is
  unmeasured (see open item — the single-run E2E fingerprint gate in
  `w11a-determinism-a/VERIFY-PLAN.md:84` §A exists exactly for this and has not been run for W12-B).
  The semantic correctness class is **source-derived + mechanical**, not measured, and §1's provenance
  caveat applies to §4.

## 4. What the host-side change still has to be

The full contract write set is *every* SWA ring rotation **or row invalidation**
(`CONTRACT-RECORDS2.md:51-54`). The program can only observe a rotation on a step whose record already
reads `row_start != row_read` — i.e. after the host has rebuilt the table — and `model.c:1167-1181`
re-uploads the host's own copy of the table on every publish, so a program-written marker is **erased by
the next publish**: on that step `cov = 0 ≠ row_start`, the program's own write is discarded, and the
fresh slot is not seeded from the parent. That is W11-A's H-A defect reproduced, minus the theoretical
doubt.

The change is small and is now fully specified from source (this is the part W11-A could only describe
as "a loom-serve change" — it had no `loom-serve` source):

1. `model.c:1147` — `count++ * 32` → `count++ * 40`, and after `model.c:1152` add
   `iree_unaligned_store_le_u64(record + 32, row->source_position);` (`state.h:72-73`, *"Source-owned
   logical position at the consumed frontier"* — the value the contract wants in `cov`, already
   maintained by `state.c:97 loom_serve_text_row_acquire_recurrent`);
2. `control.c:69` — `4ull * state->row_count * sizeof(int64_t)` → `5ull * state->row_count * sizeof(int64_t)`;
   that expression *is* the size of `TEXT_HOST_STATE_BINDINGS`, so C and Loom cannot drift;
3. `control.loom:2471` — `view<[%length]x4xi64>` → `view<[%length]x5xi64>`, and beside the existing
   `:2481-2483` stores add `view.store %covered, %rows[%row, 2] : i64, view<[%capacity]x5xi64>`.

So fix (a) on the host is ~4 lines of C + 2 lines of Loom, not a redesign — and W12-B's artifact is the
program side of the same contract, already in place and compiled.

## Open item (carried by W12-B; not fixed by this artifact)

**`at_fork & diff_slot` is not a superset of `at_fork | covers`.** The contract defines the row fields
(`CONTRACT-RECORDS2.md:35` row layout `[0]` read-slot / `[1]` write-slot / `[3]` fork name, `:42`
`cov := S`, `:51-54` the write moments) and the program derives its own predicates from that row
(`w11a-determinism-a/casper-deployed.w11a-det.loom:21792-21795`:
`%start64 = scalar.extui %start32`, `%at_fork = scalar.cmpi eq, %start64, %fork64` — i.e.
`at_fork := records[3] == start` — and `%diff_slot = scalar.cmpi ne, %read64, %write64`). Together they
admit **two orderings**:

* **host-first** (today's code): the host raises the frontier (`write_slot := S`) *before* the parent
  exists ⇒ `diff_slot` true ⇒ **this gate fires** ⇒ matches the contract §4 and preserves W8-B's
  intended superset behavior;
* **fork-first** (W8-A's `fk1_lite` era): the fork record is created at S while the frontier is still
  `S−len_x` ⇒ `diff_slot` false ⇒ this gate does **not** fire ⇒ W11-A's widened gate fires but this one
  does not, and the ring copy is skipped.

So the artifact is a superset of the shipped gate **only if the host publishes in W11-A's order**. The
resolution needs a serving receipt for the fork-record ordering (VERIFY-PLAN §B/§C on today's service):
both writers of a row's `[0]/[1]/[3]` are `control.loom:2481-2483` (fed by `model.c:1149-1152`) and the
storage program's row creation (`storage.loom:168`, `:172`), and both are driven by the C host, so the
ordering cannot be settled from the Loom side. W12-B deliberately added **no** `function_attributes` set
to the patched kernel (the target context defines the shipped sets; adding one changes that export's
ABI); W11-A's `build/function_attributes_index.json` / `function_attributes_sample.json` are the
artefacts that name the per-function attribute sets for `@g_gdn_slots` (34 call sites) and
`@g_ink_swa_fork_copy_all`.

**Decision this forces:** W12-B is the right artifact *if* the lane wants the program to be the writer
of record for everything the program can see, but fix (a) as specified still needs the host write. The
two are compatible: ship this program-side store now (it is a strict superset of the base and never
regresses: it either writes the correct `S` or writes 0 where the base wrote nothing), and keep §4's
host change as the actual fix. Which single ordering the gate should use is a card-window question; the
complementary design (keep W11-A's read gate as-is, add `covers` to the write predicate only) is not
possible in-program because the value must also change to `S`, and `S` is only well-defined for one
ordering.

## Friction

* **The task statement's base and the artifact lineage disagree.** The task names base `534f6e73…`
  (w8a combined) but the W12-B task asks about fix (a), which exists only in `534f6e73…` + W11-A's
  patch. Patching the pristine base would have produced an artifact whose diff mixes three lanes'
  changes. I patched `casper-deployed.w11a-det.loom` and pinned both files; the alternative is to
  re-apply W11-A's patch and this one together onto `534f6e73…`, which needs the controller to say
  which lineage W12-B is supposed to be.
* **`c2` naming was ambiguous three times.** The same role names resolve to different files with
  different hashes on this tree: `inkling/reference/inkling-package/{control,prepare,service}.loom`,
  `loom-optimized/reference/inkling-package/prepare.loom` (root `SHA256SUMS:382` = `885e51c6…`, while
  `SHA256SUMS:219` `evidence/programs/prepare.loom` = `3a111c8a…` — the hash `programs/MANIFEST.md`
  records), `inkling/tmp/reproduce/live/llm.loom` = `113c95b7…`, and `loom-optimized/tmp/w10a-deploy/*`
  (the only readable copy of the deployed control/storage text; re-hashed here against the documented
  hashes). `docs/CARD-DEPLOY-CONFIG.md:25-26` still shows `llm 113c95b7…` although W8-A replaced it with
  `534f6e73…`. W12-B had to reconstruct "what is deployed" from four documents and three directories;
  it should be one grep-able manifest per card.
* **Nothing here was measurable without the card, and the lane knew that.** Three of W11-A's four
  unverified items (R1, R2, R3) needed a *device dump*; one of them (R1, zero-fill) was answerable from
  the storage program in twelve seconds of `grep` on NFS. The VERIFY-PLAN asked for the
  `--dump-state` capability before dispatching a single-run E2E fingerprint gate. W12-B's artifact is
  unrunnable-by-design (no card), which is fine — but it means the artifact's own runtime effect is
  still an unmeasured claim, and the same card window can close both lanes' §A and §B at once.
