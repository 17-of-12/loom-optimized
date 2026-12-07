# SUPPLEMENT — apu-rebase-l2-20261207: the one cell the closed gate could not decide (`180k/n`)

Declared **additively**: this document and `supplement.json` add a measurement. They do not edit
the closed protocol (`plan.json`, sha `ce147158…`), do not touch the parent records
(`data/records.jsonl`, sha `2e7ded7f…`), and do not change the closed gate's verdict
(`data/GATE.{txt,json}`, `tested` — **INCONCLUSIVE**, 45×45 comparisons, 0 content mismatches).
The parent's `180k/n` cell keeps its result; this settles it in a second, separately recorded
measurement whose own plan is committed **before its first request**.

Machine-readable plan: [`supplement.json`](supplement.json) · executor: [`supplement.py`](supplement.py)
· output directory: `data/supplement/` (the parent's `data/` files stay byte-identical — see §5).

## 1. What is being settled, and why a supplement rather than a regrade

| | parent window's own numbers for this cell |
|---|---|
| arm A rep 1 | `finish=stop`, 381 completion tokens, `content_sha_ws 99b95ef0ac0ca748…` = `INKLING-NEEDLE-273` |
| arm A rep 2 | `finish=stop`, 552 tokens, same hash |
| arm A rep 3 | **`finish=length`, 1024 tokens, empty content** (`e3b0c442…`), 4223 reasoning chars, needle present *in the reasoning* |
| arm B reps 1-3 | `finish=stop`, 390 tokens each, all three the same hash `99b95ef0ac0c…` |

Five of the six reps carry one identical content hash; the sixth is a **budget artifact** — arm A's
third rep spent the whole registered `max_tokens 1024` inside the reasoning channel and never
reached a terminal answer. Under the pre-registered rule an answerable cell that is not fully
`ANSWERED` is undecidable, which is what holds the whole ladder at INCONCLUSIVE. The rule was
fixed before the run and is not renegotiated here; the only honest way to settle the cell is to
re-measure it at a budget that provably covers the observed trajectory.

## 2. The declaration

| item | value |
|---|---|
| cell | **`180k/n`** only (depth `180k`, key `n`, kind `needle`, seed 273) |
| prompt | the registered set's own row, sha `f65204af3ee81b18214afd54a51e5d2b23c6c53c62ae5c3879beed775504384e` (495,882 B, 179,977 fitted tokens) from `l2prompts.json` sha `4bd4d131…` — identical for both arms, not re-fitted |
| registered answer | `INKLING-NEEDLE-273` (`sha256 57b8d068…`, `content_sha_ws 99b95ef0ac0c…`) |
| arms | **A** deck `inkling-apu-pool64.json` (sha `890fbb84…`) → package `/home/austinsr/models/Inkling-attnv2-pool64`, program `854354a3…` (5,909,119 B) · **B** deck `inkling-apu-pool64-rebasehonest.json` (sha `54c24de6…`) → package `/home/austinsr/apu-rebase-batch-20261206/armb-swift`, program `c8ab834b…` (8,017,381 B), `storage.loom 5133094f…`, `tokenizer.json 440cd8cf…` — both re-verified on the box 2026-12-07 by sha |
| reps | **3 per arm, sequential**, A first then B (6 requests) |
| params | **`max_tokens 2048`**, `temperature 0.0`, `top_p 1.0`, `top_k 20`, `min_p 0.0`, `stream true` + `include_usage`, 5 s between requests, 1800 s per-request timeout — **identical for both arms**, and identical to the parent's params block **except** `max_tokens` |
| why 2048 | 1024 is *proven* insufficient on arm A for this prompt (rep 3 consumed all of it in reasoning); the same arm completed at 381 and 552 tokens. 2048 is the next power of two above the observed truncation point and leaves 16,631 tokens of headroom under the 196,608-token context capacity, so a cap and the context ceiling cannot be confused |
| serve route | `serve_deck.sh` (`b6e14985…`, the flock-serialized, backup-plus-sha-sidecar, revert-on-failure route) with labels `rebasesup-a` / `rebasesup-b` / `rebasesup-restore`; **no** bare `systemctl`, no other unit started or stopped |
| identity gate | one live program sha read-back (unit → deck → package → `program/llm.loom`) **immediately before each of the 6 sends**; a mismatch aborts instead of recording (the parent's G-R1 applied per send) |
| end state | arm A restored and verified — **no permanent deployment** |

## 3. Decision rule (fixed here, before the first request)

Precedence: **cap check first, then equality.** A cell is judged only on complete generations.

1. **INCOMPLETE** — fewer than 3 ok graded records for either arm's 3 declared reps.
2. **STILL-INCONCLUSIVE** — all 6 present and **any rep ends `finish_reason == "length"`**
   (a capped stream carries a partial generation, not an answer — the exact failure mode that made
   the parent cell undecidable). Report which arm/rep and its `completion_tokens`, plus §4's budget.
3. **MISMATCH** — all 6 answered and the 6 `content_sha_ws` values are **not one identical string**.
   If each arm is internally consistent but the arms differ → `MISMATCH`, reported with the first
   divergent character and both continuations; if the difference lives inside one arm's own reps →
   `UNSTABLE-WITHIN-ARM` (the parent's classification: recorded, not charged to the other arm).
4. **EQUAL** — all 6 answered and every `content_sha_ws` is the same string. Also reported: whether
   that string is the registered answer hash `99b95ef0ac0c…`; equal-but-different-from-the-registered-
   answer is reported as such and does **not** close the cell.

**Escalation if STILL-INCONCLUSIVE:** the next budget is the smallest power of two ≥ 2× the largest
`completion_tokens` seen among the capped reps (so 2048 → 4096 for a rep capped at 2048); the cell's
practical ceiling is **8192** — the prompt occupies 179,977 of 196,608 capacity, so the ladder is
2048 → 4096 → 8192 and beyond that the cell cannot be settled by raising `max_tokens` at all (it
needs a shorter prompt or the KL rung). Cost of the 4096 escalation from the parent's own timing fit
(arm A 166 s + 0.0463 s/token, arm B 132 s + 0.0493 s/token): ≈356 s per rep, ≈36 min for 6 reps.
Any escalation is a new declaration committed before it runs, never a continuation of this one.

## 4. Sequence

`preflight → serve A + readback → A r1,r2,r3 → serve B + readback → B r1,r2,r3 → restore A +
restore-check → assess`. `supplement.py all` registers an atexit restore so a run that dies before
the planned restore still leaves the box serving arm A; `serve_deck.sh` reverts its own unit backups
on any failed bring-up.

## 5. Isolation from the closed gate

`gate.py`'s G-R1 checks **every** record in `data/records.jsonl` against `plan.json`
(`max_tokens == 1024`). Appending a 2048-token record there would fail the closed window's own
identity gate and rewrite its verdict, so all supplement output goes to **`data/supplement/`**
(`preflight.json`, `swap-{A,B,restore}.json`, `restore-check.json`, `records.jsonl`,
`RESULT.{json,txt}`, `supplement.log`). The executor imports the parent's `driver.py` for the serve
route and the capture instrument (`phase_serve`, `chat`, `usage_of`), so the wire format and the
recorded fields are the parent's; the parent's `driver.py` gains one optional `label=` argument and
nothing else. The parent's `data/` files are sha-verified before and after the run.

## 6. Scope of the combined claim

See §7 of the report; in short: an EQUAL here closes the *one* undecidable cell. It does not
re-measure 2k or 32k at 2048, does not cover the 12 `m`-keys or `c` (open-ended, both-truncated at
the parent budget), and does not create a full-vocabulary KL claim — that rung of `docs/23` L2 needs
a capture-patched sequence package for **both** arms, which does not exist for this pair.
