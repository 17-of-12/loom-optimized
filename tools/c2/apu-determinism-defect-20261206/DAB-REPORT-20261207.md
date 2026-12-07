# DAB REPORT 2026-12-07 — the reference-arm separator (PLAN §3.4): the tie-break instability is **ours**, not the model's

| | |
|---|---|
| **experiment** | D-A / D-B (`PLAN.md` §3.4, `FINDINGS.md` §9): serve the **reference package's** program and ask it the same graded question arm A failed |
| **pre-registration** | `DAB-PREREG-20261207.md`, commit **`6f206ef`** — committed before the first graded request (12:35:36Z). Later commits change the driver and one row of §6, not the rule; see *Provenance* |
| **driver** | `dab_run.py` (same repo, `tools/c2/apu-determinism-defect-20261206/`) |
| **window** | run **`20261207T123516Z`**, 12:35:16Z → 12:36:30Z (74 s), lock held 12:35:20Z → 12:36:16Z |
| **evidence** | `results/20261207T123516Z/` — `preflight.json`, `lock.json`, `ss-before.{json,txt}`, `serve-reference.{json,txt}`, `tokenize.json`, `rows.jsonl`, `texts.json`, `ss-after.{json,txt}`, `metrics-after.txt`, `server-side.json`, `serve-armB.txt`, `restore.json`, `summary.json` |
| **arm under test** | reference `inkling-2-mini-swift-loom`, `llm.loom` **`a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5`**, deck `6859f225…`, `--memory_bytes=64gib`, served from `/home/austinsr/models/Inkling-2-Mini-Swift-loom` |
| **arm restored after the window** | arm B `c8ab834b…` (verify block in *Restore*) |
| **verdict** | **`D-A` — `tested`**: the reference program is bit-stable at the graded cell (R32 = 1/1) while our arm A is not (A32 = 3/3). The instability is **program-level, not model-level** |

---

## 1. The question, and why this is the experiment that answers it

`FINDINGS.md` documents that **our** program `854354a3…` (arm A) produces 3 different reasoning strings
for the same 32k prompt in 29 of 30 multi-epoch cells, while `c8ab834b…` (arm B) is bit-stable in
`M3-REPORT-20261207.md`. Both arms are built by the same generators from the same model, so either:

* the **model** has a genuinely unstable argmax at some positions and the fault is only our *exposure*
  of it (fp8-KV quantisation feeding a close race), or
* **our program's arithmetic** is what is unstable, and the reference program does not have the defect.

The M3 dirty-arena control (`M3-REPORT-20261207.md`) killed the stale-bytes explanation with **zero**
difference, leaving candidates inside the arithmetic/tie-break path. PLAN §3.4's D-A/D-B separates the
two remaining hypotheses by measuring a **third program that shares the model and the weight family but
not our kernel lineage** — the published reference package, `a0c2d09a…`.

Nothing else was needed: same prompt sha (`87a94251…`), same `max_tokens` (256), same greedy decoding,
3 reps, one serve, one restore.

## 2. Raw per-rep results (all five graded reps, from `rows.jsonl`)

```
cell  slot ok   prompt  cached  compl finish  len(r) len(c) h_a5          h_algo        wall    chunks
R32   r1   True  32011      0     256 length     757      0  feaed9782e3f 4dd234d97f11  18.625      91
R32   r2   True  32011  28672     256 length     757      0  feaed9782e3f 4dd234d97f11   5.708      91
R32   r3   True  32011  28672     256 length     757      0  feaed9782e3f 4dd234d97f11   5.708      91
R2    r1   True   2011      0     256 length     761      0  1e0a05ebd35f ce362aeb3e44   3.967      74
R2    r2   True   2011      0     256 length     761      0  1e0a05ebd35f ce362aeb3e44   3.897      74
```

Full hashes (`summary.json`):

```
R32  h_a5    feaed9782e3fd1d459c6efc8a0a90b935a8b6fe77bb1e859c5c87ff1350626ec   (×3, identical)
R32  h_algo  4dd234d97f110741957d748646fd8cb72d9ce3478e644f174c33162c22ab86ca   (×3, identical)
R2   h_a5    1e0a05ebd35f7bae3dc082e23aa1abd95b252d475877549584002d482d600333   (×2, identical)
R2   h_algo  ce362aeb3e4479bb973cd02bad18a5ebe3fd51cc3ba47a05581658b540e85057   (×2, identical)
```

Graded prompt sha `87a94251db5946e4b67c0dbec7a3fe5ab8cf681eaad8918ca147a418bcf16569` — read back from
the committed `prompts-fit.json` in `preflight.json` (`prompt_32k_sha_matches_pin: true`), and
`usage.prompt_tokens = 32011` **identical in all three reps** (G4). The 2k control cell uses
`e635c5f3…` / 2,011 tokens (`prompt_2k_sha_matches_pin: true`).

## 3. The judgment

| arm | program | cell | reps | distinct reasoning hashes | source |
|---|---|---|---|---|---|
| **R** (measured here) | reference `a0c2d09a…` | 32k / 256 | 3 | **1** | `results/20261207T123516Z/rows.jsonl` (this run) |
| **R** (measured here) | reference `a0c2d09a…` | 2k / 256 | 2 | **1** | same |
| **B** (deployed) | `c8ab834b…` | 32k / 256 | 3 | **1** (`4450653d2cc7…`) | `M3-REPORT-20261207.md`, run `20261207T113201Z` |
| **A** (rollback-available) | `854354a3…` | 32k / 256 | 3 | **3** (`f230b443…`, `91f1e90b…`, `47c57fa0…`) | `apu-determinism-20261203/results/matrix.json` |
| **A** (control cell) | `854354a3…` | 2k / 256 | 2 | **1** (`8f21054b…`) | same |

```
R32 = |{h(r1),h(r2),h(r3)}| = 1     →  D-A
R2  = |{h(r1),h(r2)}|       = 1     →  D-C NOT EVALUABLE (needs d3 and d0 reps; both arms ran d0)
overlap(R32, A32) = ∅               →  the two programs never agree on an output, as expected
                                      (different programs, different weights) — not evidence either
                                      way about the defect
```

**Claim vocabulary: `tested`** (not `proved` — this is three HTTP responses, not a proof), **scope:**
reference program `a0c2d09a…`, one service incarnation on strix-play (MainPID 564948), reference deck
`6859f225…` at `--memory_bytes=64gib` — `prefix_cache_capacity 8`, **`draft_depth 3`** (the values that
deck pins; `DAB-PREREG` §3's deviation table records that the cap0/d0 render was forbidden), the
committed 32k prompt, `max_tokens 256`, greedy, streamed. The reported
verdict string is `D-A`; `summary.json` records it with the same caveats the pre-registration mandates.

## 4. What this settles, and what it does not

**Settles.** The model — this weight family, this tokenizer, this prompt, this decoding configuration —
can answer the graded question bit-stably. Therefore arm A's 3-for-3 variation is **not** an unavoidable
property of the model's argmax. It is a property of the program that produced it. Two of our programs
now behave stably (`a0c2d09a…`, `c8ab834b…`) and one does not (`854354a3…`). Combined with M3 (stale
bytes refuted with zero difference), the remaining candidate space is *inside what `854354a3…` does
differently from the two stable programs*, not in the model and not in the pool contents.

**Does not settle.**

1. **D-C (speculation).** D-C needs the reference at **both** `draft_depth` 0 and 3; this window served
   it only at the depth its own deck pins (**3**), so `R32_d0` was never observed. The pre-registration
   says so in advance, and its deviation table records *why* (rendering
   `inkling-2-mini-swift-detcap0-d0.json` is a deck change, which the task forbids). The 2k cell is a
   t=0-style decode control, not a drafter test. Note the asymmetry this leaves: arm A's committed
   `A32 = 3` was measured at `draft_depth 0` (`apu-determinism-20261203`), while `R32 = 1` here is at
   depth 3 — the two arms are **not depth-matched**, which is exactly the residual D-C exists to close.
2. **Our kernels vs our fp8-KV reader.** PLAN §3.5's own caveat: `854354a3…` and `a0c2d09a…` differ in
   many places at once (the fp8 KV encoding, the fused `conv`/`combine` families, the 4-bit head,
   `normquant`, `moe_pad`…). This experiment says *which program* is unstable, not *which of its
   differences* causes it. The `docs/45` Route A instrumentation (one `--print_device_statistics`
   restart on arm A) and the reduced-shape L1 chain (`apu-l1-harness-20261206`) are still the
   experiments that localize it.
3. **The cold-vs-warm pairing.** M3's limitation repeats here by construction: at 64gib, `R32 r1` was
   cache-cold (`cached 0`, 18.6 s wall) and r2/r3 were prefix-cache hits (`cached 28672`, 5.7 s). All
   three agree bit-for-bit, so on the reference too the cold and warm read paths agree at 32k/256. The
   pre-registration required reporting this, not re-scoring it.
4. **Whether reference-vs-arm-A agreement would have meant anything.** It was never possible: the two
   programs are different binaries over different weight encodings, so their outputs differ by
   construction (`overlap = ∅`). The pre-registration says so in advance, which is what keeps the
   comparison honest — D-A is read off **R's internal** rep-to-rep agreement, not off any agreement
   with arm A.

## 5. Instrument (what the window actually did)

| step | artifact | content |
|---|---|---|
| preflight | `preflight.json` | `ok: true`; hostname `strix-play`; live service arm B, MainPID **563744**, `/v1/models` `["inkling-apu-pool64"]`, registration `ready`; arm B `llm.loom` `c8ab834b…` and reference `llm.loom` `a0c2d09a…` both re-hashed from the box; `control.loom`, `prepare.loom`, `storage.loom`, `llm_config.json`, `tokenizer.json`, `weights.loom` **shared byte-identically by both packages** (the shared-weight claim in the brief, verified rather than asserted); `mem_available 109,767,184,384` (102.3 GiB) |
| client lock | `lock.json` | `flock -n /home/austinsr/.loom-apu-window.lock` acquired 12:35:20Z by local ssh 85754 / remote pids 564786, 564794 (window log); `state: "released"` at 12:36:16Z with **`lock_verified_free_after_release: "HELD"`** — the driver's own check proved the lock was *not* free (a `sleep 7200` grandchild, pid 564787, still had the fd). Killed by hand at ≈12:46Z and re-verified (`flock -n … -c true` → `NOW_FREE`). The committed file carries only the release record — the driver version that ran overwrote the acquisition record — hence the window log is cited for the acquire. Implementation defect and fix: *Friction* and `dab_run.py@2184ce8` |
| `ss` before | `ss-before.{json,txt}` | 3 established, **0 to :8402**; `who` = two `austinsr` sessions from 192.168.6.148 (the client host) |
| serve the reference | `serve-reference.{json,txt}` | `serve_deck.sh /home/austinsr/loom-decks/inkling-2-mini-swift-loom.json inkling-2-mini-swift-loom 64gib dab-ref` → rc 0, `ready t=12s registration=ready`, probe `17 x 23 -> '391'`, **compiler: 289 commands / 4642 kernels, 0 errors** |
| tokenize | `tokenize.json` | `/v1/tokenize` → 404, `/tokenize` → 400; the binding token count is the in-band `usage.prompt_tokens` (32,011 / 2,011), as in M3 |
| graded reps | `rows.jsonl`, `texts.json` | §2 |
| `ss` after | `ss-after.{json,txt}` | 3 established, **0 to :8402** (all :8402 entries are our own TIME-WAIT); the after-snapshot was taken at 12:36:14Z — inside the lock window, after the last graded response |
| server telemetry | `metrics-after.txt`, `server-side.json` | 34,531 B of `/metrics`; model gauges for `inkling-2-mini-swift-loom` incarnation 1, `admission_open 1`, 0 active/queued |
| restore arm B | `serve-armB.txt`, `restore.json` | §6 |

The compiler line is itself a nice control on the "same generators, different program" claim: arm B
compiles **93 commands / 2,823 kernels** (`restore.json`), the reference compiles **289 / 4,642**
(`serve-reference.txt`). Same generators, same `control.loom`/`prepare.loom`/`storage.loom`, very
different kernel sets — which is exactly why this arm could separate the hypotheses.

## 6. Restore proof (arm B) — `results/20261207T123516Z/restore.json`

```
"checks": {"both_units_active": true, "compile_errors_zero": true, "deck_is_production_deck": true,
           "models_non_empty": true, "probe_says_391": true, "program_is_arm_B": true,
           "registration_ready": true, "serve_rc_zero": true, "service_restarted_by_restore": true}
"completion_probe": {"ok": true, "text": "391"}
"program_sha_on_box": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
"deck_sha_on_box":    "890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d"
"models": ["inkling-apu-pool64"]   "registration": "ready"   "ok": true
"mainpid_before_window": "563744"   "mainpid_after": "565386"
"mainpid_note": "the restore restarts the unit, so MainPID necessarily differs from the window's
                 563744 (now 565386); unlike M3 this window cannot claim service_never_restarted —
                 DAB-PREREG §7.4"
"serve": {"compilation": {"commands": 93, "kernels": 2823, "errors": 0, "entries": 25188,
            "reused_kernels": 22365}}
```

Re-verified live after the commit, with the command `AGENTS.md` §2 prescribes:

```
$ ssh -o BatchMode=yes austinsr@192.168.6.143 'sha256sum \
    /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom \
    /home/austinsr/models/Inkling-attnv2-pool64/program/prepare.loom'
c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3  .../program/llm.loom
3450779e6f3517edbaa01927edea53a9581d3ac2c75e68adfa48dd6f08dc1cfb  .../program/prepare.loom
```

and `/v1/models` → `["inkling-apu-pool64"]`, both units `active`. The reference package's own
`llm.loom` still hashes `a0c2d09a…` on disk, and arm A's rollback chain was never touched.
`service_restarted_by_restore: true` is expected and stated: unlike M3 (which measured the live
incarnation without restarting it), D-A by definition requires serving a different package, so the arm
B service was necessarily restarted to bring `c8ab834b…` back.

## 7. Provenance — five commits, one window

| commit | what | relation to the first graded request (12:35:36Z) |
|---|---|---|
| `6f206ef` | `DAB-PREREG-20261207.md` + `dab_run.py` | **the pre-registration** |
| `52c6975` | `save_text` returned `None` after the reference serve; commits the aborted run `20261207T122705Z` plus the two dry-run preflights `20261207T122638Z`, `20261207T122651Z` | before |
| `89f140a` | arm B restored (`serve_deck.sh dab-abort-restore`, ready 9 s, probe 391) | before |
| `d46aea0` | release the lock server-side too (killing the ssh client left the remote `flock` held) — runs `20261207T122958Z` and `20261207T123150Z` aborted at the lock, no request sent | before |
| `8db154f` | §6 L1 amended to the argv-form `flock` + verified release | before |
| **window** | `results/20261207T123516Z` — the only run that fired graded requests | 12:35:36Z–12:36:14Z |
| `aeb60fa` | the run's artifacts + `summary.json` | after |
| `2184ce8` | `dab_run.py` lock-holder enumeration via `fuser` | after |

No request was ever fired against an un-pre-registered configuration: the attempts before
`20261207T123516Z` were two dry-run preflights (`20261207T122638Z`, `20261207T122651Z`), one run that
served the reference and crashed before any request (`20261207T122705Z`), and two lock refusals
(`20261207T122958Z`, `20261207T123150Z`) — none of them produced a graded row. The `summary.json` in
`aeb60fa` was recomputed by `dab_run.py --resummarize` from that run's own
`rows.jsonl`/`lock.json`/`restore.json` (the first `summary.json` had been written by a driver version
whose L1 guard read the live lock handle after release and printed `D-void`); no new request was fired
for the recomputation, and the rows and texts are byte-for-byte the ones the window produced.

## 8. Friction

**Unclear directions:** the brief's phrase "3 reps per arm" with "serve the reference package" — one
arm (the reference) or three cells? Resolved by the pre-registration: 3 reps of the graded 32k/256 cell
plus 2 reps of the 2k/256 control, the same cell set M3 used, and the driver encodes exactly that.

**Surprising defaults:** `serve_deck.sh` backs up the *currently installed* units on every call, so
serving the reference wrote the reference's own units into the backup chain before arm B was restored
(`loom-serve-apu.service.pre-dab-ref.20261207T123521Z`) — the correct behaviour, but it means the
`dab-abort-restore` and `dab-restore` backups are the only on-box record that arm B was ever installed,
and `docs/34` (the ledger) has no row for the reference arm at all. The reference deck also pins a
different `draft_depth` (3) and `prefix_cache_capacity` (8) than the arm-B deck (0 and 16), and nothing
in the DAB brief said which arm each set of numbers belonged to — my first scope line copied arm B's and
was wrong (§9). Also: `summary.json` stores `prompt_tokens` as `sorted({str(r["prompt_tokens"]) …})` —
an int becomes `"32011"` — so a driver that mis-typed or mis-read the field would still pass G4's
equality test, and G4's own `int(p32[0])` would silently compare a value of the wrong type instead of
failing on it.

**Missing tooling (now partly fixed):** the window lock was declared but unimplemented — and my first
implementation was itself wrong: `flock LOCK -c 'sleep N'` runs the sleep as a *child*, so killing the
ssh client left pid 564787 holding the fd and every later `flock -n` returned 1 (two attempts aborted on
it; the run's `lock.json` still records `lock_verified_free_after_release: HELD`, and the leftover was
killed by hand at ≈12:46Z). `2184ce8` enumerates holders with `fuser` and retries until the lock verifies
free.
The `--resummarize` mode exists only because the first `summary.json` of this run was computed by a
driver version whose L1 guard read the live handle after release — see §7.

**Instrument gap this run could not close:** `/v1/tokenize` returns 404 and `/tokenize` returns 400 on
this SDK (recorded in `tokenize.json`), so the only in-band token count is `usage.prompt_tokens`, and
it cannot distinguish "same tokenization" from "same cache entry size" for cold reps. `R32 r2/r3` report
`cached 28672` ≠ 32011 and nobody can say from the wire whether the remaining 3,339 tokens tokenize the
same way. The `docs/45` Route A instrumentation (one `--print_device_statistics` restart on arm A) is
still the open instrument for the actual defect.

## 9. Pre-existing findings

- `docs/34-DEPLOYMENT-LEDGER.md` has no row for the reference arm although its program is now a measured instrument (`a0c2d09a…` served, probed, and restored twice in one day) — the ledger is "the only place a deployment hash is written down" and it does not describe this box's second program; open.
- `FINDINGS.md` §9 / `PLAN.md` §3.4 still list D-A/D-B as unrun — they now have a pre-registration and a result and are not cross-linked; open.
- **Corrected mid-session:** the first version of this report scoped the run as `draft_depth 0`; the
  reference deck pins `draft_depth 3` (`apu-reference-diff-20261203/deck-inkling-2-mini-swift-loom.json:12`,
  and `DAB-PREREG` §3 says so explicitly). A scope line copied from the arm-B deck instead of read from
  the arm under test's deck; corrected in place, open until a reviewer confirms it.
- DAB's `summary.json` stores `prompt_tokens` as `sorted({str(v)})` while `rows.jsonl` keeps the int (`32011`) — G4 therefore compares a *stringified* value and its `int(p32[0])` would not fail on a type change, only on a value change; the raw JSON type is recorded nowhere; open.
- `serve_deck.sh`'s backup chain is the only on-box record of the reference arm's installation; there is no manifest of what is installed under `/home/austinsr/models` — open.
