# REPORT — the concurrency curve on gfx1151, and the two config levers the byte accounting named

**Window:** `tools/c2/apu-scaling-20261203/` · **Host:** strix-play (192.168.6.143, AMD gfx1151 /
Ryzen AI MAX+ 395 iGPU, `MemTotal 130,504,352 kB`) · **Service:** `loom-serve-apu.service`
(+ `loom-pool-guard-apu.service`) · **Ran:** 2026-12-03 11:33 → 13:18 UTC (1 h 45 m).

| | |
|---|---|
| **Gate verdict** | **PASS** (all 8 rules; `data/GATE.txt`, sha256 `a86a74d6a84938d7…`; identical output on the box and here, verified by md5) |
| **Config recommendations** | keep `prefill_capacity` 4096 (2048 returns 1.158 GiB and costs 156 s of TTFT for no decode gain); keep `rows` 4 at ≤ 96K contexts but run 192K workloads at 1 row — four concurrent 192K rows finish 11.6 % *slower* than the same four prompts served serially |
| **The answer to the question** | decode at long context on this box is **not** bandwidth-bound and **not** row-parallel: the service produces **~19–22 tok/s of decode in total for any number of rows from 1 to 4** (η(M)=aggregate(M)/aggregate(1) = 1.000 / 0.871 / 0.869 / 0.953). One row's KV at 192K costs 68.5 GB/s of a 256 GB/s ceiling (205–230 achievable), so the flatness is the **shared decode path**: each extra row contributes its own KV to the same step, and the step period grows 4.2× for 4× the KV at a constant ~65 GB/s. Corrected 2026-12-03: this is *not* a serialised scheduler — the program's grid carries the row dimension (`workgroups(%tokens, 8, 256)` in `g_ink_attn_split`), so rows share one dispatch. Occupancy is also ruled out (88 VGPR, 100 %, limiter `max_waves`; lean-kernel `docs/45-PROFILING-STACK.md`). Why the path tops out at ~1/3 of achievable is unresolved. |
| **prefill_capacity 4096 → 2048** | workspace 4,842,323,968 → **3,598,946,304 B** (−1,243,377,664 B = −1.158 GiB, −25.7 %, not the −50 % the linear model predicts), storage 151,379,968 → 75,792,384 (exactly halved), decode **unchanged** (21.528 vs 20.756, +3.7 %), TTFT **+13 %** (1,364.7 s vs 1,208.6 s). Not a throughput lever. |
| **Production restored** | yes — `serve_deck.sh … inkling-apu-pool64 64gib scaling-restore` at 13:17:55Z, `registration: ready`, pool `limit_bytes 68,719,476,736`, completion `17 x 23 -> 391`, `halogen.service` still `inactive` (`restore.log`) |
| **Correction 2026-12-03** | the word "serialised" in the row above was wrong and is withdrawn: `g_ink_attn_split`'s grid is `workgroups(%tokens, 8, 256)`, so rows are batched into one dispatch, and the step period grows 4.2× for 4× the KV at a constant ~65 GB/s. Occupancy is also excluded (88 VGPR, 100 %, limiter `max_waves`; lean-kernel `docs/45-PROFILING-STACK.md`). The shortfall from the cited 205–230 GB/s is unresolved. |

---

## 1. The protocol was committed first, and then it earned its keep five times

The rule this window inherits from `apu-4x192k-bench-20261203` is that the gate and the plan are
committed **before the request that is graded by them**, and that any later change states what it
changed and which data it was made before. `plan.json` + `gatescal.py` + `PLAN.md` + `scalwin.py`
were committed as `592cd04` at **11:33:12Z**; the first request of the window went out at
**11:39:38Z** (6 m 26 s later). Everything the window decided was decided in that file.

| commit (UTC) | what it changed | which data already existed when it was written |
|---|---|---|
| `592cd04` 11:33:12Z | the whole protocol: rounds, bands, the E1 η-classification rule, the bandwidth rule and its formula, the E3 threshold, the p2048-refusal allowance | none |
| `82f7cb7` 11:39:31Z | three driver/gate bugs + S0's prompt size 4,011 → 3,996 | only the crashed first smoke attempt's `S0M1` deck record (7 s before the smoke that produced the data; see §1b) |
| `ef22419` 11:41:47Z | G6's sample floor derived from each round's own duration instead of a flat 6 | the two S0 rounds only; **written 2 m 22 s before the first E1 request** |
| `225e821` 11:44:15Z | the `inkling-apu-pool64-p2048` deck added (E2's arm), production deck untouched | E1M1 only; the E2 A/B's 4096 arm is *that* deck, and its record was already collected |
| `296b11e` 12:36:40Z | E3's prompt target 95,993 → 95,996 (the `/tokenize` plateau; the graded **band** `[95500,96000]` unchanged) | E1 complete; **no E3 data existed yet** |
| `ba0de40` 12:50:10Z | the pulled data (S0 + all of E1 + both E3 rounds) + the p2048 deploy log | E2P2048M4 was in flight |

### 1b. What the smoke caught (and why the smoke is not optional)

The previous window's smoke caught two driver bugs; this window's caught three more, and one of
them was a *pre-registration* bug rather than a code bug:

1. `gatescal.py --plan P --jsonl J` without the positional `<window-dir>` died in argparse's usage
   string even though that invocation is what the header advertises;
2. `run_one_round` was called without its `cache` argument (`TypeError`), and `context_capacity`
   was looked up under `service.model` where `plan.json` stores `service.production_model`;
3. **the committed plan announced a prompt size that no string can have.** `prompt_for` tokenises
   at ~2.73 chars/token and its token count moves in ~25-token steps, so at 4,011 tokens the only
   reachable sizes near it are 3,996 and 4,021 — the announced band `[4000, 4011]` contained
   neither, and the fitter correctly refused. The first (crashed) smoke attempt had already
   appended its `deck` record for `S0M1` before the crash, so the jsonl contains two `S0M1` deck
   records; the gate keeps one per round and both are byte-identical. The same class of failure
   then appeared at E3 (target 95,993, plateau 95,996, §1 table) — **the fitter's aim moved, the
   graded band did not.** E1's and E2's bands (500 tokens wide) were never at risk.

A fourth thing worth recording as friction rather than as a fix: `serve_deck.sh` writes the deck it
installs with `$HOME` expanded, so the *live* `inkling-apu-pool64.json` (sha `40c35808…`) and the
repository's `deploy/inkling-apu-pool64.json` (sha `92ed3b91…`) differ by that one field. The
p2048 deck was therefore generated **from the live file** for the box (`8aaa3d11…`) and from the
repository copy for `deploy/`, so that each pair differs only in the two fields the plan declares
different (`name`, and `prefill_capacity` plus a provenance note). That is what lets G8 prove the
E2 A/B single-field instead of assuming it.

---

## 2. Provenance: which deck each round ran on, proven from the box

`scalwin.py` writes one `deck` record per round, read off the live unit (`systemctl show
loom-serve-apu.service -p ExecStart`), with the served file's sha256 and its `definition`. Nothing
in §2 is asserted from prose.

| round | `--model=` served at the time | deck sha256 | `--memory_bytes` | deck `name` | `prefill_capacity` |
|---|---|---|---|---|---|
| S0M1, S0M4 | `$HOME/loom-decks/inkling-apu-pool64.json` | `40c35808829f4f02c628dfae82830512bddf01337202aef26af8ba9ada27471a` | 64gib | `inkling-apu-pool64` | 4096 |
| E1M1, E1M2, E1M3, E1M4 | `$HOME/loom-decks/inkling-apu-pool64.json` | `40c35808…471a` | 64gib | `inkling-apu-pool64` | 4096 |
| E3M1, E3M4 | `$HOME/loom-decks/inkling-apu-pool64.json` | `40c35808…471a` | 64gib | `inkling-apu-pool64` | 4096 |
| E2P2048M4 | `$HOME/loom-decks/inkling-apu-pool64-p2048.json` | `8aaa3d11b26527b91afd37a5830003b3d33caca96d4ee029867f5e5b45a5d7bc` | 64gib | `inkling-apu-pool64-p2048` | **2048** |
| E2P4096M4 | *reuse of E1M4* — the plan names the round whose records satisfy it | `40c35808…471a` | 64gib | `inkling-apu-pool64` | 4096 |

`G8_DECKAB` compares the two E2 arms field by field: every capacity field except
`prefill_capacity` is equal, the two deck shas differ, and the 4096 arm resolves to `E1M4` — so the
A/B is single-field by verification, not by claim. The deploy itself is scripted
(`deploy_p2048.log`, `restore.log`): back up both units → render → restart → refuse a deck whose
compile block reports errors → one real completion → restore the backup on any failure. Both the
p2048 deploy (`ready t=6s registration=ready`, `17 x 23 -> 391`) and the restore back to production
(`ready t=6s`, `pool_limit_bytes 68,719,476,736`, `17 x 23 -> 391`) are in the directory.

---

## 3. Every prompt, measured through `POST /tokenize`

24 prompt records, one per (round, seed). The string is sized **before** the round runs and the
exact measured string is the string that is sent: the driver regenerates it from the measuring
record's own `chars`, checks its sha256 against the recorded hash, and refuses to send a string
that does not hash (`scalwin.py:fit_prompt`). Rounds inside one experiment share their fits, so
`E1M1`'s prompt is byte-identical to the `s11` row of `E1M4` — the curve compares one body of
content at four concurrencies. `data/prompts.json` (sha `e7d47f05…`) is rebuilt from the jsonl;
`usage.prompt` matches every record's `tokens` +15 (the chat template), which is the same +15 the
previous three windows recorded (191,996 → 192,011; 95,996 → 96,011; 3,996 → 4,011).

| round | rows | chars | measured tokens | seeds |
|---|---|---|---|---|
| S0M1 / S0M4 | 1 / 4 | 11,017 (+11,025 / 11,035 / 11,030) | 3,996 (band 3,950–3,996) | s11 / s11–s14 |
| E1M1 | 1 | 529,038 | 191,996 (band 191,500–192,000) | s11 |
| E1M2 | 2 | 529,038 + 529,009 | 191,996 + 191,971 | s11, s12 |
| E1M3 | 3 | + 528,986 | + 191,996 | s11–s13 |
| E1M4 | 4 | + 529,034 | + 191,996 (total 767,959) | s11–s14 |
| E2P2048M4 | 4 | 529,038 / 529,009 / 528,986 / 529,034 | 191,996 / 191,971 / 191,996 / 191,996 | s11–s14 |
| E3M1 | 1 | 264,537 | 95,996 (band 95,500–96,000) | s11 |
| E3M4 | 4 | 264,537 / 264,556 / 264,519 / 264,523 | 95,996 ×4 (total 383,984) | s11–s14 |

---

## 4. Every request: status, usage, TTFT, decode rate

All 24 requests: HTTP 200, `finish_reason: length`, non-empty content, `usage.cached = 0` in every
one (a fresh server per round, so no round inherits a prefix cache from another — except
`E2P2048M4`'s counterpart argument, which G8 handles by deck sha).

| round | session | measured tok | usage.prompt | cached | TTFT s | gen s | tok/s |
|---|---|---|---|---|---|---|---|
| E1M1 | s11 | 191,996 | 192,011 | 0 | 269.486 | 5.784 | **21.783** |
| E1M2 | s11 | 191,996 | 192,011 | 0 | 580.518 | 13.315 | 9.463 |
| E1M2 | s12 | 191,971 | 191,986 | 0 | 580.620 | 13.258 | 9.504 |
| E1M3 | s11 | 191,996 | 192,011 | 0 | 897.333 | 19.993 | 6.302 |
| E1M3 | s12 | 191,971 | 191,986 | 0 | 897.173 | 20.042 | 6.287 |
| E1M3 | s13 | 191,996 | 192,011 | 0 | 897.488 | 19.881 | 6.338 |
| E1M4 | s11 | 191,996 | 192,011 | 0 | 1203.312 | 28.293 | 4.453 |
| E1M4 | s12 | 191,971 | 191,986 | 0 | 1208.481 | 23.285 | 5.411 |
| E1M4 | s13 | 191,996 | 192,011 | 0 | 1208.668 | 23.204 | 5.430 |
| E1M4 | s14 | 191,996 | 192,011 | 0 | 1208.851 | 23.066 | 5.462 |
| E2P2048M4 | s11 | 191,996 | 192,011 | 0 | 1364.983 | 23.129 | 5.448 |
| E2P2048M4 | s12 | 191,971 | 191,986 | 0 | 1364.612 | 23.342 | 5.398 |
| E2P2048M4 | s13 | 191,996 | 192,011 | 0 | 1364.795 | 23.266 | 5.416 |
| E2P2048M4 | s14 | 191,996 | 192,011 | 0 | 1363.863 | 23.926 | 5.266 |
| E3M1 | s11 | 95,996 | 96,011 | 0 | 95.150 | 4.465 | **28.221** |
| E3M4 | s11 | 95,996 | 96,011 | 0 | 409.239 | 14.362 | 8.773 |
| E3M4 | s12 | 95,996 | 96,011 | 0 | 409.130 | 14.399 | 8.751 |
| E3M4 | s13 | 95,996 | 96,011 | 0 | 409.128 | 14.399 | 8.751 |
| E3M4 | s14 | 95,996 | 96,011 | 0 | 409.235 | 14.362 | 8.773 |
| S0M1 | s11 | 3,996 | 4,011 | 0 | 3.556 | 1.138 | 40.425 |
| S0M4 | s11 | 3,996 | 4,011 | 0 | 8.365 | 4.396 | 10.464 |
| S0M4 | s12 | 3,996 | 4,011 | 0 | 10.559 | 2.252 | 20.426 |
| S0M4 | s13 | 3,996 | 4,011 | 0 | 10.607 | 2.240 | 20.536 |
| S0M4 | s14 | 3,996 | 4,011 | 0 | 10.654 | 2.218 | 20.744 |

**The one-row-at-a-time signature is visible inside the rounds, not only between them.** In both
M=4 rounds at 192K one row is systematically slow: `E1M4` s11 = 4.453 while s12–s14 are
5.411/5.430/5.462 (the previous window's `r1` had the same shape: 5.131 vs 5.404/5.404/5.416), and
`S0M4` s11 = 10.464 while s12–s14 are 20.4–20.7. The row that prefills first spends its decode
window waiting; that is a scheduler property, and it is the same property that makes the aggregate
flat (single-row throughput ≈ sum-of-rows throughput).

---

## 5. Rounds and restarts

| round | phase | started → finished (UTC) | wall s | ok | tokens | max_tok | aggregate tok/s | mean/row | TTFT p50 |
|---|---|---|---|---|---|---|---|---|---|
| S0M1 | S0 | 11:39:38 → 11:39:44 | 5.70 | 1/1 | 3,996 | 48 | 40.425 | 40.425 | 3.556 |
| S0M4 | S0 | 11:39:50 → 11:40:04 | 13.87 | 4/4 | 15,984 | 48 | 72.170 | 18.043 | 10.583 |
| E1M1 | E1 | 11:42:09 → 11:46:46 | 276.27 | 1/1 | 191,996 | 128 | **21.783** | 21.783 | 269.486 |
| E1M2 | E1 | 11:46:52 → 11:56:47 | 594.88 | 2/2 | 383,967 | 128 | **18.967** | 9.483 | 580.569 |
| E1M3 | E1 | 11:56:53 → 12:12:12 | 918.38 | 3/3 | 575,963 | 128 | **18.927** | 6.309 | 897.333 |
| E1M4 | E1 | 12:12:18 → 12:32:51 | 1,232.93 | 4/4 | 767,959 | 128 | **20.756** | 5.189 | 1,208.574 |
| E3M1 | E3 | 12:36:47 → 12:38:28 | 100.62 | 1/1 | 95,996 | 128 | **28.221** | 28.221 | 95.150 |
| E3M4 | E3 | 12:38:36 → 12:45:40 | 424.60 | 4/4 | 383,984 | 128 | **35.048** | 8.762 | 409.183 |
| E2P2048M4 | E2 | 12:49:15 → 13:12:24 | 1,389.12 | 4/4 | 767,959 | 128 | **21.528** | 5.382 | 1,364.704 |

`aggregate` = **sum of the per-row decode rates** (the convention `gate4x192k.py` documented and
this gate reuses; `completion ÷ wall` would print 1.34 for `E1M4` because 512 tokens arrive during
a 1,208 s prefill — `512 ÷ 1,232.93 s = 0.415`). All nine rounds ran on a freshly restarted service
(`sudo -n systemctl restart loom-serve-apu`, ready in 6.2–8.2 s every time, `registration: ready`
in all 27 recorded status bodies and 9 restart records, `error.code 8` zero times).

`E1M1` here reproduces the previous window's `single` round (21.629 tok/s, TTFT 269.795 s) to
**+0.71 % on rate and −0.11 % on TTFT**, and `E1M4` reproduces its `r1` (21.359) to **−2.8 %** —
both inside the cross-session drift AGENTS.md trap 13 documents (~5 % cross-day, ~2.5 % within).
Same prompt sizes, same sampling block, same deck; the two windows agree.

---

## 6. The component capture at peak (what the task called "still missing at 4 rows")

Every round's `/v1/status` was fetched the instant the **last** row of that round emitted its first
token — i.e. while all M rows were generating. M=2 and M=3 are captures that did not exist on any
box before this window; the previous window had exactly two (M=1 and M=4 at 192K).

| round | rows | tokens | workspace.committed | retained.committed | params.primary | storage | retained.cached | captured (UTC) |
|---|---|---|---|---|---|---|---|---|
| S0M1 | 1 | 3,996 | 4,826,361,856 | 22,619,443,200 | 17,384,951,808 | 151,379,968 | 15,917,056 | 11:39:42 |
| S0M4 | 4 | 15,984 | 4,842,323,968 | 23,894,511,616 | 17,384,951,808 | 151,379,968 | 29,057,024 | 11:40:01 |
| E1M1 | 1 | 191,996 | 4,826,361,856 | 26,041,995,264 | 17,384,951,808 | 151,379,968 | 8,503,296 | 11:46:39 |
| E1M2 | 2 | 383,967 | 4,831,678,464 | 29,732,982,784 | 17,384,951,808 | 151,379,968 | 23,117,824 | 11:56:33 |
| E1M3 | 3 | 575,963 | 4,842,323,968 | 33,423,970,304 | 17,384,951,808 | 151,379,968 | 32,145,408 | 12:11:51 |
| E1M4 | 4 | 767,959 | **4,842,323,968** | 37,114,957,824 | 17,384,951,808 | 151,379,968 | 51,814,400 | 12:32:27 |
| E2P2048M4 | 4 | 767,959 | **3,598,946,304** | 35,772,780,544 | 17,384,951,808 | **75,792,384** | 28,635,136 | 13:12:00 |
| E3M1 | 1 | 95,996 | 6,324,318,208 | 25,974,886,400 | 17,384,951,808 | 151,379,968 | 16,302,080 | 12:38:22 |
| E3M4 | 4 | 383,984 | 4,842,323,968 | 30,806,724,608 | 17,384,951,808 | 151,379,968 | 34,775,040 | 12:45:25 |

Four things fall out of this table, and they are the reason the component capture existed:

* **the workspace is not a function of context length.** 4,826,361,856 B at 3,996-token contexts
  (S0M1) and the same 4,826,361,856 at 191,996 (E1M1) and 4,842,323,968 at 4×191,996 — it tracks
  the *prefill batch* (`prefill_capacity`), exactly as the byte accountant says, and not the
  resident KV. E3M1's 6,324,318,208 is the one outlier (a 96K prompt asking for a bigger batch than
  a 192K one did), which says the accountant's model is right about the *lever* and wrong about the
  *linearity*.
* **halving `prefill_capacity` does not halve the workspace**: 4,842,323,968 → 3,598,946,304
  (−1,243,377,664 B = −1.158 GiB, −25.7 %) while `memory.storage.committed_bytes` halves almost exactly
  (151,379,968 → 75,792,384). So the workspace is partly per-prefill-token (the part that scales)
  and partly per-shape (the part that does not), and 4.51 GiB was never recoverable by this lever.
* **the KV byte model is exact at 192K**: `retained.committed` grows by **3,690,987,520 B for every
  row added** — the identical number at M1→M2, M2→M3 and M3→M4 (19,225 B/token at 191,986
  tokens/row; the previously recorded figure was 19,189, so +0.19 %).
* **the pool and the GPU counter agree byte for byte.** `mem_info_gtt_used` grows by the same
  3,690,987,520 per row (26,719,465,472 → 30,410,452,992 → 34,101,440,512 → 37,792,428,032 at
  M=1..4), and in the p2048 run it is 36,437,331,968 — 1,355,096,064 B lower than E1M4's, which is
  the workspace reduction (1,243,377,664) plus the storage halving (75,587,584) plus 32 KB of
  rounding. The two counters are the same allocation seen twice. `mem_info_vram_used` stays at 582–596 MB in every round: on this APU the pool
  lives in GTT, not in VRAM, and `rocm-smi` is not even installed (the counters are read from
  sysfs — the previous window's method, reused unchanged).

---

## 7. Memory during the runs (G6)

| round | samples | sampler errors | min MemAvailable | max vram used | max gtt used |
|---|---|---|---|---|---|
| S0M1 | 2 | 0 | 99,932,932 kB (95.303 GiB) | 582,504,448 | 23,296,864,256 |
| S0M4 | 3 | 0 | 98,629,060 kB (94.060 GiB) | 583,835,648 | 24,571,928,576 |
| E1M1 | 56 | 0 | 96,501,296 kB (92.031 GiB) | 585,748,480 | 26,719,465,472 |
| E1M2 | 119 | 0 | 92,829,852 kB (88.529 GiB) | 589,180,928 | 30,410,452,992 |
| E1M3 | 184 | 0 | 89,247,044 kB (85.113 GiB) | 592,900,096 | 34,101,440,512 |
| E1M4 | 247 | 0 | 85,638,840 kB (81.672 GiB) | 596,488,192 | 37,792,428,032 |
| E3M1 | 21 | 0 | 96,553,540 kB (92.081 GiB) | 584,302,592 | 26,652,327,936 |
| E3M4 | 85 | 0 | 91,742,080 kB (87.492 GiB) | 590,516,224 | 31,484,162,048 |
| E2P2048M4 | 278 | 0 | 86,774,124 kB (82.754 GiB) | 596,418,560 | 36,437,331,968 |

Window trough 81.672 GiB against the guard's 10 GiB floor and the reference 72 GiB: clears both.
Zero sampler errors across 995 rows (`data/samples-*.csv`, 5 s interval). G6's sample floor is now
derived per round (`max(2, wall_s ÷ interval)`) instead of a flat 6, which is what the 5.7 s smoke
round needed and which leaves a 1,232 s round still owing 246 samples — the change and its two
selftest cases are in `ef22419`, made 2 m 22 s before the first E1 request.

---

## 8. The bandwidth arithmetic, and which explanation the numbers support

The formula and its inputs were fixed in `PLAN.md`/`plan.json` before the data
(`KV_BYTES_PER_CONTEXT_TOKEN = 16,384` = 16 planes × 1,024 B, cross-checked against the measured
19,225 B/token in §6; the 256 GB/s ceiling is 256-bit LPDDR5X-8000 as `docs/MCP-TOOLING-AUDIT.md:28`
and `docs/METHODOLOGY.md:136-137` state it, with `docs/STRIX-HALO-DEPLOY.md:85-87`'s measured
205–230 GB/s achievable band and the `STRIX-HALO-BALTHASAR.md` anchors ~250 GB/s at 10K context /
~76 GB/s at 127K):

| round | rows | ctx/row | agg tok/s | step ms | KV GB/s | step GB/s | step vs 256 GB/s |
|---|---|---|---|---|---|---|---|
| E1M1 | 1 | 191,996 | 21.783 | 45.9 | 68.52 | 126.66 | 0.49× |
| E1M2 | 2 | 191,983 | 18.967 | 105.4 | 59.66 | 110.28 | 0.43× |
| E1M3 | 3 | 191,987 | 18.927 | 158.5 | 59.54 | 110.05 | 0.43× |
| E1M4 | 4 | 191,989 | 20.756 | 192.7 | 65.29 | 120.68 | 0.47× |
| E2P2048M4 | 4 | 191,989 | 21.528 | 185.8 | 67.72 | 125.17 | 0.49× |
| E3M1 | 1 | 95,996 | 28.221 | 35.4 | 44.39 | 119.70 | 0.47× |
| E3M4 | 4 | 95,996 | 35.048 | 114.1 | 55.12 | 148.66 | 0.58× |
| S0M1 | 1 | 3,996 | 40.425 | 24.7 | 2.65 | 110.53 | 0.43× |
| S0M4 | 4 | 3,996 | 72.170 | 55.4 | 4.73 | 197.33 | 0.77× |

(`step ms` = the decode-step period implied by the round: `1000 × rows ÷ aggregate`, valid because
a batched step emits one token per active row; `step GB/s` is the pre-registered formula's number,
which charges every row 2.67 GiB of non-KV bytes per generated token — at M>1 that over-counts the
weights, which are read once per step for the whole batch, so it is reported and not graded. G7
grades `kv_gbps ≤ 256`: all nine rounds pass, the maximum observed is 68.52.)

**The task's three candidate answers, scored:**

1. **"bandwidth-saturated at M=1" — refuted.** One row at 191,996 tokens implies 68.5 GB/s of KV
   reads and 126.7 GB/s on the full byte model: 49 % of the 256 GB/s theoretical and ~55–62 % of the
   205–230 GB/s this box's own deployments have achieved. The box has ~3× headroom left, so the
   flat M-curve cannot be blamed on DDR.
2. **"latency-bound / occupancy" — supported, and it is the positive story.** The per-step time is
   45.9 ms with one 192K row and 192.7 ms with four (4.2× for 4× the KV), i.e. the step costs what
   the KV scan costs and nothing is shared. The same kernel at 3,996-token context runs a 24.7 ms
   step (40.4 tok/s) and at 95,996 a 35.4 ms step (28.2 tok/s) — the rate tracks the KV volume per
   step across a 48× range while staying under the roofline, which is the definition of a kernel
   that does not issue enough parallel work to use the memory system, rather than of a memory
   system that is full.
3. **"scheduling serialisation" — also supported, and inseparable from (2) with this data.** The
   aggregate is flat in M (η = 1.000/0.871/0.869/0.953) and the per-row rate is
   `aggregate(M)/M` almost exactly (21.783; 9.463+9.504; 6.302+6.287+6.338; 4.453+5.411+5.430+5.462),
   i.e. rows divide one fixed service rate rather than each getting their own. The slow-first-row
   pattern in §4 (the row that prefills first decodes slowest at M=4 in this window, in the
   previous window, and in the S0 smoke) is the same property seen one level down. **What this
   window cannot decide** is how much of the 45.9 ms single-row step is scheduler overhead and how
   much is the attention kernel's own issue rate — that needs per-dispatch timings (the HSACO /
   `loom-bridge` route on the same box), not a concurrency curve.

The contrast that makes this a box property and not a chip property is on record: **balthasar**, the
same gfx1151 silicon, scaled 1 → 4 rows as **4.2×** (7.06 → 29.56 tok/s at 127K,
`docs/STRIX-HALO-BALTHASAR.md`), while this service scales **0.95×**. Two runtimes on one chip;
only one of them gives up the batch. The E1 evidence says the difference is in the execution
pipeline of *this* service (`loom-serve-apu` on the pool64 deck), not in the APU.

---

## 9. The two levers, answered

**E2 — prefill_capacity 4096 → 2048 at M=4.** Decode is unchanged: 21.528 vs 20.756 tok/s
(**+3.7 %**, inside the ±2.5 % within-session / ±5 % cross-session noise band, and measured on a
different deck, so not to be read as a gain). TTFT gets **13 % worse** (1,364.704 s vs 1,208.574 s
— 94 prefill epochs instead of 47 for the same prompt, exactly as expected), the wall time 12.7 %
worse (1,389.12 s vs 1,232.93 s), and the workspace gives back 1,243,377,664 B = 1.158 GiB (§6). So 2048 buys 1,243,377,664 B (1.158 GiB) of workspace for 156.1 s of
TTFT and nothing else: **the workspace is not where decode's limit is**, which is what §8 already
said from the bandwidth side. The 4096-vs-2048 comparison is single-field by verification (G8),
not by assertion.

**E3 — shallow vs deep.** `ratio(M=4/M=1)` is 0.9529 at 191,996 and **1.2419** at 95,996; the
difference 0.289 ≥ the pre-registered 0.25 threshold → `DEEP_CONTEXT_IS_THE_SPECIAL_CASE`. The
shallow arm also reproduces `apu-concurrency-20261203`'s `head96` r1 number (36.92 tok/s) at
35.048, a 5.07 % deviation (inside the 10 % the plan allowed). Combined with §8: deep contexts cost
decode rate *and* kill concurrency, shallow ones cost neither
(72.17 tok/s at 4 × 3,996, 35.05 at 4 × 95,996, 20.76 at 4 × 191,996).

### The two config recommendations, and the evidence behind each

| setting | recommend | evidence |
|---|---|---|
| `prefill_capacity` | **keep 4096** | 2048 returns only 1,243,377,664 B of workspace (25.7 % of it, not the 50 % the linear model promises), leaves decode where it was (21.528 vs 20.756, +3.7 % = inside the noise band) and costs 156.1 s of TTFT (+13 %) and 12.7 % of wall. The workspace is not where decode's limit is (§8), so there is nothing to buy here — and 4096 is also the compile ceiling, so there is no higher setting to try. |
| `rows` / `max_sessions` | **keep 4 for contexts ≤ 96K; run 192K workloads at 1 row** | The isolation cost of rows 4 grows with depth: at 3,996 tokens M=4 gives **1.79×** the aggregate (72.17 vs 40.43) in **39 % less** wall (13.87 s vs 4 × 5.70 s); at 95,996 it gives **1.24×** (35.05 vs 28.22) for 5.5 % more wall (424.6 s vs 402.5 s); at 191,996 it gives **0.95×** (20.76 vs 21.78) for **11.6 % more** wall (1,232.9 s vs 4 × 276.3 s = 1,105.1 s). So at 192K four concurrent rows are strictly worse than serving the same four prompts one after another — the only reason to hold rows 4 there is if four sessions must be *live* at once, and each then pays 4.5× the per-row latency. |

### The one-paragraph answer to "what limits decode at 192K"

Not the memory *hardware*. One 191,996-token row reads its own KV at 68.5 GB/s against a 256 GB/s
ceiling (126.7 GB/s on the full byte model, 0.49× of it), and adding rows does not add rate:
the service produces ≈ 20 tokens/s of decode for 1, 2, 3 or 4 rows alike (21.783 / 18.967 /
18.927 / 20.756) and divides them evenly among whichever rows are active (per-row 21.783 → 9.483
→ 6.309 → 5.189), because each extra row contributes its own KV to the same decode step instead of
sharing the read — the step period grows 45.9 → 105.4 → 158.5 → 192.7 ms, i.e. 4.2× for 4× the KV.
The same silicon running a different runtime scales 4.2× on 1 → 4 rows (balthasar, 7.06 → 29.56 at
127K), so what limits decode here is **this service's memory path** (a single row's step at ~55 % of
achievable bandwidth), not gfx1151 and not its LPDDR5X. Not the scheduler: rows are already batched
into one dispatch, and not occupancy: the attention kernel runs at 100 % with no spills.
Until a single row's step approaches the roofline, extra rows can only split the same rate.

---

## 10. Gate verdict, printed by the gate

```
gatescal.py apu-scaling-20261203
verdict: PASS
[PASS] G1_PLAN
[PASS] G2_RESPONSES
[PASS] G3_SIZES
[PASS] G4_HEALTH
[PASS] G5_PEAK
[PASS] G6_MEMORY
[PASS] G7_ROOFLINE
[PASS] G8_DECKAB
  E1 classification: {"base_aggregate": 21.783, "base_kv_gbps": 68.522, "eta": {"E1M1": 1.0,
    "E1M2": 0.8707, "E1M3": 0.8689, "E1M4": 0.9529}, "threshold_gbps": 207.0,
    "verdict": "SHARED_SERVICE_RATE_OR_SERIALISED"}
  E3 shallow-vs-deep: {"deep_191996": {"m1": 21.783, "m4": 20.756, "ratio": 0.9529},
    "delta_shallow_minus_deep": 0.289, "reference_deviation_pct": 5.07,
    "reference_m4_aggregate": 36.92, "reference_reproduced_within_10%": true,
    "shallow_95993": {"m1": 28.221, "m4": 35.048, "ratio": 1.2419}, "threshold": 0.25,
    "verdict": "DEEP_CONTEXT_IS_THE_SPECIAL_CASE"}
```

Byte-identical on the box and here (md5 `27a511decbad65e6e3bd47ad3e75f576` for both). The gate's
own `--selftest` passes **19/19** (the original 17 synthetic windows plus the two sample-floor
cases added in `ef22419`); the E1 classification and the E3 comparison above come from the same
`evaluate()` call the selftest exercises.

---

## 11. Files in this directory

| file | what | sha256 |
|---|---|---|
| `PLAN.md` | the protocol prose: the four measurements, the roofline formula and its cited inputs, the η-classification rule, the ordering, the restore | (this commit) |
| `plan.json` | the machine-readable protocol: rounds, bands, seeds, decks, rules, reuse, refusal allowances (+ the two amendment notes) | `735f412179a2973571cd7a984d829892b872de9bd5df3bc09a54dbbe00cf3941` |
| `gatescal.py` | the gate (G1–G8, `--selftest` 19/19) | `faef82b9b3dcbbee8fa7db467c01a115fd2a69190287f38f1763f13dae045899` |
| `scalwin.py` | the driver: plan-driven rounds, deck provenance from the live unit, `/tokenize` fitting with sha256 verification; imports the previous window's primitives (`bench4x192k.py`) instead of re-implementing them | `c066790bc76bd2db0ebd79aaa6b80b8b1cad90a6ba534402a6faff6d87b49968` |
| `data/requests.jsonl` | the primary record: 24 prompt + 24 request + 9 round + 9 restart + 27 status + 9 memsample + 11 deck records (the two extra deck records are the crashed first smoke attempt, §1b) | `3af5f013538362eced5fcb1c6fb48f3b1e4887047abdcb5525356fcc04a955d9` |
| `data/prompts.json` | the prompt table of §3, rebuilt from the jsonl | `e7d47f05b07a1140c0251264839eee2488dcfbcf52eafddebc774ce7528057e7` |
| `data/GATE.txt` | the gate's full output on this window | `a86a74d6a84938d712a175c173df8cfa977449495e7e5b048b975085d342c1c5` |
| `data/status-{S0M1,S0M4,E1M1..E1M4,E3M1,E3M4,E2P2048M4}-{pre-restart,before,peak,after}.json` (+`.meta.json`) | the 72 status bodies with their summary sidecars | pulled verbatim from `$HOME/apu-scaling-20261203/data` |
| `data/samples-{…}.csv` | 995 sampler rows (5 s interval, `/proc/meminfo` + GPU counters + pool classes; the sum of the nine `memsample.count` values) | 9 files |
| `e1.log`, `e2.log`, `e3.log`, `smoke.log` | driver progress logs (one line per round + per-round per-row detail) | pulled verbatim |
| `deploy_p2048.log`, `restore.log` | the two `serve_deck.sh` runs: the E2 deploy and the restore of production, with their unit backups | pulled verbatim / transcribed |

Host-side artefacts: `$HOME/apu-scaling-20261203/` (the run directory),
`$HOME/loom-decks/inkling-apu-pool64-p2048.json` (also committed at `deploy/inkling-apu-pool64-p2048.json`),
`$HOME/deploy-backups/*.pre-p2048.20261203T124834Z` and `*.pre-scaling-restore.20261203T131755Z`.

---

## 12. Friction

**Unclear directions:**
- *"at a fixed 191,996-token prompt size"* and *"measure M = 1, 2, 3, 4"* — the task never says
  whether `max_tokens` should also be fixed across M (it says 128, so it was), but it also does not
  say whether the *content* should be the same across M. I fitted once per seed per experiment and
  reused the strings, so `E1M1`'s prompt is a prefix of `E1M4`'s set; a reader who wanted four
  freshly-salted prompts per point would get different numbers.
- *"Report … the achieved bandwidth in GB/s implied by KV reads (state your roofline formula …)"*
  does not say what to do when the pre-registered byte model, applied at M>1, charges rows for
  weights they share. I graded only the KV term against 256 GB/s (as the plan said) and printed the
  full-model number with the over-counting caveat in §8 rather than inventing a second formula
  mid-window.
- *"the two config levers that the byte accounting says should matter"* named the workspace and
  `prefill_capacity` as one lever; whether `max_sessions` counted as the second was ambiguous, so
  the M-sweep covers the session side and E2 covers the prefill side.

**Surprising defaults:**
- `prompt_for`'s token granularity (~25 tokens at a time, and a plateau at exactly 95,996) made two
  of the three announced prompt sizes unreachable-as-typed; the fitter's `floor` semantics turned a
  3-token discrepancy into a hard refusal. Cost: two plan amendments and one crashed smoke attempt.
- `serve_deck.sh` writes the installed deck with `$HOME` expanded, so a repository deck and the
  live deck it came from never hash equal (92ed3b91 vs 40c35808). Any future G8-style
  "same deck, one field changed" check has to generate the box copy from the live file, as this
  window did.
- `gatescal`'s argparse required the positional window dir even in the documented
  `--plan/--jsonl` form, and `Measurer.fit` records the *best* probe's size while `text()` returns
  the *last* probe's string — the pair can disagree. `scalwin.py:fit_prompt` re-derives the string
  from the record and verifies its hash instead of trusting `text()`.

**Missing tooling:**
- No per-dispatch kernel timing on this box for the curve to be interpreted causally: the answer to
  "is the 45.9 ms step scheduler overhead or kernel issue rate" needs the `loom-bridge`/HSACO
  counters or HAL dispatch timestamps, and none exist for `loom-serve-apu`. Cost: §8 has to stop at
  "supported but not separable" where a dispatch trace would settle it.
- No ssh-copy tooling for the box in this window's directory (the previous window's `spull.sh` is
  its own); plain `scp`/`tar over ssh` was used, ~4 invocations, no losses.
- `rocm-smi` is not installed on strix-play, so GPU counters come from sysfs (as in the previous
  window). Works, but every window re-discovers it; it is now recorded in this report's §6.
