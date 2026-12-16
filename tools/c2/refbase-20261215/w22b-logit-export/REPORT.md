# REPORT — Lane W22-B (implement-halogen): EXP-2 logit-vector export design

**Lane:** W22-B (implement-halogen) · **Date:** 2026-12-17 · **Host:** venus
**Card:** none used. **Service mutation:** none. **git:** none (task says report, no commit).
**Claim class:** `design`, built on `verified-by-read` facts. Every number below is either (a) a
file I hashed/read this session, (b) a citation to a committed record, or (c) arithmetic on (a)/(b),
labelled `derived`. One read-only `ssh` to casper was used for pin read-backs (§1.5). No file under
`/opt/loom` or `/etc/systemd` was written.

**Upstream context this design is answerable to** (read before writing a word here):
- W21-B (`../w21b-hypothesis-audit/REPORT.md`) — the 256-token fingerprint throws the informative
  half away: distinct texts conflate *compute varied* with *argmax flipped*. EXP-2 = hash the logit
  vector.
- W22-A (`../w22a-exact-bisect/REPORT.md`, window 2026-12-16T23:02–23:20Z) — **EXP-1 is done** and
  it moved the question. Its exact-depth rows=4 table (`../w22a-exact-bisect/records/w22a-table-rows4.md`):

  | depth | 512 | 640 | 768 | 896 | 1020 | **1024** | **1025** | 1026 |
  |---|---|---|---|---|---|---|---|---|
  | distinct FP | 1 | 1 | 1 | 1 | 1 | **1** | **4** | 3 |
  | repertoire | [6] | [4] | [4] | [4] | [4] | **[6]** | **[2,2,1,1]** | [2,1,1] |
  | pairwise | 15/15 | 6/6 | 6/6 | 6/6 | 6/6 | **15/15** | **2/15 = 13.3 %** | 1/6 |

  and its rows=1 arms (`records/w22a-fp-table-rows1.json`): 1024 → 1 FP, **1025 → 1 FP (15/15)**,
  4097 → 1 FP ⇒ **H1 (multi-epoch assembly) and H2 (window/ring addressing) are both refuted as
  sufficient**; "the discriminator is the **rows≥2 geometry**". Its recorded pre-registered
  follow-ups are `rows=4 @ nsess=1 depth 1025`, `rows=2 @ 2049-vs-2048`, and **`W21-B EXP-2 logit
  hashing` — this lane**. W22-A's own sharpening (§Pre-existing findings 3): the rows=1@1025 text
  `4628e9541f1a61af…` appears in *none* of the 144 observed texts, so "the perturbation is in the
  multi-row prefill compute path, not a decode-time tie-flip — sharpening W21-B's EXP-2 (logit
  hashing) as the next instrument."
- W22-D (`../w22d-kl-followup/records/w22d-inputs-20261217.json`, frozen 2026-12-17) — the other
  open KL follow-up: **rows=1** multi-position measurement (`bin/window_w22d-multi.sh`) + a
  writer/reader bisect (`window_w22d-oldpair.sh`). It already publishes per-row hashes
  (`carryover_arms_w20d.pkg-kl-B.depth102_row = 588ca82f5cd7a9e5…`, and `pkg-kl-C … (C1 == C2)`).
  W22-B does not overlap it: W22-D measures rows=1 many positions; W22-B measures the **rows≥2**
  cell that W22-A named.

---

## 0. Answers, then evidence

**Q1 — what the deployed program does with an exported logit vector.**
`@g_logits_export` (`llm.loom:40812`, sha `534f6e73…`) is a **copy-and-softcap kernel, not an
allocation**: it rewrites the head's `view<[%spans]x200064xf32>` logits as one f32 row per span
(800,256 B/row) into the **outputs** allocation at byte offset 32,768, and that region is invisible
to HTTP — the only host path out of `outputs` is `@feedback(slot 0, outputs, 0, span_count·4)`
(`control.loom:2758`), i.e. the token region only, and the 0.3.x chat response hard-codes
`"logprobs":null`. Three gates must all be true (`@llm.logits` card flag → the launch; the
per-span SELECT bit; and the per-request `"logits": true` bit 30 of `top_k`), and the production
card sets `"llm.logits": false`, so **the deployed program computes nothing there today**.
Answer to the sub-question: **there is no second export to "use or port" for the reference cell —
`g_logits_export` needs no new work; and the one existing implementation that already produces the
reference cell's rows is `@g_logits_capture` in `pkg-kl-B` (`llm.loom 9e5c760f`), not a new
package** (§1.5 for the pin reconciliation). Recommendation: **route B — use the existing capture
path**, do not write a new path and do not flip the card flag (route A yields bytes nobody reads).

**Q2 — `g_logits_export` vs `g_logits_capture`.** Same math, same source tensor, same grid, same
800,256 B rows; they differ only in *destination* (outputs slot 5 vs the slot-0 capture tail) and
therefore in **portability**: the sequence profile streams **residual ranges only**
(`capture.h`, `model-programs.md:701`), which is exactly the capture tail — the export region is not
streamable. So the export path gives *nothing* the capture path does not, for the sequence service,
and the capture path is the one with 3 campaigns of precedent (W15-A, W18-D/W19-A, W20-D) plus
recorded row hashes (W22-D). Full table §2.

**Q3 — how the P001/P002 ids / the 1,025-token append work.** The literal ids `P001`/`P002` exist
nowhere in `refbase-20261215` or `inkling` (grepped); the referents are **prompts 0 and 1 of
`w22a-exact-bisect/work/scan/pin-1025/prompts.json`** (sha `f76e7bf6…`, pinned in `work/cut-shas.txt`
and named in every round file's `prompts_sha`), whose 1,025-token prompts are the duplicated pair in
the `[2,2,1,1]` repertoire at rows=4@1025. W22-A's method — cut `prompts_base.json 9beebe04…` with
tokenizer `a45fdc4e…` (verified byte-identical to the package `tokenizer.json` on casper) to
`ids[:D−15]`, the +15 being the measured chat-template overhead — is what produced them, and
`records/casper-records/cutverify-1025.json` proves it (`tokenize 1010 / usage 1025`, 4/4 `exact`).
The sequence protocol is documented at `docs/src/serving/http-profiles.md:515-530` and accepts an
exact `token_ids` array; for a p4096 geometry a 1,025-id append *is* one epoch, and `kl_capture.py`
already yields one 800,256 B row per append. The only change needed to reach W22-A's exact
multi-row geometry is **one new deck file** (`rows 4, context 16,384, prefill 4,096`) — no new
artifact class, ~20 lines of JSON, and the deck-form/`capture_slots` arithmetic is in §3.

---

## 1. Q1 — trace of `@g_logits_export` in the deployed program

Program: `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` = **`534f6e7353c0544f…`** (re-hashed this
session, §1.5). Local copy used for the reads: `tmp/w15a/pkg-base/program/llm.loom` (same sha).

### 1.1 the kernel and its three gates

| aspect | fact | source |
|---|---|---|
| kernel / export name | `kernel.def export("g_logits_export") @g_logits_export(%spans: index)` | `llm.loom:40812` |
| grid | `workgroups(%spans, %chunks=1563, %c1) workgroup_size(%c128,1,1)` → 1563·128 = **200,064 columns**, one f32 each | `llm.loom:40814-40816` |
| row width | `view<[%spans]x200064xf32>` = **800,256 B/row** (200,058 vocab + 6 pad) | `llm.loom:40851`, `:40828` (`%vocab = 200058`) |
| input | `%logits` — the head output buffer produced earlier in the same command by `@g_head_mv_t8/t16_q8_p40` and `@g_head_select` | `llm.loom:67690-67696` (launches) → `:40851` (`buffer.view %logits[0]`) |
| transform | softcap `30·tanh(x/30)` (as `30·(1 − 2/(e^(2x/30)+1))`, `sc_k = 0.03333333333333333`, `sc_cap = 30.0`) for `column < 200058`; the 6 pad columns pass the **raw** value (`%value = scf.select %in_vocab, %sc_v, %x`) | `llm.loom:40852-40862` |
| output | `%region = 32768 : offset`; `buffer.view %outputs[32768] : view<[%spans]x200064xf32>`; `view.store %value, %out_view[%span, %column]` | `llm.loom:40863-40865` |
| gate 1 (card) | `config.def @llm.logits = false : i1`; launch wrapped in `scf.if %logits_on` where `%logits_on = config.get @llm.logits`; comment: *"Load-time capability (card config llm.logits, default off)"* | `llm.loom:51436-51437`, `:67697-67701` |
| gate 1 authority | *"Variant `config` values override program defaults and reach both preparation and generated native stages."* → the card value, not only the program default, decides | `docs/src/serving/model-documents.md:213` |
| gate 2 (slot) | `%has_slot = index.cmp ult, %span, %slots`; `%slots = config.get @llm.logit_slots` (`config.def @llm.logit_slots = 0 : index` at `:51439`; the only non-zero provider is `prepare.loom:162-167`, inside `scf.if %logits_cfg`: `%logit_slots = scalar.minsi %spans, %rows`) | `llm.loom:40846`, `:67699`; `prepare.loom:162-167` (sha `3a111c8a…`) |
| gate 3a (span selected) | `%flags = view.load %packets[%span,6]`, `%selected = (flags & 1) != 0` | `llm.loom:40839-40842` |
| gate 3b (per-request opt-in) | `%top_k = view.load %packets[%span,7]`; `%flag = 1073741824` (bit 30); `%wanted = (top_k & flag) != 0`; `%export = %selected & %wanted & %has_slot` | `llm.loom:40843-40847` |
| gate 3b provenance | `// logits:begin // "logits": true asks for this request's logits rows (loom-skills#736): bit 30 of the record's top_k (kernel g_logits_export).` + `@logits_key = bytes("6c6f67697473")`; `@request_options` masks it into `top_k` (`%logits_flag = 1073741824`, `%logits_mask = 1073741823`) | `control.loom:268-271`, `:312-317`, `:347-350` (sha `ebe653e0…`) |
| span bound | `index.assume %spans_arg [range(%spans_arg, 1, 8192)]` and `%live_span = span < count` (header `view<4xi32>[0] = count32`) | `llm.loom:40817`, `:40832-40837` |

### 1.2 is there space for it? (trap 52 — every extra allocation must be declared)

`storage.loom:131-141` (sha `5133094f…`) declares, **inside `scf.if %logits_on`**, allocation
slot 5:

```
  // logits:begin
  // Opt-in logits readback (card config llm.logits, default off; gen_llm.py g_logits_export): the outputs allocation also holds
  // one full-vocabulary f32 row per slot (min(span_capacity, rows)) after the 8192-span token region. …
  %logits_on = config.get @llm.logits : i1
  scf.if %logits_on {
    %logit_region = scalar.constant 32768 : i64
    %logit_row    = scalar.constant 800256 : i64
    %logit_slots  = scalar.minsi %span_capacity, %rows : i64
    %logit_rows   = scalar.muli %logit_slots, %logit_row : i64
    %logit_total  = scalar.addi %logit_region, %logit_rows : i64
    func.call @allocation(%allocations, %c5, %logit_total, %c0_i64) : (buffer, index, i64, i64)
  }
  // logits:end
```

Slot map around it: `:90` slot 0 = `%feedback_bytes`, `:91` slot 1 arena, `:92` slot 2 metadata,
`:93` slot 3 table, `:94` slot 4 `%token_bytes`, **`:95` slot 5 = `%span_floor`** (the token-only
size when the flag is off), `:124-128` slots 6-10 (drafter, gated by `draft_depth`). So slot 5 is
declared twice — unconditionally as `%span_floor`, and as `%logit_total = 32,768 + n·800,256` when
`llm.logits` is on — and the kernel's write offset (`32768`) matches `%logit_region` exactly. The
write is in-bounds **iff** the card enables the flag; enabling the kernel without the storage block
would be an out-of-allocation write (trap 52). This is the *same* mechanism W15-A used to add space
for `@g_logits_capture`, which the patcher mirrors verbatim (`inkling/bin/kl-patch-seq.py:232-239`).

`n = min(span_capacity, rows)` with `span_capacity = context_capacity / prefill_capacity`, so the
number of rows the program can hold — and therefore the number of rows any one epoch can return — is
capped by the **deck**, not by the kernel (used in §3):

| deck | rows | context | prefill | span_capacity | `@llm.logit_slots` / capture slots |
|---|---|---|---|---|---|
| production `deploy-inkling-4x192k-agent.json` `7581042b…` | 4 | 196,608 | 4,096 | 48 | 4 |
| W22-A rows=1 deck `…w22a-rows1.json` `41ee65fe…` | 1 | 196,608 | 4,096 | 48 | 1 |
| registered KL deck `deploy-w18d-kl.json` `5a2d7b11…` | 4 | 8,192 | 512 | 16 | 4 |
| W22-D corpus deck `deploy-w22d-kl-corpus.json` `dbddd637…` | 1 | 200,704 | 1,024 | 196 | 1 |
| **proposed `deploy-w22b-kl-rows4-p4096.json`** (§3) | 4 | 16,384 | 4,096 | 4 | 4 |

### 1.3 why the rows never reach the host on the chat path

- `control.loom:2756-2758` (`@plain_epoch`) and `:4317-4320` (`public @epoch`) both do
  `%length = %span_count · 4` then `@feedback(%c0, %outputs, %c0_i64, %length)` — the feedback for
  output slot 0 is **the token words only**. The logit rows live at `outputs + 32,768`, outside
  `[0, span_count·4)`.
- hrx `chat.c:1781` and `:1833` append the literal `,"logprobs":null` (reference tree = SDK **0.3.1**,
  commit `54b42d1d…`; the deployed binary is **`loom-serve 0.3.0 (commit e2c41a720363…)`**, re-read
  this session). Same conclusion as `docs/KL-CAPTURE-NOTES.md` / `docs/LOGPROBS-PLAN.md`: the field
  exists but is hard-coded null, and LOGPROBS-PLAN Phase 1 (a second `(offset,length)` pair over
  `outputs` covering `[span_count·4, span_count·800256]`) is *not implemented* in the binary we run.
- `capture.h` (serve/service/text): a sequence capture may name **residual ranges only**; the
  response carries `metadata` + exact byte storage for those ranges. Slot-5 bytes are not residual
  bytes in a chat deployment.

**Therefore route A ("set `llm.logits: true` in the card and read the rows") buys device bytes that
no 0.3.0 endpoint returns** — matching W16-C exactly ("`g_logits_export = 0` because the card sets
`llm.logits: false`"; profiling proved the launch was folded away, and even with it on, there is no
read-back). The card change also invalidates the card's own precedent set (00c66e64 is the pinned
production card) for zero measurement gain. **Recommend route B.**

### 1.4 the one thing route A would have bought that route B does give

`argmax(row)` **is** the greedy token at T=0 — so the logit vector is a complete description of what
the model produced, whereas W21-A/W22-A's 256-token text is a lossy projection of it. That is
precisely the EXP-2 axis, and route B (capture) delivers it with zero new code.

### 1.5 which package is the reference cell, and the pin reconciliation

Three `llm.loom` shas float around; only one pair matters:

| fact | value | source |
|---|---|---|
| live program on casper GPU 1 | `llm.loom = 534f6e7353c0544f…` | re-hashed this session (`sha256sum /opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom`) |
| production package (pkg-base) | llm `534f6e73`, prepare `3a111c8a`, control `ebe653e0`, service `a390abcf`, storage `5133094f`, model.json `00c66e64` | task facts + `w18d-kl-twoarm/records/w18d-inputs-20261217.json` (`base_package_pins_tmp_w15a_pkg_base`) + live re-hash of `model.json` this session (`00c66e6404d2d52c…`) |
| **capture package for that exact program** | `tmp/w18d-20261217/pkg-kl-B`: llm **`9e5c760f…`**, storage `5ca4b9c6`, prepare `aa8d5185`, control `3d9ac16a`, service `b1c75c8e`, model.json `ea19784b` | `w18d-kl-twoarm/records/w18d-inputs-20261217.json` (`capture_packages.pkg-kl-B`), `w20d-twin-kl-window/records/w20d-staging-audit-20261217.json` (`pkgB_*`), `w20d-twin-kl-window/bin/window_w20d-twin.sh:8-9` |
| why 9e5c760f *is* 534f6e73 + patch | `identity_rule`: `llm_diff_source_pair_lines = 2287`, `llm_diff_capture_pair_lines = 2287`, `armB_vs_w15a_served_pkg: "llm.loom only, 6 +/- lines = the d2edf75 comment change (evidence/armB-vs-w15a-diff.txt); all five support files identical"`; `bin/compile_arms.sh:44` "arm B re-proof (534f6e73): capture kernel from the d2edf75-patched file" | `w18d-kl-twoarm` records/evidence |
| the patcher itself | `inkling/bin/kl-patch-seq.py` commit `d2edf75`, sha256 `2a7fba05039e3c51…` — **re-hashed this session: identical** (`sha256sum` → `2a7fba05039e…`), so the package is rebuildable from the pinned script; still install the recorded package (no rebuild needed) | `w18d-kl-twoarm/records/w18d-inputs-20261217.json` (`patcher`) |
| it was served and it worked | W20-D served pkg-kl-B on 2026-12-16 and recorded the row hash `588ca82f5cd7a9e5…` at depth 102 (`w22d` record `depth102_row`); W20-D's `records/kl-stats-C1-vs-C2-floor.txt` = 9 positions, depths 102..110, **KL mean/p95/max 0, top-1 100 %, RMS Δp 0** across a cold restart | `w20d-twin-kl-window/records/`, `w22d-kl-followup/records/w22d-inputs-20261217.json` |

**Discrepancy resolved (and filed in Friction):** the lane brief's "kl-B `69e53f87` with llm
`416dcf13`" matches **no file in either repo** — `grep -rl` over `loom-optimized` and `inkling`
returns nothing for either sha (re-run this session). `416dcf13` in the W18-D records is a *different*
arm (`pkg-kl-B2`, W20-D `p0007 24004d05`), and the package whose llm equals the deployed program is
`9e5c760f`. Also: `inkling/reference/inkling-package/` ships llm `4608e5a8…` — **not** the live
program; do not use it. The production card `00c66e64` has **no `llm.logprobs` key at all**; its
only logits-related key is `variants.gguf.services.chat.config."llm.logits" = false` (verified by
reading the file this session) — `llm.logprobs: false` is from the KL card `ea19784b`, not from
production.

---

## 2. Q2 — `@g_logits_export` vs the kl-patch-seq `@g_logits_capture` path

| | `@g_logits_export` (native, `llm.logits`) | `@g_logits_capture` (kl patch, `llm.capture_logits`) |
|---|---|---|
| source tensor | `view<[%spans]x200064xf32>` = `%logits` (head output) | same (`%logits` / features source, `kl-patch-seq.py:78`, `:295`) |
| math | `30·tanh(x/30)` for `column < 200058`; pad columns = raw f32 | same softcap; **pad columns = `0x80644000` ×6 sentinel** (`kl-patch-seq.py`; sentinel recorded in `w15a/bin/kl_capture.py:76-81` and used as the shape gate) |
| row size | 800,256 B | 800,256 B |
| destination | `outputs` allocation, slot 5, offset 32,768 + span·800,256 | **slot 0** (feedback) extension at `capture_tail = feedback_bytes + …`, indexed by span (`kl-patch-seq.py:232-239`, `:276`) |
| slot count | `min(span_capacity, rows)` (`llm.loom:51439`, `prepare.loom:164`) | `min(span_capacity, rows)` (`kl-patch-seq.py:239` `%capture_slots`) |
| declared by | `storage.loom:131-141` (`scf.if %logits_on`) | patched `storage.loom` (same file, `:232-239` of the patcher) |
| who reads it | chat: `@feedback(slot 0, …, span_count·4)` → **not read**; `"logprobs": null` hard-coded | `@capture_epoch(state, shape, count, plan)` names the triples → sequence service streams them base64 (`capture.h`; `http-profiles.md:515-530`; `sequence.c:207-231`) |
| card key | `llm.logits` | `llm.capture_logits` (+ `llm.logits` stays false in `ea19784b`) |
| also disabled by the patch | — | `config.def @llm.prefix_cache 0` (`kl-patch-seq.py:276`; card `ea19784b` sets `llm.prefix_cache: "0"`) ⇒ **the KL arm is cache-free by construction**, so a row cannot be fabricated from a cached endpoint. The production chat deck sets `prefix_cache_capacity: 2`; W22-A's deck-note records that caching *does* change repeat results ("two identical 8K, concurrent → 4.1 s total (prefix shared)"). |
| precedent | never used on casper (`g_logits_export = 0`, W16-C) | W15-A → W18-D → W19-A → W20-D → W22-D, with per-row hashes recorded (`588ca82f…`, `7f81b1b9…`) |

**Verdict on "use or port":** *use*. The capture kernel is a port of the export kernel that already
exists for exactly the program we care about (`534f6e73` + `d2edf75`), is streamed by a documented
endpoint, and has a byte-identical-restart measurement to its name. Writing a new export path would
duplicate it and still leave the read-back problem unsolved until LOGPROBS-PLAN Phase 1 lands.

---

## 3. Q3 — the sequence protocol at depth 1,025 (and the multi-row geometry)

1. **Protocol.** `docs/src/serving/http-profiles.md:515-530` ("Known-token sequences"): the request
   carries `{"model", "position", "token_ids", "options"}`; *"the server does not tokenize text,
   select an extra token, or advance beyond those IDs"*; each response carries `position`,
   `next_position`, the exact `token_ids` consumed and opaque source `data` (the captured bytes for
   that epoch). **Depth is therefore exact by construction** — no probe search, no ±2 tolerance
   (the defect W22-A fixed at the chat level) and no sampler in the loop: the logit row *is* the
   output. `capture.h` adds: a capture may name **residual** ranges only, and the response owns an
   exact byte copy of them.
2. **Multi-append.** `deploy-w18d-kl.json` (`5a2d7b11`) fixes rows 4 / context 8,192 / prefill 512;
   `model-documents.md:364` defines `prefill_capacity` as *"Maximum tokens admitted to one submission
   across all active rows. Longer prompts span multiple submissions."* A 1,025-id append on that deck
   executes as 512 + 512 + 1 tokens (3 submissions, 3 epochs, 3 chunk responses, 3 rows), which is
   exactly what `kl_capture.py:70-71` does (`while pos < len(ids)-1: n = min(chunk, len(ids)-1-pos)`),
   keys each row by the consumed count (`kept[pos]`, printed `pos 102:` in W20-D's log for the
   103-id/102-chunk case) and refuses any row whose pad ≠ `0x80644000 × 6` (`:80-82`).
3. **rows > 1.** An epoch with *k* spans writes *k* rows (`min(span_capacity, rows)` slots), and
   `@capture_epoch` returns *k* triples, so one response can carry several rows. `kl_capture.py`
   keeps `rows[-1]`; a 4-session reproduction needs the small multi-session harness in §4.4.
   **The p4096/rows4 geometry is the one that reproduces W22-A's rows=4@1,025 epoch exactly**: 4
   sessions × 1,024 ids = 4,096 tokens = one full prefill → one epoch, 4 spans, 4 rows, and
   `capture_slots = min(16384/4096, 4) = 4` fits them exactly (this arithmetic is why context must be
   16,384, not 8,192: 8,192/4,096 = 2 slots < 4 spans).
4. **New deck (the only new artifact class).** Two files, same inline deck form as `5a2d7b11`/`dbddd637`,
   both resolving to the installed pkg-kl-B `model.json` (`ea19784b`, `presets.sequence`):

   ```json
   { "name": "w22b-kl-rows4-p4096",
     "model": {"path": "/opt/loom/Inkling-2-Mini-fp8kv/model.json",
               "preset": "sequence", "programs": "source"},
     "definition": {"kind": "sequence", "rows": 4,
                    "context_capacity": 16384, "prefill_capacity": 4096} }
   ```
   ```json
   { "name": "w22b-kl-rows1-p4096",
     "model": {"path": "/opt/loom/Inkling-2-Mini-fp8kv/model.json",
               "preset": "sequence", "programs": "source"},
     "definition": {"kind": "sequence", "rows": 1, "max_sessions": 1,
                    "context_capacity": 16384, "prefill_capacity": 4096} }
   ```
   Both are legal (`config.decl @llm.context [16, 1048576]`, `@llm.spans [1, 8192]`,
   `@llm.tokens [1, 8192]`, `@llm.rows` — `llm.loom:51443-51447`), and both are precedented
   (`41ee65fe` is the same rows1/prefill-4096 shape as a *text* deck; `dbddd637` is the same
   rows1/max_sessions-1 form at prefill 1,024). Pinned in the lane's `PINS` at staging time; the
   rows=1 file may be replaced by `deploy-w22d-kl-corpus.json` `dbddd637` if a second new deck is
   contested (that deck exists and W22-D already runs it), at the cost of testing prefill 1,024
   instead of 4,096.

---

## 4. The pre-registered EXP-2 ladder (the design output)

All three arms run off **one** installed package (pkg-kl-B), so a deck swap is a drop-in rewrite +
restart, not a package swap. One window, serialised after W22-A/W22-D.

### 4.1 arms

| arm | deck | measurement | rows / rep | reps |
|---|---|---|---|---|
| **A** (registered KL geometry) | `5a2d7b11` rows4 / 8,192 / p512 | `ids1-1025.json` + `ids1-1026.json`, chunk 512 → rows at 512, 1,024, 1,024, 1,025, 1,026 (+ a second row at 512 and 1,024 from the other session = the intra-process control) | 6 | 4 |
| **B** (production-shaped multi-row) | `w22b-kl-rows4-p4096` | 4 **concurrent** sessions, each `ids[:1024]` (`ids4-1024.json`), then each `ids[:1025]` (`ids4-1025.json`) → 1 epoch per append, 4 rows per append | 8 | 4 |
| **C** (rows=1 control, W22-A's EXP-1 arm) | `w22b-kl-rows1-p4096` | 4 single appends `ids[:512]`, `ids[:1024]`, `ids[:1025]`, `ids[:1026]` (chunk 4096) → 4 rows | 4 | 4 |

Arm B is the arm that measures the cell W22-A called the discriminator; arm C is its own control
(W22-A showed the *text* is unique there, so a differing **row** at 1,025 in arm C — and only there —
is the direct proof of W21-B's "the metric throws away the informative half"); arm A is the cheapest
extension of W20-D's existing depth-102 floor to the boundary pair.

### 4.2 id sets (all four depths from one tokenization; W22-A's own corpus)

- Source: `w22a-exact-bisect/work/prompts_base.json` (`9beebe04…`, 4 salted texts of 33,375 tokens
  each per `work/cut-method.json.base_local_counts`).
- Tokenize once with the package tokenizer `a45fdc4e7e66a035…` (re-hashed from casper this session)
  using venus `tmp/w15a/tok-venv/bin/python3` (**tokenizers 0.21.0**, verified present) →
  `w22b-base-ids.json` (4 arrays), then slice `ids[:N]`, N ∈ {512, 1,024, 1,025, 1,026}.
- **Gate G-id-1** `len(ids[i]) == 33375` for all four i (must equal W22-A's recorded counts).
- **Gate G-id-2** `tokenize(scan/pin-1025/prompts1.json) == 1010` — the value the *service* reported
  (`records/casper-records/cutverify-1025.json`), proving our local tokenizer agrees with the
  engine's. If it disagrees, fall back to `POST /tokenize {"model","content"}` on the live chat
  service (`http-profiles.md:868`; W22-A noted that `/v1/tokenize` 404s while `/tokenize` answers)
  before the window.
- Note W22-A's cuts are `ids[:D−15]` (chat-template overhead +15, measured constant across a
  17,000× range). The sequence arm has no template, so EXP-2 cuts `ids[:D]` — the sequence depth is
  the id count, and the 1,024/1,025 pair is preserved exactly.
- All six files (`ids1-512/1024/1025/1026`, `ids4-1024/1025`) sha-pinned in `w22b/PINS` before the
  window; every capture command passes `--expect-sha`-equivalent (the harness asserts on the file it
  reads, as `w21a-depth-driver.sh:169-174` does).

### 4.3 metrics (this is the "hash the logit vector" part)

1. **Row identity** — `sha256` of the raw 800,256 B row, recorded per position in
   `<prefix>.meta.json` (the existing format, `kl_capture.py:90-92`) and aggregated into
   `records/w22b-row-dedupe.json`: `{arm: {depth: {n_rows, n_distinct, shas[]}}}`. Precedent for the
   field: W22-D's `depth102_row`. **Every number in the report is derived from these meta files**,
   never from prose (the AGENTS.md §1 rule).
2. **Row difference** (new, ~50 lines, `bin/w22b-rowdiff.py A.meta+bin B.meta+bin`): for position-
   matched rows — `max|Δx_raw|` after inverting the softcap exactly (`x = 30·atanh(v/30)`; the store
   is `30·tanh(x/30)`, so the inverse is exact up to f32 rounding) and `max|Δv|` on the capped value;
   the columnwise ULP histogram (≤1 ULP vs >1 ULP); `argmax` index and value; the top1−top2 margin;
   the count of argmax changes. The margin matters: **if `max|Δx| < top1 − top2`, the argmax cannot
   flip**, which is the falsifiable half of W21-B's dichotomy.
3. **Distribution metrics** — `kl_npz.py <prefix> out.npz` (keys `d<p>`, already supports multi-row
   bins: it asserts `len(bin) == len(positions)·800256`) then the pinned scorer
   `inkling/tools/kl-stats.py` (**sha `60448f596fe32efa…`**, re-hashed this session; the same one
   W20-D used) for KL mean/p95/max, top-1 agreement %, RMS Δp.
4. **Tie-out to the text** (optional, cheap) — decode `argmax(row)` with `tokenizer.json` and compare
   against the first token of the recorded completion for the same prompt in
   `w22a-exact-bisect/records/casper-scan/rows4/1025/x4_1025_<r>.json` (`rows[].content`).

### 4.4 one new harness line for arm B

`kl_capture.py` runs one session per invocation and keeps `rows[-1]`. Arm B needs the 4 appends to
be submitted together so the engine groups them into one 4-span epoch (the way `w6a_workload.py
--nsess 4` does for chat). Add `bin/w22b-kl-multi.py` (~60 lines): read `ids4-<D>.json`, spawn the 4
`kl_capture.py` invocations behind a start barrier (file-gate + `wait`), one output prefix per
session; or (equivalent) `for p in 1 2 3 4; do kl_capture.py … p$p.bin 4096 & done; wait`. Row→
session attribution comes from each process's own `.meta.json`.

### 4.5 verdict rules (mechanical, pre-registered)

Let `S(arm, D)` = the set of distinct row shas at depth D across reps.

1. `|S(C, 1025)| > 1` while W22-A's text at that cell was unique → **W21-B confirmed directly**: the
   compute varied sub-ULP and the fingerprint could not see it. (Highest-information, lowest-cost
   result in the design.)
2. `|S(C, D)| = 1` for all D and `|S(B, 1024)| > 1` → the variation is **specific to multi-row
   epochs** (row↔epoch assembly / multi-row prefill compute), confirming W22-A's §PF-3 in logit
   space; quantify with `rowdiff` and check the argmax against W22-A's 4 families.
3. `|S(B, 1024)| = 1` and `|S(B, 1025)| > 1` → the multi-row cell is deterministic at 1,024 and
   varies at 1,025 — the second-epoch (1-token span) path is the locus; the follow-up becomes
   `rows=2 @ 2049-vs-2048`.
4. Any pair of rows with `max|Δx_raw| < top1 − top2` **and** different argmax → the row metric is
   wrong (impossible), i.e. an instrument failure; stop and investigate before scoring anything.
5. Any capture `REFUSED` (pad sentinel, registration, short row) → stop reason, no partial verdict.
6. Intra-process control (arm A's duplicate rows at 512 and 1,024) is reported separately, never
   merged into `S` — two sessions computing the same prefix in one process is a different question
   from two reps across a restart.

### 4.6 cost (derived, from measured precedents)

| item | value | source |
|---|---|---|
| restart → `registration=ready` (kl arm) | **3.0 s** | `w20d .../records/casper-window/poll-start-b-*.log`, `poll-start-c-*.log`, `poll-c2-restart-*.log` |
| restart → ready (production arm) | 6.0 s / 6.2-6.3 s | `poll-restore.log`; `tools/c2/apu-test-tiers-20261206/NOTES.md` |
| full W20-D window (preflight + 2 package swaps + 2 restarts + restore + verify) | **58 s** (21:58:03 → 21:59:01Z) | `w20d .../records/casper-window/driver.log` |
| one `kl_capture.py` (103 ids → 1 row, 800,256 B) | < 2 s | same driver.log (probe+capture in the same second) |
| W22-A chat round at 1,025 (4 sessions × 256 tok) | 11.7 s wall | `records/casper-scan/rows4/1025/x4_1025_1.json` |
| **W22-B estimate** | 1 package install + 3 deck swaps + 12 per-rep restarts ≈ 13 × ~10 s restart + 12 capture rounds + preflight/restore ≈ **25-35 min card**, well inside the ≤ 90 min window convention | derived |
| artifacts | 72 rows × 800,256 B = **57.6 MB raw**, ~21 MB gz (2.67× — W22-D recorded 19.2 MB → gz 7.2 MB) | derived from rows × measured ratio |

### 4.7 procedure (the runbook the dispatcher executes)

1. **Stage on venus.** `w22b/PINS` from §1.5 (6 package files + `5a2d7b11` + the 2 new decks + the 6
   id files + `kl_capture.py` + `kl_npz.py` + `kl-stats.py 60448f59…` + `w22b-rowdiff.py` +
   `w22b-kl-multi.py`); `bin/w22b-stage-check.sh` (mirror of the `w20d-stage-check.sh` pattern:
   `sha256sum -c` every staged file against PINS; fail-closed).
2. **Preflight on casper** (adapt `window_w20d-twin.sh:93-97` `verify_prod` + `w20d-restore-verify.sh`
   `b8a4e2a2…`, which W22-A's report says passes when invoked from its staged path — reuse fix
   `bash "$STAGE/w20d-restore-verify.sh"`): unit active; ddir contents exactly
   `10-variant.conf 20-stop-timeout.conf`; six production pins; `--model=` path resolves; back up
   `10-variant.conf` byte-identically; refuse if any pin mismatches (the W19-A lesson: never
   transcribe a sha from rendered text — hash the file).
3. **Install pkg-kl-B** with the `cp → .new → sha verify → atomic mv` pattern (`window_w20d-twin.sh:111-123`;
   the package files are hardlinked — a truncating `cp` clobbers every sibling inode).
4. **Arm loop.** For each deck in {A `5a2d7b11`, B `w22b-kl-rows4-p4096`, C `w22b-kl-rows1-p4096`}:
   write the drop-in to point at that deck, `systemctl restart`, poll `registration=ready` for the
   deck's model name (timeout 840 s, `registration_poll.py 06a41442…`), then per rep: cold restart →
   poll → capture (`timeout 600`) → next rep. `kl_probe.py` gate before each arm's first capture.
5. **Restore (mandatory, last phase).** Restore the backed-up drop-in + all six package files,
   restart, and run the pinned `w20d-restore-verify.sh`; require `VERIFY_FAILS=0`; write
   `records/restore-verify.txt` + `records/pins-after.txt` (W22-A's rc=127 driver defect is recorded —
   call the script by its staged path).
6. **Score on venus** (§4.3) and write `records/w22b-row-dedupe.json` first, then any table.
7. **Serialisation.** Run only when no other card window is live (W22-A's window ended 23:20Z; W22-D's
   windows M/O are queued ahead/behind) — one `loom-serve` per device, GPU 0 / qwen / `casper-gpu-api`
   untouched.

---

## 5. Risks and how the design answers them

| risk | answer |
|---|---|
| The KL arm's geometry is not production's, so a clean row could be read as "the chat fanout is unexplained" | That is why arm B exists: rows 4 / prefill 4,096 is the *same* epoch geometry as `7581042b…`/`41ee65fe…`, and arm C matches W22-A's EXP-1 rows=1 arm. Every arm is judged against its own text-level precedent, never against a different cell. |
| `capture_slots = min(span_capacity, rows)` silently truncates rows | The §1.2 table computes the slots per deck *before* staging (this is exactly the trap that kills a 4-session arm on an 8,192/p4096 deck: 2 slots < 4 spans). |
| Caching (session/prefix) fabricates a row | The patched arm defines `@llm.prefix_cache 0`; per-rep cold restarts zero the session cache; the intra-process duplicate is reported separately (rule 6). |
| Softcap compression hides tiny differences | `rowdiff` inverts the cap exactly (`30·atanh(v/30)`) and reports both capped and raw magnitudes plus the ULP histogram. |
| Deck-name collision (every arm's model name differs) | Deck names `w22b-kl-rows4-p4096` / `w22b-kl-rows1-p4096` are unique; the poll asserts on the exact name, as W20-D does (`MODEL_ID=w18d-kl-seq`). |
| Shipping a new deck breaks the pinned-deck convention | Two new JSON files, sha-pinned in the lane, leaving `7581042b…` and `5a2d7b11…` untouched — the pattern W22-A used for `41ee65fe…` and W22-D used for `dbddd637…`. |

---

## Friction

**Unclear directions**
1. The brief's *"P001/P002"* is not a resolvable identifier: `grep` for `P001|P002|P-001|P-002` over
   all of `refbase-20261215` and `inkling/{docs,*.md}` returns nothing. I answered for prompts 0 and 1
   of `w22a-exact-bisect/work/scan/pin-1025/prompts.json` (`f76e7bf6…`) — the 1,025-token cut whose
   outputs form the duplicated pair in the `[2,2,1,1]` repertoire — and said so rather than guessing
   silently. A lane id scheme (`W22-A x4_1025_1..6`, `p0006..p0010` in the W18-D pids record) exists
   and would have been enough.
2. The brief's package pins *"kl-B 69e53f87 with llm 416dcf13"* match nothing in either repo (grep,
   this session); the records for the deployed program's capture package say **llm `9e5c760f`** and the
   `416dcf13` llm belongs to a different arm. Two of the four "deployed files" citations in the brief
   (`w10a-deploy/evidence/preflight-inputs/control.loom ebe653e0`, `model.json 00c66e64`) were correct
   and I re-hashed both live; the *reference* package (`inkling/reference/inkling-package`, llm
   `4608e5a8`) is not the live program, which cost a detour.
3. `llm.logprobs: false` quoted in the brief is from the KL card `ea19784b`; the **production** card
   has no `llm.logprobs` key at all (only `llm.logits: false`). The wording implied otherwise.

**Surprising defaults**
1. `@llm.logit_slots` defaults to **0** (`llm.loom:51439`) while the *only* non-zero provider is
   `prepare.loom:162-167`, inside `scf.if %logits_cfg` — so a card that enables `llm.capture_logits`
   but not `llm.logits` gets a capture region and no export slots, and a program built with
   `llm.logits: true` but compiled without the prepare block would write out of slot 5 (trap 52). Two
   coupled config keys with one default of 0 is a footgun; W15-A already hit the sibling bug (the
   `@llm.capture_logits` read-back defect recorded in `docs/KL-CAPTURE-NOTES.md` §4).
2. `prefill_capacity` is per **submission across all active rows**, not per row
   (`model-documents.md:364`) — the reason "depth 1,025 at rows=4/prefill 4,096" is a *two-epoch*
   prompt, and the fact W22-A turned into the EXP-1 verdict. Nothing in the brief pointed at it.
3. The reference tree is SDK **0.3.1** (`54b42d1d`) while the deployed binary is **0.3.0**
   (`e2c41a72`); `chat.c:1781/:1833` cites are therefore about a newer source than the running
   program. It agrees with the internal record, but the mismatch should be stated in any citation.

**Missing tooling**
1. No row-diff tool. `kl_npz.py` + `kl-stats.py` answer KL/top-1/RMS but not `max|Δlogit|`, the ULP
   histogram, argmax or the top1−top2 margin — and the margin is the quantity that decides whether an
   observed text fanout is a tie-flip. Specified as `bin/w22b-rowdiff.py` (§4.3.2).
2. No multi-session capture harness. `kl_capture.py` is one-session and keeps only `rows[-1]`, so it
   cannot express the rows=4 reproduction (W22-A's chat side has `w6a_workload.py --nsess 4`; the KL
   side has nothing). Specified as `bin/w22b-kl-multi.py` (§4.4).
3. No tokenizers venv carried forward: W22-A built a pinned 0.23.3 venv (and warns the PyPI default
   wheel is a reworked 1.0.0 binding with a different API) but it is not on venus now — only
   `tmp/w15a/tok-venv` (0.21.0). Rebuilding/pinning it is a staging step nobody owns; and W22-A's
   `/v1/tokenize` 404 vs `/tokenize` asymmetry still stands.
4. No generic single place listing decks + pins across lanes: `5a2d7b11`, `dbddd637`, `41ee65fe`,
   `7581042b` each live inside a different lane's `bin/`/`work/` and had to be discovered per lane
   (W22-D's `records/...json.decks` is the closest thing to an index).
