# W17-B — draft gate semantics: is the `rows > 1` gate intentional, can drafting run at 4 rows, and what is the 45–67 ms host gap?

Lane: W17-B (implement-halogen), refbase-20261215. Date 2026-12-16. Read-only lane: no card, no
service action, no git commit (controller commits).
Inherited: W16-C (`tools/c2/refbase-20261215/w16c-draft-forensics/REPORT.md`) and
W17-A (`tools/c2/refbase-20261215/w17a-draft-ab/PLAN.md`, pre-registered run
`01KEZWB7XKQPF53S0M3WKW7976`).
Status: report-only lane — no card written, no service action, no git commit (controller commits).
`python3 gate/derive.py --check` after these writes: **pass** ("registries and rendering match the
records"); no `records/*.json` is added because every figure here is reproduced by the two scripts
in `evidence/` run against committed source files, and the rendered documents do not cite this
lane. Every number in this report comes from a file listed in `evidence/files.txt` or from the two
scripts in `evidence/`.

## Sources actually read (hashes re-measured in this session)

| file | sha256 (first 16) | size | role |
|---|---|---|---|
| `tools/c2/refbase-20261215/w10a-deploy/evidence/preflight-inputs/control.loom` | `ebe653e0ea884177` | 225,076 B (4,336 lines) | the control section W16-C cites ("4020–4130 / 4270–4345") |
| `evidence/programs/prepare.loom` | `3a111c8a5efd8251` | 16,165 B (295 lines) | **the initialiser of `control_state[1700]`**; equals `prepare_sha` in `w10a-deploy/evidence/casper-work/deploy_receipt.json` |
| `tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom` | `534f6e7353c0544f` | 5,904,465 B | the **deployed program** (`deploy_receipt.json` `sha_to`) |
| `tools/c2/refbase-20261215/w8a-combined/evidence/pins.json` | — | — | `pristine_monolith = 113c95b7…`, `arm_B_combined = 534f6e73…` |
| `tools/c2/refbase-20261215/w10a-deploy/evidence/casper-work/deploy_receipt.json` | — | — | `sha_from 113c95b7… → sha_to 534f6e73…`, `deck_sha ab5de9d3…`, `prepare_sha 3a111c8a…` |
| `tools/c2/refbase-20261215/w10a-deploy/evidence/preflight-inputs/prod-deck.json` | `ab5de9d35b12f06e` | 2,002 B | the deployed deck: `rows: 4`, `draft_depth: 2`, `continuation_epochs: 1` |
| `tools/c2/refbase-20261215/w10a-deploy/evidence/drafter_preflight_candidate.json` | — | 2,377 B | `verdict PASS, draft_depth 2`, target/draft region geometry, the four `@epoch` stage bindings with line numbers |
| `/home/user/projects/inkling/reference/hrx-system/loom/src/loom/serve/service/text/abi_v1.loom` | `b9c9f9e58b5163a9` | 3,538 B | the SDK v1 **shape catalog** (`@catalog/@packets/@level`) — decides which `(tokens,spans)` shapes exist |
| `/home/user/projects/inkling/reference/hrx-system/loom/src/loom/serve/service/text/model.c` | (checkout `17.11.7688725750-1`) | — | the host submission path (line numbers cited below) |
| `tools/c2/casper-profwin-20261214/tmp/profwin-20261214/dispatches.json` (published as `tmp/profwin-20261214/dispatches.json`) | — | 26,482,095 B, 86,837 records | the profiled capture whose "45–67 ms at record 150" is the subject of §3 |

Provenance chain that matters for §1/§3: the capture in `tools/c2/casper-profwin-20261214` was
profiled on program **`113c95b7…`** (`pins.json: pristine_monolith`), casper later ran
**`534f6e73…`** (`deploy_receipt.json: sha_to`, `w8a-combined/build/casper-deployed.w8a-combined.loom`),
whose control section is the `ebe653e0…` `control.loom` and whose prepare is the `3a111c8a…`
`prepare.loom`. So the gate analysed here is the gate in the program that is deployed now, and the
capture analysed in §3 is from the immediately preceding program revision.

---

## 1. Gate table

### 1.1 The object and its address

`control_state[1700]` is a **32-entry i32 table** declared inside `@encode_epoch`
(`w10a-deploy/evidence/preflight-inputs/control.loom:4061-4063`):

```
4061  %gate_at = index.constant 1700 : offset
4062  %gate_view = buffer.view %control_state[%gate_at] : buffer -> view<32xi32>
4063  %gate_raw = view.load %gate_view[%gate_slot] : view<32xi32> -> i32
```

It is one of five control-state tables that `@epoch` reads
(`control.loom:4265-4276`; also listed with line numbers in
`w10a-deploy/evidence/drafter_preflight_candidate.json`):

| offset | view | contents |
|---|---|---|
| `128` | `view<128xi32>` | advance stage per shape index (`control.loom:4266`, view at `4270`) |
| `640` | `view<128xi32>` | verify stage per shape index (`control.loom:4267`, view at `4271`) |
| `1152` | `view<128xi32>` | dflash-warm stage per shape index (`control.loom:4268`, view at `4272`) |
| `1664` | `view<3xi32>` | draft descriptor: `[0]=propose_first`, `[1]=levels`, `[2]=kind` (`control.loom:4269`, loads at `4274-4276`) |
| `1676` | `view<1xi32>` | the **gate flag** for the current epoch: `(stage << 8) \| length` (`control.loom:4280-4282`; written by `@encode_epoch` at `4076-4078`) |
| `1700` | `view<32xi32>` | the **gate table** keyed by `first_count` (`control.loom:4061-4063`) |

### 1.2 Where the table is initialised — `prepare.loom:247-271`

The table is not written at runtime and it is not a constant: it is built once by
`@prepare` (`evidence/programs/prepare.loom:79`, `prepare_sha 3a111c8a…` in the W10-A deploy
receipt) while it walks the compiled shape list. The shape list itself arrives as the
`@prepare(..., %shapes, %shape_count, ...)` parameter and is produced by the SDK v1 ABI
(`abi_v1.loom:28` `func.def public @catalog(%limit)`).

> Which `prepare.loom`: the repo holds two. `tmp/ref-r9700/program/prepare.loom`
> (`87f0f5c16e4ee049…`) contains no `1700`/`1676` at all and belongs to a different program
> lineage; `evidence/programs/prepare.loom` (**`3a111c8a5efd8251…`**) is the one named by
> `w10a-deploy/evidence/casper-work/deploy_receipt.json: prepare_sha` and is the file quoted here.

```
evidence/programs/prepare.loom
247      %same_shape = scalar.cmpi eq, %tokens, %spans : i64         ← only DECODE shapes
248-250  %gate_slots = 32 ; %few_spans = scalar.cmpi ult, %spans, %gate_slots
         %gate_ok = scalar.andi %same_shape, %few_spans : i1
251      scf.if %gate_ok {
252-253    %gate_at = index.constant 1700 : offset
             %gate_view = buffer.view %state[%gate_at] : buffer -> view<32xi32>
254        %gate_slot = index.cast %spans : i64 to index              ← index = the span count
255-257    %gate_i32 = index.cast %i : index to i32 ; %gate_one = 1
             %gate_idx1 = scalar.addi %gate_i32, %gate_one : i32      ← stored low byte = i+1
258-260    %gtag_base = scalar.constant 256 : i64 ; %gtag = %tag + 256
             %gvstage = func.call @stage(%verify_root, %gtag) : (buffer, i64) -> (i32)
261-265    @config_i64(%gvstage, llm.context / llm.pool / llm.tokens / llm.spans / llm.width)
266        @config_i64(%gvstage, %gated_key, %gated_on)               ← llm.gated = ON
267        @parameter(%gvstage, %c0_i32, %c0_source, %checkpoint, %policy)
268-269    %gate_shift = 8 ; %gv_high = scalar.shli %gvstage, %gate_shift : i32   ← stage << 8
270        %gate_tag = scalar.ori %gate_idx1, %gv_high : i32          ← (stage<<8) | (i+1)
271        view.store %gate_tag, %gate_view[%gate_slot] : i32, view<32xi32>
272      }
```

Two facts fall out of those 25 lines:

1. **The entry is a stage selector, not a length.** The stored i32 is
   `(verify_stage << 8) | (shape_index + 1)`. The stage it names is a *second, dedicated verify
   stage for the same shape*, built with `llm.gated = ON` (`%gated_on`, line 266), while the
   ordinary stage for that shape (`@stage(%verify_root, %tag)` at line 229) is configured
   `%gated_off` at line 235. So the gated path runs a different compiled command, it does not
   merely truncate the ordinary one.
2. **Only decode shapes get an entry.** `%gate_ok` requires `tokens == spans` and `spans < 32`.
   Prefill/mixed shapes (`tokens > spans`) have no entry, hence cannot gate.

### 1.3 Which `first_count` values (1…31) have non-zero entries

`first_count` is `@encode_epoch`'s span count for the epoch's first plan
(`control.loom:4015` signature; `@encode_epoch` first delegates to `@plain_encode_epoch` at
`control.loom:4016`, then bounds the count at `control.loom:4024-4025`:
`%bounded_first = scalar.assume %first_count [range(%first_count, 1, 8192)] : i32` /
`%spans = index.cast %bounded_first : i32 to index`). It is the number of **spans/sessions in the
batch**, i.e. the deck's `rows` — so the deployed deck (`rows: 4`) always runs epochs with
`first_count == 4`.

The table is indexed by `min(first_count, 31)` and only ever written at `spans` values that the
shape catalog contains. The catalog (`abi_v1.loom:3-26`) only produces power-of-two span counts:

```
level(count)   = 32 - ctlz(count - 1)            (0 for count == 1)
row_begin(k)   = k * (k + 1) / 2
capacity(k, L) = min(1 << k, L)
catalog(L)     = for k in [0, level(L)+1):  tokens = capacity(k, L)
                 for j in [0, k+1):         spans  = capacity(j, tokens)
```

Recomputed in `evidence/gate-table-derivation.py` (output in `evidence/gate-table-derivation.txt`):
for any limit ≥ 16 the decode shapes (`tokens == spans`) below 32 are **1, 2, 4, 8, 16**, so

| `first_count` | gate table | can the gate fire? |
|---|---|---|
| 1 | entry exists (computed like any other: `(stage << 8) \| (shape_index + 1)`) | **never** — the gate additionally requires `first_count > 1` (`control.loom:4042`) |
| 2, 4, 8, 16 | non-zero | **yes** (subject to `all_spec`) |
| 3, 5, 6, 7, 9…15, 17…31 | **0** | no — no compiled shape, so `has_shape` is false |
| ≥ 32 | not addressable (`few_spans` forces 0) | no |

**Rows 4 is exactly a gated batch size** (`1700[4]` non-zero), and the asymmetry is structural: a
3-session batch would draft normally, a 4-session batch would not. Empirical confirmation for the
profiled program: the capture contains 7 executed `(4,4)` verify commands (7 `g_spec_accept`
dispatches at grid `4 × 1 × 1`), i.e. the gated 4-row verify really runs.

### 1.4 The full runtime condition and the forced path

`@encode_epoch` (`control.loom:4039-4078`), comment verbatim at line 4039:

```
4039  // occupancy / context gate: all spans speculative and at least 2 of them -> verify the anchors only
4041-4042 %try_below = 1 ; %try = scalar.cmpi ugt, %first_count, %try_below
4043      %flag_value = scf.if %try -> (i32) {
4044-4050   %nspec = scf.for %g = [%c0 to %spans] (acc) { credit = requests[g,7];
                                                    acc += (credit != 0) ; scf.yield }
4051      %all_spec  = scalar.cmpi eq, %nspec, %first_count    ← EVERY span is speculative
4053      %occupied  = scalar.cmpi ugt, %first_count, 1
4055-4058 %gate_limit = 32 ; %few_spans = first_count < 32 ; %gate_slot32 = minui(first_count, 31)
4061-4063 %gate_view = buffer.view %control_state[1700] : view<32xi32> ; %gate_raw = load [%gate_slot]
4064      %gate_shape = scf.select %few_spans, %gate_raw, 0
4065      %has_shape  = scalar.cmpi ne, %gate_shape, 0
4066-4069 %ctx_over = (0 != 0) ; %g0 = occupied | ctx_over ; %g1 = all_spec & g0
                      %gate_in = g1 & has_shape
4070      %flag_sel = scf.select %gate_in, %gate_shape, 0 ; scf.yield %flag_sel  (else: 0)
4075  %gate = scalar.cmpi ne, %flag_value, %c0_i32
4076-4078 view.store %flag_value, buffer.view %control_state[1676][0] : view<1xi32>
```

and what the flag then costs, still inside `@encode_epoch`:

```
4080-4083 %length = scf.select %gate, %c1_i32, %length_host   ← per-span length forced to 1
4084-4086 scf.if %gate { view.store %length, %device[s, 0] }  ← the device metadata row is rewritten
4087-4091 %flags/%credit from requests[s,6..7]; %not_gate = (flag_value == 0)
          %mark_spec = speculative & not_gate                  ← the "speculative" bits are NOT written
```

and in `@epoch` (`control.loom:4280-4331`):

```
4280-4282 %flag_at = 1676 ; %flag_view = … ; %flag = view.load %flag_view[0]
4283  %gated        = scalar.cmpi ne, %flag, %c0_i32
4284-4286 %flag_low = flag & 255 ; %flag_nz = scf.select %gated, %flag_low, 1
                      ← the forced length is re-used as the shape index (see 4287-4292)
4288-4289 %flag_shift = 8 ; %gated_stage = scalar.shrui %flag, 8   ← the stage from the table
4292  %eff_index    = scf.select %gated, %flag_shape, %shape_index  ← ALL three tables re-indexed
4293  %ungated      = scalar.cmpi eq, %flag, %c0_i32
4294  %propose_on   = scalar.andi %propose, %ungated     ← propose is skipped when gated
4295-4303 scf.if %propose_on { %level = 32 - ctlzi(span_count - 1) ; %chosen = min(level, levels-1)
                               %pstage = propose_first + %chosen
                               %proposal = func.call @execute_5(%pstage, %metadata, %tokens,
                                                 %draft_origins, %draft_cache, %carry) }
4305-4308 %vstage = scf.select %gated, %gated_stage, verify_view[eff_index]
          func.call @execute_7(%vstage, %residual, %metadata, %origins, %state, %tokens,
                               %committed, %results)
4312  func.call @feedback(%c1, %results, 0, 40·spans)    ← D2H read of the result bank
4315-4316 %astage = advance_view[eff_index] ; func.call @execute_6(%astage, …)  ← advance alternative
4320  func.call @feedback(%c0, %outputs, 0, 4·spans)    ← D2H read on the advance path
4323-4330 %done = scf.if %drafting → %wstage = warm_view[eff_index] ;
                   func.call @execute_6(%wstage, %residual, %accepted, %draft_origins,
                                         %draft_cache, %carry, %tokens)   ← dflash warm
```

So "verify the anchors only" means concretely: the batch is re-pointed at the **gated compile of
the same shape** (the command configured `llm.gated = ON`, i.e. the one whose epilogue is
`g_spec_rows → g_quant_q8 → g_head_mv_t4_q8_p40 → g_head_select → g_spec_accept`), each span's
declared length becomes 1 (one token per span = the anchor), the speculative marks are cleared,
and **no proposal is issued that epoch**. Because nothing is proposed, the next epoch's spans carry
no draft credit, so `all_spec` fails and the gate turns itself off — the epoch alternation visible
in the capture (gated and non-gated epochs side by side) is this self-cancelling behaviour, not
noise. It is also why the reported acceptance is arithmetically 0.0 whenever the gate is on, as
W16-C established from the captured `@epoch`; the measured `acceptance: 0.0` in
`tools/c2/refbase-20261215/c4-steady-ours-20261215.json` is that consequence, not a drafter bug.

### 1.5 Why the gate exists (answer to "intentional, safety, or single-row wiring")

The code says *occupancy*, and the builder corroborates it: the gated compile is produced per
shape by `prepare.loom` (25 lines of dedicated logic, lines 247-271, plus a second
`@stage(%verify_root, tag + 256)` per decode shape), and the drafter is described in the same
file as a fixed block:

```
prepare.loom:204-205  // A DFlash block is [anchor, <mask> x depth] (llama.cpp's n_max + 1 tokens),
                      // capped at the trained block size: 4 streams at depth 3 propose 16 tokens
                      // (one int8 matvec pass per drafter weight) instead of 64 (GEMM).
```

with `%block_full = 8` (206), `%block_tokens = 8` (207) and, for a cohort of `%cap = 1 << level`
spans (200), `%cap_tokens = scalar.muli %cap, %block_tokens` (208). The proposal machinery is
therefore sized per *cohort*, and the target's verify stage for a multi-span batch with all spans
speculative is the cheaper gated compile. Nothing in the gate text refers to a limitation
("single-row draft_state", missing cache geometry), and there is no accept-rate constant or
tested-history note in `control.loom`/`prepare.loom` to inspect — the only prose is the two-line
comment quoted in §1.4 (the 4,336-line control.loom and the 295-line prepare.loom contain no
percentage; I grepped). The
drafter is *not* single-row-only: `prepare.loom:182-224` compiles one propose stage per level
(`@stage(%propose_root, %shift)` at 201, `%levels32 = minui(levels_all, 11)` at 193-194), the draft region has
its own page-table copy and cache (`drafter_preflight_candidate.json`: *draft region 2 planes,
2,048 B/position, block 32,768, 16 positions/page, own page-table copy*, bound at
`control.loom:4303` via `@execute_5`), and `g_spec_accept`/`g_spec_rows` exist in the 4-row
verify compile. So the honest reading is **(a) intentional design**, not a stale table cell.

---

## 2. Enabling drafting at 4 rows

**Verdict: (a) intentional design.** Production at `rows = 4` should run `draft_depth 0`; the only
reason to run `draft_depth 2` at 4 rows is the measurement W17-A has already pre-registered.

Refutation of hypothesis (b) — "`control_state[1700][4]` is a wrong table entry":

1. The value is *derived*, not authored: `prepare.loom:247-271` computes it from the `(4,4)` shape
   (its shape index and the `llm.gated = ON` verify stage at `tag + 256`). There is no literal to
   correct — writing `0` there requires changing the rule (`%gate_ok`) or the compile, not a cell.
2. `@encode_epoch` reads that table only when **all** spans are speculative
   (`control.loom:4050`), i.e. only in the state where a proposal round-trip already exists.
   Setting the slot to 0 would not "enable 4-row drafting", it would remove the *anchor-only* mode
   and route such epochs to the ordinary 4-row verify at the host-requested length — a different
   correctness contract, not drafting at depth 2.
3. The gate also self-cancels every other epoch (§1.4): even with the slot non-zero, half the
   epochs are ungated and do propose through `@execute_5` at the 4-span level. Drafting at
   `rows = 4` is therefore already partially happening on the live program; the measured 0.0
   acceptance is the gated half plus the anchor-only verify, and W17-A's
   `spec_decode_proposed_draft_token_count` will not be 0 for the whole run.

Consequences to act on:

* **Production setting.** The deployed deck (`deploy_receipt.json: deck_sha ab5de9d3…`,
  `preflight-inputs/prod-deck.json`) carries `rows: 4, draft_depth: 2`. Per this verdict the
  effective behaviour at 4 rows is "drafting off for gated epochs, off-equivalent for the accept
  counters"; the recommendation is `draft_depth: 0` for production rows-4 decks, and to reserve
  `draft_depth > 0` at rows 4 for measurement windows (W17-A's, which needs a program/deck pair
  registered per W17-A's contract).
* **No patched program built in this lane, and none should be built now.** The task's (b) branch
  asks for a *fail-closed patched program on `534f6e73`* only if 4-row drafting is viable as a fix.
  It is not a fix (above), and W17-A's window `01KEZWB7XKQPF53S0M3WKW7976` is already registered
  against `534f6e73` — any program change produces a new sha and invalidates that registration,
  and this lane is explicitly not allowed to touch the service. Recorded instead as the recipe, so
  a future window can be built without re-deriving it:
  1. change `prepare.loom`'s `%gate_ok` rule (`247-249`) or the `first_count > 1` term at
     `control.loom:4041`; do not hand-edit `control_state[1700][4]`;
  2. compile parity: `tools/c2/refbase-20261215/w14c-o3-norm/bin/compile-all.sh` +
     `bin/parity.py` (`build/roots.txt` = **136** base roots; `build/roots_patched.txt` = 139 =
     base + the 3 W14-C roots). A control/prepare-only edit does not touch any `kernel.def`, so
     every `.hsaco` is byte-identical and parity is trivially `EXPECTED_CHANGED = {}`;
  3. the fail-closed evidence pattern is the W10-A pair
     (`evidence/cpu-only-gate-receipt.json` 3,302 B + `evidence/drafter_preflight_candidate.json`
     2,377 B, both `verdict PASS`).
* **Pre-registration for a draft-at-rows-4 window:** none written here — W17-A's
  `draft-ab-01KEZWB7XKQPF53S0M3WKW7976` already is that window (rows 4, deck `6a0155b3`, program
  `534f6e73`), and W17-A's §4 already carries the falsifier for a zero `proposed`. W17-B's answer
  to (b) is a refutation with the reason above, plus the patch recipe kept in this file.

---

## 3. The 45–67 ms host gap

Evidence: `tmp/profwin-20261214/dispatches.json` (86,837 dispatch-event records, ids strictly
`1…86837`, one queue `HRX queue 0`, timestamp span 31,259.930 ms), analysed by
`evidence/gap-census.py` → `evidence/gap-census.txt`. The window is the one W16-C §6 used: program
`113c95b7…`, workload `c4_steady` then `4x33K --max-new 16` at temperature 0
(`tools/c2/casper-profwin-20261214/evidence/summary.json`).

### 3.1 The gap census

```
positive gaps between consecutive records : 86,836   median 1.88 µs   total 528.099 ms
gaps >= 1 ms                              : 14
gaps >= 10 ms                             :  4
     67.252 ms  idx 74915  (prev g_ink_mix2  → cur g_token_info)
     45.654 ms  idx 79011  (prev g_ink_mix2  → cur g_token_info)
     45.246 ms  idx 83107  (prev g_ink_mix2  → cur g_token_info)
     30.784 ms  idx      1  (prev g_prep_q8_0_q4_0 → cur g_token_info)   ← the weight-prep/launch gap
kernel durations                          : median 118.68 µs, mean 353.90 µs
```

So there are exactly **three** per-step gaps in the whole capture (the fourth is the startup
`g_prep_q8_0_q4_0` weight-preparation gap), they are 45.2–67.3 ms, and all three sit at the *same
structural position*: immediately after a 132-record block that ends in `g_ink_mix2` and
immediately before a `g_token_info` prologue. W16-C's "record 150 in the drafted steps" is this
same place (74915 − 74764 = 151).

### 3.2 What the capture actually contains, decoded

Command boundaries are recoverable from the per-command `g_token_info` prologue and the
`g_head_select`/`g_spec_accept` epilogues:

```
g_token_info occurrences : 85 →  grid 4096×1×1  n=66  from idx 1        (the 4,096-token prefill
                                                                       commands, @llm_advance:
                                                                       head_select but NO
                                                                       g_spec_accept)
                            grid    4×1×1  n=19  from idx 70819        (the rows-4 decode commands)
g_spec_accept            :  7   (one per executed @llm_verify command)
```

The decode phase (records 70819…86836, 16,018 records) is a period-5 sequence of commands
`T W T W X | T W T W X | T W T W X | T`, where `T` is the full 1,965-record `(4,4)` verify
(`… g_spec_rows, g_quant_q8, g_head_mv_t4_q8_p40, g_head_select, g_spec_accept`), `W` is the
17-record `@llm_dflash_warm` (`g_token_info, g_dsp_save_frnn, 3×(g_dsp_fuse_norm, g_quant_q8,
2×g_mv_q8_0_k2304_t4_q8), 2×g_dsp_kv_store_swa, g_dsp_kv_store_paged`) and `X` is a **132-record
block whose kernel multiset is exactly the multiset of the 132 records that follow the gap**
(`Counter == Counter` → True; per-dispatch durations identical in 17/132 pairs; W16-C reported
25/132 on its own pairing). The `T → W` start deltas are 0.349–0.681 ms (the warm command is
submitted in the same `@epoch` invocation right after the verify, exactly as `control.loom:4305→4330`
prescribes), the `W → X` deltas are 0.351–0.433 ms, and `X → next T` is the 45–67 ms hole. The
`T → next-T` cadence alternates 22.965 / 91.441 / 23.155 / 70.547 / 23.218 / 69.716 ms.

Accounting for the decode phase:

| | value |
|---|---|
| recorded span | 347.353 ms |
| recorded device busy | 174.262 ms (50.2 % of span) |
| recorded gaps | 173.092 ms, of which 158.152 ms in the 3 gaps ≥ 10 ms |
| **application-measured decode window for this very run** | **301.0 ms for 16 tokens = 18.81 ms per 4-row epoch** (`evidence/summary.json`, `decode_s 0.301`, `tok_s 49.7631` per session) |
| same program, same deck, **not profiled** | 1,600 tokens in 7.26 s = **18.15 ms per epoch** (`tools/c2/refbase-20261215/c4-steady-ours-20261215.json`: program `113c95b7`, deck `ab5de9d3`, `draft_depth 2`, `agg_tps 218.8`, `acceptance 0.0`) |
| records the profiler itself dropped | 13,478 (W16-C; ≈ 7 whole 1,965-record commands) |

### 3.3 Verdict

**The 45–67 ms gap is a hole in the profiling output, not host latency.** The decisive numbers: the
application measured the profiled run's own decode at 18.81 ms per 4-row epoch and the un-profiled
run of the same program+deck at 18.15 ms, while the recorded step spans in the "drafted" steps are
69.7–91.4 ms. A real 45–67 ms host stall per epoch would put that arm at 4 / 0.0914 = 43.8 tok/s
aggregate against the 218.8 tok/s measured on the same program+deck — a 5× contradiction. Consistent
with that, the recorded decode phase accounts for only 174 ms of device work inside a 347 ms span,
and the ~7 missing commands × 1,965 records = 13,755 matches the profiler's own reported 13,478
dropped records; the 132-record `X` block is a *partially written* record batch for a command whose
remaining 1,833 dispatches were never emitted — which is exactly why its multiset matches the
following command while its durations mostly do not. Instrumentation:
`--device_profiling_mode=dispatch-events`, `--device_profiling_flush_interval_ms=100`
(`tools/c2/casper-profwin-20261214/evidence/driver.sh`), ~2,000 events per 18–23 ms epoch ≈ 100
events/ms — far above what the AMD dispatch-events path collects per millisecond, so loss and
partial batches are expected. W16-C's "device busy is equal in both shapes" is confirmed here
(per-command busy 21.0–23.3 ms in every `T`), and the "second 132-record block" it noticed is the
partial batch, not a second submission.

The **real** host-side cost per epoch is what the two arms differ by: 22.9–23.3 ms recorded cadence
vs 18.15 ms un-profiled ≈ **4.6–5.2 ms per epoch**, and the code explains it — the submission path
is fully serialised, with an explicit drain between submitting and publishing, so the next epoch's
work cannot be queued while the current one runs
(`/home/user/projects/inkling/reference/hrx-system/loom/src/loom/serve/service/text/model.c`):

```
1712  loom_serve_text_model_submit_epoch(...)      ← 1204: plan write 1422/1427 (first + continuation),
                                                      control_capture 1435, residency_acquire 1446,
                                                      state_grow 1458, publish_state_bindings 1460
                                                      (invoke @encode_state 1165, @bind_request 1199),
                                                      invoke @encode_epoch 1497, epoch_upload 1556,
                                                      invoke @epoch_step 1599, capture_submit 1605)
1714  loom_runtime_execution_drain(model->execution)   ← host blocks until the device work retires
1715  loom_serve_text_model_complete_epoch(...)    ← 1624: invoke @publish_epoch 1662 + row bookkeeping
```

plus, inside the program itself, the synchronous result readback
`func.call @feedback(%c1, %results, 0, 40·spans)` (`control.loom:4312` for the verify path,
`:4320` for the advance path) which the SDK implements as a device→host copy through the native
module (`control.c` `options.feedback = {3, feedback}` → `TEXT_HOST_OUTPUTS` / `TEXT_HOST_RESULTS`
/ `TEXT_HOST_NEXT_RESULTS`): the warm command is not submitted until that readback completes
(`control.loom:4312` feeds the verify result bank, `:4330` consumes `%accepted` from it).
Ranked against that: (1) the drain + serialised publish (measured ~4.6–5.2 ms); (2) the `@feedback`
readback inside `@epoch`; (3) the `@encode_epoch`/`epoch_upload` host work (gated path adds the
`scf.for` over all spans, `control.loom:4079-4098`); (4) a gate "read round trip" — none exists,
the gate is pure host arithmetic in `@encode_epoch` over `control_state`, no device access; (5) the
45–67 ms figure itself — a profiling artefact (§3.3).

The direct test is already pre-registered and needs no new work: **W17-A phase P**, the profiling
on/off A/B on `534f6e73` (`w17a-draft-ab/PLAN.md` §5, `bin/run-window.sh p|P`). Prediction from
this analysis: the P arm reproduces ~18–19 ms per epoch and the p arm ~18–23 ms, i.e. no 45–67 ms
term in either; if the P arm instead shows a genuine per-step stall beyond ~5 ms, §3.3's
"recording hole" conclusion is wrong and the host path above is the place to look.

---

## Pre-existing findings (max 5)

1. **Program lineage drift** (documented in §"Sources"): the W8-A `control.loom` hash recorded in
   W16-C (`ebe653e071535b37…`) and the hash of the file at
   `w10a-deploy/evidence/preflight-inputs/control.loom` (`ebe653e0ea884177…`) agree on 8 hex
   characters and differ after; `local_shas.txt` also lists sizes (3,333,314 B / 100,543 lines) that
   match neither. One of the two records is a transcription error; the file in hand is the one
   quoted throughout this report.
2. **`c4-steady-ours-20261215.json` dates disagree**: `date_utc 2026-12-15T02:06:30Z` vs
   `result.time "2026-12-14 21:06:30"` for the same measurement (5 h offset). Used here for the
   throughput number only.
3. **`tmp/profwin-20261214/dispatches.json` vs `tools/c2/casper-profwin-20261214/`**: the same
   capture is published twice (26,482,095 B under `tmp/`, and the campaign dir with
   `evidence/analysis.json` + `driver.sh`), with no hash cross-reference, and the analysis there
   covers only records 72,782…86,818 of 86,837 without saying why.
4. **The 132-record partial record batch** (§3.2) is a defect of the profiling pipeline (records
   written for 132 of 1,965 dispatches, then re-emitted), not of the model — worth filing so the
   next profiled window measures the collection path too (e.g. a larger
   `--device_profiling_buffer_size_gb` / shorter flush interval and a check that "dropped" stays 0).
5. **A 3-session batch behaves differently from a 4-session one** (§1.3): the gate table only has
   entries at power-of-two span counts < 32, so rows 3/5/6/7 never gate while rows 4/8/16 do. Any
   future rows-vs-throughput curve that does not account for that will read the step at 4 as an
   anomaly.

---

## Friction

**Unclear directions**
1. The task says the gate is at "control.loom 4020-4130 / 4270-4345" and separately asks to find
   `control_state[1700]` "in control.loom, config.loom, card_defaults.loom, prepare.loom and the
   model.json/params". The write is in `prepare.loom:247-271`; the read is in `control.loom:4061`.
   Naming the initialiser file in the task would have saved most of the search. Note also that
   `config.loom` and `card_defaults.loom` do not exist in
   `w10a-deploy/evidence/preflight-inputs/` (that directory holds `control.loom`,
   `prod-deck.json`, `storage.loom`); they exist only under `tmp/ref-r9700/program/` (the
   `87f0f5c1` program lineage) and neither contains `1700`/`1676`.
2. "the deployed one: 00c66e64… model.json; find the sha" — no local file hashes to `00c66e64…`;
   `tmp/ref-r9700/model.json` (7,184 B) is the closest local model.json and is a different
   preset set (`rows: 4`, context 131072). The deployed `model.json` lives on casper at
   `/opt/loom/Inkling-2-Mini-fp8kv/model.json` (from the deck's `model.path`) and was not fetched.
3. The task's §2 asks for "w14c's compile-all/parity harness, **166-root** list"; `w14c-o3-norm`
   ships `build/roots.txt` = **136** (+ 3 patched = 139) and `compile-all.sh` itself documents
   "the 136 base roots are the same set W11-A/W12-B swept". The 166 figure could not be reproduced
   from any file in the repo.

**Surprising defaults**
4. `w8a-combined/build/casper-deployed.w8a-combined.loom` (5,904,465 B, `534f6e73…`) is the
   **kernels/card** file only — `grep -c encode_epoch` = 0 — while its name says "deployed …
   combined". The control section that the service actually executes sits in a sibling file
   (`w10a-deploy/evidence/preflight-inputs/control.loom`). Reading the "deployed program" alone
   cannot answer any control-flow question; W16-C noted the same symptom ("no literal 1676/1700 in
   the deployed combined program").
5. The shipped deck runs `draft_depth: 2` at `rows: 4`, i.e. a setting that this lane shows is
   inert for the accept counters — a default that invites exactly the misreading W16-C had to
   correct.

**Missing tooling**
6. No published artefact turns a profwin capture into command-level structure (which command each
   dispatch record belongs to). Every lane re-derives it from kernel names; `evidence/gap-census.py`
   is this lane's version and should be promoted next to `casper-profwin-20261214/analyze.py`.
7. No record-bundle hash for the profiled capture: `casper-profwin-20261214/evidence/bundle.sha256`
   exists (132 B) but `tmp/profwin-20261214/dispatches.json` is reachable under two paths with
   different sizes; the file analysed here should be hashed in the lane record.
8. No tool derives the shape catalog / gate table from `abi_v1.loom` (SDK) + `prepare.loom`
   (campaign) — `evidence/gate-table-derivation.py` is a first version.
