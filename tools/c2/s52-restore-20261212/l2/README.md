# l2/ — the −24.2 % wall window for the q1 LDS staging (READY, not yet run)

This is a **dedicated, pre-registered, production-disrupting APU window** that reproduces the
row-15 measurement (`4632583b → bbd1589a`, 189.294 → 143.398 ms/tok, −24.17 %, median, 16/16
paired, sign test p=1.5e-5) for this arm: **deployed `c8ab834b` (arm A) vs `c8ab834b` + q1 LDS
staging (arm B, program `bad80905…`)**.

It is **not** run inline in a bounded session: it stops `loom-serve-apu`, runs ~16 pairs of
4×192K decode (240 min budget), and must restore + verify production. Run it in a window where
the APU can be down for ~4 h.

## Components (all in this dir, relocatable — the driver uses `HERE`/`HERE/data`)

| file | role |
|---|---|
| `spanwin.py` | the window driver (preflight / snapshot / serve / fit-warm / warmup / round / block / bar-decision / restore-check / gate). Copied verbatim from the proven `apu-spanl1-lds-20261203` window. |
| `gate_spanl1.py` | the gate (decides PASS/FAIL/INSUFFICIENT/DEPLOY-FAILED from `plan.json` + `data/rounds.jsonl` + `data/bar-decision.json`; no live query). Selftest 14/14. |
| `plan.json` | the pre-registered protocol (identical measurement/protocol/statistic/bar to row 15; only the window name, the production program sha = `c8ab834b`, and the arm-B identity differ). |
| `deck-inkling-apu-pool64-s52q1lds.json` | the arm-B deck (= production row-17 deck with `name` + `model.path` swapped; `prefix_cache_capacity` 16). |
| `build_armB.sh` | assembles the arm-B package on the box: copies the production package, swaps `program/llm.loom` for the patched program, and verifies (program sha + every other file byte-identical) + installs the deck. No service touched. |
| `run_window.sh` | the protocol-order orchestrator: preflight → snapshot → serve A → warm A → block A (16) → bar decision → serve B → warm B → block B (16) → serve restore → restore-check → gate. Any failure/SIGINT takes the restore path (serve_deck.sh, then a hard-fallback to the snapshot units). |

## The arms

| | Arm A (control) | Arm B (treatment) |
|---|---|---|
| model id | `inkling-apu-pool64` | `inkling-apu-pool64-s52q1lds` |
| package | `$HOME/models/Inkling-attnv2-pool64` | `$HOME/models/Inkling-attnv2-pool64-s52q1lds` |
| `program/llm.loom` sha256 | `c8ab834b…` (the deployed program) | `bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501` |
| change | — | `g_ink_attn_split_span_q1` FAR-loop KV staged through a 4 KiB LDS page (this campaign's patch) |

The only difference between the arms is the program file (verified by `build_armB.sh`).

## Run it (from venus, once the APU can be down ~4 h)

```
D=<this campaign dir>
APU=austinsr@192.168.6.143

# 1. stage the patched program + the window on the box
ssh $APU 'mkdir -p $HOME/apu-s52q1-lds-20261212'
scp -p "$D/patched.llm" $APU:$HOME/apu-s52q1-lds-20261212/patched.llm
scp -p -r "$D/l2" $APU:$HOME/apu-s52q1-lds-20261212/

# 2. assemble arm B (verify program sha + all-other-files-identical) + install the deck
ssh $APU 'bash -s $HOME/apu-s52q1-lds-20261212/patched.llm \
              $HOME/apu-s52q1-lds-20261212/l2/deck-inkling-apu-pool64-s52q1lds.json' \
   < "$D/l2/build_armB.sh"

# 3. run the window (blocking, ~4 h; auto-restores on any failure / Ctrl-C)
ssh -t $APU 'cd $HOME/apu-s52q1-lds-20261212/l2 && nohup bash run_window.sh > run.out 2>&1 &'
#   watch:  ssh $APU 'tail -f $HOME/apu-s52q1-lds-20261212/l2/data/window.log'

# 4. read the verdict
ssh $APU 'cat $HOME/apu-s52q1-lds-20261212/l2/data/GATE.txt'
```

## The bar (pre-registered, `plan.json`)

- Statistic: per row `decode_ms_tok = 1000·gen_s/completion_tokens`; round value = median of the
  4 rows; `d_i = A_i − B_i` at matched index (block structure: 16 A rounds, swap, 16 B rounds).
- **PASS** iff n ≥ 16 (after suspect exclusion) and
  - **P1 size:** `median(d) > 0` and `median(d)/median(A) ≥ bar` (bar = 0.05, raised only by the
    one-time arm-A MAD rule, capped at 0.10, decided before the first B round);
  - **P2 sign:** `count(d_i > 0) ≥ 13` (exact one-sided binomial p ≤ 0.01).
- Validity (decode-dominated rounds): per row `cached_tokens ≥ 180000` and `ttft ≤ 120 s`;
  per round `wall ≤ 300 s` (hard `timeout -k 15 300`). Max 2 rejections/arm, 1 re-warm/arm.
- Every round carries a **read-back** of the program + deck sha256 of what the live unit served.
- Directional expectation: **same sign as row 15** (arm B faster); the magnitude need not equal
  24.2 % — q1 is a rewritten kernel, not span_l1, and it is one of four decode kernels.

## Safety

- The APU is a **production host** (`loom-serve-apu` active, serving `c8ab834b`). `run_window.sh`
  restores production on every path (serve_deck.sh → hard-fallback to the snapshot units →
  restore-check) and always writes `data/GATE.txt`.
- `build_armB.sh` refuses to build if the production program is not `c8ab834b`, and verifies the
  arm-B package differs from production **only** in `program/llm.loom`.
- Preflight refuses a unit carrying `--device_profiling_*` and any write outside `$HOME`.
