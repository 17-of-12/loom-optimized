# kvint8-apu-port-20261217 — lane report

No REPORT.md existed before 2026-12-17b (prior lanes left `records/*.json` only; this file starts here and
is appended per lane). All numbers below are read back from the files/commands cited.

---

## 2026-12-17b — FIX storage fork: add cache-region geometry declaration (review B1)

**Scope.** Storage lane only: `patch_storage_int8.py` + `out/storage.int8.loom` + records. No git, no
card, no service, no casper, no lean-kernel edits, `gen_kvint8_apu.py`/`out/llm.int8.loom` untouched
(parallel llm-patcher lane owns them and is live on the shared NFS: `out/llm.int8.loom` sha
`0c3fa6be433ad10256e3b5b2be031fadc7c9fbc90ceb1e82ee643d851121e80e` at lane start,
`b269947e6e18a10062124dcbfad1423e73bb1c5769c58df83a6ee6dbb9b91480` at lane end; this lane wrote neither).

### Finding fixed (review B1, blocking)
The v1 fork (`92a2783c412cc40f50c2909ac7e5e288d08c74baece08b17cd48778025c8017a`) grew `%biased_pool` and
declared the gate-parseable `sca` region but left the **geometry records unchanged**. The host parses the
geometry record's cache regions — one (allocation, origin, plane count, plane stride, per-page bytes) tuple
each — and builds demand-backing/eviction/fork/snapshot ranges from them; a side arena not declared there
is never demand-committed and its first store faults (trap 52 class). Precedent proven at
`tools/c2/kvint8-sidecar-20261201/patch_sidecar.py:727-768` (storage-sc17.loom sha 02d7ffbb): geometry
104→144 / 144→184, side tuple at offset 104, draft tuple moved 104→144.

### Files + shas (after this lane)
| file | sha256 |
|---|---|
| `patch_storage_int8.py` | rewritten (B1 hunks + extended selftest) |
| `out/storage.int8.loom` (fork v2) | `8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce` |
| `tmp/storage.int8.v1.loom` (v1 preserved) | `92a2783c412cc40f50c2909ac7e5e288d08c74baece08b17cd48778025c8017a` |
| `records/storage-diff.txt` (regenerated) | `804cf701ef0e56239c0c085430d9d586c4facc9b06233681be43fb980d6af46d` (+35 lines) |
| `records/geometry-int8-fork-v2.json` (new gate receipt) | `3202223fdd1599fcfa1f34a58b2568a39789f27ec82d5c2f893a2dc65b361cb0` |
| `tmp/geometry-fp8-control-rerun-20261217b.json` | `ba9eeb3fd52c87a6e2b2d1ce922590e020b71bb85538d6023fd0ac436a80e698` |
| `records/g3-storage-fork.json` | updated (`fork_v1_pre_B1` + `b1_fix` sections) |
| `records/registry-entry-apu-kvint8-sidecar.json` | `storage_sha256` → v2, `_comment`/`_expect_note` updated |

### Diff summary (input `5133094f…` → fork v2, +35 lines, all five hunks)
- **S1** header comment (13 lines): documents the side arena **and the geometry side-region tuple (review B1)**.
- **S2** (unchanged from v1): `%sca_planes 16`, `%sca_pos_bytes 64`, `%sca_plane_bytes = %pool*64`,
  `%sca_bytes = %sca_plane_bytes*16`, `%sca_block_bytes 1024`, `%pool_plus_sca`,
  `%biased_pool = %pool_plus_sca + %alignment_bias`.
- **S3 (B1)** `%geometry_one = index.constant 104 → 144 : offset`, `%geometry_two = index.constant 144 → 184 : offset`.
- **S4 (B1)** after `view.store %block_bytes, %geometry_view[12]`:
  `%side_at = index.constant 104 : offset` + `%side_view = buffer.view %geometry[%side_at] : buffer -> view<5xi64>` +
  5 stores `[ %c1_i64 (allocation 1), %pool_bytes (origin), %sca_planes, %sca_plane_bytes, %sca_block_bytes ]`
  (modeled on patch_sidecar.py:747-768; uses this fork's own `%sca_*` names; no new allocation id).
- **S5 (B1)** draft region `%region_at = index.constant 104 → 144 : offset`.
- Unchanged: `%kv_position_bytes 1024`, `%plane_count 16`, `geometry_view` fields 0..12, allocation count 11,
  all ids, draft region content, recurrent 174227456, logits region, private/origins/map arithmetic.

### Selftest
`python3 patch_storage_int8.py --selftest` → **SELFTEST PASS (19 controls, 0 failures)**:
CLI positive (pinned input → fork, rc=0); CLI negative (wrong input sha, rc=2); reverse-patch byte-identity
positive (`reverse(patch(input)) == input`, structure-aware, every inserted block and changed line verified)
and corruption negative (one space appended to `func.def public @llm_storage…` → `reverse()` refuses with
`post-check failed: reverse patch does not reproduce the input byte-for-byte`); per-hunk shape checks
(S1–S5 each exactly once, old lines zero, no plan-literal 1024 constant); anchor-drift negatives on
`%pool_bytes` **and** `%geometry_one`; S2/S3/S4 adjacency negatives; double-apply refusal.

### Gate verdicts (lean-kernel `scripts/arena-geometry-check.py`, registry deck rows 4 × ctx 196608, 64gib, no `--pool`)
- **bad80905 + fork v2** → `VERDICT: PASS`; storage parsed (`roots ['llm_storage:34']`, was `:28` in v1 —
  header growth), no UNPARSABLE; regions: kv 1,024 B/pos × 16 max_offset 64,625,852,415 (margin 4,093,624,321),
  draft 2,048 B/pos × 2 max_offset 34,762,424,319, sca 64 B/pos × 16 (unbounded — fp8 program doesn't address it).
  Region set identical to the v1 receipt → the B1 fix moves no program reach.
  Recorded: `records/geometry-int8-fork-v2.json` (+ `tmp/geometry-int8-fork-v2.txt`).
- **bad80905 + input storage (control rerun)** → `VERDICT: PASS`, checks/regions identical to
  `records/geometry-fp8-control.json` (kv 64,625,852,415, draft 34,762,424,319). Recorded:
  `tmp/geometry-fp8-control-rerun-20261217b.json`.
- **Gate limitation kept (not fixed, per task):** `StorageRegion` has no base-offset field, so when the
  int8 program addresses the sca region its reach (side base `pool×16384` + sidecar reach vs region-local
  `pool×1024`) structurally looks OUT_OF_BOUNDS. Honest verdict for the int8 pair remains the recorded
  `refuse:OUT_OF_BOUNDS` expectation in the registry entry; a full int8-program pairing is pending the
  parallel patcher lane — not faked here.

### Compile parity (exact command + result)
`/home/austinsr/loom-0.3.0/.venv/bin/loom-compile <file> --format=vm --config=llm.logits=false --output=tmp/storage-compile-<label>.vmfb`
(via `patch_storage_int8.py` compile_check, timeout 120): **input rc=0, fork rc=0, artifact
`e7580c50abb0873a2101387058d705862cf0dee66bd8f45476e88eba3c01321c` identical for both** — reproduces the
previous lane's reported receipt exactly. Note: the tool CAN compile storage standalone this way, but the
artifact is a 16-byte module identical across contents (proves parse/elaborate rc=0 only); content equality
is proven by the reverse-patch check, and this caveat is now recorded in `records/g3-storage-fork.json`.

### Friction
- Unclear directions: task said "append to REPORT.md or a dated correction record" — no REPORT.md existed in
  the campaign dir; created REPORT.md and merged the update into `records/g3-storage-fork.json` (v1 data kept
  under `fork_v1_pre_B1`).
- Missing tooling: the task named the gate flags but not the invocation root; reconstructed the exact command
  from `lean-kernel/scripts/arena-geometry-check.py --help` + prior receipt records (1 extra lookup, no cost).
- The `loom-compile --format=vm` storage artifact is content-independent (16 bytes, same sha for input and
  fork) — the "compile parity" gate cannot discriminate storage content; documented in g3, real proof is
  reverse-patch + geometry gate.

### Pre-existing findings
- `MASTER-PLAN.md` §5 still prints the literal S2 text (`%sca_pos_bytes 1024`, no geometry hunk) that the
  gate refuses as UNPARSABLE — the plan text itself was never amended after the v1 deviation; doc vs artifact
  contradiction persists (documented in records/g3-storage-fork.json).
- `loom-compile` storage-only `--format=vm` produces a 16-byte artifact identical for any storage content —
  a check that cannot fail on content (now caveated in records/g3-storage-fork.json).
- v1 fork artifact `92a2783c…` was preserved only in `tmp/` (gitignored) by the previous lane; still not a
  committed record (this lane had no git): preserved as `tmp/storage.int8.v1.loom`.
