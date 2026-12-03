# PLAN — apu-spanl1-lds-20261203: how to measure the patched kernel (pre-registered, NOT run by this window)

Written and committed **before** any timing of the patched program on strix-play. Nothing in this file may
be edited after the first measured round except by appending; the pass rule is computed by script
(`gate_spanl1.py`, §6), not by hand (AGENTS.md rule 20, as practised by
`tools/c2/apu-scaling-20261203/gatescal.py`).

## 1. The question, in one line

Does staging the KV page through LDS in `g_ink_attn_split_span_l1` (`patched_a.llm`,
`bbd1589a3001d31d…`) lower the decode-step period at 4 × 191,996-token sessions, against the deployed
program `4632583b80b36cfe…` whose step period is **192.7 ms** (`tools/c2/apu-scaling-20261203/REPORT.md:259`,
E1M4)? Predicted direction: down. Predicted magnitude: not claimed — this plan only tests "≥ 5 % faster".

## 2. The two arms

| | arm A (control) | arm B (treatment) |
|---|---|---|
| program | `$HOME/models/Inkling-attnv2-pool64/program/llm.loom` | `$HOME/models/Inkling-attnv2-pool64-spanl1lds/program/llm.loom` |
| sha256 | `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef` | `bbd1589a3001d31d9e8b5ca325a654cffe7ec1ae2846270e9fcc9ad69e59d426` |
| deck | `$HOME/loom-decks/inkling-apu-pool64.json` | `deck-inkling-apu-pool64-spanl1lds.json` (in this window; every field identical except `name` + `model.path`) |
| service | `loom-serve-apu.service` @ `--memory_bytes=64gib`, port 8402 | same unit, only `--model=` swapped |

Arm B is installed as a **new package** (never by editing arm A's package): copy arm A's `model.json` next to
the patched `llm.loom`. `programs: "source"` means the card compiles `llm.loom` itself — which is the point:
arm B's gfx1151 codegen is the code under test (the emulator proved the IR, not this codegen).

## 3. Protocol

1. **Round** = one `burstn.py` 4-session run at the pool64 shape (`--mode fresh --rows 4 --tokens 192000
   --max-tokens 512 --temperature 1.0`), exactly the driver call pool64 used
   (`tools/c2/apu-pool64-20261203/REPORT.md:84`), with `--tag` naming arm and pair index. Every health check
   that tool runs must pass (registration `ready`, one real completion) before the round counts.
2. **Pair** = arm A round immediately followed by arm B round, then a second pair as B,A, alternating
   (AB, BA, AB, …) so warm-up/thermal drift cannot favour one arm. **≥ 16 pairs** (32 rounds).
3. **Swap per arm** — one program swap per arm per pair, via `serve_deck.sh` (it backs the units up to
   `$HOME/deploy-backups/<unit>.pre-<label>.<UTC>Z`, refuses to overwrite a backup, and restores the backup
   automatically if the new combination does not come up ready).
4. Cost, stated up front: a round is ~1,143 s wall and a swap ~5 min ⇒ 32 rounds + 32 swaps ≈ 11 h. If the
   executing window cannot afford 16 pairs it records how many it ran; **fewer than 16 pairs is
   `insufficient`, never `no effect`.**
5. Recorded per round in `data/rounds.jsonl`: `pair_index`, `arm`, `program_sha` (read back from the
   service), `tag`, `aggregate_tok_s`, per-session `tok/s` + `ttft` + `err`, `wall_s`, and the
   `/v1/status` snapshot (`data/status-<arm>-<pair>.json`). Plus the driver's own jsonl/csv, untouched.
6. Derived statistic per round: `step_ms = 1000 × rows ÷ aggregate_tok_s` (the definition
   `tools/c2/apu-scaling-20261203/REPORT.md:266` uses; rows = 4 here). Recorded, not re-derived by hand.
7. Secondary, recorded and reported but **unable to rescue a failed primary**: per-session tok/s spread,
   TTFT, and whether arm B's completion texts equal arm A's for the same prompts (a second numerics check
   on top of the emulator diff).

## 4. The statistic and the pass rule (fixed now)

Let `d_i = step_ms(A_i) − step_ms(B_i)` for `i = 1..n`, `n ≥ 16`. Arm B **passes** iff **both**:

* **P1 (size):** `median(d) > 0` **and** `median(d) / median(step_ms(A)) ≥ 0.05`. The 5 % bar is the
  cross-session noise band measured by `tools/c2/apu-scaling-20261203` (±2.5 % within session, ±5 % across
  sessions), so a pass must clear the noise, not just the sign.
* **P2 (consistency):** `#{i : d_i > 0} ≥ 13` for `n = 16` (exact binomial one-sided `p = 0.0106`); for
  `n > 16`, the smallest `k` with `P(X ≥ k | n, 0.5) ≤ 0.01`.

Verdicts are `PASS`, `FAIL` (measured, not faster), `INSUFFICIENT` (n < 16 or too many excluded rounds),
`DEPLOY-FAILED` (arm B never came up — see §5). **Exclusion rule, fixed now:** a round whose `wall_s` deviates
> 25 % from its own arm's median is flagged `suspect` and excluded from both medians but still reported; no
other exclusions are permitted.

## 5. Abort and restore

* If arm B fails to start (`registration != ready`, a `TARGET/059`-class compile diagnostic, or the smoke
  completion fails): stop immediately, restore arm A, record `DEPLOY-FAILED` with the log, and do **not**
  count the pair. Production must never be left on a failing arm.
* Restore (also the end-of-experiment action): put the saved pre-experiment unit files back
  (`$HOME/deploy-backups/loom-serve-apu.service.pre-<label>.<UTC>Z`,
  `loom-pool-guard-apu.service.pre-<label>.<UTC>Z`), `systemctl daemon-reload`,
  `systemctl restart loom-serve-apu loom-pool-guard-apu`, then verify the served program sha is
  `4632583b80b36cfe…`, `/v1/models` answers, and one real completion returns. `tools/serve-variant.sh
  restore --from <saved>` is the scripted equivalent. Both packages stay on disk afterwards.

## 6. The gate script (written before the first round, run after the last)

`gate_spanl1.py --selftest` (synthetic windows: all-B-faster, all-A-faster, 12/16, 13/16, a 4 % win, a
`suspect` round excluded, n = 15 → `INSUFFICIENT`, arm-B-deploy-failed) and then
`gate_spanl1.py <window-dir>` reading `plan.json` + `data/rounds.jsonl` only — no live service query, no
re-measurement. Its output is pasted into the measurement window's REPORT.

## 7. Exact commands (on strix-play; `sshpass` only if the dispatch route needs it)

```bash
# 0. read the control program back
ssh strix-play 'sha256sum $HOME/models/Inkling-attnv2-pool64/program/llm.loom'      # 4632583b…
# 1. install arm B as its own package (arm A untouched)
ssh strix-play 'mkdir -p $HOME/models/Inkling-attnv2-pool64-spanl1lds/program \
   && cp $HOME/models/Inkling-attnv2-pool64/model.json $HOME/models/Inkling-attnv2-pool64-spanl1lds/'
scp venus:/home/user/projects/loom-optimized/tools/c2/apu-spanl1-lds-20261203/patched_a.llm \
    strix-play:$HOME/models/Inkling-attnv2-pool64-spanl1lds/program/llm.loom          # bbd1589a…
scp venus:/home/user/projects/loom-optimized/tools/c2/apu-spanl1-lds-20261203/deck-inkling-apu-pool64-spanl1lds.json \
    strix-play:$HOME/loom-decks/inkling-apu-pool64-spanl1lds.json
# 2. serve one arm (backs units up, restarts, verifies, auto-restores on failure)
ssh strix-play '$HOME/serve_deck.sh $HOME/loom-decks/inkling-apu-pool64-spanl1lds.json \
   inkling-apu-pool64-spanl1lds 64gib spanl1-lds'
# 3. one round
ssh strix-play 'burstn.py --url http://127.0.0.1:8402 --model inkling-apu-pool64-spanl1lds \
   --tag lds-p01B --mode fresh --rows 4 --tokens 192000 --max-tokens 512 --temperature 1.0'
# 4. swap to the other arm and repeat; per pair write data/rounds.jsonl + data/status-<arm>-<pair>.json
# 5. after >= 16 pairs: python3 gate_spanl1.py .   ->  GATE.txt (paste into the measurement REPORT)
# 6. restore arm A (§5) and confirm the served sha is back to 4632583b…
```

## 8. Not touched by the measurement window

`models/Inkling-attnv2-pool64/program/llm.loom` (read-only), `/opt/loom`, casper, the inference service unit
files apart from the documented swap + restore, and anything in `tools/c2/apu-pool64-20261203/`.
