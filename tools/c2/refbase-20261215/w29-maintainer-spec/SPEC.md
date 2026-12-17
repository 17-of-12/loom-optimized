# W29 maintainer handoff spec — host-side closure of the determinism boundary

Date: 2026-12-17 (UTC). Lane W29-A (implement-qwen4). **No card, no service touched; nothing here
is deployed by this lane.** Updated 2026-12-17 by lane W32-A (architect sign-off follow-up,
W31-C): §0 gains the provenance ask; §1 records the correlator fix (`f764639`) and the post-fix
map hashes; §7 points at the corrected correlator, at the machine-readable expected-moves golden
file (`expected-moves-w25c-golden.json`, emitted by `emit_expected_moves.py` beside this file),
and asks the maintainer's change set for the one shared v1-packet `bin/` script (row 398).
Sources: W28-A master-architect verdict
(`../w28a-architect/REPORT.md`, verdicts A/C/D), W28-C fair-share lane
(`../w28c-fair-share/REPORT.md` + record
`records/w28c-fairsim-20261217T063248Z.json` sha256
`139d4a597355ddffc0ea7b281fcf641a09249ef6fa1eb43c4fbe1af6a3ce15d5` — erratum 2026-12-17: the
record's `inputs.reference_packing_c.pin` field names a path that does not exist; see
`../w28c-fair-share/records/CORRECTIONS.md`; every other field re-verified by W29-C), W27-C audit
(`../w27c-abi-audit/REPORT.md`), W27-B ordered-submission receipts
(`../w27b-ordered-submit/REPORT.md`), W28-B ADMIT mapping (`../w28b-admit-logz/REPORT.md`), and
the boundary document `loom-optimized:docs/DETERMINISM-BOUNDARY-20261217.md`.

Audience: the hrx-system loom-serve maintainer. The campaign closes determinism as a characterized
host-scheduling limitation (W28-A verdict A); the items below are the SDK-side work that would
remove the limitation or make it observable. Order is roughly the architect's; dependencies are
stated.

## 0. Reference-vs-deployed caveat (applies to every item)

All source-level work in this spec was done against the pinned **reference** tree
`inkling:reference/hrx-system/loom/src/loom/serve/service/text/` (Nov-22 snapshot; `packing.c`
sha256 `75f0f1dd65d809b945f5ec5221789bd7ad26c1564511a4a301b7a099b4de525b`, byte-identical to the
W25-C pin — three trees agree, W28-C §9). The deployed binary's provenance is **not proven** to
match that source (W27-C §6: strings + record vocabulary match the casper 0.3.1 checkout, but no
build-id/commit link), and the SDK binary is not rebuildable locally (host checkout stale Nov-22,
W28-A verdict A). The W28-C harness nonetheless reproduces every measured cell (21/21 shared k
cells vs W27-A, W26-A live logs byte-for-byte, W25-C golden lines) — the strongest available
evidence that the reference source models the deployed packer — but **the maintainer must
re-verify each item against the actual SDK build at integration time**.

**Provenance ask (architect handoff, 2026-12-17):** publish a build-id/commit link for the
deployed 0.3.1 binary — one line is enough — so every source-level item above can be re-anchored
to the actual build instead of re-running W27-C's string forensics. The pin home is
`../w25c-abi-v1-surface/sources/PINS.md` (the six host sources against checkout `54b42d1d…`,
`packing.c` = `75f0f1dd…`); a provenance publication should **point at that file** rather than add
another pin copy — the pin already lives there and in the machine-readable
`../w25c-abi-v1-surface/tests/source-pins.sha256`, and inline in this spec and
`docs/DETERMINISM-BOUNDARY-20261217.md` (`lean-kernel:docs/50-OPEN-ITEMS.md` row 399 counts the
copies).

## 1. Confirm ADMIT field emission; fix the placeholder record fields

**Status correction (2026-12-17, W29-A):** the architect's item 1 said "wire dead
`LOOM_SERVICE_TEXT_SPAN`/`epoch` telemetry" after W27-C §3 found zero call sites in the matching
source and a negative live capture. **The "dead telemetry" half is superseded:** the deployed
build *does* emit rich `span` and `epoch` records — W28-B's committed captures hold 6,150 `span`
+ 1,542 `epoch` records in arm A alone (`../w28b-admit-logz/records/w5/scanA/logz/*.stream`,
counted 2026-12-17), with per-span `row/session/kind/position/tokens/select/consumed_tokens` and
per-epoch `scheduler/packing/spans/scheduled_tokens/prefill_tokens/model_ns` — and W28-B used
them as its truncation evidence. W28-B REPORT §2 says it outright: the span/epoch records are
"[emitted by] this build [even] though the 0.3.1 checkout has no call sites" — the reference
tree's zero-call-site finding is a statement about a tree nobody serves, and W27-C's negative
capture was the wrong ring / capture mode (one-shot `GET /logz` snapshot-then-hold vs a
pre-started SSE capture of the model-scoped stream; W28-B PLAN amendments A1–A3 record the
fixes). Per-span planned tokens are therefore already observable on the deployed build — the
auditor sees which row was shorted without fingerprint inference.

What remains of item 1 is the field-wiring half, now sharper:

- The `prepared` records' `session`, `overtake_budget` and `queue_ns` fields are **placeholders**:
  they read 0 on every arm **including the budget-4 ones**, contradicting the `admit` records of
  the same requests (verified against the committed captures 2026-12-17: `admit` carries
  `session` 1–4 and `overtake_budget` 0 on the live deck / 4 on the key-absent variant; `prepared`
  reads 0/0 for both). W28-B §2's "unwired placeholders … or indistinguishable from outside" is
  settled for these three fields.
- `queue_rank` reads 0 in **all 72** `admit` records of all four arms — unwired, or genuinely
  rank 0 at depth 1; indistinguishable from outside (`unsupported`), and no route exposes a
  pending-queue depth. Confirm emission or drop the field.
- Document which of each record's fields are wired (W28-B named six `prepared` fields as "server
  ground truth"; two of them are not).

This is what makes the §7 verification protocol self-certifying (row table measured, not inferred)
and it removes the class of "was it set or defaulted" questions that produced the W27-A deck error
(W28-B §4; the budget question itself is now answered: the key-absent deck ran with budget 4 in
force and behaved identically — the captures, not a deck diff, settle it).

**Verification of the counts above (2026-12-17, W29-C + W30-A):** recounted directly from the
committed captures by two further lanes — `admit.overtake_budget` 0 in 40/40 live-deck records and
4 in 32/32 key-absent-variant records; `admit.overtakes` 0 in 72/72; the `prepared` placeholder
tuple `(session, overtake_budget, queue_ns, queue_rank) = (0,0,0,0)` in 72/72; arm A alone holds
6,150 `span` + 1,542 `epoch` records. W29-C filed the correlator gap (it never parses `admit`)
as investigation `f6428f67-19b9-46dc-94d6-a00382d08b6b` (D2); a dated correction block in
`../w28b-admit-logz/REPORT.md` (originals untouched) supersedes that report's §1 "server ground
truth … 72/72 prepared records" wording (a placeholder reading — the live-deck number is right
only because `admit` agrees) and its §3 "indistinguishable from outside" caveat (answered by the
same captures). `lean-kernel:docs/50-OPEN-ITEMS.md` rows 393/394.

**Correlator gap fixed (2026-12-17, `loom-optimized` commit `f764639`, W29-C D2).**
`tools/c2/refbase-20261215/w28b-admit-logz/bin/w28b-correlate.py` now parses the `admit` event —
the per-round map gains `n_admit` + `admit_records`, each arm gains the admit-budget columns — and
the regenerated map over the committed `records/w5` captures is
`tools/c2/refbase-20261215/w28b-admit-logz/records/w5/w28b-admit-map.json` sha256
`558ce2b3f02a1916ae740736197c6d4ecd081329b425cc7ffa56ec547d213738` and
`tools/c2/refbase-20261215/w28b-admit-logz/records/w5/w28b-admit-map.md` sha256
`a291997d316686931fbe3b86bb2bf5acbcca021ea98259cea672d23718bcfe29` (pre-fix pair: json
`b0ed3ef33b0943f0…` / md `0901726d8e54e710…`; that pair also carried the D3 `.md`/`.json`
mislabel, W29-C). No published behavioural number moves (FIFO 18/18, span-evidence 18/18, fps
unchanged). `docs/DETERMINISM-BOUNDARY-20261217.md` already cites the post-fix pair (§1 item 5,
§8, §4 correction row, W31-B), and
`tools/c2/refbase-20261215/w31b-docpins/check_doc_pins.py --all` verifies the corpus at
PASS=91 FAIL=0 (run 2026-12-17, lane W32-A, after this spec's own edits — W31-B's wiring figure
was PASS=89 before these two claims were added; the count grows with each new claim).

Until the placeholder fields are fixed, per-row admission data must come from the `admit` records
(not `prepared`) plus harness recomputation from the pinned packer (what W27-A/W28-C did).

## 2. Canonical packing `next_row` (~3 lines, `packing.c:50-57`)

W27-A §3.5(3): when every eligible row was admitted in the epoch (no deferral), return
`next_row = 0` instead of "row after the first expanded one", removing the epoch-to-epoch
rotation while leaving the deferral case untouched. **Status note:** this item is *subsumed* by
item 7's patch A, which makes the visit order canonical (`0 … row_count-1`) and therefore makes
`next_row` (= first active row + 1) canonical by construction. Ship item 2 alone only if the
maintainer rejects patch A's visit-order change; the two are alternatives, not additions.

## 3. FIFO row assignment independent of overtake history

Make the `acc_i → row_i` assignment contractual — a function of accept order alone, independent
of the overtake cursor's history — in the row-binding path
(`inkling:reference/hrx-system/loom/src/loom/serve/service/text/session.c:26-52`,
`request_admission.c:361-363`). **Measured status:** the deployed binary already assigns rows
strict FIFO by accept order on the live deck (18/18 rounds, both decks; `admit.overtake_budget` 0
in 40/40 live-deck records and 4 in 32/32 key-absent-variant records, `admit.overtakes` 0 in
72/72 — recounted 2026-12-17 from the committed captures; W28-B §2's "`overtake_budget: 0` in
72/72 records" reads the `prepared` placeholder and its correction block supersedes it —
`tested`), and the live deck sets `"admission_overtakes": 0` (line 21
of deck sha256 `7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e`). This item is
therefore about making the binary's FIFO property independent of deck configuration and
overtake history — hardening, not a behavior change on the current production deck. (Source
facts: default is `rows`,
`inkling:reference/hrx-system/loom/src/loom/serve/server/configuration.c:291`; a non-zero budget
head-skips, `admission.c:9-16`. Head-skip was never observed on the deployed binary; W28-B §3-§4.)

## 4. Optional: explicit batch-submit protocol

An explicit multi-session submission endpoint so the row table is *supplied* rather than raced
(W27-A §3.5(4)). Biggest change of the seven; only worth it if the product surface is genuinely
batched agents. The client-side stagger (W27-B B1/B2) already achieves determinism for the
current chat surface at zero SDK cost — see the boundary document §5.

## 5. Patcher PINS path-keying weakness (fail-closed fix)

The W25-C patcher `loom-optimized:tools/c2/refbase-20261215/w25c-abi-v1-surface/patch/patch_abi_surface.py`
(sha256 `5f5e7922da8a6f2610eb0f8c213c751120c76135de9b0650c2d1c6107819e640`): its
`PINS` is keyed by the literal default path `sources/control.loom` (lines 35-38, 93-96). Invoking
the patcher with any other SRC path **silently skips the content pin** (anchor + marker guards
still apply, so a modified file at a different path would be patched unpinned — W27-C §2, named).
Fix: key the pin by content hash (or canonicalized path) and fail closed on mismatch. Until
fixed: mandate default-path invocation plus an independent sha preflight (the W27-C run-sheet
pattern).

## 6. `--print-effective-config`

Render the *effective* text-service configuration — every deck field with defaults applied, not
just written keys — or serve it (e.g. a `/v1/config` read). There is currently no way to list
"what knobs exist / what is in force" without reading
`inkling:reference/hrx-system/loom/src/loom/serve/server/configuration.c`, and deck diffs that
show written keys only let two "deck-identical" arms differ in the one field that sets the row
table (W27-A Friction; the W27-A→W28-B deck error is the worked example).

## 7. Ship fair-share packing patch A, with the verification protocol

**The patch.** `loom-optimized:tools/c2/refbase-20261215/w28c-fair-share/patch/packing.c.patch`
(sha256 `a38d5456a5903a7554f8247b71234b1a0488161c6420863f43b7f984023f2958`; git-format, applies
clean to the pinned `packing.c` — verified `patch -p1 --dry-run`, and
`work/packing_proposed.c` sha256
`2664f17756d6b91c0f182491ac013158e21860039c3eda3533978d4d492fc9da` *is* the patched file). Two
behavioral changes, both inside the pure function; signature, `spans` layout and every other plan
field untouched:

1. **Visit order: rotation → canonical** (`0 … row_count-1`), so the admitted set is a function
   of the ready table alone;
2. **Expansion: sequential pour → equal shares** — `base = token_capacity / n`, `rem =
   token_capacity % n` over the **n active** rows, first `rem` rows take `base+1`, each capped at
   its ready length and `chunk_size`, capped rows release their share to the next row that can
   take it; unspent remainder defers to the next epoch. `row_scale` becomes *derived*, not
   configured (W28-C §6) — no new knob for a deck to get wrong.

**Evidence (37-cell simulation, record sha above; machine-readable
`../w28c-fair-share/tests/fairsim-output.txt`):**

- k>1 (order-dependent) in **20** cells with the deployed packer → **0** with patch A. Variant B
  (expansion-only, cursor kept) reaches 0 in only 35/37 — the two span-limited `rows8 … span4`
  cells stay k=8 under B because the choice of *which* rows get spans is itself the rotation.
- **Epoch-count invariance:** `ref_epochs == prop_epochs` in all 37 cells and in all 600 sweep
  tables — the patch changes *who* is served per epoch, not how much capacity exists, so
  epoch-budget-based behavior (and throughput at the epoch level) is neutral by construction.
- **v1 packet, first epoch: unchanged** in all 20 k>1 cells (same `granted`, same `ordinal`,
  `padding` 0). Continuation epochs: A emits `(4,4)`-shaped plans — a valid v1 kind **only once
  the encoder accepts the derived span count** (W28-C §7; the unpatched control.loom rejects
  `(4,4)` — one of W25-C's two silent-remap cases, its "patch #2" dependency). **Dependency
  note:** this encoder-side acceptance is a separate thing from the W25-C §5-§7 ABI-surface patch,
  which is a non-goal below; the maintainer must not conflate them.
- **Golden-suite cost, measured:** W25-C's suite passes 100 % against the reference packer; patch
  A costs **8** golden rows (T1 shape ×4 + T1 `next_row` ×3 + T4), variant B costs 5. Re-derivations
  spelled out in W28-C §8 (T1 → `(1024,1024,1024,1024)` t=4096 all cursors; T2/T3/T5/T6 and the
  15 campaign arm triples byte-identical under both).
- Catalog health: `ref_miss / prop_miss / bal_miss = 0` across the 600-table sweep; no new
  catalog misses. Padding-plan counts in the 800-case property suite: reference 391, patch A 573
  (captured suite outputs `../w28c-fair-share/tests/w25c-suite-with-*.txt`). **Flag:** W28-C §7's
  prose says the padded-plan count "falls 391 → 573 … in the direction of correctness", but its
  own captured outputs show the count *rising*; the direction claim does not match the artifact
  and the maintainer should adjudicate it at integration (the invariant and miss counts are the
  load-bearing facts, and they are clean).
- Cross-checks: 21/21 shared k cells agree with W27-A's published table; W26-A live logs D/D2/E
  reproduced byte-for-byte; W25-C golden v1 lines reproduced by the harness port (W28-C §9).

**Verification protocol (W27-B-style, pre-register before the window):**

- Arms: 4×1025 (rows4), 4×1028 (rows4), 2×2049 (rows2), 4×33,390 (rows4 — the W19-C geometry).
  Concurrent 4-session (or 2-session for the rows2 arm), T=0 seed 7, fresh restart per round,
  N ≥ 6 rounds per arm; cut texts pinned and re-verified exact before their arms (W27-B pattern).
- Fingerprint: session-sorted tuple of `sha256(content + NUL + reasoning)`
  (`w22a_fp_table.py`, pin `e82ad37c…`).
- **Pass:** 1 fingerprint family per arm under concurrency. Pre-patch controls must fan out on the
  same arms (measured on the overrun geometries: 4 families on 4×1025 in W22-A, 3 in W27-B's window,
  3 on 4×1028 in W25-A — per-window re-derivation required, repertoires are not stable across
  windows).
- Secondary checks per arm: epoch count identical to the pre-patch control (invariance above);
  no session receives a distinct grant (read the row table + per-span grants from ADMIT/span
  records instead of inferring — the corrected correlator
  `../w28b-admit-logz/bin/w28b-correlate.py` parses the `admit` event since commit `f764639`, and
  its regenerated map is `../w28b-admit-logz/records/w5/w28b-admit-map.{json,md}`; post-fix
  hashes in §1); truncated-family shas expected to change (the plan
  shape changes 1025→1024 by design) — record the new families, do not compare to old shas.
- Perf A/B: same deck, same cuts, pre/post patch; **expected neutral** on epoch-count grounds
  (37/37 + 600/600 invariant), but W28-C measured offline simulation only — take tok/s and TTFT
  receipts in the window (W27-B window pattern: preflight, one service per device, restore +
  independent read-back).
- Deck: run on the live production deck (`7581042b…`) as-is; no deck change is part of this item.

**Ship together with:** item 1's field fixes (the packer no longer encodes who held which row;
the `admit`/`span` records already carry it on the deployed build, but the `prepared` placeholders
must stop contradicting them), the encoder-side `(4,4)` acceptance dependency above, and **one
shared `bin/` script deriving a v1 packet from a packing plan**
(`lean-kernel:docs/50-OPEN-ITEMS.md` row 398: three derivations exist — W25-C's `abi_v1.loom`
golden, W26-A's live `v1[...]` annotator, W28-C's C++ port in `work/fairsim.cc` — and none is
callable from the others; W28-C Friction 3 asks for one script in `bin/`; this change set is where
it lands, and the §7 verification protocol consumes it).

**Ship-together caveat (added 2026-12-17, W29-C/W30-A; `lean-kernel:docs/50-OPEN-ITEMS.md` row
397):** patch A **cannot ship alone**. (1) Its continuation plans (`(4,4)` at 4×1025, `(16,4)` at
4×1028) are representable only once `control.loom` accepts the derived span count — W25-C's
control.loom **patch #2** — and the unpatched control.loom rejects/remaps `(4,4)` silently (one of
W25-C's two silent-remap cases). (2) The golden suite that would gate it **fails on the intended
fix**: W25-C's suite passes 0 FAIL against the reference packer, **8** against patch A, **5**
against variant B (captured in
`../w28c-fair-share/tests/w25c-suite-with-{reference,proposed,variant-b}-packing.txt`; the 8 =
T1 shape ×4 + T1 `next_row` ×3 + T4) — every moved line is an intended change. The re-derivation
is prose in W28-C §8 **and, since 2026-12-17 (lane W32-A), a machine-readable golden file beside
this spec**: `expected-moves-w25c-golden.json` (emitted by `emit_expected_moves.py` in this
directory; derivable offline from the two captured suite outputs — their sha256s are bound in the
file — and re-verified by `python3
tools/c2/refbase-20261215/w29-maintainer-spec/emit_expected_moves.py --check`; every run asserts
the 8 lines byte-identical to W28-C §8's verbatim block and the two known non-FAIL deltas).
Running the suite as-is still reads a correct patch as a regression unless the golden set is
applied: treat the suite's rc as a regression signal only for lines **outside** that set. (The full W25-C ABI-surface patch remains the §8 non-goal;
the dependency here is the encoder-side acceptance only, per the dependency note above.)

## 8. Non-goals (named by the architect, W28-A verdicts A/C — do not relitigate locally)

- **No local SDK rebuild.** The deployed binary is not rebuildable from the host checkout (stale
  Nov-22 snapshot); any local "fix" would be unverifiable against the deployed artifact.
- **No `prefill_capacity` 8192 production adoption.** It moves the boundary (receipts: W27-B C1/C2)
  but re-baselines numerics and memory; explicitly ruled out as a production change.
- **Do not deploy the W25-C ABI patch** (`w25c-abi-v1-surface/patch/control.loom.patched`, sha256
  `56c8c7bad34fa527d0eeed8fef3c23b8e2bf0eb42f34cd940a8a7b5ffcb6ed7f`): its readback channel is
  refuted as written (W27-C §3/§5 — no observer of control_state exists; design C `unsupported`),
  and deployment is a named non-goal. The patch file remains valid *staging evidence* for item 5's
  PINS discussion only.
- No M2 reference-rule adoption; no gdb-class operator tooling on the live service; no further
  c4_steady reps; no draft>0 relitigation (W28-A verdict C).

## 9. Acceptance checklist for the maintainer

1. §1 telemetry: `span`/`epoch` records confirmed emitted on the integrated SDK build (they are
   live on the deployed 0.3.1 build — W28-B captures); `prepared` placeholder fields fixed or
   removed; `queue_rank` emission confirmed; verified by a live `/logz/stream` capture during a
   4×1025 concurrent round.
2. §7 patch A: integrated against the real SDK source; 37-cell k table re-run on the integrated
   tree (k=1 everywhere); golden re-derivations applied (W28-C §8; machine-readable golden:
   `expected-moves-w25c-golden.json` beside this file, emitted and re-verified by
   `emit_expected_moves.py`); verification protocol arms all
   at 1 fingerprint; perf A/B within noise. The control.loom patch #2 dependency (or equivalent
   encoder-side `(4,4)` acceptance) **and the one shared v1-packet `bin/` script** (row 398) land
   in the **same change set** (row 397), and the golden
   suite is run knowing it fails 8 rows on the intended patch (0/8/5 ref/A/B) — its rc is
   meaningful only for lines outside the golden set.
3. §5 patcher: content-hash-keyed PINS, negative test (modified file at a non-default path) fails
   closed.
4. §6: `--print-effective-config` (or equivalent) renders the live deck's effective values,
   including `admission_overtakes`.
5. Items 2/3/4: only if the maintainer's design review prefers them over patch A / the batch
   protocol; each carries its measured status above.

## Friction (lane W29-A)

- W28-C §7's "falls 391 → 573" direction claim contradicts its own captured suite outputs (count
  rises); flagged in §7 above rather than silently corrected — the original report is untouched.
- The ADMIT literal-field zeros (W28-B §2) make item 1 partly self-referential: the fix's success
  criterion is readable only after the fix ships.
- No tool in the tree derives a v1 packet from a packing plan (third copy of the formula now
  exists — W28-C Friction 3); the verification protocol in §7 would benefit from one script in
  `bin/`. *(W32-A: the ask now sits in §7's ship-together list and checklist item 2 —
  `lean-kernel:docs/50-OPEN-ITEMS.md` row 398 — same change set as patch A.)*