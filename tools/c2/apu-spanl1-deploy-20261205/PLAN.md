# apu-spanl1-deploy-20261205 — plan (pre-registered)

**This file is the pre-registration. It is committed before the first graded
request (two-step: protocol commit, then `PRECOMMIT.json` recording the protocol
commit's sha + committer timestamp; the gate checks every graded/soak record
postdates the protocol commit). Nothing below is interpretable as a result —
results live only in `data/records.jsonl` and `data/GATE.txt` produced by
`gate.py`, the only interpreter.**

## 1. The decision under execution (already made — not re-litigated here)

Arm **B** (span_l1: KV staged through LDS once instead of three duplicate
fetches; f32 atomics; no bias change) is cleared to ship, per the
`apu-spanl1-lds-20261203` window:

- **decode** 189.294 → 143.398 ms/token at 4x192K, 16/16 paired, sign test
  p = 1.5e-5 (`data/rounds.jsonl`);
- **L1** byte-identical on the emulator (`bridge-l1-4sess-diff.json`, max_abs 0.0);
- **L2** content-correct: the earlier STOP was a budget artefact — the probe ran
  at max_tokens 256 while arm B's trajectory is 217 tokens and arm A's 231, both
  answering 391; at 1024 and 4096 every arm answers 3/3
  (`apu-l2-bisect-20261204`, verdict R1).

Arm B does **not** change numerics: only the KV staging changes (3 duplicate
fetches → 1). The f16-bias delta belongs to arm D, which is not being deployed.

This window executes the cleared decision: corrected-budget L2 content
equivalence A vs B, the in-place production deploy, and the soak.

## 2. Service state the plan relies on (verified by `preflight`, fail-closed)

- Host `strix-play` (192.168.6.143). Units `loom-serve-apu` +
  `loom-pool-guard-apu` both active; `--memory_bytes=64gib`;
  no `--device_profiling`; readyz 200.
- **Production live**: deck `$HOME/loom-decks/inkling-apu-pool64.json`
  (sha256 `40c35808…471a`) → package
  `$HOME/models/Inkling-attnv2-pool64` → `program/llm.loom`
  **sha256 `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`**
  (arm A, size 5,855,509); registration `ready`; 0 compile errors;
  `/v1/models` lists `inkling-apu-pool64`.
- **Arm B package** (already staged, read-only for this window):
  `$HOME/models/Inkling-attnv2-pool64-spanl1lds/program/llm.loom`
  **sha256 `bbd1589a3001d31d9e8b5ca325a654cffe7ec1ae2846270e9fcc9ad69e59d426`**
  (size 5,855,563), deck
  `$HOME/loom-decks/inkling-apu-pool64-spanl1lds.json`.
  All four non-program artifacts (`tokenizer.json`, `model.json`,
  `program/storage.loom`, `program/control.loom`) sha-identical to arm A.
  Both decks: `definition.draft_depth` 0, `rows` 128, `context_capacity` 196608,
  `model.path` absolute.
- The only holder of `/dev/kfd` is the serve unit's MainPID (checked at
  preflight and at every live verification).
- dmesg page-fault/GCVM/oom line count baseline (recorded at `init`, 21 at
  writing time): the window must end at **≤ baseline** — any new fault line is
  a rollback trigger.
- `MemAvailable` ≥ 256 MiB at preflight (the 5.8 MB program swap and the
  ~64 GiB pool live inside the unit's own 64 GiB memory_bytes; nothing here
  touches the host's other allocations).

## 3. L2 content equivalence, A vs B (corrected budget)

**Adopted gate rule** — `apu-l2-bisect-20261204/REPORT.md` §8, rec 1, applied
to this window as pre-registered:

1. **Budget ≥ the longest arm's trajectory.** The longest trajectory observed
   across all arms in the windows above is arm A's 587 completion tokens (the
   4096-budget concurrent outlier; arm B's trajectory is 217; D/BD's 386).
   Budget: **max_tokens 1024** (≥ 587).
2. **Compare only reps with `finish_reason == stop`.** A truncated
   (`finish_reason == length`) rep is **UNINTERPRETABLE** — it is reported and
   excluded from the comparison, and it is *never* a mismatch. A missing or
   transport-failed rep is **MISSING** and makes its depth INSUFFICIENT.

**Protocol.**

- Prompts: `l2prompts.json` — the 15-key × 3-depth set from the L2 window
  (2k/32k/180k), sha256-pinned per request against the file
  (`l2prompts.json` sha256 `4bd4d131…4686`). Keys per depth:
  - `a` (answerable: "What is 17 x 23? …" — must contain **391** on every stop
    rep of both arms),
  - `n` (needle: `INKLING-NEEDLE-271/272/273` per depth — must contain the
    needle on every stop rep of both arms),
  - `m1…m12` (reasoning probes), `c` (concurrent probe).
- Key order within a depth: **a, n, m1…m12, c** — the answerable and needle
  keys first so the graded cells are protected by the deadline (a recorded
  deviation from the L2 window's m-first order, pre-registered here).
- 3 reps per key → 45 graded requests per arm per … per depth; 135 per arm;
  **270 total**. Reps are identical prompts (same session family, distinct
  session ids).
- Order: **arm A at 2k → 32k → 180k, then arm B at 2k → 32k → 180k.**
  Arm A runs on production with **no swap** (preflight proved it live at
  `4632583b…`); arm B runs on its own deck via `serve_deck.sh` (64 GiB, label
  `spanl1deploy-B`); the production package is **not touched until the deploy**.
- Params: `temperature 0.0, top_p 1.0, top_k 20, min_p 0.0`, streaming with
  usage, 10 s gap, per-request timeout 1800 s, one retry on transport failure.
- Before **every** graded send: fail-closed live-sha check — the live unit's
  `ExecStart --model` deck → package → `program/llm.loom` sha256 must equal the
  running arm's pinned sha; mismatch = refusal, the send is not made.
- 1024 budget + 180k context (≤ 181,011 prompt tokens + 1024) fits
  `context_capacity` 196,608.
- **Hard deadline (UTC): last L2 request ≤ 2026-12-06T04:00:00Z.** Beyond it,
  graded work stops and the gate calls INSUFFICIENT (no partial pass).
  Rationale: measured per-request walls at this budget class — 2k ≈ 100 s,
  32k ≈ 135 s, 180k ≈ 415 s median (bisect step 5, 90 requests/depth) — put
  the ~20 h estimate well inside 19 h.

**L2 verdict (per depth, then overall):**

- PASS — no key MISMATCHED on stop reps, no key MISSING, and the 391/needle
  presence checks pass on every stop rep of both arms;
- FAIL — any MISMATCH on stop reps (a content divergence at equal budget is
  the deploy blocker);
- INSUFFICIENT — any MISSING rep (or a failed presence check with no stop rep
  to judge).

## 4. Deploy (only on L2 PASS)

In-place swap of the production package's program — the unit's deck and
package path are **unchanged** (production deck → production package →
`program/llm.loom`); only the program's bytes become arm B's:

1. **Backup**: `cp -p` production `llm.loom` (sha-verified `4632583b…` first)
   to `llm.loom.pre-spanl1deploy.<UTC>`; write a `.sha256` sidecar next to it
   (the pin, not the computed value, is verified against the file — a backup
   that does not verify is refused). A backup name is never overwritten.
2. **Stage**: `cp -p` arm B's program (sha `bbd1589a…`, size 5,855,563 —
   verified) to `llm.loom.new` in the same directory; verify the staged
   sha.
3. **Install**: `mv -f llm.loom.new llm.loom` (same filesystem → atomic
   rename; no partial program is ever observable).
4. **Point the unit at the production deck** (it may still be on the B deck
   from L2): `serve_deck.sh` production deck, `--memory_bytes=64gib`, label
   `spanl1deploy-proddeck`; wait for registration `ready` + 0 errors (≤ 900 s);
   restart `loom-pool-guard-apu`.
5. **Verify** (recorded as one `verify-live` record):
   - `program/llm.loom` sha256 **`bbd1589a…` read back from the production
     deck→package path** (the ExecStart path, not a guess);
   - deck path is the production deck; memory 64 GiB; no `--device_profiling`;
   - registration `ready`, 0 compile errors, readyz 200;
   - `/v1/models` lists `inkling-apu-pool64`;
   - both units active; `/dev/kfd` held only by the unit's MainPID;
   - a real completion to "What is 17 x 23?" contains **391**.

Any step failure → **rollback engaged automatically** (below). There is no
manual judgment call at this point.

## 5. Soak (on the deployed production)

The four fitted 191,996-token prompts from the spanl1 window (seeds 11–14,
sha-pinned in `soakprompts.json`, sha256 `348e6536…507`), `max_tokens 256`,
`temperature 0.0`, 4 rows fired concurrently (the 4-session 192K configuration
of the decode window). Three stages:

- **warm** (uncounted): a fresh pool must not hit the prefix cache — every row
  `cached_tokens == 0`, per-row TTFT ≤ 1800 s, round wall ≤ 2400 s;
- **round 1** (counted): every row `cached_tokens ∈ [180000, 192500]`,
  per-row TTFT ≤ 120 s, round wall ≤ 300 s, finish ∈ {stop, length};
- **round 2** (counted): same bounds as round 1.

After **each** stage: `/v1/status` snapshot (registration, compile errors,
pool retained `committed/cached/peak` bytes, active requests), dmesg
fault-line count, and the stage's wall. Over the whole soak window: the
`loom-serve-apu` journal must gain **no** error-class lines (fault|error|fail|
cannot|panic|gcvm). After round 2: a recorded 391 probe.

**Pool charge bar** (pre-registered from `apu-spanl1-lds-20261203/
data/rounds.jsonl`, where both arms' 4x192K rounds committed **34.691 GiB**
of the 64 GiB pool, peaks 52.96–53.08 GiB): committed after each counted round
must be within **[32.96, 36.43] GiB** (±5%). A materially worse charge
(above the bar) is a rollback, not a retry.

**Keep (KEEP) requires all of:** both counted rounds valid per the bounds
above; registration `ready` and 0 compile errors at every snapshot; pool
charge inside the bar at both counted rounds; the after-r2 391 probe passes;
dmesg fault count at the end ≤ baseline (no new fault lines); no new journal
error-class lines over the soak window; round-1 and round-2 contents identical
per key at temperature 0 (divergence is a content mismatch).

**Rollback triggers (pre-registered; a trigger means restore, not retry):**
a failed registration (any stage), a content mismatch (L2 MISMATCH, 391
probe failure, or r1/r2 divergence), a materially worse pool charge, a new
dmesg fault line, or an invalid round.

**Hard deadline (UTC): last soak request ≤ 2026-12-06T12:00:00Z.**

## 6. Rollback / restore (identical on every failure path)

1. If the production program's sha ≠ `4632583b…`: restore the newest
   `llm.loom.pre-spanl1deploy.*` backup **whose sha verifies as the A pin**
   (unverified backups are refused);
2. If the live unit is not on the production deck: serve it
   (`serve_deck.sh`, label `spanl1deploy-rollback`); else restart the unit;
3. Wait for registration `ready` + 0 errors (≤ 900 s); restart the guard;
4. **Restore-check** (recorded): program sha `4632583b…` read back from the
   production deck→package path, registration ready, readyz 200, 0 errors,
   `/v1/models`, both units active, `/dev/kfd` only the unit's MainPID, and a
   real 391 completion.

A failed restore is the **first line** of the report. An emergency trap in
`run.sh` engages this rollback unless the gate has finalized a decision in
`data/state.json`.

## 7. Boundaries

- The only units touched are `loom-serve-apu` and `loom-pool-guard-apu`
  (stop/restart). No other service, no other host.
- No builds: arm B's program is the already-validated `bbd1589a…` file; the
  L1 byte-identity and the decode/L2 evidence come from the windows cited
  above, not re-run here.
- No writes outside `$HOME` except the two unit files (via `serve_deck.sh`)
  and `data/` records; the production package write is the single, backed-up,
  sha-verified program swap of §4.
- Arm D (f16 bias) and arm BD remain on their own decks and packages; nothing
  here touches their programs.
- `drafter_preflight.py` (inkling bin) is run on the B program + production
  package + production deck as an **advisory** parse at `draft_depth` 0; it
  does not gate the deploy (drafting is off in every deck involved) and it
  PARSes the package — it does not build or serve.

## 8. Provenance

| value | source |
|---|---|
| arm A program sha `4632583b…` (5,855,509 B) | live unit readback 2026-12-05, `apu-bd-deploy-20261204/REPORT.md` §restore |
| arm B program sha `bbd1589a…` (5,855,563 B) | `apu-spanl1-lds-20261203/REPORT.md` §5, §12 (deploy gate) |
| production deck sha `40c35808…` | live unit readback 2026-12-05 |
| L2 prompt set + key semantics | `apu-l2-bisect-20261204/l2prompts.json` (shas pinned per request) |
| budget 1024 / stop-only comparison | `apu-l2-bisect-20261204/REPORT.md` §8 rec 1 (adopted verbatim) |
| longest trajectory 587 (A) / 217 (B) / 386 (D, BD) | `apu-l2-bisect-20261204/data/records.jsonl`, step 5 |
| soak prompts (191,996 tok × 4, seeds 11–14) | `apu-spanl1-lds-20261203/data/prompts-A.json` sessions, final fitted shas |
| pool charge 34.691 GiB (both arms, 4x192K) | `apu-spanl1-lds-20261203/data/rounds.jsonl` |
| per-request wall medians 99/135/415 s (2k/32k/180k) | `apu-l2-bisect-20261204/data/records.jsonl`, step 5 (4096 budget; our 1024 tail is shorter) |
| dmesg baseline 21 | `sudo dmesg` 2026-12-05T05:23Z (re-anchored at `init`) |
| `commonbd.py`, `serve_deck.sh` | `tools/c2/apu-bd-deploy-20261204/`, `tools/c2/apu-l2-bisect-20261204/` (unmodified copies) |
