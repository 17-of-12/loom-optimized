# PLAN — apu-scaling-20261203: what actually limits decode at long context on gfx1151

Window directory: `tools/c2/apu-scaling-20261203/`. Host **strix-play**
(192.168.6.143, gfx1151 / Ryzen AI MAX+ 395 iGPU, `MemTotal 130,504,352 kB`, GTT 124.46 GiB).
Service `loom-serve-apu.service` serving `inkling-apu-pool64` from
`$HOME/loom-decks/inkling-apu-pool64.json` at `--memory_bytes=64gib`
(program `llm.loom 4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`,
pool `limit_bytes 68,719,476,736`), supervised by `loom-pool-guard-apu.service`.
`halogen.service` is inactive and stays inactive; casper and balthasar are not touched.

Written and committed **before the first request of the window**, like the window this one
continues (`tools/c2/apu-4x192k-bench-20261203`, whose gate was committed 8 min 14 s before its
first request). The three files here are the whole pre-registration: `plan.json` (the rounds and
the decision rules, machine-readable), `gatescal.py` (the gate + `--selftest`) and `scalwin.py`
(the driver). Nothing about the shape of the window is decided after seeing a number.

## The question, and what is already known (cited, not re-derived)

| known | value | source |
|---|---|---|
| one session, 191,971 tokens, cold | **21.629 tok/s**, TTFT 269.795 s | `tools/c2/apu-4x192k-bench-20261203/REPORT.md` §3 (round `single`, gate PASS) |
| four sessions, 767,959 tokens, cold | **21.359 tok/s** aggregate (5.131/5.408/5.404/5.416), TTFT p50 1,207.632 s | same, round `r1`; ratio to M=1 **0.9875** |
| four sessions, 383,972 tokens (4 × 95,993) | **36.92 tok/s** aggregate (9.201–9.256), TTFT 406.0 s | `tools/c2/apu-concurrency-20261203/REPORT.md` `head96` r1 (v2 program, 32 GiB pool, `max_tokens` 64) |
| four sessions, 4 × 47,996 | 55.36 tok/s aggregate (13.8/row) | `docs/APU-CAPACITY-CEILING-20261203.md` |
| pool cost per resident context token | **19,189 B/token** at 4 × 191,996 (19,166–19,202 across five resident states) | `apu-4x192k-bench-20261203/REPORT.md` §5, §9c |
| workspace at M=4, `prefill_capacity` 4096 | **4,842,323,968 B** (4.510 GiB) captured with `active_requests 4` | same, `data/status-r1-peak.json` |
| `prefill_capacity` ceiling on gfx1151 | **4096** (8192/16384 compile-rejected) | `docs/APU-STATE-20261203.md:44`, `docs/MODEL-GEOMETRY.md:71-87` (`@llm.epoch_tokens range 1..8192`) |
| M=4 on balthasar at 127K | 29.56 tok/s = **4.2 × the single-session 7.06** (near-linear) | `docs/STRIX-HALO-BALTHASAR.md` |

The two boxes disagree about what M=4 does: on strix-play four rows share one service rate
(ratio 0.9875), on balthasar four rows scaled 4.2×. That disagreement is the reason this window
exists: **the M-curve is missing its middle** (M=2 and M=3 were never measured on either box), and
without them "M=4 is flat" cannot be told apart from "M=2 already saturates".

## The four measurements

**S0 — the smoke** (3,996-token prompts, `max_tokens` 48, one row then four rows). The driver↔gate
wiring is proven on cheap data before the data that counts, the way the previous window's `smoke/`
did — that smoke caught two driver bugs (a missing `"rec": "request"` field and the wrong JSON
level for `parameters.primary`) that eyeballing had missed. This window's own smoke then caught
three more before any real data: `--plan/--jsonl` without the positional window dir traced back
instead of erroring, `run_one_round` called without its `cache` argument, and a prompt band the
committed plan could never satisfy — `prompt_for` quantises at ~2.73 chars/token, so the first
commit's `4,000..4,011` band has no string in it (the generator yields 3,996 or 4,021 there). The
S0 rounds now announce 3,996 tokens with band `[3950, 3996]`; E1/E2/E3 (500-token-wide bands) are
unchanged, and the amendment is recorded in `plan.json` rather than silently rewritten.

**E1 — the concurrency curve at 191,996 tokens per row.** M = 1, 2, 3, 4. One fresh service
restart per point (`sudo -n systemctl restart loom-serve-apu`, verified `registration: ready`
before the round), so no point inherits a prefix cache from another. `max_tokens` 128 (the task
specifies 128), the project SAMPLING block (`temperature 1.0, top_p 1.0, top_k 20, min_p 0.0,
seed 1234` — never temperature 0, `docs/BENCHMARK-METHOD.md`; the seed makes every row
reproducible). Prompt strings come from the harness generator every previous window on this box
sent (`prompt_for(chars, seed)` from `$HOME/apuprof/driver.py`, imported), sized through
`POST /tokenize` with the sha256 of the exact string recorded, and **the same four strings are
reused across M** (seed 11 in every round, seeds 11–12 at M=2, …, 11–14 at M=4), so the curve
compares one body of content at four concurrencies instead of comparing four different prompts.
Reported per point: per-row decode rate, aggregate, TTFT per row, and the peak `/v1/status`
capture (the four pool component classes fetched the instant the last row of the round emits its
first token — M=2 and M=3 are captures that have never existed).

**E2 — prefill_capacity 4096 vs 2048 at M=4.** The 4096 arm **is E1M4** (same window, same deck
sha, same prompt size, same `max_tokens`, fresh server); re-running it would not add a number, so
`plan.json` marks the round `reuse: E1M4` and the gate checks the reuse by comparing deck sha256s
rather than trusting the sentence. The 2048 arm is deployed from a second deck
(`$HOME/loom-decks/inkling-apu-pool64-p2048.json`, `name: inkling-apu-pool64-p2048`, every
capacity field identical to the production deck except `prefill_capacity`), served through
`tools/c2/apu-pool64-20261203/serve_deck.sh` at `--memory_bytes=64gib`, which backs the live
units up, renders new ones, restarts, refuses a deck whose compile block reports errors, runs one
real completion and restores the backup automatically if any of that fails. The question is
whether 2048 buys back enough of the 4.51 GiB workspace to matter; if 2048 is compile-rejected the
way 8192/16384 are, the round is recorded as a refusal and the window still passes (the plan
permits that refusal in advance, because the task asks for an answer and not only for a success).

**E3 — shallow vs deep.** M=1 and M=4 at 95,993 tokens (`max_tokens` 128), the shape measured
36.92 aggregate before, compared with E1's 191,996 pair. `ratio(depth) = aggregate(M=4) /
aggregate(M=1)`; a shallow-minus-deep difference ≥ 0.25 says deep context is the special case,
|difference| < 0.25 says rows 4 is an isolation setting at any depth. The measured 96K M=4
aggregate is also checked against the 36.92 it should reproduce (10 % tolerance); a disagreement is
printed, never hidden.

**Order** (also in `plan.json.run_order`): S0 → E1 (M=1,2,3,4) → E3 (M=1,4) → deploy p2048 →
E2P2048M4 → restore production. All production-deck rounds run before the one deck swap, so the
only window in which the service serves a non-production deck is the E2 arm that needs it.

## The bandwidth arithmetic (formula and inputs, stated before the data)

The task's rule: *state the formula and its inputs; do not assume 216 GB/s without saying where it
comes from.* So, for a round with rows *i*, each with measured context `c_i` tokens and measured
decode rate `r_i` tok/s:

```
KV_BYTES_PER_CONTEXT_TOKEN = 16,384 B
    = 16 planes x 1,024 B (docs/APU-STATE-20261203.md, the pool geometry)
    = 8 global KV visits x 2,048 B/position (docs/STRIX-HALO-DEPLOY.md sec.4 step table)
    cross-checked against the measured 19,189 B/token total pool cost at 4 x 191,996
    (apu-4x192k-bench-20261203 sec.5: 16,384 B of pool + the SWA/scale residual)

kv_bytes_per_s   = SUM_i ( r_i x c_i x 16,384 )                       # what the row's own KV costs
NON_KV_BYTES_PER_TOKEN = 2,668,801,792 B (2.485 GiB)
    = (SWA rings 0.34 GiB + active experts 6.8 GiB + dense weights 2.8 GiB) / 4 rows, from the
      same step table (the fp8 KV term is excluded here - it is the c_i x 16,384 term above)
step_bytes_per_s = SUM_i ( r_i x (c_i x 16,384 + NON_KV_BYTES_PER_TOKEN) )

DDR_CEILING_GBPS   = 256            # 256-bit LPDDR5X-8000 theoretical, the figure the repo
                                    # itself uses (docs/MCP-TOOLING-AUDIT.md:28 "gfx1151 Strix
                                    # Halo, 1000 MHz x 8 x 256-bit / 8 = 256 GB/s";
                                    # docs/METHODOLOGY.md:136-137 warns that 256 GB/s belongs to
                                    # LPDDR5X, not to the R9700's 643 GB/s GDDR6)
USABLE_GBPS        = 205–230        # docs/STRIX-HALO-DEPLOY.md:85-87 (local sglang bench ~240
                                    # GB/s peak / 165–197 GB/s effective, community ~215 GB/s);
                                    # a second anchor exists: ~250 GB/s achieved at 10K context and
                                    # only ~76 GB/s at 127K (STRIX-HALO-BALTHASAR.md) - which is
                                    # exactly the regime this window measures
graded rule (G7):  kv_gbps <= 256 GB/s for every round. A round that implies more bytes/s than
                   the hardware can move has a wrong byte model or a wrong measured rate; the
                   comparison against the achievable band is printed, not graded, because the
                   band itself is a cited figure, not a measurement of this box.
```

The E1 verdict rule, fixed in `plan.json` before the data: with `eta(M) = aggregate(M)/aggregate(1)`
(and `aggregate` = the sum of per-row rates, the convention the previous window documented —
`completion/wall` would print 1.58 for a four-row round because 512 tokens arrive during a
1,207 s prefill):

| condition (all numbers measured in this window) | verdict |
|---|---|
| `kv_gbps(M=1) ≥ 0.9 × 230 GB/s` (= 207) | **BANDWIDTH_BOUND_AT_M1** — one row already moves all the memory the box can move; rows can only divide it |
| otherwise and `max(eta(2..4)) < 1.10` | **SHARED_SERVICE_RATE_OR_SERIALISED** — every row divides one fixed service rate (the signature of one execution pipeline shared by the rows, not of a per-row resource) |
| otherwise and `1.10 ≤ max(eta) < 3.0` | **PARTIAL_SHARING** — the batched step costs more as rows are added, but sublinearly |
| `max(eta) ≥ 3.0` | **NEAR_LINEAR** — rows scale nearly independently and nothing shared limits decode |

Note what the M-curve can and cannot decide. `eta` alone separates "rows divide one fixed service
rate" (η≈1) from "rows scale independently" (η≈M); it cannot separate *bandwidth* from *any other
single shared limit*, which is why the classification is joined with the roofline arithmetic above.
That is also why M=2 and M=3 are needed: the previous window's M=1/M=4 pair cannot tell
"saturates at M=1" from "saturates at M=2", and balthasar's 4.2× says the flat curve is not a law
of gfx1151.

## What is recorded, and where

Per round, in `data/` (and pulled back into this directory): `status-<round>-{pre-restart,before,
peak,after}.json` (+ `.meta.json` sidecars with the four component classes and the row/token
annotation), `samples-<round>.csv` (every 5 s: `/proc/meminfo`, the GPU counters — `rocm-smi`
is not installed on strix-play, so `mem_info_{vram,gtt}_used` from sysfs, plus the four pool
classes), and in `data/requests.jsonl` one `prompt` record per string sent, one `request` record
per row (HTTP status, `usage.{prompt,completion,cached}`, TTFT, gen seconds, decode rate,
finish_reason, output sizes), one `round` record, one `restart` record, one `memsample` summary and
one `deck` record (the live unit's ExecStart, the deck file's sha256 and its `definition`).
Paths in the records are scrubbed to `$HOME`.

`gatescal.py` (`--selftest`: 17 synthetic windows, each mutating exactly one thing) grades
G1_PLAN, G2_RESPONSES, G3_SIZES, G4_HEALTH, G5_PEAK, G6_MEMORY, G7_ROOFLINE, G8_DECKAB and prints
the E1 classification and the E3 comparison; its full output on the window is committed as
`data/GATE.txt` and pasted into `REPORT.md`.

## Restoring production

`bash tools/c2/apu-pool64-20261203/serve_deck.sh $HOME/loom-decks/inkling-apu-pool64.json
inkling-apu-pool64 64gib scaling-restore` — the scripted deploy used by every window since
(AGENTS.md trap 23: more than one health check — registration + the compile block + a real
completion; trap 29: every failure path restores the backed-up units). Then verified:
`loom-serve-apu` active, `registration: ready` for `inkling-apu-pool64`, pool
`limit_bytes 68,719,476,736`, one real completion (`17 × 23 → 391`), and `halogen.service` still
inactive. The window's own work is the only thing the box keeps: `$HOME/apu-scaling-20261203/`.

## Not touched

casper (and its `loom-serve-gfx12`), balthasar, `halogen.service` (inactive before and after),
`/etc/halogen`, any inference provider config, and every other deck file in `$HOME/loom-decks` —
the p2048 deck is added, never substituted for `inkling-apu-pool64.json` on disk.
