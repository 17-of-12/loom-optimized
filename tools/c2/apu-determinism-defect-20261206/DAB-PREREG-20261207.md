# DAB-PREREG 2026-12-07 — running D-A/D-B (the reference package) under today's constraints

**Written and committed 2026-12-07 ~11:56 UTC, on venus, before the first graded request of the
window.** This file is the pre-registration for the one experiment `PLAN.md` §3.4 /
`FINDINGS.md` §9 named as the separator and that still had not been run — now that
`M3-REPORT-20261207.md` has closed the M3 control (`refuted`, rule M3-B) and left this one open:

> **The one experiment this does not close.** The task's separating question — *is the tie-break
> instability the model's or our program's?* — is answered by the reference package
> (`a0c2d09a…`, `PLAN.md` §3.4), **not** by arm B, and that arm has still not been run.

It changes no verdict that already exists and re-registers nothing retroactively. It is the
pre-registration for **the reference arm only**: `R32` (and, secondary, `R2`).

Driver: `dab_run.py` (same directory, committed in the same commit as this file). The driver
decides nothing this file did not already fix; every open parameter is declared here and nothing
here is adjustable after the first request.

---

## 1. The pre-registered rule, quoted verbatim

`PLAN.md` §3.4 ("Decision rules — written before the first graded request"), the rows this window
can fire, quoted in full:

> Let `A32` = arm A's distinct count at 32k, `R32` = arm R's at 32k, `A2`/`R2` = the 2k controls,
> `R32_d3` = the draft-depth-3 control.
>
> | rule | condition | verdict | what it means, and what we do next |
> |---|---|---|---|
> | **D-A** | `A32 >= 2`, `R32 == 1`, all guards pass | **the defect is in our package** | the engine *can* be deterministic across prefill epochs on this box, so the epoch machinery is not inherently racy. Next: bisect **our** program at **8k**, not 32k … |
> | **D-B** | `A32 >= 2`, `R32 >= 2`, all guards pass | **the defect is in the engine or the model** | our kernels are an amplifier, not the cause. Stop bisecting kernels. File upstream with both program hashes, both decks, the shared signature … |
> | **D-C** | `R32 == 1` at `draft_depth 0` but `R32_d3 >= 2` (or the reverse) | **the path difference is speculative decoding** | … |
> | **D-void** | any arm trips a §3.3 guard | **inconclusive** | report the guard that tripped, verbatim, with the raw rows. Do **not** substitute another prompt, another `max_tokens` or another deck to force a verdict. |
> | **D-null** | `A32 == 1` (arm A does **not** reproduce in this window) | **the window is void for arm A** | … |

`PLAN.md` §3.3 (the observable, inherited by `M3-PREREG-20261207.md` §A.5 #1):

> Per rep: `h = sha256(reasoning_content + "\n===REASONING===\n" + content)`, and
> `cached = usage.prompt_tokens_details.cached_tokens`.
>
> **Decision, per arm:** `distinct(h)` over its 3 reps at 32k.

`FINDINGS.md` §A.5 #2 (the non-degeneracy guard, inherited): *"refuse a cell whose
`len(reasoning) == 0` on any rep"*, and #3 (*"Report `cached_tokens` in-band per rep, so
cold/warm is not confounded"*).

---

## 2. Feasibility of step 2 as the task words it — settled before measuring, with receipts

The task says: *"Serve the reference package (preflight first: it needs its own weights/head/prepare,
and its storage is f16 — **if it cannot be served on this box with the current deck, say so and stop
rather than improvising a deck change**)"*, and separately: *"No deck changes."*

That question is answered here, before any request, so no judgement call happens mid-window.

### 2a. The reference package on this box is complete and its `llm.loom` is the pinned program

Read back 2026-12-07T11:55Z from `austinsr@192.168.6.143:/home/austinsr/models/Inkling-2-Mini-Swift-loom`
and, for comparison, the live arm B package `Inkling-attnv2-pool64`:

| file | reference `Inkling-2-Mini-Swift-loom` | arm B `Inkling-attnv2-pool64` | |
|---|---|---|---|
| `program/llm.loom` | `a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5` | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` | **differs** (this is the whole point) |
| `program/storage.loom` | `d1b75d6420b892c6b297ed3f73331faa349f0f0f4f514e7a450d8f9327ebc666` (f16) | `5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f` (fp8 e4m3) | **differs** |
| `program/prepare.loom` | `3450779e6f3517edbaa01927edea53a9581d3ac2c75e68adfa48dd6f08dc1cfb` | `3450779e6f3517edbaa01927edea53a9581d3ac2c75e68adfa48dd6f08dc1cfb` | identical |
| `program/control.loom` | `ce2133116d7b9d18f9af5e620522cc310ab327d316a59e88ba1639935b3d9ebd` | `ce2133116d7b9d18f9af5e620522cc310ab327d316a59e88ba1639935b3d9ebd` | identical |
| `tokenizer.json` | `440cd8cf3b7f6ba2dcd37e710aa2880e2a306306b2af2f075703177d84c2c8be` | `440cd8cf3b7f6ba2dcd37e710aa2880e2a306306b2af2f075703177d84c2c8be` | identical |
| `llm_config.json` | `26279f6d51a7053cdcea6a8a98baf061cd05b8e14a2a9b180e591e237e626077` | `26279f6d51a7053cdcea6a8a98baf061cd05b8e14a2a9b180e591e237e626077` | identical |
| `weights.loom` | `9f1aa250572ffb5dd047e0d3b3209d008c2c85d2aec9f9fc394f758b2fb215e0` | `9f1aa250572ffb5dd047e0d3b3209d008c2c85d2aec9f9fc394f758b2fb215e0` | identical |
| `model.json` | `9d53380e47f2d26c1d86371dae32522b0f805d15a3037588fe7d78099c62c558` | `9d53380e47f2d26c1d86371dae32522b0f805d15a3037588fe7d78099c62c558` | identical |

`amodel.loom`, `head_weights.loom` (`746132fc…`), `program/service.loom` (`5dcd083b…`) and the two
`program/vision_*.loom` (`49eba21b…`, `a58e5f7f…`) are likewise present and identical between the two
packages; the `weights/` directory (the nvfp4-q8 GGUF, the dspark GGUF and the mmproj — 18 GB total)
is present, so **the reference package does have its own weights, head and prepare** as the task
requires. `a0c2d09a893c…adc1fc5` is byte-for-byte the pinned reference `llm.loom`
(`docs/20-DEPLOYED-KERNEL-INDEX.md`, and the `vm-versions` local op `ref/`).

**Consequence the task states and the shas confirm, and which strengthens §3.4:** arm B *is* the
reference package with `llm.loom` + `storage.loom` replaced — same weights, same tokenizer, same
`prepare.loom`. So this window is **not** the "different tokenization family" comparison §3.5 feared:
the reference arm and the M3 arm B arm tokenize the graded prompt identically (§4 G4 checks it in
band). The two arms differ in exactly the two files whose difference is under test.

### 2b. "The current deck" cannot name the reference package — but an existing, unmodified deck can

`serve_deck.sh <deck.json> …` writes `--model=<deck.json>` into the serve unit, and a deck's
`model.path` is the package. The live production deck `inkling-apu-pool64.json`
(`890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d`) names
`/home/austinsr/models/Inkling-attnv2-pool64/model.json`, i.e. arm B. **Served as-is it cannot serve
the reference**, and editing it would be the deck change the task forbids.

The non-improvised route exists and is used: the reference's **own committed deck**
`inkling-2-mini-swift-loom.json`, on the box at
`/home/austinsr/loom-decks/inkling-2-mini-swift-loom.json`, sha256
`6859f22595d135b1dbf9c53cbd7d2ee37cba9291ea0f789dc67781be502a7573`, byte-identical to the repo copy
`tools/c2/apu-reference-diff-20261203/deck-inkling-2-mini-swift-loom.json` and unmodified since
2026-12-03 18:46. It is the deck `PLAN.md` §2 pins as arm R's, it is the deck the 2026-12-03/04
reference-diff window served, and using it writes no new deck and edits no deck. The production deck
is untouched and is restored afterwards.

### 2c. The f16 storage is servable at the pool size the current serve uses

`tools/c2/apu-f16-fault-20261206/FINDINGS.md` Verdict 1 (receipt `data-evidence/stage0.json`, read
from a live serve of this exact package): `kv_position_bytes 2048`, `plane_count 16`,
`bytes_per_position 32768`, `memory_bytes_status 68719476736` (= 64 GiB), `derived_pool 2097152`,
`derived_pool × 32768 == memory_bytes` (`holds: true`). So the f16 reference at
`--memory_bytes=64gib` — the value both this box's production serve and the reference-diff window
use — gives exactly the arena that program addresses: no 2× disagreement, which is the geometry
condition `AGENTS.md` trap 46 asks for. Trap 46's wedge was the *variant* whose program and storage
disagreed, and its rule ("prove the arena geometry agrees **and** pass the reduced-shape L1 chain")
is written for an f16 variant of *our* program; here program and storage are one published pair, and
that pair served on this box with 0 compile errors and a correct completion. **Verdict: serve it.**
The residual risk (a GPU wedge needing a human reboot) is stated in §7.

---

## 3. What is executed, and exactly how it deviates from §3.4 as written

The task allows *"follow it, or say precisely why it cannot be executed as written"*. Here is the
difference, declared before measurement, with the reason and the consequence.

| PLAN item | as written | executed here | why / consequence |
|---|---|---|---|
| P3 / P5 — the arm R decks | render `inkling-2-mini-swift-detcap0-d0.json` (cap 8→0) and the cap0-d3 control | **not rendered**; the reference is served with its own committed deck, `prefix_cache_capacity 8`, `draft_depth 3` | the task forbids deck changes. Consequence 1: **D-C cannot be evaluated** (it needs the reference at both `draft_depth` 0 and 3). Consequence 2: rep 1 is cache-cold and reps 2–3 are prefix-cache-warm — the *same shape* as M3's arm-B triple (cap 16, r1 cold, r2/r3 warm), which is what makes `R32` comparable to `B32`; it is recorded per rep (A.5 #3) and stated in the report as the same limitation M3's report carries. |
| P1 / P2 — arm A in this window | render the arm-A cap0 deck, serve arm A, measure `A32` in-window | **arm A is not served**; `A32` is taken from the committed record | the task's boundaries: no deck changes, and arm B must be restored (serving arm A would need a second package swap and the `inkling-apu-pool64-bf-cap0` deck). Consequence: **D-null cannot be evaluated** — D-null is defined on the *in-window* `A32`. The committed values are used instead (§4b). |
| P4 — the graded reps | 3 × 32k + 2 × 2k, `/tokenize` ≥ 8,192 | 3 × 32k (the decision cell) + 2 × 2k (secondary, §5) | the task fixes "3 reps per arm" at 32k; the 2k pair is PLAN's own §3.4 secondary statistic and costs ~4 s |
| P6 — restore | `serve_deck.sh …/inkling-apu-pool64.json inkling-apu-pool64 64gib detdef-restore` | exactly that (label `dab-restore`), plus the §7 verification block | |
| M3's client lock | none existed (`M3-REPORT-20261207.md` Friction: *"no client lock or lease"*) | a window lock + `ss` snapshots before and after (§6) | closes the M3 friction for this window |

Everything else (§3.2 request shape, §A.5 #1 observable, §3.3 guard form) is unchanged.

---

## 4. The parameters, all frozen here

### 4a. The arm

| field | value |
|---|---|
| host / url / ssh | `strix-play`, `http://192.168.6.143:8402`, `austinsr@192.168.6.143` |
| package | `/home/austinsr/models/Inkling-2-Mini-Swift-loom` |
| expected `program/llm.loom` | `a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5` |
| deck | `/home/austinsr/loom-decks/inkling-2-mini-swift-loom.json`, sha `6859f22595d135b1dbf9c53cbd7d2ee37cba9291ea0f789dc67781be502a7573` |
| `--memory_bytes` | `64gib` (the value the current serve and the reference-diff window both use) |
| serve tool | `/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh`, sha `b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10` (= the repo copy at HEAD; the *uncommitted* working-tree edits in `apu-determinism-20261203/` belong to another lane and are not used) |
| model id | `inkling-2-mini-swift-loom` |
| label | `dab-ref` (serve), `dab-restore` (restore) |
| driver | `dab_run.py`, results dir `results/<runid>` |

### 4b. The comparison set (committed, not re-measured — see §3)

| arm | program | 32k/256 on prompt `87a94251…`, greedy | source |
|---|---|---|---|
| A (fp8, the 2026-12-03 window) | `4632583b…` | `f230b443ab406352a2e5bae70cf3acd8b93db3d623ed84ceac132d3a09c2a33d`, `91f1e90b77b0e94e28220ae05a4d3be33cbacaa49fd04de7cd7ef763eb4b063d`, `47c57fa0411b02d60c3a1120ef3c6f760c290d31f975a728db433e8f08afa958` → **`A32 = 3`** | `tools/c2/apu-determinism-20261203/results/matrix.json`, cell `"32k same prompt (cap0, H-cache)"`, `prompt_id P41`, all three reps `cached = 0`, `finish = length` |
| A2 (same window, 2k) | `4632583b…` | `8f21054b81b1dd445131d24c1b53b7b1a48414c0cfee1dedd015e41d788a1609`, `n_reps 2`, `distinct 1` in **both** 2k cells (`"2k same prompt (cap8, control)"` and `"2k same prompt (cap0, control)"`) → **`A2 = 1`** | same file; `apu-determinism-20261203/PLAN.md:27` — "Every graded request: `temperature 0.0`, `max_tokens 256`, streaming", so the 2k cell matches this window's `max_tokens` too |
| B (the current arm, fp8, d0) | `c8ab834b…` | `4450653d2cc7d33f…` ×3 at 772 chars → **`B32 = 1`** | `M3-REPORT-20261207.md`, run `20261207T113201Z` (commits `f6bb316`, `c6267ad`) |
| **R (this window)** | `a0c2d09a…` | **to be measured = `R32`** | this pre-registration |

`A32 >= 2` (3 distinct) and `A2 == 1` and `B32 == 1` are taken as given, so the D-A/D-B condition on
arm A is satisfied on record and the only unknown is `R32`.

### 4c. The request (identical to M3-PREREG P3/P4, so the rows are joinable)

```
content        = the 32k prompt from apu-determinism-20261203/results/prompts-fit.json
                 sha256(text) = 87a94251db5946e4b67c0dbec7a3fe5ab8cf681eaad8918ca147a418bcf16569
                 (88,093 chars / 31,996 tokens per prompts-fit.json, re-measured 2026-12-07;
                 `M3-REPORT-20261207.md` Friction records the committed text as 88,171 chars — the
                 doc/artifact disagreement is open and filed; the driver pins the sha, not the count.
                 The reference's tokenizer.json is the same 440cd8cf… file arm B uses, so the token
                 ids are the same ones M3 sent.)
max_tokens     = 256        temperature = 0 (greedy)     stream = true
session        = dab-R-32k-r{1,2,3}
secondary pair: the 2k prompt sha e635c5f3808cce0e69b1386c12ed5b8c52c25fa9e460ce15bb664600997a281f
                 (1,996 tokens, 5,387 chars), max_tokens 256, sessions dab-R-2k-r{1,2}
```

The 32k triple is the decision cell. The 2k pair is recorded and reported but **does not gate**
`R32` (the task fixes the rep count at 3 for the 32k cell; §3.4 names `R2` as a secondary).

---

## 5. The observable (frozen)

Per rep, same as `M3-PREREG-20261207.md` P1 / `PLAN.md` §3.3 — both orderings, so the rows join to
the 20261203 matrix **and** to the M3 rows (the `m3_dirty_arena.py` helpers, byte-identical):

```
h_a5        = sha256(reasoning_content + "\n===REASONING===\n" + content)
h_det20261203 = sha256(content + "\n===REASONING===\n" + reasoning_content)
sha_reasoning, sha_content, len_reasoning, len_content,
completion_tokens, prompt_tokens, cached_tokens, finish_reason, ttft_s, wall_s, chunks, ok
```

`R32 = |{h_a5 over the three 32k reps}|`; `R2 = |{h_a5 over the two 2k reps}|`.

---

## 6. The guards (all pass or the window is `D-void`), and the lock

| id | requirement | how it is checked |
|---|---|---|
| G0 | preflight refuses everything else: `hostname == strix-play`; the two units `loom-serve-apu` + `loom-pool-guard-apu` both `active`; the **live** `llm.loom` sha equals `a0c2d09a…` after the reference serve; the reference deck sha equals `6859f225…`; the production deck sha equals `890fbb84…`; the local prompt sha equals `87a94251…`; the 2k prompt sha equals `e635c5f3…`; `MemAvailable > 40 GiB`; the serve produced `registration = ready` with `compilation.errors == 0` and answered `17 x 23 -> 391` | `dab_run.py` preflight + the captured `serve_deck.sh` stdout |
| G1 | the program is re-read **before every single request** and must still be `a0c2d09a…` (the `m3_dirty_arena.py` G4 pattern; the arm B deploy's own rule) | ssh `sha256sum` before each of the 5 requests |
| G2 | `len(reasoning) > 0` on every rep (A.5 #2). Empty `content` is expected at 256 max_tokens (A.5 #2's precedent: arm A's content was empty 39/39) and is recorded, not treated as a trip | per rep |
| G3 | `finish_reason == "length"` on every rep — a refused or truncated stream is not a determinism sample | per rep |
| G4 | `usage.prompt_tokens` is **identical across the three 32k reps** and ≥ 8,192 (PLAN P4's floor). The observed count is also compared to the 32,011 M3 measured from arm B with the same tokenizer, and reported; a difference there is reported as a deviation, not smoothed | per rep + `POST /v1/tokenize` (attempted and recorded; the binding number is the in-band `usage.prompt_tokens`, as in M3) |
| L1 | **client-side lock**: `flock -n /home/austinsr/.loom-apu-window.lock sleep 7200`, launched over ssh and held for the whole window (advisory — only clients that use the same lockfile cooperate), plus `serve_deck.sh`'s own `~/.serve-deck-loom-serve-apu.lock` for the two unit writes | the holder pid and its exit status are recorded in `lock.json`; if the lock is already held the window refuses. **Amended after two aborted attempts (runs `20261207T122647Z`, `20261207T122958Z`) and before any graded request:** the original `flock -c 'sleep N'` ran the sleep as a *child*, so killing the ssh client left pid 563220 holding the fd and every later `flock -n` returned 1 (M3's friction — "no client lock or lease" — now has a working implementation). The driver now uses the argv form `flock -n LOCK sleep N`, records the remote holder pids, kills them by pid on release, and proves release with `flock -n LOCK -c true` (`lock.json` → `lock_verified_free_after_release`) |
| L2 | **`ss` snapshots before and after** the window: `ss -tanp` (all TCP) and `ss -tn state established`, plus `who` and `pgrep -fa loom-serve` on the box. Both snapshots are saved as artifacts and pasted in the report; any established connection to `:8402` other than the driver's own is named in the report | before/after the 5 graded requests |

(L2 note for the report: M3 recorded `192.168.6.148:40846` as a foreign connection during its window.
`192.168.6.148` is this host — venus, `austinsr-Venus-series`, confirmed with `ip -4 -o addr show`
2026-12-07. The driver runs on venus, so M3's "connection from another host" was its own client; the
snapshot here is the record that lets that be checked rather than argued.)

If any guard trips: verdict `D-void`, report the guard verbatim with the raw rows, and per §3.4
**no** substitution of prompt, `max_tokens`, or deck.

---

## 7. The serve plan, the fallback, and the restore

1. **lock** — §6 L1, then the before-snapshot (§6 L2).
2. **serve the reference** —
   `ssh austinsr@192.168.6.143 'cd ~/apu-rebase-l2-20261207 && PROBE_TIMEOUT=900 ./serve_deck.sh /home/austinsr/loom-decks/inkling-2-mini-swift-loom.json inkling-2-mini-swift-loom 64gib dab-ref'`.
   The tool backs both units up into `~/deploy-backups/` with sha sidecars, refuses to overwrite a
   backup, renders the units from the deck, restarts, waits for `registration = ready`, requires
   `compilation.errors == 0` and a `17 x 23 -> 391` completion, and **on any failure restores the
   backups automatically** (the trap-29 behaviour). Stdout is saved whole to
   `results/<runid>/serve-reference.txt`.
   *Fallback:* if the reference cannot be served, the task says that **is** the result: record
   `serve-reference.txt`, confirm the auto-revert restored arm B (program `c8ab834b…`, units,
   `/v1/models`, a 391 completion, new MainPID), and report `R32 = not_attempted` with the failure
   text. No improvised deck, no second attempt with different fields.
   *Risk stated:* `AGENTS.md` trap 46 — an f16-KV serve on this box wedged once (2026-12-06) and
   needed a human reboot. That wedge was a program/storage addressing disagreement in a variant; here
   the pair is the published one (§2c) and it served here before. The risk is not zero and is
   accepted because the task asks for this arm.
3. **the 5 graded requests** — §4c, G1 before each.
4. **restore arm B** —
   `ssh … 'cd ~/apu-rebase-l2-20261207 && ./serve_deck.sh /home/austinsr/loom-decks/inkling-apu-pool64.json inkling-apu-pool64 64gib dab-restore'`,
   then the verification block: `llm.loom == c8ab834b…`, `inkling-apu-pool64.json == 890fbb84…`, both
   units `active`, `/v1/models` non-empty and listing `inkling-apu-pool64`, `registration = ready`,
   a real completion containing **391**, and the **MainPID** before and after with the note that the
   restore restarts the unit, so the MainPID necessarily differs from `549615` (the pid M3 and this
   window's preflight saw) — unlike M3, which measured without a restart, this window cannot claim
   `service_never_restarted`, and does not.
5. **after-snapshot** (§6 L2), then `results/<runid>/{preflight,serve-reference,rows,tokenize,restore,ss}.json`
   + `run-<runid>.log`.

---

## 8. What this window will not claim

- It does not evaluate **D-C** (needs the reference at `draft_depth` 0 **and** 3; only d3 is served —
  §3). If `R32 >= 2`, the speculation-vs-arithmetic residual stays open and the report must say so.
- It does not evaluate **D-null** (needs an in-window arm A measurement — §3).
- It does not separate "our kernels" from "our fp8-KV state path" (`PLAN.md` §3.5) — for D-A the
  report must carry that caveat verbatim.
- It does not re-register any existing verdict, and it is not the M1 scan or the M2 dispatch-count
  check (both still unrun).
- One window, one service incarnation for the 3 reps. The reference arm's absolute output cannot be
  compared to arm B's (different program, different KV dtype); only the intra-arm *distribution* is
  the measurement. Content-level agreement between arm R and arm B is reported as a coherence
  observation, never as a determinism result.
