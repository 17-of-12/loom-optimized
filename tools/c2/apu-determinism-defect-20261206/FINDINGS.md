# FINDINGS — same-path greedy non-determinism past one prefill epoch

**Written:** 2026-12-06, on venus, **read-only** (no ssh, no service command, no GPU work, no compile).
**Purpose:** to state a defect that an upstream maintainer who has never seen our tree can reproduce,
with the assertion it violates quoted, a repro that fits in a terminal, the mechanism candidates each
paired with its cheapest observation, and an explicit null discriminator. **The mechanism is not
settled here and this file does not claim it is.**

**Everything below is either (i) a quote from a file that exists, with a line number, (ii) a number
read back out of a committed artifact, or (iii) an explicit hypothesis labelled as such.**

| identity | value | how checked |
|---|---|---|
| program examined | `tools/c2/apu-spanl1-lds-20261203/base.llm`, sha256 `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`, 5,855,509 B, 83,682 lines | `sha256sum` + `wc -lc` this window |
| program it stands for | the `strix-play` production arm A (`Inkling-attnv2-pool64/program/llm.loom`) | recorded in `tools/c2/apu-spanl1-lds-20261203/REPORT.md` §"Final production state"; **not** re-verified this window (no ssh) |
| measurement window | `tools/c2/apu-determinism-20261203/`, pre-registered commit `a09bb2b…`, run 2026-12-04 03:39–03:48Z | `RESULTS.md`, `results/matrix.txt`, `results/requests.jsonl` |
| production deck | `deploy/inkling-apu-pool64.json` — `prefill_capacity 4096`, `draft_depth 0`, `continuation_epochs 1`, `prefix_cache_capacity 8`, `rows 4`, `context_capacity 196608` | read this window |
| kit under discussion | `/home/austinsr/.agents/skills/loom-benchmark/scripts/{consistency.py,gates.sh,determinism.py,bench_common.py}` | read this window |

---

## 1. The assertion, quoted

`consistency.py` asserts **two** things and excuses a divergence only when the two runs took
**different paths** (differing `cached_tokens`).

The determinism half — `consistency.py:70-74`:

```python
paths = [{} for _ in prompts]
for i, rs in enumerate(solo):
    for r in rs:
        paths[i].setdefault(r["cached"], []).append(r)
paired = [any(len(g) > 1 for g in ps.values()) for ps in paths]
repeat = [all(len({r["text"] for r in g}) == 1 for g in ps.values()) for ps in paths]
```

`paths[i]` groups the alone-runs of prompt *i* by `cached`. `repeat[i]` is "every group has one
output". The verdict text — `consistency.py:85-87`:

```python
if not all(repeat):
    print("NOT DETERMINISTIC: the same prompt alone, on the same path (equal cached tokens), gave different greedy output "
          "(a race in a kernel, not a near-tie)")
```

The excuse half — `consistency.py:76-79` and `:131`:

```python
# divergences that must be near-ties: concurrent vs alone, and an alone run on another path vs the first alone run
pairs = [(i, "concurrent", together[i]) for i in range(a.n) if not concurrent_same[i]]
pairs += [(i, f"alone with {r['cached']} cached tokens", r) for i in range(a.n) for r in solo[i][1:]
          if r["cached"] != alone[i]["cached"] and r["text"] != alone[i]["text"] and repeat[i]]
...
near = all(repeat) and bool(gaps) and all(g is not None and g <= 1.0 for g in gaps) and len(gaps) == len(pairs)
```

`gates.sh:151-152` (inside `dev_gates`) turns that into a gate result:

```bash
  run consistency "$T" "$S/consistency.py" "$url" --model "$model" --pkg "$pkg" "${LL[@]}"
  [ -n "${done[consistency]:-}" ] && { grep -q "^PASS$" gates_consistency.log || result[consistency]=1; }
```

### 1a. A same-path divergence cannot be excused — by construction, not by luck

Three independent reasons, all readable in the quoted lines:

1. **The excuse list excludes it.** `pairs` only collects a run-to-run difference when
   `r["cached"] != alone[i]["cached"]` (`:78-79`). A same-path divergence never enters `pairs`, so no
   llama.cpp log-prob gap is ever measured for it (`:99-118` is only reached through `pairs`).
2. **The escape hatch is gated on the predicate that fails.** `near` (`:131`) begins `all(repeat)`,
   and `repeat[i]` is precisely the predicate that is false for a same-path divergence. So
   `near == False` whenever the defect is present, and the final `print("PASS" if all(same) or near
   else "FAIL")` (`:134`) can only print `FAIL`.
3. **`same` is false too.** `same[i] = concurrent_same[i] and repeat[i] and …` (`:81`).

So on our data the gate does not merely fail — it fails with the *specific* message at `:86-87`,
which is the correct diagnosis and the one we are filing.

The kit also **hunts** for a same-path pair deliberately, `consistency.py:66-68`:

```python
        while len({r["cached"] for r in solo[i]}) == len(solo[i]) and len(solo[i]) < 4:
            solo[i].append(run(p))
```

With `prefix_cache_capacity 0` every run reports `cached = 0`, the set has one element, and the loop
exits immediately with `paired = True` — the gate gets a same-path comparison on its first attempt.
The excuse path is available only when the cache is *on* and the two runs disagree about it.

### 1b. Why the default gate has never seen this

The gate's prompts are built from `doc(1000)` (`consistency.py:27-28`, `bench_common.py:95-102`,
`DOC_PREFIX = {1000: (2000, 4688)}`). Measured this window from the kit's own data file:

```
doc(1000) chars = 4688
max prompt chars over all i (until body exhausted): 1372 at i = 4
=> chars/token of this doc: 4.688
chars needed for 4096 tokens at that rate: 19202
```

At the default `--n 4` the four prompts are **744 / 901 / 1,058 / 1,215 characters** (measured). And
the bound is structural, not a default: because the body is 4,688 characters, **no `--n` at all**
produces a prompt longer than **1,372 characters ≈ 293 tokens**. Against `prefill_capacity 4096`
that is **one prefill epoch, always**. The gate cannot reach the second epoch by any argument it
accepts. Reaching it would need ≈19,200 characters — 14× beyond what its generator can emit.

This is the reason the defect survived the gate: not a weak threshold, but a prompt generator that
cannot express the regime.

---

## 2. The minimal repro

Deck: `deploy/inkling-apu-pool64.json` with **exactly one** field changed,
`definition.prefix_cache_capacity: 8 -> 0`; `git diff`/`diff` the two decks and confirm they differ
only there (`det.py --phase makecap0` does this check and refuses otherwise).

```
# 1. deck = deploy/inkling-apu-pool64.json with exactly one field changed:
#      definition.prefix_cache_capacity: 8 -> 0   (diff must show only that field)
# 2. prompt = tools/c2/apu-determinism-20261203/results/prompts-fit.json  depths["32k"].text
#      88,093 chars; 31,996 tokens by POST /tokenize; sha256 87a94251db5946e4b67c0dbec7a3fe5ab8cf681eaad8918ca147a418bcf16569
# 3. three sequential requests, one session header each, nothing else in flight:
for r in 1 2 3; do curl -s http://127.0.0.1:8402/v1/chat/completions -H 'Content-Type: application/json' \
    -H "X-Loom-Session: det-r$r" -d '{"model":"inkling-apu-pool64","messages":[{"role":"user","content":"<prompt>"}],
    "max_tokens":256,"temperature":0,"stream":true,"stream_options":{"include_usage":true}}' > out$r.json; done
# 4. validity guard, else the run is VOID: usage.prompt_tokens_details.cached_tokens == 0 on all 3,
#    finish_reason == "length" on all 3, len(reasoning_content) > 0 on all 3.
# 5. DECISION OBSERVABLE:  h_r = sha256(reasoning_content + "\n===REASONING===\n" + content), r = 1..3
#    3 distinct h_r  ->  NON-DETERMINISTIC on a held path (cache off, path held, sampler greedy).
#    1 distinct h_r  ->  deterministic at this depth.
#    Never hash content alone: it is the empty string at max_tokens 256 in 39/39 recorded rows (sec. 5).
```

**Correction (2026-12-07, record repair).** Two facts inside the block above are corrected against
the committed artifact; neither is a re-measurement, and the wrong figures are left in place above
rather than rewritten.

- **Step 2's char count.** The committed `depths["32k"].text` is **88,171 chars** — `wc -c` of the
  text as stored in `tools/c2/apu-determinism-20261203/results/prompts-fit.json`, which has not
  changed since its commit `ea9068d`. The "88,093" written here and in §A.5 #4 is wrong. The
  pinned sha256 `87a94251…` is correct (it is what the artifact hashes to). The token count
  (31,996 by `POST /tokenize` under arm A's tokenizer) is a separate measurement and is untouched.
- **Step 5's observable vs the lane's instrument.** Step 5 pre-registers the *reasoning-first*
  form. The earlier lane's driver `apu-determinism-20261203/det.py:227` computes the
  *content-first* form `sha256(content + "\n===REASONING===\n" + reasoning)`, which is what that
  lane's own pre-registration (`apu-determinism-20261203/PLAN.md` §3 "Metrics (exact)") and all
  of its committed receipts specify. The reasoning-first form is this lane's pre-registered
  observable (`PLAN.md` §3.3 here, §A.5 #1 below), implemented by `m3_dirty_arena.py` (`h_a5`).
  The M3 control of 2026-12-07 recorded **both** orderings per rep and they agreed on all six
  graded reps (`M3-REPORT-20261207.md`), so no verdict in this lane depends on the choice.
  Reproducing with `det.py` yields the content-first hash; the receipts `f230b443…`,
  `91f1e90b…`, `47c57fa0…` are content-first.

14 lines. `temperature 0`, `max_tokens 256`, 3 repetitions, `cached_tokens` asserted 0 on every
request. No llama.cpp reference, no tokenizer, no log-prob channel is needed to decide it — the
observable is three hashes.

**Where the recorded receipt came from.** The committed 3/3-at-cap0 receipt is prompt **P41**
(31,996 tokens, text sha256 `43257ec0b6bb7521…`), from `results/requests.jsonl`. P41's text is **not**
committed in this tree (it came from the L2 window's `data/prompts-A.json`), so a third party
reproducing from committed artifacts uses **F45-32k** above. Both are 31,996 tokens; both diverge —
F45-32k's same-path pair (r2 × r3, `cached 28672/28672`, cap8) diverges at reasoning char 207
(`results/matrix.txt`, group `depth-32k`).

---

## 3. The evidence, pasted

`results/matrix.txt` — the seven groups that contain a **same-path** divergent pair, i.e. a pair
whose two sides report equal `cached_tokens`:

```
depth-8k (cap8, H-depth)                             3    3          no (3)
    pair r2 x r3: DIVERGES (cached 4096/4096) reasoning@159
depth-16k (cap8, H-depth)                            3    3          no (3)
    pair r2 x r3: DIVERGES (cached 12288/12288) reasoning@177
depth-32k (cap8, H-depth)                            3    3          no (3)
    pair r2 x r3: DIVERGES (cached 28672/28672) reasoning@207
32k same prompt (cap8, H-cache)                      3    3          no (3)
    pair r2 x r3: DIVERGES (cached 28672/28672) reasoning@126
32k same prompt ALONE (cap8, H-order control)        3    3          no (3)
    pair r2 x r3: DIVERGES (cached 28672/28672) reasoning@177
32k same prompt ASIDE 3 concurrent (cap8, H-order)   2    2          no (2)
    pair r1 x r2 b1: DIVERGES (cached 28672/28672) reasoning@367
32k same prompt (cap0, H-cache)                      3    3          no (3)
    pair r1 x r2: DIVERGES (cached 0/0) reasoning@185
    pair r1 x r3: DIVERGES (cached 0/0) reasoning@185
    pair r2 x r3: DIVERGES (cached 0/0) reasoning@207
```

The cap0 triple is the clean case: three fresh runs, `cached = 0` on all three, three distinct
`output_sha256`, all `finish = length`:

```
P41 rep 1 cond cap0 depth 32k tokens 31996 cached 0 outsha f230b443ab406352 ttft 22.798
P41 rep 2 cond cap0 depth 32k tokens 31996 cached 0 outsha 91f1e90b77b0e94e ttft 22.679
P41 rep 3 cond cap0 depth 32k tokens 31996 cached 0 outsha 47c57fa0411b02d6 ttft 22.732
```

and the 2k controls are byte-identical in every group they appear in (`depth-2k` 3/3 identical,
`2k … (cap0, control)` and `(cap8, control)` 2/2 identical each).

**The gate's own verdict on this data**, applied to the cap0 triple: `paths[0] = {0: [r1, r2, r3]}`,
`paired = True`, `repeat = False`, so `:86-87` prints *NOT DETERMINISTIC … (a race in a kernel, not a
near-tie)*, `same = False`, `near = False`, and the gate prints `FAIL`.

One example of the divergence, verbatim (`results/requests.jsonl`, P41 cap0 r1 vs r3, first
difference at reasoning char 185):

```
 r1 ... '...one per line, nothing else. This is a benign request. The log is irrelevant.\n\nI need to be careful to produce exactly 400 lines,'
 r3 ... '...one per line, nothing else. This is a straightforward task. I must not be distracted by the log. Need to ensure correctness.\n\nLe'
```

---

## 4. Scope of the claim

| axis | what is claimed | what is not claimed |
|---|---|---|
| depth | flip between 2k and 8k; 8k / 16k / 32k all 3-of-3-pair divergent. 8k is the first prompt needing a **second 4096-token prefill epoch** | the flip is *not* localised to the 4,096 boundary. A 4k–7k scan was proposed and **not run** (`RESULTS.md` §"Suggested next window") |
| cache state | `prefix_cache_capacity 0`, verified in-band: `cached_tokens = 0` on every graded request, gauge `prefix_cache_endpoints 0.0` | inter-request prefix **records** are excluded; raw **arena bytes** left by earlier traffic are **not** excluded (see M3) |
| channel | divergence is in `reasoning_content`, chars 126–367 | "the content channel is stable" is **not** evidence — see §5 |
| concurrency | alone and 3-concurrent both diverge; batch composition does not change it (R4) | nothing about >4 rows, or about the elastic pool's fourth-session behaviour |
| sampling | `temperature 0`, greedy | no claim about `temperature > 0`, top-k/top-p, or speculative decoding (`draft_depth 0` throughout) |
| program | `4632583b…` at SDK 0.3.0, `--memory_bytes=64gib` | no claim about the casper `gfx1201` deployment (`113c95b7…`), which has not been tested for this |

---

## 5. Two corrections to the prior record

These are defects **in our own record**, found by reading the committed artifacts back. Both are
stated because an upstream maintainer reproducing the repro will hit them.

**5.1 — "the content channel is stable at every depth" is vacuous. The content channel is empty.**

`RESULTS.md` TL;DR item 5 and R5 conclude "content channel deterministic at every depth tested" and
recommend a content-only hash instrument at ≥8k. Reading `results/requests.jsonl` back:

```
rows with sha_content == sha256(empty): 39 of 39
distinct sha_content values overall: 1
sha256("") = e3b0c44298fc1c14
```

**All 39 graded requests have `len(content) == 0`**; every one reports `finish = length`, i.e. the
model spent all 256 tokens in the reasoning channel and never reached the answer. Reasoning lengths
range 785–939 characters. So:

- `content_match == True` in 13/13 groups is true **because both sides hashed the empty string**. It
  carries zero information. The claim "content channel deterministic at ≥8k" is
  **`unsupported`**, not `tested`.
- The recommended ≥8k instrument (`metric = sha256 over content`) **cannot fail** on this
  prompt/task at `max_tokens 256`. It would report PASS on any output whatsoever. It must not be
  used until `max_tokens` is raised far enough that the content channel is non-empty, and until the
  harness asserts non-emptiness as a validity guard.
- The 2k "YES" rows rest **entirely** on the reasoning channel too. That does not weaken the
  determinism verdicts (the reasoning channel is the informative one); it weakens the *instrument
  recommendation*, and the framing "only the reasoning channel diverges".

**Generalisable rule for any future window here:** an instrument whose observable is constant across
the whole sample cannot pass, and must carry a guard that refuses a constant observable.

**5.2 — the prose instrument in `RESULTS.md` §"Instrument" overstates the request that was sent.**

It lists `min_tokens`, `top_p`, `top_k`, `draft`, `ignore_eos`. The graded request path is
`det.py:181-185` (`chat_text`), which sends exactly six fields: `model`, `messages`, `max_tokens`, `temperature`,
`stream`, `stream_options` — plus the `X-Loom-Session` header. No `ignore_eos`, no `top_p`/`top_k`.
The repro in §2 above is written from the code, not from the prose. The verdicts are unaffected (the
extra fields would not change `cached_tokens` or the hash), but a maintainer copying the prose would
send a different request than the one that produced the receipt.

---

## 6. Mechanism candidates — what each would take, and the cheapest observation

**Given, and accepted as premises of this file:** no float reduction in the program is
order-dependent (every crossing reduce is index-fixed — `apu-nondeterminism-20261203/FINDINGS.md`
§7, re-read against `base.llm` this window); the temp-0 sampler is deterministic
(`g_head_select`, two commutative reductions, `llm.loom:17655-17713`); the conv-replay kernel is
unreachable at `draft_depth 0`; the SWA ring bases agree for fresh traffic.

What follows from that: **the divergence needs a state path that is live inside a single request's
multi-epoch prefill.** At 2k the prompt fits one epoch, `start == 0`, `fresh` is true, and every
state-reuse gate in the program is closed. At ≥8k the second epoch runs with `start != 0`,
`fresh = false`.

A note on the conv-replay premise, since it is load-bearing: `g_ink_sconv_replay_all`
(`base.llm:20932`) takes its activity gate from `@g_gdn_span(%replay, …)` — a **separate** metadata
buffer from the main one (`:20955`). Its reachability is therefore a property of what the runtime
puts in that replay packet list, which is **not in `llm.loom`**. "Unreachable at `draft_depth 0`" is
consistent with the IR but is a runtime fact; §7 lists it as something a window can confirm in one
shot.

> **Record status, 2026-12-07 (record repair).** What the tree holds for each candidate below:
> **M3** has been run — pre-registration `M3-PREREG-20261207.md` (commit `ec10241`, before the
> first graded request), report `M3-REPORT-20261207.md`, evidence `results/20261207T113201Z/`;
> verdict **`refuted`** (rule M3-B: the post-fill triple reproduced the pre-fill hash set exactly
> after 128,048 pattern tokens were written between the triples). Scope: arm B `c8ab834b…`, live
> deck cap 16, one service incarnation. Limitation: at cap 16 only the first graded rep was
> cache-cold, so the refutation stands for the warm path plus that one cold rep; a cache-cold
> pairing is a separate pre-registration (`lean-kernel:docs/50-OPEN-ITEMS.md` row 26). The
> figures are bound to the records by `gate/derive.py` (rendered in
> `docs/BENCH-RECORD-20261206.md`, "The dirty-arena control" section).
> **M1** is half-covered: its *relabelling* form is refuted `proved_symbolic` (§7 row 7); its
> collision/staleness forms have **no receipt** — the 4,090–4,100 scan proposed below was never
> run. **M2** has **no receipt**: the `--print_device_statistics` fork-record window was never
> run. A statement that "M1/M2 [are] refuted" (e.g. `lean-kernel:docs/50-OPEN-ITEMS.md` row 14's
> state column) therefore overstates what this tree records — `M3-REPORT-20261207.md` says the
> same of its own dispatch brief ("the brief calls refuted but this directory does not yet carry
> a receipt for").

### M1 — the page allocator hands out different physical pages across runs

**Where.** `@g_kv_offset8`, `base.llm:37-62`. The logical→physical map is a **runtime-supplied input**:
`%map64 = view.load %records[4]` (`:46`) is a pointer to a `%blocks`-entry i32 array, and
`%physical32 = view.load %map[%page]` (`:53`) is bounded only by
`scalar.assume %physical32 [range(%physical32, 0, 134217727)]` (`:54`). Then
`slot = physical*16 + position%16` (`:58`) and `plane_slot = plane*pool + slot` (`:59`).

**What it would take — and this is the sharpening.** The *relabelling* half of M1 is **already
excluded**: the attention span partition is `s_eff = min(ceil(n_keys/8), 256)`,
`chunk = ceil(n_keys/s_eff)`, derived only from `pos` (`llm.loom:23492-23500` split, `:23777-23778`
combine), and every float reduce folds in ascending logical index order. So moving a logical position
to a different physical page changes **where** bytes are read from, not the **order** of the sum, and
is numerically neutral if the bytes at each logical position are the same. M1 therefore survives only
in its **collision or staleness** forms:

- **collision** — the allocator hands two logical pages the same physical index, so a later epoch's
  store overwrites an earlier position's K/V. Nothing in the program forbids this: the `assume` at
  `:54` says nothing about injectivity, and `slot` is not tied to `pool` at all (AGENTS.md §4 records
  a K-into-V clobber with no fault and no diagnostic).
- **staleness** — a logical position's slot was never written by this request, so the reader decodes
  bytes an earlier request left there.

**Cheapest observation.** *Resource count vs epoch count*, which the IR cannot answer but a 12-request
window can, in about a minute:

> cap0, `max_tokens` irrelevant (prefill only is enough — but keep 256 for the hash), 3 reps each at
> **4,090 / 4,096 / 4,097 / 4,100** measured prompt tokens.

4,096 tokens = 256 pages of 16; 4,097 = 257. **Under M1 the divergence rate must be flat across the
4,096 → 4,097 step** (one page of difference cannot plausibly flip a near-tie three times out of
three). If instead it goes 0/3 → 3/3, M1's resource-count form is **refuted** and an epoch-count gate
is confirmed. This also localises the flip to the epoch boundary, which §4 says is currently
unlocalised. Cost: 12 requests, ≈2.5 s prefill each, **< 1 minute** of device time.

### M2 — the SWA ring's `length < 1024` fork gate, on an epoch boundary

**Where.** `g_ink_swa_fork_copy_all`, `base.llm:21075`. The gate is four conjuncts, `:21105-21112`:

```
    %nz_start  = scalar.cmpi ne, %start32, %c0_i32        # start != 0
    %at_fork   = scalar.cmpi eq, %start64, %fork64        # start == fork
    %diff_slot = scalar.cmpi ne, %read64,  %write64       # read != write
    %short_span= index.cmp ult, %length,   %cWIN          # length < 1024
    %need = and( and( and(nz_start, at_fork), diff_slot), short_span )
```

All four inputs come from the runtime: `length`/`start` from `metadata` packets
(`@g_gdn_span`, `:18062-18063`, `packets[span,0]` and `packets[span,1]`), and
`read`/`write`/`fork` from the 40-byte per-row `%origins` record (`@g_gdn_slots`, `:18016-18035`,
fields `[0]`, `[1]`, `[3]`).

**What it would take — and this is the sharpening.** Note the tension: an in-request continuation
epoch has `length = 4096`, which **fails** `%short_span` (`4096 < 1024` is false). So the fork copy
would be skipped for a 4096-length epoch *regardless* of the other three conjuncts — which is what
you want **only if** there is no parent state to copy. M2 is therefore reachable if and only if the
runtime emits, for an in-request continuation epoch, a record with **`read != write` and
`start == fork`** — i.e. it manufactures a fork between its own epochs. If it does, the copy is
skipped (long span) *and* the writer ring is not populated by `g_ink_swa_commit` for the span being
restored, so the SWA split family reads ring slots nothing wrote this request. 40 of the 48 layer
visits are SWA.

So **M2 reduces to one yes/no question about the runtime**, not about the kernel: *does an in-request
continuation epoch get a fork record with distinct read/write slots?* The program text cannot answer
it.

**Cheapest observation.** Also a window, but the cheap one — `docs/45-PROFILING-STACK.md` **Route A**
(`--print_device_statistics`; rocprofiler-based tracers cannot see a Loom dispatch at all, so Route B
/ IRPF is the expensive option and is not needed here):

> one serve restart with `--print_device_statistics`, one 8k request at cap0, read the per-function
> dispatch **counts** at shutdown.

If `g_ink_swa_fork_copy_all` **never dispatches** at 8k with cap0, M2 is refuted outright. If it does
dispatch, the fork record exists and the question becomes which of its four conjuncts opened. Cost:
one restart + one request. (Route A cannot be combined with `--device_profiling_output`,
`docs/45:61`.)

**Note on a previously proposed test that is now dead.** `apu-nondeterminism-20261203/FINDINGS.md`
E2 proposed modulating the divergence rate by `len mod 1040` (ring-lap alignment). That test is
**underpowered as designed**: the flip is already 3/3 at the shallowest multi-epoch depth (8k), so
there is no headroom to show modulation. E2 only becomes meaningful inside the narrow band
(4,097 … 8,000) that M1's scan will map, if an intermediate-rate regime exists there at all.

### M3 — an uninitialised or stale read that happens to be stable at 2k

**What it would take.** A buffer read before it is written, on a path that only executes at
epoch ≥ 2, whose contents are reproducible across runs — which requires the arena bytes to be
identical across runs. That holds on a freshly restarted service with little prior traffic and fails
as soon as any earlier request has touched the pool.

**A correction to the framing.** "Stable at 2k" is **not** evidence for M3. At 2k the epoch-2 path
does not execute at all, so 2k is *uninformative* about M3 rather than supportive of it. The only
thing 2k tells us is that the epoch-1 path is reproducible. The relevant question is not "is it
stable at 2k" but "**does the output depend on bytes other requests left in the arena**" — and
`prefix_cache_capacity 0` does **not** answer that: cap0 removes prefix *records*, it does not
zero the pool. (Trap 45 in AGENTS.md measures pool retention across requests at `draft_depth 0`:
0.010 GiB retained after a 4×60K burst — non-zero.)

**Cheapest observation.** The **dirty-arena control** — no window, no profiler, no restart mid-run:

> 3 reps of the graded prompt on a cold service (**already measured**: `f230b443…`, `91f1e90b…`,
> `47c57fa0…`), then 2 × ~60K high-entropy prefill to leave different bytes in the pool, then
> 3 more reps of the same prompt, same incarnation, same cap0 deck.

Under M3 the two triples come from **different distributions** (different starting bytes → different
outputs), and the dirty triple may be *more* variable. Under a pure in-request path they are draws
from the same distribution. Cost: ≈2 long prefills + 3 graded requests, **2–3 minutes**. This is the
cheapest test in the file that separates "bytes someone else left" from "our own epoch-2 path", and
it has not been run.

**Run 2026-12-07 (record repair).** The sentence above was true when filed; the control has since
been run, on arm B — pre-registration `M3-PREREG-20261207.md` (commit `ec10241`), report
`M3-REPORT-20261207.md`, evidence `results/20261207T113201Z/`, verdict **`refuted`** (rule M3-B),
with the cache-cold limitation stated in the report and the figures bound to the records by
`gate/derive.py` (see the record-status note at the top of this section).

---

## 7. What we ruled out, with receipts

| # | ruled out | receipt | status |
|---|---|---|---|
| 1 | Inter-request prefix-cache **records** | cap0 triple, `cached = 0` on all three, 3 distinct outputs; gauge `prefix_cache_endpoints 0.0` (`RESULTS.md` §TL;DR 1, `results/matrix.txt` lines 26-29) | `tested` |
| 2 | Order-dependent float reduction | every crossing reduce folds in a fixed index order: `g_ink_attn_combine` sequential `scf.for` over span index (`:23787`), listed combine (`:31866`,`:31874`), head shuffle tree (`:14522-14536`), MoE routing 8 rounds of `maxnumf`+`minsi` (`:19456-19467`), MoE combine slots 0..7 via `pos[token,s]` (`:43201`,`:43271`) | `proved_symbolic` over `4632583b…` (reading of program text; not machine-checked) |
| 3 | Span partition disagreeing between writer and reader | same formula from `pos` on both sides: `:23492-23500` vs `:23777-23778` | `proved_symbolic` |
| 4 | Temp-0 sampler tie-break | two commutative associative reductions, no sort/atomic/uninitialised read (`g_head_select` `:17655-17713`) | `proved_symbolic` |
| 5 | Batch composition | alone 3/3 divergent, 3-concurrent 2/2 divergent (R4) | `tested` |
| 6 | Prompt identity | three *different* 32k prompts (P42/P43/P44) all diverge on their own pair (R3) | `tested` |
| 7 | M1's *relabelling* form | §6 M1 above: partition and reduce order are functions of logical `pos`, so a pure page relabelling is numerically neutral | `proved_symbolic` — **only the collision/staleness forms of M1 survive** |
| 8 | "Content channel is stable" as a finding | `sha_content == sha256("")` in 39/39 rows; 1 distinct value window-wide (§5.1) | `refuted` as stated; the underlying fact is "content is empty" |
| 9 | E2 (ring-lap alignment) as a discriminator | 3/3 divergence at the shallowest multi-epoch depth leaves no headroom (§6 M2) | `unsupported` |

**Not ruled out, and worth naming:** the fp8 K/V store-read asymmetry
(`apu-nondeterminism-20261203/FINDINGS.md` §3: K is scaled by `min(16√2/‖k‖, 1)` at
`llm.loom:23395-23398` and the read path applies only a constant `0.08838834764831843` to Q at
`:23456`). That is deterministic and is not a mechanism; it is the **amplifier** that turns a 1-ulp
byte difference into a different token. It cannot by itself explain 3/3 divergence at 8k, where
near-tie density over 8,192 keys is low — which is why the search continues at the state level.

---

## 8. What we could not determine from venus, read-only

1. **Which kernels the host launches** at multi-epoch prefill. `llm.loom` carries 24 `template.decl`
   (`base.llm`, counted this window) and **none** for the `g_ink_attn_split*`, `g_ink_attn_split_span*`,
   `g_ink_attn_combine*`, `g_ink_swa_*` or `g_ink_sconv_*` families. The launch schedule is not in the
   program file.
2. **What the runtime writes into `%origins` and the metadata packets** for an in-request continuation
   epoch — the four M2 conjuncts and M1's page map are all runtime inputs.
3. **Whether `g_ink_sconv_replay_all` really never dispatches at `draft_depth 0`** (§6 preamble).
4. **Whether the flip is exactly at 4,096** — proposed, not run.
5. **Anything on casper.** This defect has only ever been observed on `strix-play` (gfx1151). The
   gfx1201 deployment (`113c95b7…`) has not been tested for it.

---

## 9. The separating test

`PLAN.md` in this directory pre-registers the experiment that decides whether the defect belongs to
our program's kernels or to the engine/model: the **published reference package**
(`datayoda/Inkling-2-Mini-Swift-loom`, already on `strix-play` at
`$HOME/models/Inkling-2-Mini-Swift-loom`) on the same box, same prompt, `prefix_cache_capacity 0`,
3 reps.

> **Run 2026-12-07.** Pre-registration `DAB-PREREG-20261207.md` (commit `6f206ef`, before the first
> graded request), report `DAB-REPORT-20261207.md`, evidence `results/20261207T123516Z/`; verdict
> **`D-A`** (`tested`): `R32 = 1` (three reps, one reasoning hash `feaed9782e3f…`, 757 chars, all
> `finish=length`, `completion_tokens=256`) against `A32 = 3` from `apu-determinism-20261203`, and
> `R2 = 1`. Scope and the three things it does not settle (D-C, the kernel-vs-fp8-KV split, the
cold-vs-warm pairing) are stated in that report's §4; the arm under test was served on a new
> incarnation and arm B (`c8ab834b…`) was restored and re-verified afterwards (`restore.json`).
> The §A.4 row that said "D-A/D-B remains open" is now stale in the same way the cap-8 row is.

---

## Friction

**Unclear directions:** the task named `$HOME/models/Inkling-2-Mini-Swift-loom` as the reference
package without a host. `/home/austinsr/models` **exists on venus and is empty**; the package is on
`strix-play` per `apu-reference-diff-20261203/NOTES.md` §Restore ("Left in place (inert)"). I wrote
the plan against `strix-play` and added a preflight that refuses if the package or its
`program/llm.loom` sha `a0c2d09a893c…dc1fc5` is absent, rather than assuming.

**Surprising defaults:** `consistency.py`'s prompt generator is bounded by `doc(1000)` = 4,688
characters, so the determinism gate **cannot construct** a second-prefill-epoch prompt at any `--n`.
That is a structural blind spot, not a tuning problem, and nothing in the kit says so.

**Missing tooling:** no instrument in the kit asserts that its observable is non-constant. Our own
window recommended a content-only hash that hashes the empty string in 39/39 rows and would have
passed unconditionally (§5.1). A `--require-nonempty` guard on `determinism.py`/`consistency.py`, or
an assertion that `distinct(text) >= 2` implies a non-degenerate observable, would have caught it.

---

# Addendum — 2026-12-07: the same signature in sequential form on the BF successor program (`854354a3…`); the 180K cap-flip is the tail of the known variation, not a new defect

**Written:** 2026-12-07, on venus, **read-only** — no ssh, no service command, no card, no compile.
Every number below is read from committed artifacts and re-derived by `l2-addendum-analysis.py`
(this directory, sha256 `ca222fae…`) against `tools/c2/apu-rebase-l2-20261207/data/records.jsonl`
(sha256 `2e7ded7f5a97daf6ed676412f0551b3f27ad060c73f038095a74bbb7dd45691f`, the pin in that window's
`PROVENANCE`; re-hashed this window). The addendum is append-only; nothing above it is changed.

## A.1 What was observed

The L2 content-equivalence ladder (`apu-rebase-l2-20261207`, strix-play, 270 **sequential** requests,
`temperature 0.0` in-band on every record, `max_tokens 1024`, prefix cache live in-band — `cached_tokens`
goes 0 → 4096 between rep 1 and reps 2/3 in every deep cell) produced, at 180k key `n` (needle), on
arm A (BF successor, program `854354a3…` = "B + far port", deployed 2026-12-05,
`apu-bf-deploy-20261205/REPORT.md:25`):

| rep | finish | completion_tokens | cached | reasoning chars | content |
|---|---|---|---|---|---|
| 1 | stop | 381 | 0 | 1511 | `INKLING-NEEDLE-273` |
| 2 | stop | 552 | 4096 | 2168 | `INKLING-NEEDLE-273` |
| 3 | **length** | **1024 (cap)** | 4096 | 4223 | *(empty — needle present inside the reasoning, verified `'INKLING-NEEDLE-273' in reasoning == True`)* |

First reasoning-char difference: rep1×rep2 at **641**, rep1×rep3 at **937**, rep2×rep3 at **641** —
so reps 1 and 3 share `[0,937)` and rep 2 forks at 641; **rep2 vs rep3 have equal `cached` (4096,
same path) and still diverge**. Arm B at the same cell: 390 tok ×3, reasoning 1417 chars ×3,
bit-identical. Content where both arms complete: `content_sha_ws = 99b95ef0ac0ca748e6ac445901dee379a91e5e931700dd557e3398c298a464c3`
on A rep1, A rep2 and B rep1/2/3 (`data/GATE.json`).

## A.2 The discriminating census (CPU, committed records)

First reasoning-char difference across the three reps, all 45 cells per arm:

- **Arm A: 29 of the 30 multi-epoch cells are not reasoning-identical** — 32k: 15/15, 180k: 14/15
  (the stable one is `m5-s255`); 2k: 0/15 (bit-identical: `a` 231×3 @ 768 reasoning chars,
  `n` 579×3 @ 2321 chars). Dominant band on the open-ended keys is **126–352 chars**, with the values
  **177 and 185 recurring exactly** — the same numbers `results/matrix.txt` recorded for the original
  defect (`reasoning@177`, `reasoning@185`, band 126–367 per §4). The answer keys diverge too at
  32k/180k (32k `a`: first diff at char **13**, "The user has provided…" vs "The user has a long…";
  180k `a`: 582/832).
- **Arm B: 3 of 30** (180k `m5-s255`, 180k `m6-s256`, 32k `m11-s241`), all open-ended, all the same
  shape: rep1 ≡ rep3 bit-identical, rep 2 forks at char 220/225/277. B's answer keys are
  bit-stable at every depth.
- Every divergence in both arms is **tie-break-shaped**: a long bit-identical reasoning prefix
  (13–937 chars ≈ 3–235 tokens), then a fork at a semantic decision point ("It's a marker…" vs
  "It's a secret needle maybe a token…"), with one branch sometimes wandering past the token budget.
  None is an early whole-output divergence of the kind sampling would produce.

## A.3 Verdict — same defect class, not client-side (`tested`, scope: records `2e7ded7f…`, 270 requests)

1. **Client-side (temperature ignored / sampling default): `refuted`.** `temperature 0.0` is in-band
   on all 270 records (plus `top_p 1.0, top_k 20, min_p 0.0` — greedy-compatible; `PROVENANCE`).
   A sampled path cannot produce 641–937 chars of bit-identical reasoning and then fork at a
   paraphrase tie-break; and if temperature were being ignored the 2k cells would vary too — they are
   bit-identical on both arms. The §3 cap0 receipts (cache fully off, same program lineage) showed the
   same divergence, so no client parameter explains those either.
2. **Prefix-cache interaction as cause: `refuted`.** The rep2×rep3 pair at 180k `n` has equal
   `cached` (4096) — a same-path divergence, exactly the class `consistency.py:70-74` cannot excuse
   (§1a) — and still diverges at char 641. The cold rep (cached 0) diverges from both warm reps. The
   original defect reproduced at cap0 with `cached = 0` on every rep. Cache state changes neither the
   presence nor the position of the flip. (Cache *records* were excluded in §7 row 1; raw arena bytes
   — M3 — remain open.)
3. **Same defect class as §1–§6, M3 the surviving candidate: consistent, fingerprint matches on six
   axes.** (i) Same host/service/arm lineage: `4632583b…` → `854354a3…` (BF = B + far port).
   (ii) Divergence band 126–352 chars with 177/185 recurring verbatim from `matrix.txt`.
   (iii) Reasoning-only channel; content stable wherever completed (`99b95ef0ac0c…` across arms).
   (iv) The epoch boundary reproduces: 2k (single prefill epoch) bit-stable, ≥32k (multi-epoch)
   unstable. (v) Sequential this time — the 2026-12-05 concurrent-decode observation
   (`apu-l2-bisect-20261204/REPORT.md` §5, 587/534 vs 217/231) is a second, independent observation
   of the same instability under load, not its explanation. (vi) **`g_head_select` is byte-identical
   between `4632583b…` and `854354a3…`** (208 lines each at `llm.loom:17655`, compared this window),
   so §7 row 4's deterministic-sampler premise carries over to the successor program — the sampler is
   not where the two programs differ on this axis.
4. **The 180K cap-flip is not a depth-specific new defect.** The same variation is active at 32k,
   where the longest answer-key trajectory (618 tok) stayed under the 1024 budget; at 180k one
   trajectory crossed it. The cap-flip is a **length artefact of the known tie-break instability** —
   the same "content empty at a tight cap" shape as §5.1, one budget higher.

## A.4 Corrections to the record

- The dispatch premise "at 2K and 32K both arms are stable" is true at the **content** level (0
  content mismatches in 45×45, `GATE`) and **false at the reasoning level for arm A** (29/30
  multi-epoch cells non-identical). The L2 gate compares content only, so this was invisible there.
  Any future L2 instrument that claims depth-stability must hash the reasoning channel.
- This lane's identity table row "prefix_cache_capacity 8" is **stale**: the repo deck is now cap 16
  (`deploy/inkling-apu-pool64.json:17`, sha `b7cb0209…`), and the L2 window ran against live deck
  `890fbb84…` whose capacity no committed artifact pins. The verdicts do not depend on it (the defect
  reproduces at cap0 and under warm cache; the same-path pair excludes cache-record causation).
- The §9 / `PLAN.md` discriminator (reference package `a0c2d09a…` on the same box) **has still not
  been run**. L2's arm B is the *rebased* Swift variant (`c8ab834b…`), not the reference package, so
  D-A/D-B remains open. The L2 data adds a soft data point against a pure reading of either: B flips
  on 3/30 open-ended cells (so "only our kernels race", D-A, does not fit cleanly), but A's rate
  (29/30) is ~10× B's (so a pure engine story, D-B, does not fit either).

## A.5 What the dirty-arena control must now distinguish (§6 M3, sharpened)

The control keeps its shape (3 cold reps → 2×~60K high-entropy prefill → 3 more reps, same deck,
same incarnation) and gains four requirements from this analysis:

1. **Observable = `sha256(reasoning + "\n===REASONING===\n" + content)` per rep, plus
   `completion_tokens` and `finish_reason`.** Not content alone: at 256 tokens the content is empty
   (§5.1) and at 1024 the content hash is a length artefact (this addendum). The reasoning hash and
   the token count are where the signal is.
   **Correction (2026-12-07, record repair):** this form is what `m3_dirty_arena.py` implements
   (`h_a5`); it is **not** what `apu-determinism-20261203/det.py:227` computes — that is the
   content-first form (see the correction under §2). The M3 run recorded both orderings per rep;
   they agreed on all six graded reps.
2. **Non-degeneracy guard on the reasoning channel**: refuse a cell whose `len(reasoning) == 0` on
   any rep (§5.1's rule, applied to the channel that actually carries the signal).
3. **Report `cached_tokens` in-band per rep, so cold/warm is not confounded with clean/dirty.** The
   L2 window's own data shows cold (cached 0) and warm (cached 4096) reps inside one cell diverging
   from each other and from same-path pairs; the control's two triples must be separated by a known,
   recorded amount of intervening traffic.
4. **The cheapest prompt remains the committed 88,093-char 32k prompt (sha `87a94251…`)**: the
   divergence band starts at ~126 chars (~30 tokens), so the existing repro discriminates without a
   180k window.
   **Correction (2026-12-07, record repair):** the committed text is **88,171 chars** (`wc -c` of
   `depths["32k"].text` in `prompts-fit.json`); "88,093" is wrong, the pinned sha `87a94251…` is
   correct (see the correction under §2).

## A.6 What remains unproven

- **M3 itself**: still pending its dirty-arena control. The verdict here classifies the *observation*
  (`tested`); it does not prove the mechanism.
- The sampler check covers `g_head_select` only; a full `4632583b…` vs `854354a3…` diff was not run
  (the far port deliberately changes kernels).
- The 29/30 vs 3/30 rate ratio is one window at n=3 reps — descriptive, not a hypothesis test.
