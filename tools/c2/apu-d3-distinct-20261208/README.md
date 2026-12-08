# apu-d3-distinct-20261208 — the third `draft_depth 3` registration

**Question.** Does `draft_depth 3` on the rebased arm B program survive *genuinely distinct* content, or
does the adoption depend on the prefix cache? **Consequence if it fails:** `draft_depth 3` is withdrawn and
the box returns to the registered d0 deck.

The first two registrations never tested it. Gate 2's six rounds took **151.7 s for round 1 and 13.8 s for
rounds 2-6** in all five attempt directories: the salt sat at the **end** of a 225,076-byte filler, so
rounds 2-6 were prefix-cache hits on round 1's prefix, and the `cached` plateau at 3.327 GiB measured *one*
round's KV being held, not eviction under distinct content. This window fixes the defect in three ways and
records the fix in the ledger (row 18, dated correction):

1. **the salt is in front** — the first bytes of every prompt, ahead of any filler;
2. **the filler itself is round-derived** — `base_filler` is rotated by a salt-derived *word* offset
   (`measurement.shape.filler_word_offsets`), so the whole 225,000-byte body differs per round and the
   tokenisation shape stays the same;
3. **a warm round is voided, not averaged** — admissibility needs `cached_tokens ≈ 0` on a round's *first*
   token, with wall time in the cold band (`>= 120 s`) as the registered substitute where the drafter serve
   omits the counter. `analyze.py` V8 decides this per round and a warm round voids the run.

## Files

| file | role |
|---|---|
| `PREREGISTRATION.md` | the rule set, written before measuring. The JSON block between the `REGISTRATION-JSON-BEGIN/END` markers is the machine-readable half and the *only* source the tools read; its sha256 is stamped into every artifact. |
| `analyze.py` | the executable rule set: schema, prompt builder, all V/E rules, the renderer, and every fixture. `--selftest` proves the expectation table; `--dry-run` renders it. |
| `driver.py` | execution. Every fact it records comes from `analyze.py` — it adds the SSH probes and nothing else. `--selftest` proves the write path and both end states; `--dry-run` prints the plan. |
| `results/<runid>/` | `summary.json` + `analysis.txt`, written atomically by one write path; `results/LATEST` points at the newest timestamped run, never at a fixture. |
| `results/synth/<case>/` | the seven fixture cases the selftest judges (same `evaluate()` a live run goes through). |

## Commands

```bash
python3 analyze.py --print-rule              # the registration, as the tools read it
python3 analyze.py --selftest                # 51 checks (the expectation table + rule-set integrity)
python3 analyze.py --dry-run                 # render every fixture to results/synth/<case>/analysis.txt
python3 analyze.py results/<runid>/summary.json   # judge one recorded run -> prints and rewrites analysis.txt

python3 driver.py --dry-run                  # the exact serve commands, shape and derived bounds
python3 driver.py --selftest                 # 9 checks: probe layer, parsers, both end states, write path
python3 driver.py --simulated                # write + judge a fixture run through the driver's own path
python3 driver.py --live --arm d3            # execute the window on strix-play
python3 driver.py --live --resume <runid>    # continue an interrupted run from the rounds it holds
```

## How a run is judged

`V0 schema → V6 registration pairing → G pre-flight gate → S d3 serve → V1 rounds and sessions → V8 cold
admissibility → V2 readiness → V3 contamination → V4 gpu health → V5 deadline → V7 unexplained serve
restart → E1 terminal deck state → E2 committed margin → E3 cache over content → E4 guard intervention`,
first FAIL wins; otherwise ADMIT. Two rules exist only because of the earlier windows:

* **V8** (cold admissibility) and **V5**'s derived `wall_s` — a run whose headline duration was typed in
  (`3.0 s`) rather than read from its own records passed the ancestor's ceiling. The summary's wall is now
  the sum of its own records, and a fixture cannot disagree with them.
* **E3 end state** — when the subject deck is kept served (ADMIT/VOID) there is no fresh process to clear,
  so `MAX_POST_RESTART_CACHED_GIB` is not applied and the analysis says so instead of judging a number that
  does not exist for that arm.

`post_restore` is written as `{"pending": true}` at run start and replaced at settle, so an in-flight or
aborted run is judgeable (verdict VOID) rather than unreadable; the end state itself is built by
`analyze.restore_record`, the same builder the fixtures use.

## Boundaries

Host `strix-play` (`austinsr@192.168.6.143`), GPU `0000:c5:00.0` only — `rocm-smi` is absent, so vram comes
from the registered sysfs probe and is *never* used as a pool proxy (the 1.0 GiB number is the BAR aperture;
the pool comes from the heartbeat/logz record). Rollback is row 18's command
(`cd /home/austinsr/apu-rebase-l2-20261207 && ./serve_deck.sh /home/austinsr/loom-decks/inkling-apu-pool64.json
inkling-apu-pool64 64gib rollback-d3`). A live window requires a card window: one server per device.
