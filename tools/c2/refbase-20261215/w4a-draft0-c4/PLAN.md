# PLAN — Lane W4-A: c4_steady on the undrafted deck (deck-swap window, draft_depth 0), casper GPU 1

Pre-registered 2026-12-15, BEFORE any swap or measurement. Decision numbers taken before this
plan existed are void. Measurement only; the live program `113c95b7…` and the production deck
`ab5de9d3…` (model `inkling-4x192k-agent`) are restored and verified at the end.

## Question

Is the 218.8 vs 229.8 tok/s c4_steady gap drafting overhead?

- Ours today on the deployed (draft_depth 2) service: **218.8** agg tok/s
  (record: `tools/c2/refbase-20261215/c4-steady-ours-20261215.json`, window 7.26 s,
  warmups 216.9/217.3/220.6, acceptance 0.0).
- Reference on the same script (`/home/austinsr/refwin-20261214/c4_steady.py`): **229.8**
  (published 235.1). Gap: 11.0 tok/s = 4.8 % of 229.8.

## Arm

Program `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` served with the
undrafted deck `/home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json`,
sha `50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516`, `draft_depth 0`,
`context_capacity 196608`, model id **inkling-fp8-4x192k** (name differs from production).
Swap is drop-in only (attnvar recipe, `tools/c2/attnvar-window-20261213/`): the production
drop-in `10-variant.conf` (sha `7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302`)
with exactly the `--model=` arg re-targeted to the draft0 deck; device and pool flags unchanged.
No package change, no program change — the served program sha must read back `113c95b7…`.

## Deck diff (exact, from the two JSON files on casper; full sorted-key diff)

| key | draft0 deck | production deck |
|---|---|---|
| `name` | `inkling-fp8-4x192k` | `inkling-4x192k-agent` |
| `definition.draft_depth` | 0 | 2 |
| `definition.max_tokens` | 32768 | 8192 |
| `definition.admission_overtakes` | absent | 0 |

Everything else identical: same `model.path` (`/opt/loom/Inkling-2-Mini-fp8kv/model.json`),
preset `chat`, `programs source`, `rows 4`, `max_sessions 4`, `context_capacity 196608`,
`prefill_capacity 4096`, `continuation_epochs 1`, `prefix_cache_capacity 2`, same `options.notes`.
Deck shas read on casper: draft0 `50b7453c…`, prod `ab5de9d3…` (both match the task pins).

## Measurement

`python3 /home/austinsr/refwin-20261214/c4_steady.py http://127.0.0.1:8402 4
--model inkling-fp8-4x192k` — the exact script and flags of the 218.8 reference run
(4 streams, 400 tokens/stream, script-default warmups and temperature), 3 or more independent
invocations against the freshly restarted draft0 service. Per invocation report the JSON line:
`agg_tps`, `window_s`, `warmup_agg_tps`, `acceptance` (field must be absent or 0 — with
draft_depth 0 there is no drafter; a non-zero acceptance would mean the deck is not the one
served). Window statistics across invocations: **median, min, max**. Undraftedness is confirmed
twice: deck sha at swap time, and acceptance absent/0 in every pass.

### Reference points (not re-measured in this window)

- draft2 ours: 218.8 (today, same host/script, record above).
- reference: 229.8 same script / 235.1 published.

### Drift control (informational, not a decision input)

One post-restore c4_steady pass against the restored production service, to check the
218.8 baseline still reproduces after the window (bounds card/thermal drift during the window).

## Decision rule (pre-registered)

Noise band: ±2.5 % (within-session decode noise floor, AGENTS trap 21 / attnvar PLAN).

Band around the reference: [229.8 × 0.975, 229.8 × 1.025] = **[224.06, 235.55]**.
Band around ours: [218.8 × 0.975, 218.8 × 1.025] = **[213.33, 224.27]**.
The bands overlap in [224.06, 224.27].

  - median > 224.27 (in the reference band only) → **GAP WAS DRAFTING**
    (draft0 recovers to within noise of 229.8).
  - median < 224.06 (in ours' band only) → **GAP IS REAL**
    (stays within noise of 218.8; drafting is not the cause).
  - median in [224.06, 224.27] (overlap) or outside both bands → **INCONCLUSIVE**, named.
- Secondary report: per-pass spread (min–max) of the draft0 passes; if min–max > 5 % of median,
  the window is flagged UNDERPOWERED and the verdict downgraded one level.
- The drift-control pass is reported but never overrides the rule above.

## Restore contract (mandatory, every exit path)

1. Re-install the saved production drop-in byte-identical (sha `7c5804bf…` verified after copy).
2. `systemctl daemon-reload && restart loom-serve-gfx12`.
3. Verify: unit active; `/home/user/projects/lean-kernel/scripts/casper-serve-ready.sh` prints
   READY (registration ready + model listed + real completion); program sha on disk
   `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`; `prepare.loom` sha
   `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54`; `/v1/models` id
   `inkling-4x192k-agent`; one real completion via the ready script.
4. Any failure of the restore = CRITICAL, manual intervention named in the report.

## Boundaries

GPU 1 only (`GPU-df296ae94fa9916a`). Never GPU 0 / `loom-serve-qwen35` / `:8081` / radiance.
Never edit `/opt/loom`. `timeout` on every ssh/compile/wait. Scratch on casper under
`/home/austinsr/wt/w4a-draft0-c4/work`. Fail closed on any sha mismatch or HTTP failure:
stop, restore, report.