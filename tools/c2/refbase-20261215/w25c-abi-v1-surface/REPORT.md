# W25-C: v1 epoch-ABI surface — (requested, granted, padding) per epoch

Investigation 7ff45132-abcd-40cb-8716-d8bbefd3139c.
Lane: `tools/c2/refbase-20261215/w25c-abi-v1-surface/`.
Date: 2026-12-17 (UTC). Status: tests + patch candidate complete, deploy pending operator window.

## 1. The issue

The deployed text path admits each submission to a closed power-of-two catalog
(`sources/abi_v1.loom`, functions `@level/@row_begin/@capacity/@catalog/@packet/@packets`).
A 4100-token / 4-span workload runs a (4096,4) stage (ordinal 80, records 4096) plus a
(4,1) stub epoch; the host passes `records` as the packet capacity operand of
`@encode_epoch`. Nothing records the (requested, granted, padding) triple, so the
campaign determinism fingerprint window (per-session text-hash set,
`w6b-determinism/REPORT.md:181-183`) cannot distinguish runs that carried different
implicit padding. W25-B's minimal fix: surface the triple per epoch and put it in the
fingerprint window.

## 2. Where the truth lives (supersedes W25-B citations)

- The catalog is NOT in llm.loom 534f6e73, control.loom ebe653e0, prepare.loom,
  service.loom, or storage.loom (zero occurrences of the relevant symbols in all five).
- It IS `serve/service/text/abi_v1.loom` in the casper hrx-system 0.3.1 checkout
  (`/home/austinsr/build/hrx-system`, commit 54b42d1d), JIT-compiled from embedded data
  by `abi_v1.c` (service roots `catalog`/`packets`). Call chain: `model.c:1408-1415`
  (`model->source.v1`) → `loom_serve_text_v1_select_packets` → `@encode_epoch`
  (`control.c:217` binds `IREE_SVL(encode_epoch)`; `model.c:1498` calls it).
- The epoch's token total is produced by `packing.c loom_serve_pack_spans`, which is
  generic (no power-of-two logic) and always returns `plan.token_count <= token_capacity`
  (live deck `token_capacity = prefill_capacity = 4096`). So the v1 stage is always
  representable and padding = granted - requested >= 0 **for every plan the packer can
  produce**; negative padding can only appear if a future packer writes raw sums.
- The 24 golden cases W25-B's REPORT attributed to `regime.py` live in
  `w25b-c1-contract/audit.py` (lines 36-75, verified 24/24 vs emitted C); the 12 limit
  values were not recorded anywhere in that lane, so they are re-derived here and pinned
  in the Loom golden module instead.

### Divergence found (2026-12-17, C golden plans vs W25-B observation)

`packing.c` (reference 0.3.1) with `minimum_count = 1025` (prompt rows) admits 3 of the
4 rows (3075 tokens) and defers row 4 — that is the shape W25-B observed as "3 rows /
3075 + deferred". The deployed path fills to capacity (4096, row 3 capped at 1021,
continuation 4), matching measured A4 continuation=16. Conclusion: the deployed serve
binary was built from a different SDK source than the casper 0.3.1 checkout. Tests here
pin both behaviors explicitly (T2 = reference semantics, T1/T4 = deployed fill-to-capacity).

### RETIRED 2026-12-18 — the divergence above was a test-input error (W27-A §1.5)

Investigation `67159280-7e11-4b11-b396-d96475da49fd` closed the conclusion. W27-A traced
the caller and verified it in the reference checkout @ `54b42d1d` (`service.c:402-404`,
`loom_serve_text_prepare_ready`): a PREFILL (prompt) row's ready span is
`{input.count - input.offset, 1}` — **`minimum_count` is 1 for prompt rows**; only drafted
DECODE rows carry `minimum_count = width` (`service.c:405-417`, `{width, width}`). The
`minimum_count = 1025` input used in the claim above is one the deployed prompt path never
produces. Probing this lane's own pinned `packing.c` (sha256 `75f0f1dd65d809b945f5ec5221789bd7ad26c1564511a4a301b7a099b4de525b`)
with the deployed input `{1025, 1} x 4` at `token_capacity 4096`, `span_capacity 4`,
`chunk_size 4096` yields `{1025,1025,1025,1021}`, `t = 4096`, `deferred = 0` for **every
cursor 0-3** (the shortened row rotates with the cursor), plus the `(4,1)` continuation
epoch for the 4-token remainder — exactly the deployed shape W22-A/W25-A/W26-A measured
(W27-A `records/packprobe-all-cursors.txt`; independently re-probed in this lane 2026-12-18
while correcting this report). **There is no reference-vs-deployed packer divergence; the
deployed binary's packing source IS the casper 0.3.1 checkout.** The "3 rows / 3075 +
deferred" shape is a genuine packer answer, but for the `minimum_count = full-row` (decode)
input. The test suite now pins both inputs with their true provenance: T1 = prompt rows,
`minimum_count = 1`, the deployed input, asserted for every cursor; T2 = drafted-decode
row shape, `minimum_count = full row`.

## 3. Verified semantics (all numbers below were executed, not derived on paper)

Loom golden module (`tests/abi_v1_golden.loom`, 19 cases, driven through the real
JIT-compiled program by `loom-test`):

| limit | catalog rows | catalog count | spot entries |
|---|---|---|---|
| 1 | 1 | 1 | (1,1) |
| 2 | 3 | 3 | (1,1),(2,2) |
| 3 | 3 | 6 | (2,2) cap-capped |
| 4 | 3 | 6 |  |
| 5 | 5 | 10 | (4,4)=40, (5,5)=10 |
| 7 | 5 | 10 |  |
| 13 | 5 | 15 | (8,4)=8, (13,13)=15 (SDK golden) |
| 16 | 5 | 15 |  |
| 17 | 7 | 21 | (16,16)=17, (17,17)=20 |
| 100 | 9 | 36 |  |
| 1024 | 11 | 66 |  |
| 4096 | 13 | 91 | (1,1)=0, (1024,1024)=57, (4096,4)=80 |

Production-shaped triples (limit 4096; identical expected values asserted in the C
mirror, `tests/packing_split_test.cc`):

| shape | ordinal | granted | padding |
|---|---|---|---|
| (4096,4) 4100-first, A4-first, N2-first | 80 | 4096 | 0 |
| (4,1) 4100-stub | 3 | 4 | 0 |
| (16,4) A4-continuation | 12 | 16 | 0 |
| (2,1) N2-stub | 1 | 2 | 0 |
| (4092,4) | 80 | 4096 | 4 |
| (4094,4) | 80 | 4096 | 2 |
| (4095,4) | 80 | 4096 | 1 |
| (3000,4) | 80 | 4096 | 1096 |
| (1025,4) | 68 | 2048 | 1023 |
| (3,1) | 3 | 4 | 1 |
| (5,2) | 7 | 8 | 3 |
| (4098,2) raw total | 92 | 4096 | **overflow (granted < requested)** |
| (7,16) spans > tokens | 10 | 8 | stage (16,1) but only 8 records |

Two of these corrected hand-derivation errors caught by running the real program:
`level(4098) = bit_width(4097) = 13` (ordinal 92, not 79 — the limit-capped row k=13 is
part of the 91-entry catalog), and `level(8) = 3` so (7,8) maps cleanly to (8,8); the
real silent-remap case is (7,16) → ordinal 10 → stage (16,1) with records 8 (records
come from the token level, ordinal from the span level).

Property sweep (C, 800 deterministic plans at caps 16/4096 against the real
`packing.c`): all invariants held — `token_count <= token_capacity`, span bounds,
sum = token_count, catalog representability (0 misses), 391 plans carried positive
implicit padding.

SDK's own `abi_v1_test.loom` (2 cases, 13 expectations) also passes against the same
program (gate 3).

## 4. Gates (all green, `tests/run_all.sh`, exit 0)

1. `sources/` sha256 pins (`tests/source-pins.sha256`).
2. `loom-test` golden module: 19/19 cases, 0 failed samples.
3. `loom-test` SDK cases: 2/2.
4. C golden plans (T1-T6) + arm triples + 800-case property sweep on the real
   `packing.c` (compiled with the `tests/shim/iree/base/api.h` shim).
5. `loom-check --mode=verify` (parse + verify) on pristine AND patched control.loom.

Negative controls (both caught): corrupted golden expectation → 1 failing case
(EXPECT/001); corrupted C expectation → 1 FAIL. The suite is a real gate, not a ritual.

Runner note: raw ELF tools on this Debian 12 host need the vendored-loader bridge
(`/home/austinsr/loom/glibc/ld-linux-x86-64.so.2 --library-path glibc:venv-bin <tool>`);
`loom-check` takes `.loom-test` files with `// RUN: <mode>` (bare mode word, no `%s`).

## 5. The patch (`patch/patch_abi_surface.py` → `patch/control.loom.patched`)

`control.loom.patched` sha256 `56c8c7ba` (sidecar `.sha256`), +27 lines, single insertion
after the draft-gate flag store at [1676] in `@encode_epoch` (line 4078 of the source):

- [1680] first_requested — sum of `plan[s][0]` over `s in [0, first_count)`
- [1684] first_granted — `%first_packet_capacity`
- [1688] first_padding — signed `granted - requested` (negative = catalog overflow)
- [1692] next_requested — sum over the continuation cohort
- [1696] next_granted — `%next_packet_capacity`

Why [1680,1700): full constant-offset sweep of both programs — control.loom's
control_state constant offsets are {0,1,2,8,12,16,36,64,88,128,640,1152,1664,1672,
1676,1700,2048}; llm.loom uses no offsets in [1600,2100). [1676,1680) is the
draft-gate flag, [1700,1828) the gate table built by prepare.loom.

Properties: host plan untouched (the gate rewrites device rows, not plan rows); `@encode_epoch`
signature unchanged (control.c binding unaffected); no host rebuild; syntax copied from
existing patterns in the same file (scf.for-with-accumulator, view.store, index.assume).
Patcher is fail-closed: pinned source sha, unique anchor, marker guard, deterministic
output (re-run reproduces byte-identical artifact; re-pointing it at a patched file is
refused).

Verified: `loom-check --mode=verify` passes on the patched file (SDK 0.3.0 local venv).
Caveat: production programs build against SDK 0.3.1; the local wheel is 0.3.0. All
inserted syntax already occurs in the source file, so the risk is confined to verifier
drift between 0.3.0 and 0.3.1 — the deploy step should re-run `run_all.sh` gate 5 from a
0.3.1 toolchain (or a first-request probe of the live service) before trusting it.

## 6. Fingerprint window integration (harness-side)

The fingerprint window is the w6b-determinism harness's per-session text-hash set, not an
SDK concept. With the patch deployed, the determinism harness reads [1680,1700) after
each epoch via the same hal.buffer readback the pending 3-arm window already plans for
[1676] and [1700][4], and folds the 5-word record into the per-run fingerprint. Runs
with different padding then hash apart instead of silently comparing as identical.

### Readback channel — REFUTED 2026-12-17 (W27-C audit; correction block filed by lane W29-A)

The §6 mechanism above ("via the same hal.buffer readback the pending 3-arm window already plans
for") and the §7 step-3 readback are **refuted as written** by the W27-C audit
(`../w27c-abi-audit/REPORT.md` §3, §5; verdict statuses pasted there): the claimed channel does
not exist. The proposal chain ends at W16-C REPORT §6 — an unexecuted proposal with no window
record — and the mechanism class is wrong anyway: `control_state` is **host memory** inside
loom-serve, not a device `hal.buffer`. Verified absence: no SDK debug/export/introspection API
for control_state (grep of the serve tree: 0 hits); no HTTP route, log line, or capture channel
carries it (`capture.c` copies **device** residual ranges; `/v1/observe` is a request-completion
WebSocket). W27-C also recorded that the deployed build emits **no** per-span/epoch records (zero
call sites outside telemetry.c/h in the matching source; its live capture negative over 83 batches
/ 4 active requests). **That half is superseded** (2026-12-17, W29-A): W28-B's committed captures
show the deployed build *does* emit them — 6,150 `span` + 1,542 `epoch` records in arm A alone
(`../w28b-admit-logz/records/w5/scanA/logz/*.stream`, counted this session) — and W28-B REPORT
§2 says so: the span/epoch records are emitted by "this build [even] though the 0.3.1 checkout
has no call sites". W27-C's negative was the wrong ring / capture mode (one-shot `GET /logz`
snapshot-then-hold vs a pre-started SSE capture of the model-scoped stream; W28-B PLAN amendments
A1–A3 record the fixes). What survives of W27-C §3 untouched is the load-bearing half for this
correction block: no channel anywhere reads `control_state` — the span/epoch records carry the
packer's plan (row/session/kind/position/tokens), not control_state words — so the [1680,1700)
fields the W25-C patch writes still have no observer.
Verdict table (W27-C §5): "W25-C §6/§7 readback channel exists — **refuted**"; "design C (patch
deploy + field readback) — **unsupported**, blocked pending SDK wiring". Only gdb-attach-class
operator tooling could read the fields (freezes all threads; not recommended on a live service).

What survives: the **patch itself** (W27-C §2 — byte-identical rerun `56c8c7ba…`, 5 gates + 2
negative controls pass, [1680,1700) free across both production sources). What dies is the
**observation plan**: per-epoch (requested, granted, padding) has no window-grade channel with
the patch or without it. What the deployed service does expose is `/logz` epoch-level aggregates
(`epoch_tokens` vs requested proves truncation happened, not which span shorted); per-span data
remains indirect (W26-A logit-row split, W27-B fingerprints), or harness-side recomputation from
ADMIT records + the pinned packer (W27-A REPORT §3.1 — the route W27-A/W28-C actually used).
Deploy of `control.loom.patched` is a named non-goal of the 2026-12-17 master-architect verdict
(`../w28a-architect/REPORT.md` verdict C); see also `../w29-maintainer-spec/SPEC.md` §8.

## 7. Deploy plan (pending operator approval — live service)

Rides the pending 3-arm maintenance window as a control.loom text swap:
1. Re-verify pins + gate 5 from a 0.3.1 toolchain.
2. `control.loom` → `patch/control.loom.patched` (atomic mv, precedent
   `bin/deploy_w10a.sh`), service restart loom-serve-gfx12.
3. One 2K probe: expect service healthy; read back [1680,1700) and confirm
   first_granted == 4096, first_padding >= 0 for the probe's rows.
4. Rollback: restore `sources/control.loom` (ebe653e0), restart.

## 8. Lane inventory

- `sources/` — evidence copies with sha256 pins (PINS.md): abi_v1.loom/.h/.c,
  abi_v1_test.loom, packing.c/.h (casper 0.3.1 checkout), control.loom + prepare.loom
  (production pins, pins-index-20261216.json).
- `tests/abi_v1_golden.loom` — 19 check.cases (the W25-B "regime.py golden table" seed,
  re-derived and executed).
- `tests/packing_split_test.cc` + `tests/shim/` — C mirror + real packing.c tests.
- `tests/run_all.sh` — the 5-gate runner; per-run logs + JSON summary in `records/`.
- `patch/patch_abi_surface.py` + `patch/control.loom.patched` (+`.sha256`).
- `records/w25c-abi-test-*.json` — latest: all gates pass.

## 9. Open items / escalations

- Deploy approval for the control.loom swap (section 7) — operator decision.
- 0.3.1 verifier confirmation (section 5 caveat) — needs a 0.3.1 toolchain or the live
  probe.
- CLOSED 2026-12-18: the "reference-vs-deployed packer divergence" (section 2) was a
  test-input error, not a source divergence — retired per W27-A §1.5 (investigation
  `67159280-7e11-4b11-b396-d96475da49fd`). Deployed prompt rows carry `minimum_count = 1`
  (`service.c:402-404`); with that input the casper 0.3.1 `packing.c` reproduces the
  deployed shape exactly (see the RETIRED block in section 2 and the corrected T1/T2 in
  `tests/packing_split_test.cc`). Any future C-side guard must be written against the
  deployed input (prompt rows `minimum_count = 1`), not against the `minimum_count =
  full-row` shape.
- Suggested next lane: wire the [1680,1700) readback into the w6b harness fingerprint
  (harness-side change, no program work).
- SUPERSEDED 2026-12-17 (lane W29-A, W27-C audit): the "wire the [1680,1700) readback" item above
  is not executable as written — no observer of control_state exists on the deployed build or in
  the SDK source (see the correction block under §6 and `../w27c-abi-audit/REPORT.md` §3/§5). The
  harness-side route to per-epoch grants is recomputation from `/logz` ADMIT records + the pinned
  packer (W27-A REPORT §3.1), which is what W27-A and W28-C did; the SDK-side wiring is maintainer
  item 1 in `../w29-maintainer-spec/SPEC.md`.
