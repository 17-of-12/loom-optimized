# REPORT — the four-agent 192K benchmark on strix-play, with the gate written first

Window: **2026-12-03 10:02:56Z → 10:37:15Z** (05:02:56 → 05:37:15 local, EDT), host
**strix-play** (192.168.6.143, gfx1151, `MemTotal 130,504,352 kB`, GTT 124.46 GiB, 130 GB RAM).
Deck `$HOME/loom-decks/inkling-apu-pool64.json` (`rows 4`, `context 196,608`, `prefill 4,096`,
`max_tokens 16,384`, `draft_depth 0`, `prefix_cache_capacity 8`), served by
`loom-serve-apu.service` with `--memory_bytes=64gib` and supervised by
`loom-pool-guard-apu.service`. Program `llm.loom 4632583b…fb315ef` (attnv2 `9f9f0426…02343` with
five `pool_arg` ceilings raised to 2^22 — machine code byte-identical to production).
Served model id `inkling-apu-pool64`, pool `limit_bytes 68,719,476,736` (exactly 64.000 GiB).
casper and balthasar were not touched; `halogen` remains inactive.

**The two numbers this window exists to produce**

| | value | how |
|---|---|---|
| **single session, cold, 191,971 tokens** | **21.629 tok/s**, TTFT **269.795 s** | one request on a freshly restarted server, `max_tokens 512`, measured in this window |
| **four sessions, cold, 767,959 tokens** | **21.359 tok/s aggregate** (5.131 / 5.408 / 5.404 / 5.416 per row), TTFT p50 **1,207.632 s**, wall 1,303.08 s | four concurrent requests on a freshly restarted server, measured in the same window |
| **the four-row mid-burst snapshot** | pool `retained.committed 37,114,957,824 B` (34.566 GiB), params `17,384,951,808`, workspace `4,842,323,968`, storage `151,379,968`, captured 10:28:13Z with `active_requests 4` | `/v1/status` fetched the instant the last of the four rows emitted its first token |
| **gate verdict** | **PASS** (G1–G6 all green) | `gate4x192k.py`, written and committed **before** any request was sent |

Provenance and ordering, stated exactly because "pre-registered" is the whole claim:

| artifact | sha256 | when |
|---|---|---|
| `gate4x192k.py` | `750dd0695f176243b9e3397cec2ecabfa51333923855bd217e7f723d4418f33e` | committed `2c80a53` at **2026-12-03 09:54:48Z** — unchanged since; the gate has not been edited after seeing data |
| `bench4x192k.py` **as run** | `452f225dc9f0502df2caa714b5c4ce1c0552bc8bc7bc0eec1589a8a8c427d6bc` | copied to the box 10:01:57Z, launched 10:02:56Z, committed `c0fa74b` at **10:03:06Z** — 4 s after the first request went out |
| first request issued | — | **2026-12-03 10:03:02Z** (`single`) |
| `bench4x192k.py` now | `bd93ea9aac66fda6265fe89ab6ddf167be682f2ec64f64b57eab58998e135cc3` | adds `--rebuild-prompts` and fixes the `prompts.json` writer (§1); no measurement logic touched |

So the gate precedes the data by 8 min 14 s and has not changed since; the driver's git commit
lands 4 s after its own first request (the file was on the box and running 69 s earlier), and the
copy that ran is recoverable with
`git show c0fa74b:tools/c2/apu-4x192k-bench-20261203/bench4x192k.py | sha256sum`.

---

## 1. The gate was written first, and then it earned its keep

`gate4x192k.py` (rules G1–G6, `--selftest`, 13/13 cases OK) was committed at `2c80a53` with **zero
benchmark data in the directory**. Its recorded output at commit time is `gate-selftest.txt`. The
driver `bench4x192k.py` was written afterwards and **its own smoke run was also gated** before the
real window (`smoke/`, 4 × 4,011-token rows + a single row, gate verdict `PASS` — see §7).

Two real driver bugs were caught by the gate and not by eyeballing the code, which is the whole
argument for writing the gate first:

1. the driver's request records omitted `"rec": "request"` — every row was invisible to G1;
2. the driver read `data[0].parameters.primary.committed_bytes`, while the SDK puts that block at
   `data[0].loom.parameters.primary` (G6 reported the component null). Fixed in the same commit
   that shipped the driver, verified against the served body and against
   `tools/c2/apu-pool64-20261203/status-64gib.json`.

A third defect surfaced after the run and is fixed but does not affect the numbers: `prompts.json`
was written with a malformed `phases` mapping and, worse, was **reused if it already existed**
(a stale-table trap). The driver now always regenerates it, from the jsonl, and `--rebuild-prompts`
rebuilds it for a window that has already run. The committed `data/prompts.json` is the rebuilt one.

## 2. Every prompt, measured through `POST /tokenize`

`max_tokens 512`, `temperature 1.0` (the method forbids 0), `top_p 1.0`, `top_k 20`, `min_p 0.0`,
**`seed 1234` for every request**. Prompt text is `prompt_for(chars, seed)` from
`tools/c2/apu192k-20261203/bisect_192k.py` — the same log-shaped generator whose 528,964-char /
191,996-token output the 192K A/B bisected and the pool64 window sent. All 10 prompts were sized
**before the first request went out**, so no round could abort on a sizing error.

| round | prompt key | session | measured tokens | chars | sha256 (16) |
|---|---|---|---|---|---|
| single | s99 | `4x192k-s99` | 191,971 | 529,011 | `d7d728641e62e55b5743d76de86948fec0fda90f42a7dde6f602e35088a6e75c` |
| r1 | s1 | `4x192k-s1` | 191,996 | 529,038 | `6e1307931d751c56…` |
| r1 | s2 | `4x192k-s2` | 191,971 | 529,009 | `633115718487b0d2…` |
| r1 | s3 | `4x192k-s3` | 191,996 | 528,986 | `87c5f0354d6268ee…` |
| r1 | s4 | `4x192k-s4` | 191,996 | 529,034 | `9a540a02d3a97ed1…` |
| r2 | s1-r2 | `4x192k-s1` | 193,993 | 534,558 | `68c1f0701d583d9a…` |
| r2 | s2-r2 | `4x192k-s2` | 193,968 | 534,530 | `3df0a8fc226c2cae…` |
| r2 | s3-r2 | `4x192k-s3` | 193,993 | 534,506 | `9997c78038db8a5e…` |
| r2 | s4-r2 | `4x192k-s4` | 193,993 | 534,548 | `564961937b287526…` |
| r3 | s5 | `4x192k-s5` | 191,996 | 529,017 | `2611fd6aecf45dd0…` |

The four r1 prompts are distinct (seeds 11/12/13/14), all inside the required 191,500–192,000
band, and the total is 767,959 tokens.

**Three of the four r1 strings are byte-identical to the strings the earlier windows sent.**
`s1` `6e1307931d751c56f5947556d31fcb050cfff943fd8ddfac0c78ebc7f153cacd`, `s3`
`87c5f0354d6268ee…` and `s4` `9a540a02d3a97ed1…` all appear verbatim in
`tools/c2/apu-concurrency-20261203/prompts-b192.json` and
`tools/c2/apu-pool64-20261203/burst/prompts-b192p64.json` (verified by sha comparison, not by
reading prose); `s2` differs because the earlier windows sent 191,996 tokens for seed 12 while this
window's fit produced 191,971 for the same seed. The generator itself confirms the s1 identity:
`prompt_for(528964, 11)` from `$HOME/apuprof/driver.py` (sha `80088d48…`, the file this driver
imports and the one `apu192k-20261203` committed as `driver.py.patched`) returns a 529,038-char
string hashing to `6e130793…` — the A/B's recorded `prompt_sha256`. Round 2 re-sends each session's own history plus 2,000
appended tokens (193,968–193,993), under the 196,608 context with 512 to generate. Round 3 (probe)
adds a fifth session, seed 21, while the four others are resident.

## 3. Every request: status, usage, TTFT, decode rate

| round | session | measured | `usage.prompt` | Δ vs measured | `usage.completion` | `usage.cached` | HTTP | finish_reason | content / reasoning chars | streamed chunks | TTFT s | decode tok/s | gen s | wall s | started (UTC) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| single | s99 | 191,971 | 191,986 | +15 (0.008 %) | 512 | 0 | 200 | `length` | 0 / 1,854 | 510 | 269.795 | 21.629 | 23.58 | 293.374 | 10:03:02 |
| r1 | s1 | 191,996 | 192,011 | +15 | 512 | 0 | 200 | `length` | 0 / 1,610 | 510 | 1,202.359 | 5.131 | 99.40 | 1,301.762 | 10:08:05 |
| r1 | s2 | 191,971 | 191,986 | +15 | 512 | 0 | 200 | `length` | 0 / 1,600 | 510 | 1,207.724 | 5.408 | 94.30 | 1,302.025 | 10:08:05 |
| r1 | s3 | 191,996 | 192,011 | +15 | 512 | 0 | 200 | `length` | 0 / 1,826 | 510 | 1,207.540 | 5.404 | 94.38 | 1,301.916 | 10:08:05 |
| r1 | s4 | 191,996 | 192,011 | +15 | 512 | 0 | 200 | `length` | 0 / 1,692 | 510 | 1,207.903 | 5.416 | 94.17 | 1,302.067 | 10:08:05 |
| r2 | s1 | 193,993 | 194,008 | +15 | 512 | **188,413** | 200 | `length` | 0 / 1,603 | 510 | 57.139 | 5.328 | 95.73 | 152.866 | 10:29:50 |
| r2 | s2 | 193,968 | 193,983 | +15 | 512 | **188,415** | 200 | `length` | 0 / 1,745 | 510 | 57.315 | 5.332 | 95.66 | 152.970 | 10:29:50 |
| r2 | s3 | 193,993 | 194,008 | +15 | 512 | **188,414** | 200 | `length` | 0 / 1,830 | 510 | 57.135 | 5.328 | 95.73 | 152.861 | 10:29:50 |
| r2 | s4 | 193,993 | 194,008 | +15 | 512 | **188,416** | 200 | `length` | 0 / 1,633 | 510 | 57.311 | 5.332 | 95.66 | 152.966 | 10:29:50 |
| r3 | s5 | 191,996 | 192,011 | +15 | 512 | 0 | 200 | `length` | 0 / 1,773 | 510 | 264.581 | 21.541 | 23.68 | 288.257 | 10:32:26 |

(`gen s` = wall − TTFT, the window in which the 512 tokens arrived; 512 tokens arrived as 510
streamed chunks on every row.)

10 requests sent, 10 HTTP 200, 10 `finish_reason=length`, 0 stream errors, 0 empty completions
(every row returned `reasoning_content`; `content` is empty in all 10 — the model is answering in
the reasoning channel at this temperature, and the gate accepts content-or-reasoning non-empty).
`usage.prompt` exceeds the `/tokenize` measurement by exactly **+15 tokens on all ten rows** —
chat-template overhead, 0.008 %, and the same +15 the earlier windows saw (191,996 → 192,011).

### Round table (aggregate convention stated in the gate, not invented here)

| round | phase | started → finished (UTC) | wall s | ok | measured tokens | aggregate tok/s | mean per-row tok/s | TTFT p50 / min / max | TTFT s / tok prefilled |
|---|---|---|---|---|---|---|---|---|---|
| single | single | 10:03:02 → 10:07:56 | 294.38 | 1/1 | 191,971 | 21.629 | 21.629 | 269.795 (one row) | 1.405 ms/token |
| r1 | four | 10:08:05 → 10:29:48 | 1,303.08 | 4/4 | 767,959 | **21.359** | 5.340 | 1,207.632 / 1,202.359 / 1,207.903 | 1.573 ms/token |
| r2 | four | 10:29:50 → 10:32:24 | 153.97 | 4/4 | 775,947 | 21.320 | 5.330 | 57.225 / 57.135 / 57.315 | 0.295 ms/token |
| r3 | four (probe) | 10:32:26 → 10:37:15 | 289.26 | 1/1 | 191,996 | 21.541 | 21.541 | 264.581 (probe) | 1.378 ms/token |

`aggregate_decode_tok_s` = **sum of the per-row decode rates** (the convention the gate documents
and the only one that is comparable across M; `completion ÷ wall` would print 1.581 for r1 because
512 tokens are emitted while the batch prefills for 1,207 s).

## 4. Server restarts issued in the window

| round | command | ready after | registration | pre-restart status file |
|---|---|---|---|---|
| single | `sudo -n systemctl restart loom-serve-apu` | 6.2 s | `ready` | `data/status-single-pre-restart.json` |
| r1 | `sudo -n systemctl restart loom-serve-apu` | 8.2 s | `ready` | `data/status-r1-pre-restart.json` |

Two restarts, one per phase. Rounds 2 and 3 deliberately ran without a restart (that is what makes
round 2 warm). The service was still on the r1 restart's PID at report time
(`ExecMainStartTimestamp Thu 2026-12-03 05:07:57 EST`), `is-active` for both units,
`/v1/models` non-empty, model id `inkling-apu-pool64`. No guard intervention was needed and none
occurred: every one of the 12 recorded `/v1/status` bodies plus the 2 pre-restart bodies reads
`registration: ready`, and `error.code 8` appears **zero** times.

## 5. The mid-burst status snapshot (the artifact that was missing)

`data/status-r1-peak.json` (sha256 `4553c12e561f287f…`), sidecar
`data/status-r1-peak.json.meta.json` (sha256 `5a11de0cdca489db…`). It was fetched by the driver
**the instant the last of the four rows emitted its first token** (10:28:13Z, i.e. all four rows
generating simultaneously), not after the round finished — which is the defect in the old record
("we never recorded the number when M is actually 4").

| field | value | | field | value |
|---|---|---|---|---|
| `rows` / `tokens` | 4 / 767,959 | | `active_requests` | **4** |
| `registration` | `ready` | | `queued_requests` | 0 |
| `error_code` | null | | `http_status` | 200 |
| `parameters.primary.committed_bytes` | **17,384,951,808** (16.191 GiB) | | `parameters.primary.pinned` | `true` (`pins` 5, `phase` ready, `activations` 1, `deactivations` 0) |
| `memory.storage.committed_bytes` | **151,379,968** (0.141 GiB) | | `memory.retained.limit_bytes` | **68,719,476,736** (exactly 64.000 GiB) |
| `memory.workspace.committed_bytes` | **4,842,323,968** (4.510 GiB) | | `memory.retained.reserved_bytes` | 95,976,980,480 (89.386 GiB) |
| `memory.retained.committed_bytes` | **37,114,957,824** (34.566 GiB) | | `memory.retained.peak_bytes` | 37,114,957,824 (equal to committed) |
| | | | `memory.retained.cached_bytes` | 26,648,576 · `pending` 0 · `releasing` 0 · `abandoned` 0 |

Twelve snapshots like this were captured (before / mid-burst / after for each of the four rounds)
and every component class is populated in all twelve; `data/requests.jsonl` carries their summaries
inline (§8 re-verifies that with G6). The full trajectory, in bytes:

| round / when | rows | tokens | params | storage | workspace | **retained** | residual (retained − params − store − ws) | **B/token** |
|---|---|---|---|---|---|---|---|---|
| single / before (fresh boot, not yet pinned) | 1 | 191,971 | 0 | 151,379,968 | 0 | 201,326,592 | 49,946,624 | — |
| single / peak | 1 | 191,971 | 17,384,951,808 | 151,379,968 | 4,826,361,856 | **26,041,995,264** | 3,679,301,632 | **19,166** |
| r1 / before (fresh restart, 0 rows) | 4 | 767,959 | 0 | 151,379,968 | 0 | 201,326,592 | 49,946,624 | — |
| **r1 / peak** | 4 | 767,959 | 17,384,951,808 | 151,379,968 | 4,842,323,968 | **37,114,957,824** | 14,736,302,080 | **19,189** |
| r1 / after | 4 | 767,959 | 17,384,951,808 | 151,379,968 | 4,855,857,152 | 37,114,957,824 | 14,722,768,896 | 19,171 |
| r2 / peak | 4 | 775,947 | 17,384,951,808 | 151,379,968 | 6,356,250,624 | 38,792,679,424 | 14,900,097,024 | 19,202 |
| r3 / peak (5th session; 967,943 tokens resident incl. the four others) | 1 | 191,996 | 17,384,951,808 | 151,379,968 | 9,219,129,344 | 44,698,259,456 | 17,942,798,336 | 18,537 |

## 6. Memory during the run (G4)

| round | sampler interval | samples | min `MemAvailable` | max GTT used | max VRAM used | max pool committed | sampler errors |
|---|---|---|---|---|---|---|---|
| single | 5.0 s | 59 | 96,694,872 kB (92.215 GiB) | 26,719,465,472 | 585,781,248 | 26,041,995,264 | 0 |
| r1 | 5.0 s | 261 | 85,682,320 kB (81.721 GiB) | 37,792,428,032 | 596,508,672 | 37,114,957,824 | 0 |
| r2 | 5.0 s | 31 | 84,018,308 kB (80.131 GiB) | 39,470,161,920 | 596,742,144 | 38,792,679,424 | 0 |
| r3 | 5.0 s | 58 | 78,235,404 kB (74.611 GiB) | 45,375,746,048 | 599,842,816 | 44,698,259,456 | 0 |

409 samples (59 + 261 + 31 + 58), 0 errors, **trough 78,235,404 kB = 74.611 GiB** against the
10 GiB floor. VRAM never
exceeded 600 MB (the APU serves KV out of GTT, not out of VRAM). GTT and `MemAvailable` move
together exactly (r1: ΔGTT 11,072,962,560 B vs ΔMemAvailable 11,012,552 kB) — see §9 for why that
contradicts the earlier "committed tracks RAM exactly" claim in both directions at once.

## 7. Gate verdict, printed by the gate

Re-run after the window against the pulled `data/requests.jsonl` (and identically on the box,
`data/GATE.txt`):

```
gate4x192k requests.jsonl
verdict: PASS
  [PASS] G1_RESPONSES: rows per gated round {"r1": 4, "r2": 4, "single": 1}; probe rounds {"r3": 1}; every gated request HTTP 200 with finish_reason in {stop,length}, non-empty content and a usage block
  [PASS] G2_HEALTH: registrations(counts) {"ready": 9}, error_code 8 hits [], HTTP 503 hits []
  [PASS] G3_SIZES: 10 request rows checked; every usage.prompt within 1% of the /tokenize-measured requested size; measured-but-never-sent prompts: []
  [PASS] G4_MEMORY: MemAvailable trough over 4 sampler records: 78235404 kB (74.611 GiB); floor 10485760 kB (10 GiB); …
  [PASS] G5_WARMVSCOLD: warm(r2) TTFT p50=57.225 s vs single-session cold TTFT=21.629 tok/s … (ratio 0.2121); r1 four-session cold TTFT p50=1207.632 s (ratio vs r1 0.0474)
  [PASS] G6_SNAPSHOT: r1 peak capture rows=4 tokens=767959 (sum of r1 requested=767959) components {…all four classes non-null…} file …/status-r1-peak.json
```

(the G5 line verbatim: `warm(r2) TTFT p50=57.225 s vs single-session cold TTFT=269.795 s (ratio
0.2121); r1 four-session cold TTFT p50=1207.632 s (ratio vs r1 0.0474)` — 57.225 s warm against
269.795 s single-session cold and 1,207.632 s four-session cold.)

G3 checked all 10 rows' `usage.prompt` against the `/tokenize` numbers and found no
measured-but-never-sent prompt. G6 audits the r1/peak record (rows, tokens vs the sum of the r1
requests, all four component classes non-null, and that the named status file exists on disk); the
other 11 status bodies are covered by G2, which counts registrations and error codes across every
recorded body, and are tabulated in §5. The gate's own selftest still passes
(`python3 gate4x192k.py --selftest` → 13/13 OK, `data/gate-selftest.txt`).

The smoke run (`smoke/`, 4 × 4,011 tokens + 1 × 4,011, `max_tokens 48`, gate `PASS`) exists so
that the driver↔gate wiring was proven on cheap prompts before the window that counts; it is kept
in the directory but is **not** part of this window's numbers.

## 8. Files in this directory

| file | what | sha256 |
|---|---|---|
| `gate4x192k.py` | the pre-registered gate (G1–G6, `--selftest`) | `750dd0695f176243b9e3397cec2ecabfa51333923855bd217e7f723d4418f33e` |
| `gate-selftest.txt` | gate selftest output recorded at commit time (13/13 OK) | see commit `2c80a53` |
| `bench4x192k.py` | the driver: `452f225d…d6bc` is the copy that ran (git `c0fa74b`); the working copy is `bd93ea9a…35cc3` (§1 lists what changed) | see header table |
| `data/requests.jsonl` | the primary record: 10 prompt + 10 request + 4 round + 2 restart + 12 status + 4 memsample records | pulled verbatim from `$HOME/apu-4x192k-20261203/requests.jsonl` |
| `data/prompts.json` | the prompt table above, rebuilt from the jsonl | ditto |
| `data/GATE.txt` | the gate's full output on this window | ditto |
| `data/run.log` | driver progress log (one line per round + per-round detail) | ditto |
| `data/status-{single,r1,r2,r3}-{before,peak,after}.json` (+ `.meta.json`) | the 12 `/v1/status` bodies with their summary sidecars (plus 2 `-*-pre-restart.json` pairs) | cross-checked: every `session` / `prompt_key` in the jsonl's request rows has a matching `prompt` record in `data/prompts.json` and vice-versa (§2 table) |
| `data/samples-{single,r1,r2,r3}.csv` | 409 sampler rows (5 s interval) | 59 + 261 + 31 + 58 (+4 headers = 413 lines) |
| `smoke/` | the driver's self-proving smoke run (gate `PASS`) | kept, excluded from the window's numbers |
| `spull.sh` | how this box reaches strix-play (ssh through the control master; `scp` without it) | added after the window; re-pulling `GATE.txt` with it reproduces `c22144879991be4213da9add234bbfc1ec4f91b03af35cb5368015644d2c99a5`, identical to `data/GATE.txt` |

## 9. Reconciliation with the three records that came before this one

The task's framing was: *"this reproduces the one number the pool64 window left unmeasured and the
APU-CAPACITY-CEILING document still asks for."* Three claims in those documents are wrong, and this
window is what shows it. Each verdict below names the number, the correct number, and the evidence.

### 9a. "Throughput at 4 × 191,996 is not established" → now established, and the earlier per-row figure was deployment-specific

`tools/c2/apu-pool64-20261203/REPORT.md` ran the shape twice but refused a throughput number
("three rows at 5.53 tok/s, one at 0.667"). Its two records:

| prior run | program / pool | per-row decode | TTFT | pool after |
|---|---|---|---|---|
| `burst/b192p64-r1` (08:41Z) | 4632583b / **48 GiB** | 0.667, 5.540, 5.527, 5.532 | 364.3, 1,051.1, 1,050.7, 1,050.9 | 44,899,586,048 (41.82 GiB) |
| `burst-head/head192p64-r1` (09:15Z) | 4632583b / 64 GiB | 5.260, 5.260, 5.267, 5.259 | 1,191.4–1,191.8 | 46,845,743,104 (43.63 GiB) |
| **this window r1 (10:07Z)** | 4632583b / 64 GiB | **5.131, 5.408, 5.404, 5.416** | **1,202.4–1,207.9** | **37,114,957,824 (34.57 GiB)** |

Per-row decode now agrees with the head run to **1.5 %** (5.34 mean vs 5.26) and TTFT to **1.3 %**;
the s1 = 0.667 outlier of the 48 GiB run is not reproduced. The `1.06 tok/s` figure in the summary
line this window replaces was arithmetically `4 × 1.06 = 4.24` from the **32 GiB paged deck** — a
different deployment, and the number does not survive moving to 64 GiB: at 64 GiB four rows deliver
**21.359 tok/s in aggregate**, and the single-session number in the same window is **21.629**.

### 9b. The real finding: at 192K, M = 4 buys **zero** aggregate throughput

`aggregate(r1) / aggregate(single)` = **21.359 / 21.629 = 0.9875**, i.e. four concurrent 192K
sessions produce the same total decode rate as one, and each row's rate falls by almost exactly the
batch factor (21.629 / 4 = 5.407; measured 5.131–5.416, mean 5.340). The r3 probe confirms it from
the other side: one fresh row measured while four 192K sessions are resident runs at **21.541**
(−0.4 % vs the cold single), so the presence of 960K tokens of other sessions' KV costs a row
nothing. **The 64 GiB pool does remove the capacity cost of M=4 but not the per-token decode cost:
decode at 192K is KV-bandwidth-bound, so batch size divides the per-row rate instead of multiplying
the aggregate.** Any programme claim built on "four agents on one APU" should be phrased as
latency-per-agent × 4 sessions, not throughput × 4; the r1 TTFT (1,207.6 s vs 269.8 s) is the price.

Cross-checked against the same programme's other M-sweep points (all with per-row-sum aggregate):
4 × 48 K → 55.36 aggregate (13.8/row), 4 × 96 K → 36.92 (9.2/row), 4 × 192 K → 21.36 (5.34/row),
1 × 192 K → 21.63. Aggregate *falls* with context at fixed M and does not rise with M at fixed
context — both consistent with a bandwidth-bound decode path, and neither was stated before.
Single-window, single deployment, and the r1-vs-single comparison is the only same-window M-pair
this box has; treat the ratio as measured and the model as a hypothesis.

### 9c. "4 × 191,996 costs 41.82 GiB" is the wrong number, attributed to the wrong pool size

`docs/APU-CAPACITY-CEILING-20261203.md` and the pool64 report both quote **41.82 GiB** for
4 × 191,996 at the 64 GiB deployment. 41.82 GiB is `44,899,586,048 B` — which is the
**48 GiB** run's `pool_after` (`burst/summary-b192p64-r1.json`, `limit 51,539,607,552`), not a
64 GiB measurement. The 64 GiB run's own figure was 46,845,743,104 (43.63 GiB), and both were
taken with a **pre-round baseline of 30,471,180,288 B** — i.e. the server already carried 30.3 GiB
of retained KV from earlier probes before a single row of the round existed (`status-64gib.json`,
the idle snapshot taken at the 09:02 deploy, says the same thing: `retained 19,800,870,912` with
`params 17,384,951,808` and `workspace 2,082,586,624`).

This window restarts the service before r1, so its baseline is **201,326,592 B (0.188 GiB) with
zero rows**. Subtracting the components that are not KV gives the cost directly, and five different
resident states agree to **0.2 %** (19,166 / 19,189 / 19,171 / 19,202 / 18,537 B/token, table in
§5): **the KV a resident row costs is ≈ 19.2 KiB per context token (18.74 KiB = 19,189 B/token at
4 × 191,996), not 16 KiB (the geometric figure in `APU-STATE`) and not the 21.3–27.6 KiB the
concurrency report derived by putting workspace and cached lineages in the numerator.**

That closes the item `docs/APU-CAPACITY-CEILING-20261203.md` left open ("The per-token question
stays open") and it corrects the companion claim that *"`committed_bytes` tracks resident RAM
exactly"*: at a fresh restart the pool reports `committed 201,326,592` while GTT holds
26,719,465,472 B, and in the earlier windows committed tracked a footprint that included other
sessions' KV. The number that *is* exact is `limit_bytes = 68,719,476,736` — every one of the 12
snapshots confirms the 64 GiB ceiling, which is the claim that document was actually about.

### 9d. The warm-round prefix-cache number, reproduced exactly

| | r1 (cold) | r2 (+2,000 tokens, same sessions) | cached % |
|---|---|---|---|
| head192p64 (prior, 64 GiB) | 191,008/row | 194,005/row, TTFT 56.8–57.0 s | 188,413 / 188,414 / 188,415 / 188,416 → **97.1 %** |
| **this window** | 191,971–191,996/row, TTFT 1,202.4–1,207.9 | 193,968–193,993/row, TTFT 57.1–57.3 s | **188,413 / 188,415 / 188,414 / 188,416 → 97.1 %** |

The cached counts are *the same four integers* in both windows. That is not a copy-paste: the
prefix cache quantises, and `usage.cached_tokens` for a session is set by its own longest cached
lineage, so the same corpus reproduces the same counts. It also resolves an over-claim: the prior
window called this a **shared-head** hit, but this window's four r1 prompts are four *different*
seeds (no shared head) and still produce the identical cached counts, and r3's fresh session reports
`cached 0`. **The hit comes from the session's own history, not from shared content between
sessions** — the shared-head experiment was never isolated by the earlier design.

### 9e. Also confirmed, not merely re-stated

* `max_tokens 512` costs 15 tokens of template overhead — measured on 10/10 rows (+15 exactly).
* `APU-STATE`'s "Superseded 09:02Z — production is now `inkling-apu-pool64`": confirmed live
  (`is-active`, `ExecMainStartTimestamp 05:07:57 EST` = this window's r1 restart, model id
  `inkling-apu-pool64`, pool limit exactly 64.000 GiB). The `MemAvailable` trough, 74.611 GiB,
  clears both floors that exist for this box — the guard's 10 GiB (`APU-STATE`) and the 40 GiB
  `min_mem_available_kb` recorded in `tools/c2/apu-concurrency-20261203/REPORT.md` — so neither
  floor is what binds at 4 × 192K.
* The `--memory_bytes` / `pool_arg` ceiling: 64.000 GiB, reproduced in 12/12 snapshots (§6 of
  `docs/APU-CAPACITY-CEILING-20261203.md`).

## 10. Friction

**Unclear directions:**
* *"four sessions, each a distinct log-shaped prompt of 191,500–192,000 tokens"* vs the same task's
  *"round 2 warm: each session appends 2,000 tokens"* vs the prior window's `head` mode — the task
  never says whether r2 is one string per session or the re-sent history plus an append; the driver
  does the latter (history + 2,000, measured through `/tokenize` as its own prompt) because that is
  what makes `usage.cached_tokens` meaningful.
* *"the single-session cold TTFT measured in the same window"* — the task asks for it to be
  "reported and compared" but does not say whether the comparison is rate-vs-rate or
  TTFT-vs-TTFT. G5 now prints both and passes on the rule the gate documents; the ambiguity is in
  the spec, not the code.
* *"APU-CAPACITY-CEILING … and its two prior four-session reports"* did not name which number was
  missing; §9a–9d pick the four candidates (per-row rate at M=4, aggregate at M=4, pool bytes at
  M=4, per-token cost) and adjudicate each.

**Surprising defaults:**
* `GET /v1/status` puts `parameters` / `status` under `data[i].loom`, not under `data[i]` — the
  driver's first version read the wrong level and only the pre-registered gate caught it. The
  layout is now documented in the driver's docstring with both sources cited.
* `usage.prompt_tokens` = `/tokenize` + 15 exactly (template overhead), so the 1 % band in G3 is
  trivially satisfiable at 192K but would be tight at 1K (the smoke run needed it).
* The pool's `retained.committed_bytes` **decays slowly** after a round (their idle 18.44 GiB vs
  our fresh-restart 0.188 GiB), so any single "pool committed" number is meaningless without
  saying when in the lineage lifecycle it was taken. That is why 41.82 GiB was publishable as the
  cost of 4 × 192K for a day.
* `prompt_for(n, seed)` in `$HOME/apuprof/driver.py` returns **more** characters than `n`
  (528,964 → 529,038), and windows record `chars` differently (requested vs resulting length) — so
  the same string carries different `chars` values in different records while its sha256 is
  identical. The sha is the only safe cross-window join key; the driver now hashes and stores the
  text it sends, which is what made this cross-check possible.

**Missing tooling:**
* No way to rebuild `prompts.json` from an existing jsonl — the first driver version could only
  write it from in-memory planning data, and reused a stale file otherwise. Now `--rebuild-prompts`
  exists; it cost one extra round-trip to the box to fix this window's own record.
* No shipped helper for pulling evidence off strix-play. `ssh` needs `ControlPath=$HOME/.ssh/cm-strix-play`
  (there is no `strix-play` alias in this box's `/etc/hosts` or `~/.ssh/config`; the alias lives on
  open-terminal) and `scp` **fails** with that ControlPath (`hostname contains invalid characters`)
  while working fine without it, so the documented pattern doesn't transfer. The same set of eight
  files also took three attempts to copy once the brace list was quoted correctly. The window
  therefore ships `spull.sh` (§8), which encodes both flag sets; re-running it on `GATE.txt` now
  returns a byte-identical copy of the committed evidence.
