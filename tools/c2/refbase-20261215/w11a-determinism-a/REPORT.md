# W11-A report — determinism fix (a): records[2] coverage contract, on the deployed program 534f6e73

Lane W11-A (implement-qwen4), 2026-12-15. No card, no service. Artifacts under
`/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w11a-determinism-a/` (`artifacts.sha256`,
record `records-w11a-det.json`). No git commit (task rule). **Asked:** define and implement fix
(a) — the `records[2]` coverage contract — integrated with (b)+(c), as a fail-closed scripted
patch on the DEPLOYED base `534f6e73…` (w8a combined, not 113c95b7); compile the whole monolith
(all gfx1201 roots); report contract + diff sites + compile evidence + what needs the card.

## What I did

1. Read w7d/w8b reports + patch + the base's origins sites. Census on base: `records[2]` = 0
   stores/0 loads anywhere; 34 `@g_gdn_slots` call sites; fork gate base :21714–21724; builder
   atomics :17979/:17991; out-of-scope atomics :43462/:43525 (moe scatter).
2. `mkw11a.py` (sha256 `1469f1f8…`): (a) reader+gate coverage predicate, (b') gated transfer,
   (c) dense-list ported verbatim from `mkw8b.py`. Fail closed (sha256+md5 base pin; anchors
   exact-once per kernel range; substitutions count-asserted; census). Re-run reproduces the
   identical output hash; `patch --dry-run` on a base copy applies. Patch 1,438 lines / 111
   hunks; output `casper-deployed.w11a-det.loom` sha256 `ff1433ea…`, md5 `b604ccb3…`, 84,787 ln.
3. Whole-monolith sweep `bash bin/compile-all.sh` (136 roots × {base, patched}, gfx1201, loom-
   compile 0.3.0, 272 compiles, `build/sweep.log`) + `bin/parity.py`; wrote `CONTRACT-RECORDS2.md`,
   `VERIFY-PLAN.md` (pre-registered; rules computed by `bin/fingerprint_gate.py`); scorer
   validated on fixtures AND the 34 real W8-A base rounds.

## The contract (CONTRACT-RECORDS2.md)

- **Field:** `records[2]` = `cov`, i64, each 40-byte origins row (`[0]` read-slot, `[1]`
  write-slot, `[3]` fork name, `[4]` paged-KV map — unchanged). Default **0**.
- **Writer:** the host (loom-serve row bookkeeping), CPU-side, in the phase that already updates
  `records[0]/[1]/[3]`: `cov := S` (that step's start) at every **SWA ring rotation** or **row
  invalidation**; unchanged otherwise; zero-fill at row creation. Starts increase strictly, so a
  stale marker never re-fires; re-executed steps correctly re-fire.
- **Readers (program):** both sites share `covers = (cov == start) & (start != 0)`;
  `use_parent = (read != write) & (at_fork | covers)`:
  - `@g_gdn_slots` (34 call sites): `reader = use_parent ? read : write` — at a marker step the
    reader is the parent; the stale writer slot is never read.
  - `g_ink_swa_fork_copy_all`: gate fires on `(at_fork | covers)` — parent ring copied into the
    fresh writer slot exactly once per rotation. This is **(b')**, a monotone superset of the
    shipped gate. **Deviation from W8-B's (b):** W8-B shipped the un-gated `nz_start & diff_slot`;
    its own SOUNDNESS §3 shows that re-copies the parent ring over the writer's accumulated
    positions whenever slots differ — a regression. (b') keeps every legacy firing (incl.
    `short_span`; length ≥ 1024 served by `g_ink_swa_commit`, W7-D §1.2), adds only marker steps.
- **Mismatch policy:** no in-program mismatch branch (garbage ≡ marker, indistinguishable).
  Fail-safe is structural: unmaintained buffer (today's host — 0 stores anywhere) ⇒ `cov = 0`
  never fires ⇒ **legacy behavior bit-for-bit** (no-op, never a regression; safe to stage before
  the host change). Contract-maintaining host ⇒ marker fires exactly at rotations ⇒ H-A's
  stale-slot read class eliminated by construction; no recompute/fallback needed. Host obligations
  H1–H4 (zero-fill; write at every rotation; never spurious; `[1, 2^31)`); the H3 residual
  (spurious marker on a forked row) is detected by receipt R2, not in-program.
- **Diff sites (exact):** `@g_gdn_slots` base def :18016 / block :18021–18026 → patched def
  :18066 / block :18071–18090 (`%cov64` :18079, `covers` :18086, select :18090);
  `g_ink_swa_fork_copy_all` base def :21688 / gate :21714–21724 → patched def :21752 / gate
  :21779–21800 (`%cov64` :21790, `ori` :21798, `a0` :21799). Census: `records[2]` loads 0→2
  (one per site), stores still 0, legacy selects 1→0, atomics 4→2, `[%fallback_count]` 192→0.

## What I measured

**Compile (tested, gfx1201, loom-compile 0.3.0 — whole monolith, both files):** `roots: 136  ok:
122  pre-existing-fail(par): 14  patch-induced: 0  missing: 0` — **PARITY: OK**. The 14
pre-existing failures (rms/concat/sconv family) fail identically (FAILED_PRECONDITION / SUBRANGE/009)
on the **deployed base** too — not patch-induced. All five changed roots exit 0 both sides.
Metrics base→w11a (`build/metrics_out.txt`):

| kernel | VGPR | SGPR | occ | LDS | spill | icount | atom |
|---|---|---|---|---|---|---|---|
| g_attention_fallback_list | 13→16 | 32→34 | 100 | 1040→2080 | 0 | 526→803 | 2→0 |
| g_ink_swa_fork_copy_all | 4 | 20→22 | 100 | 0 | 0 | 109→121 | 0 |
| g16_ink_attn_split_listed / _swa | 56 | 34 / 44→46 | 100 | 0 | 0 | 324→338 / 305→346 | 0 |
| g16_ink_attn_combine_listed | 16 | 20→24 | 100 | 0 | 0 | 203→223 | 0 |

Builder grows as designed (LDS 1040→2080 B, icount +53 %, atomics 2→0); fork_copy +12 icount is
the cov load + ori gate (w8b's −18 % was the un-gated variant). Base metrics identical to W8-B's
base table for all five kernels — consistency receipt for both lanes.

**Gate scorer on real data (base program, 34 W8-A rounds, prompt set `9beebe042a47…`, fresh
restart per round, all cold):** per-session distinct texts **{4, 3, 3, 4}** — the "fixed repertoire
of 3–4 texts" signature, measured; pairwise full-fingerprint agreement **33/561 = 5.9 %** (W6-B:
4.8 % — consistent); verdict **FAIL, 17 distinct fingerprints, exit 1** — what the defect predicts.
Sensitivity: P(all 16 rounds identical | defect) ≤ 0.059^15 ≈ **3.7e−19** (conservative bound
0.25^15 ≈ 9.3e−10). All 50 W8-A summaries: `cached_tokens_all_zero: true` — restarts flush the
prefix cache (the gate's cold-round premise). Evidence: `evidence/w8a-primary-fingerprint-analysis.txt`.

## What I conclude

- **tested (compile level):** the patched monolith parses/typechecks/lowers on gfx1201, zero
  patch-induced failures across all 136 roots; changed kernels hold occ 100 %, zero spills.
- **proved_symbolic (construction):** (c) value-preserving by W8-B's argument (verbatim port);
  (a)+(b') preserve every legacy firing; on an unmaintained host they ≡ the shipped program.
- **not proved:** L1/L2 equivalence, runtime determinism — no execution (no card, no service).
  The fix works **only** once the host maintains the contract; today's host writes no
  `records[2]` anywhere, so patched-on-today's-host ≡ legacy program.

## What still needs the card (VERIFY-PLAN.md, pre-registered; scorer ready)

1. **R1–R3 host receipts** (zero-fill dump; cov-write ↔ rotation log one-to-one; record dump
   across a rotation) — the API exposes neither the origins buffer nor row bookkeeping.
2. **Fingerprint gate**: pinned salted prompt set, N ≥ 16 fresh-restart rounds at 33k, PASS ⟺
   one fingerprint across all valid rounds; plus the **positive control** on the unmodified host
   (expected FAIL — a PASS there means the gate is broken). ~30 min.
3. **S1** no-regression A/B at <1k (patched ≡ original bit-identical); **S2** depth scan
   (4,090/4,096/4,097/4,100, 8,183/15,990/33,390); **S3** L2 KL at 32k (w8c battery). Window
   ≈ 1–1.5 h serialized.
4. Host-side implementation (loom-serve change) — separate window; this artifact is the program
   side, safe to stage before it.

## What I could not determine
Whether the runtime zero-fills the origins buffer (if garbage, a spurious `cov == start` collision
is theoretically possible — R1/R3 are the receipts; the program cannot distinguish garbage from a
marker by construction); the host's exact rotation points (bookkeeping code is not in this tree);
anything runtime (no card, no service this lane).

## Friction
- **Unclear directions:** none.
- **Surprising defaults:** W8-B's shipped (b) (un-gated transfer) contradicts its own SOUNDNESS
  §3; I integrated (b') as the gated superset and flagged the deviation rather than silently
  porting. Also: W8-B's "emulator `[%fallback_count]` 192→0" is a static census, not an emulator
  run (no emulator harness in this tree; noted in not_attempted).
- **Missing tooling:** no way to observe the origins buffer or row bookkeeping from outside the
  service (R1–R3 need a loom-serve debug instrument); no program-side workaround.