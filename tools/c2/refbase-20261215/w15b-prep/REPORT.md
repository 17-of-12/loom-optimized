# W15-B report — Lane 1 prep: tool_call corpus past 4,090 tokens + records-row capture patch for 534f6e73

Date 2026-12-16 · lane `tools/c2/refbase-20261215/w15b-prep/` · host legion (NFS tree) ·
**no card window, no service touched, nothing committed** (the controller commits; everything this
lane produced is listed in `evidence/` and uncommitted in the shared tree).

---

## Corpus

Task item 1: the `tool_call` group was blocked at every registered depth ≥ 4,090 (the registered
corpus was 1,099 tokens — W10-B open item A-2). Delivered:

| | |
|---|---|
| builder | `corpora/build_tool_call_corpus.py` (`b76fdb6c3c8035db93b1b9493ad373a5321ccd318211eb464d377b83325c9d51`) — deterministic: literal text, no RNG, no external fetch; a 16-function tool vocabulary, two single-turn traces per function (32 traces: definitions + calls + results), byte-stable on re-run |
| corpus | `corpora/tool_call_long.json` (`88328cc07091f4cf9fcc9f912a7d6f592c676aa422ca82090016530c3e8c512e`), 33 339 B / 26 430 chars / **8 574 estimated tokens** |
| registration | written through the harness's own path (`l2battery.py --write-cells`), not hand-edited: `w8c-l2-harness/cells.json` `prompt_groups.tool_call` now holds **both** the new 8 574-token corpus and the existing 1 099-token canary corpus (the registry supports several per group, so the short one stays as the sub-1K stratum instead of being replaced) |
| derived docs | `w10b-l2-fixes/L2-PREREG-AMENDMENT-A2A6.md` and `w9c-canary-l2/L2-PREREG-AMENDMENT-canary.md` regenerated from the registration |

Unblocks (from `cells.json`'s own cell depths): **L2.2** (4090/4096/4097/4100) and **L2.3** (8183).
Still blocked on this group: L2.4 (15 990), L2.5 (31 996), L2.6 (179 996) — 8 574 estimated tokens
is the minimum that clears L2.3, not enough for the deep cells.

## Capture patch

Task item 2: a scripted, fail-closed patcher that turns the deployed monolith into the
**origins-tap** package — the W11-B tap kit (magic header, slot-0 residual tail, fail-closed gate,
`@capture_epoch` residual ranges) pointed at the *records row* instead of the expert ids.

`bin/patch_origins_tap.py` (`27fdc7f1…`) — pins all four bases by sha256 before writing anything,
every insertion is an exact-anchor replacement (`FAIL-CLOSED` if an anchor's occurrence count is
not the expected one), and `--check` re-renders and refuses if an artifact drifted from its builder
(the `mkw14b.py` habit). Inputs → outputs:

| base (pinned) | output | output sha256 |
|---|---|---|
| `llm` `534f6e73…` (`w8a-combined/build/casper-deployed.w8a-combined.loom`) | `work/llm.origins-tap.loom` | `529a9fb580c9d86d9e48f8f3c5236e71fd53e024b88e88d8f0069a6006431b01` |
| `storage` `5133094f…` (trap-42 pin, `w10a-deploy/evidence/preflight-inputs/`) | `work/storage.origins-tap.loom` | `13aa06568ec7f056ac92fcd823b3d87188d2fc64ff971c702794ea3c450a2e4a` |
| `prepare` `3a111c8a…` (`tools/c2/apu-profile-20261202/pkg/prepare.loom`) | `work/prepare.origins-tap.loom` | `e4d7e9b58238931efb03769493e42ae281706dda9e749b382d2d5773ccbfa5c6` |
| `control` `ebe653e0…` (`w10a-deploy/evidence/preflight-inputs/control.loom`) | `work/control.origins-tap.loom` | `f54a14dfb022b7bbc9136f734ef0651215e9db79c775a607d1cb941dc3f0a3fb` |

What the patch adds:

* **llm.loom** — `config.def @llm.origins_tap = true` + `@llm.origins_tap_tail`;
  `kernel.def export("g_ink_origins_tap")`; **one** `kernel.launch` at the head of `@llm_advance`
  (`@llm_verify` untouched — the deck is draft0). The kernel is one work-item per span (128 ≥ the
  deck's 48): for each span the device packet marks live it takes `(row, start)` through
  `@g_gdn_span` — the program's own packet reader, so no packet offset is re-invented — reads the
  record with the very view `@g_gdn_slots` uses (`view<5xi64>`, 40 B row), and writes a 64 B row
  `magic|span|row|start|records[0..3]` at `tail + span*64`. Spans that are not live write nothing,
  so their rows stay stale and the host rejects them on the magic word (the W11-B `t <= 4` gate's
  equivalent).
  On the row width the task's two hints disagree ("records `[0..3]` per row, e.g. 32 B rows; check
  actual row stride from `storage.loom`"): the stride is not in `storage.loom`, the *program's* row
  is 40 B (`view<5xi64>`, `:18016`), the *host's* record is 32 B / 4 words (`model.c:1149`). The
  patch reuses the program's reader and dumps words 0..3 — it adds no second opinion on the
  discrepancy W14-B A1 Friction 1 already owns.
* **storage.loom** — slot 0 extended by **65 536 B** (1 024 dump rows; the deck needs 48 =
  3 072 B) **unconditionally**, no new allocation id and no new `buffer.alloca<global>`, so trap 52
  is structurally avoided. Unconditional because a `config` gate in `storage.loom` reads false at
  materialize time (KL-CAPTURE-NOTES §1).
* **prepare.loom** — `config.decl`s + the `llm.origins_tap_tail` rodata key + per-stage
  `config_i64(llm.origins_tap_tail) = max(maximum × 36864, span_capacity × 4)`.
* **control.loom** — `config.decl @llm.origins_tap`; `@capture_epoch` rewritten so each span's
  residual range is the 64 B dump row (that is what makes the dump host-readable); and the
  kl-patch-seq **h5** block (`@prepare_request` + the SELECT/"wanted" arming) carried over from
  the W11-B package — the deployed `control.loom` has no `@prepare_request`, so the sequence
  service has no ABI entry point without it.

`@@llm_verify` check is enforced mechanically, not just claimed: `bin/trap52_check.py` refuses if
the tap launch is not strictly inside `@llm_advance`.

## Verification

*Compiles (gfx1201, SDK 0.3.0 `/home/austinsr/loom-0.3.0`), `bin/compile_all.sh`, all six invocations
in one run:*

| root | source | result |
|---|---|---|
| `g_ink_origins_tap` (new) | patched | exit 0, hsaco `15e00e02734fa1105a3dc961e45dd534e57034b608437cf3e8d6114a234ab4e9`, 9 184 B |
| `g_ink_copy_buf` | pinned base | exit 0, `9a3b0542ee23bb10f2698b40fdfd184a2d24b3507a809320600351bfb4b4a90b` |
| `g_ink_copy_buf` | patched | **byte-identical** to the base compile (same sha) |
| `g_ink_moe_topk` | pinned base | exit 0, `e3f91e2d1a481c94edc50af9443a149f688c41fd8b488152fcf1e06f836ee2b3` |
| `g_ink_moe_topk` | patched | **byte-identical** to the base compile (same sha) |
| unrooted | patched | exit 1 `error [COMPILE/REQUEST]: unrooted module has mixed default entry categories; select roots explicitly`, **0 STRUCTURE errors** — the documented expected rejection for any multi-entry file |

`g_ink_copy_buf` is the kernel the new kernel definition was inserted above and `g_ink_moe_topk` the
kernel whose command body grew; both compiling byte-identically is the proof the patch adds no code
inside existing kernels (the W11-B parity pattern).

*Emulator (`run_bridge.sh`, `QUAL=/home/austinsr/rocjitsu-venus`, preset gfx1201_r9700):* **7/7 runs
rc=0, 7/7 outputs byte-exact** against the generated references (`bin/run_emu.sh`,
`bin/verify_fixtures.py`, references in `work/expected/`): `o-1span`, `o-3spans`, `o-gate-count`,
`o-gate-empty`, `o-tail-128`, `o-row0-fresh`, `o-full-128` (all 128 work-items — the widest deck
case, 48 spans, is a subset). Header/offset verification was feasible and was done for every row
field, not just the magic.

First attempt **failed one case** and the failure was real: `o-3spans` came back with the correct
header (`magic/span=2/row=9/start=17`) but `records=(0,0,0,0)`. The fixture builder had sized
`origins.raw` as `max(min_rows, max(row))` instead of `max(row)+1`, so row 9 sat past the end of the
buffer and the emulator zero-read it. Fixed in the generator, and the generator now refuses any
live packet naming a row its `rows` map does not define — the class of bug that hid it. Kernel
unchanged (same hsaco), re-run clean.

*Static (`bin/trap52_check.py`, PASS):* `llm: buffer.alloca<global> count unchanged (193)` ·
`storage: @allocation count unchanged (13)` · `storage: slot 0 = feedback_bytes + 65536 (no new
allocation id)` · `geometry: tail=7247757312 spans_max=48 max_byte=7247760384 <= declared=7247822848
(margin 62464 B)` · `llm: 1 tap launch (%ot_c1) dumps to %features (slot 0)` · `llm: tap launch is
inside @llm_advance, @llm_verify untouched (deck = draft0)` · `tail recipe identical in prepare.loom
and control.loom (hidden_row=36864, span word=4)` — the last one is the check that the tail address
the kernel reads, the one prepare publishes and the one `@capture_epoch` advertises cannot drift
apart (a drift would silently hand the host ranges that are not the rows).

*Harness checks (task item 1's gates, re-run today):* `python3 l2battery.py --selftest` →
**SELFTEST: PASS**, rc 0, 149 OK lines (the task text calls it a 148-check selftest; the extended
version prints 149). `python3 l2battery.py --check-cells` → rc 0, `cells.json matches
w7c-porta-l12b/L2-PREREG-DRAFT.md (sha c680a5e09c5e…)`. `l2battery._pick_corpus(tool_call, 4090)`
and `(…, 8183)` → `w15b-prep/corpora/tool_call_long.json`; `(…, 8575)` → `None` (one token past the
corpus the group is correctly blocked again). `python3 gate/derive.py --check` → `derive: registries
and rendering match the records`, rc 0 (run today, with this lane's records present).

## Window notes

`WINDOW-NOTES.md` (this lane) is the driver's operating instruction: artifact table with the four
shas and the deployed pins they replace; preconditions (pins, the `service.loom`/`model.json` gap,
one-`loom-serve`-per-device + drain check, `trap52_check` on the copy being installed); the 8-step
procedure (hash the backup → install → deck `draft_depth 0 / 196608 / 4096 / max_sessions 1` →
start → **bounded probe** (512-token append, expect the zero-filled row 0, two failures ⇒ restore)
→ capture ≥ 1 H-A rotation → restore and pin-verify); the read-back contract (decode 64 B → the
six field checks → keep both the device dump and the host `--emit-outputs2` blob); the deck-constant
table with each constant's source (48 spans derived, matching `prod-deck.json`; production runs
`draft_depth 2` while the window uses 0 — state it in every claim); and the four open items the
driver must close, led by *"nothing about this package has ever run on the card"*.

---

## Friction (three lists)

**Unclear directions**
1. The task named the program as `534f6e73` with no path, and pointed at
   "`w8a-combined/build` or `tmp_ref`" for the deployed prepare/control/storage. `w8a-combined/build/`
   holds **no** `prepare.loom`/`control.loom`/`storage.loom`; the real pins are
   `w10a-deploy/evidence/preflight-inputs/{control,storage}.loom` and
   `tools/c2/apu-profile-20261202/pkg/prepare.loom`. Resolved by hashing the candidates (the
   `w8a-combined/build` llm file == `w11b-expert-tap/work/base.llm.loom` == the `534f6e73` pin).
2. "dump the origins records ([0..3] per row, e.g. 32 B rows; **check actual row stride from
   storage.loom**)" — the stride is not in `storage.loom`, and the two numbers in the sentence
   disagree (program row 40 B vs host record 32 B; W14-B A1 Friction 1). Had to pick the program's
   reader; documenting the choice cost more than writing the code.
3. "Emulator-verify header/offsets **if feasible**" leaves the required evidence set undefined
   (which cases, which fields). Mirrored `w11b-expert-tap`'s harness format; that turned out to work
   and produced a real bug catch, but "if feasible" forced a judgement call on scope.
4. The task's scope line said "for 534f6e73 (#1)" while the header said "(halogen)" and the
   deployment target is casper GPU 1. Only inferable from `casper-deployed.w8a-combined.loom` +
   W11-B's window procedure; the notes now cite that inference instead of asserting a host.

**Surprising defaults**
1. SSA in LOML commands: `@llm_advance` defines `%c1` *after* the point where a head-of-body launch
   has to use it, so a launch inserted at the head cannot reference `%c1` (W11-B got away with it
   because its hoist *defines* `%c1`). Needed a uniquely-named `%ot_c1` — and a `--check`-reproducible
   patcher is what makes finding that cheap.
2. The emulator **zero-reads** out-of-range `buffer.view` loads instead of failing: a fixture whose
   input buffer is one row too short produced correct header bytes and silently zero records. Any
   fixture builder must size input buffers from the *max* index used, and mine now asserts that.
3. `storage.loom`'s slot sizes are `func.call @allocation(...)` numbers with no per-kernel layout
   table, so "is this byte inside slot 0" can only be answered by re-deriving the recipe — which is
   why the patch hard-codes `max(maximum × 36864, span_capacity × 4)` in three files and why the
   checker exists.
4. `cells.json` accepts several corpora per group (good), but the same registration also has to be
   written into the amendment docs (`w10b A2A6`, `w9c canary`) for `--check-cells` to agree — one
   fact, two files, both must move.

**Missing tooling**
1. No public CLI for "which corpus would cell X use": `_pick_corpus` is a private function, so the
   acceptance check had to `importlib`-load `l2battery.py` and call it. A `l2battery.py --explain
   --cell L2.3` would make the acceptance criterion one command instead of a code spelunk.
2. No lane scaffold: every lane hand-copies the same five-script kit from a sibling
   (`patch_*`, `compile_all`, `gen_fixtures`, `run_emu`, `trap52_check` — W11-B's set copied and
   adapted here). A `bin/new-lane` template would stop each lane re-deriving the harness contract,
   and would have caught the 40 B-vs-32 B row question as a schema field instead of prose.
3. `w8a-combined/evidence/pins.json` has **no per-kernel entry for `g_ink_copy_buf`** (0
   occurrences), so the copy-buffer parity had to be proven base-vs-patched rather than against a
   published pin — and `w11b-expert-tap/bin/compile_tap.sh` hard-codes its sconv pin as a string
   instead of reading it from that file.
4. `--selftest` prints a line per check but reports no count (`148` vs the `149` lines now printed
   is guesswork); a JSON summary line would make "selftest PASS" verifiable without counting.

## Pre-existing findings (max 5)

1. `tools/c2/refbase-20261215/w8a-combined/build/` contains no `prepare.loom`, `control.loom` or
   `storage.loom` (only `casper-deployed.w8a-combined.loom` + compile artifacts) although the task
   said the deployed trio sits there; they live in `w10a-deploy/evidence/preflight-inputs/` (+
   `tools/c2/apu-profile-20261202/pkg/prepare.loom`). W11-B worked around it by copying the bases
   into its own `work/`; this lane instead reads them in place and pins them.
2. `w10a-deploy/evidence/preflight-inputs/` has **no `service.loom` and no `model.json`**, though its
   name promises the preflight input set. That is why both W11-B and this lane must defer the
   service/model hunks to `inkling/bin/kl-patch-seq.py` on the host — a recurring window-blocking
   gap, worth fixing by adding those two files to the pinned evidence set.
3. `w8a-combined/evidence/pins.json` (2 086 B) contains no `g_ink_copy_buf` entry: the per-kernel
   hsaco pin set is incomplete, so parity checks for unlisted kernels silently degrade to
   "compare two compiles of my own making".
4. Production deck vs window deck: `prod-deck.json` runs `draft_depth 2`, `max_sessions 4`, while
   every tap window in this refbase runs `draft_depth 0`, `max_sessions 1`. No document reconciles
   the two, so each lane re-states the caveat. A line in the W15-A/W15-B plan naming "the window
   config is not the production config" would end the repetition.
5. `w8c-l2-harness/prompts/` and this whole `w15b-prep/` tree are **untracked in git** (`??`), and
   the shared NFS tree currently carries other lanes' uncommitted edits (`w11c-l2-budget`,
   `w15a-gates-window`, `w15c-porta-fixed`). Per the task the controller commits; until it does, the
   corpus/prompt artifacts exist only as working-tree files (AGENTS.md §3 wants records committed
   *before* the documents that cite them).
