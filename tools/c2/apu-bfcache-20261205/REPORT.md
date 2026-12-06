# apu-bfcache-20261205 — BF prefix-cache capacity ladder: REPORT

Date: 2026-12-05 22:51Z → 2026-12-06 00:22Z (~90 min wall) · Box: strix-halo (`192.168.6.143`)
Window dir: `tools/c2/apu-bfcache-20261205` · Protocol commit (anchor): `674a623d` (2026-12-05T22:49:51Z)

## VERDICT: **DEPLOY-OK** — production now runs the BF program at `prefix_cache_capacity` 16 GiB

Hypothesis under test (from the BF deploy window's rolled-back soak): *both* soak failures at
8 GiB — (a) 3/4 rows lost their 192k prefixes (coverage), and (b) pool committed 39.253 GiB
(out of the [32.96, 36.43] band) — were symptoms of the 8 GiB cache being too small for BF's
per-row entries, not defects of the BF program.

**Result: confirmed, and more cleanly than expected.** At cap ≥ 16 GiB the BF program passes the
repeat-round rule with 4/4 rows cached, wall 58–59 s (rule ≤ 340 s), and — key finding — pool
committed **34.691 GiB, byte-identical to the B program's footprint in every state**. The +4.56 GiB
"pool charge" measured in the BF window was a function of the **cap-8 eviction state**, not a fixed
cost of the BF program.

---

## 1. The pre-registered bar we are responding to (BF window, `apu-bf-deploy-20261205`)

The BF window's pre-registered soak keep-bar had two triggers, and **both fired**:

1. **Pool charge** — repeat-round pool committed `39.253 GiB` vs the pre-registered band
   `[32.96, 36.43] GiB` (B baseline 34.691 ± tolerance). At cap 8, the four BF rows' entries
   cannot all be retained, so each prefill churns (allocates, evicts, re-allocates) and the
   elastic pool's committed high-water grew +4.56 GiB during the round and never returned.
2. **Prefix-cache coverage** — only **1 of 4 rows** retained its 192k prefix in the repeat round
   (3 rows cached only the ~4.1k-token header); repeat wall 690–693 s vs the sub-300 s bar.
   At cap 16 this run measures 4/4 rows cached with repeat wall 58–59 s.

The BF window's rollback was fail-closed and clean (production back at B, verified). This window
is the pre-registered capacity experiment that determines whether the BF program is salvageable.

## 2. Protocol (pre-registered in `plan.json` before any measurement)

- Arms: `B8` (production deck, cap 8, baseline reference) → `BF16` → `BF24` → `BF32`.
- Per BF arm, single-variable decks derived from the production deck (only `name`,
  `model.path` → BF package, `prefix_cache_capacity`, `options.notes` change; drift-checked
  field-by-field vs the production deck, excluding those).
- Per arm: stop guard → restart serve unit on the arm deck (64 GiB limit) → post-serve program
  readback must match the arm pin → **warm round** (4×192k soak rows s1–s4 concurrent, all
  `cached=0` required for validity) → **repeat round** (same rows; all 4 must cache) →
  probe-391 (`17 x 23` → `391`) after the repeat.
- **Repeat-round rule** (per BF arm, all required): 4/4 rows `cached_tokens ≥ 180,000`;
  repeat wall ≤ 340 s; pool committed ≤ 58 GiB; registration `ready`; zero compilation errors;
  zero journal error-class lines in-window; zero new dmesg `page fault|GCVM|oom` lines;
  probe-391 present.
- Deploy iff ≥1 BF arm PASSes: **smallest passing cap** (16 → 24 → 32). Deploy = production
  deck capacity field + notes only (name/model.path/capacity preserved), then swap the production
  program to the BF binary; both swaps preceded by verified backups; post-serve readback must
  match the BF pin.
- **Post-deploy 2-round soak on production** (the BF window's own soak protocol): post-warm
  (4×192k concurrent, all `cached=0`) → post-repeat (same 4 rows; all must cache; same zero-error
  and pool sanity gates).
- Restore: if deploy or post-soak fails → restore program + deck from verified backups; if the
  restore fails, abort with `ABORT-RESTORE-FAILED` (never leave production in a broken state).
- Integrity: all graded records postdate the protocol commit (anchor `674a623d`,
  `data/plan_commit.json`); soak prompts sha-pinned (`soakprompts.json`); single-instance lock.

## 3. Results

Pool committed GiB identical in every round of every arm: **34.691** (post-serve 18.441,
grows to 34.691 during the 4×192k warm, stays there). `cached_bytes` ~0.041 GiB (pool field,
not the prefix cache). dmesg `page fault|GCVM|oom`: 21 → 21 (all 21 pre-existing, Nov 23/30).
Journal error-class: 0 in-window. Probe-391: present after every arm's repeat.

| arm | deck cap | program (readback) | serve | warm wall (valid) | warm TTFT s1–s4 (cold) | repeat wall | repeat cached s1–s4 | repeat TTFT s1–s4 | pool (committed/limit) | rule |
|---|---|---|---|---|---|---|---|---|---|---|
| B8 | 8 | bbd1589a (B) | ok t=8.8s, 0 err | 1253.7 s (valid) | 1214.0 / 1219.4 / 1219.3 / 1219.6 | 69.2 s | 188413 / 188415 / 188414 / 188416 | 29.2 / 34.4 / 34.7 / 34.6 | 34.691 / 64.0 | baseline (n/a) |
| BF16 | 16 | 854354a3 (BF) | ok t=11.9s, 0 err | 948.2 s (valid) | 909.3 / 912.9 / 913.1 / 913.0 | **59.1 s** | 188413 / 188414 / 188416 / 188415 | 24.3 / 20.7 / 24.5 / 24.4 | 34.691 / 64.0 | **PASS** |
| BF24 | 24 | 854354a3 (BF) | ok t=11.9s, 0 err | 949.6 s (valid) | 915.4 / 915.2 / 911.5 / 915.1 | 58.1 s | 188416 / 188415 / 188413 / 188414 | 23.3 / 19.7 / 23.5 / 23.4 | 34.691 / 64.0 | **PASS** |
| BF32 | 32 | 854354a3 (BF) | ok t=11.8s, 0 err | 951.5 s (valid) | 917.2 / 917.0 / 916.9 / 913.3 | 58.6 s | 188416 / 188415 / 188414 / 188413 | 24.2 / 24.0 / 24.3 / 20.5 | 34.691 / 64.0 | **PASS** |

Observations:

- **BF16 is the smallest passing cap** (pre-registered deploy choice). BF24/BF32 add nothing
  measurable: identical wall (58.1/58.6 s vs 59.1 s), identical pool, identical coverage.
- **BF cold-prefill win holds at 4×192k concurrency**: warm TTFT 909–917 s vs B's 1214–1219 s
  (ratio 0.75 — matches the far port's single-row 0.759). Even cached repeats are faster:
  BF 19.7–24.5 s vs B 29.2–34.7 s.
- **Pool charge is cap-8-only.** BF@8 measured 39.253 GiB committed (BF window); BF@16/24/32 and
  B@8 all measure 34.691 GiB in the same states. The extra committed in the BF window came with
  the cap-8 churn (entries that cannot be fully retained get allocated/evicted during prefill;
  the elastic pool's committed high-water rises and is never returned). Mechanism is inferred —
  what is measured is the state dependence: same program, same protocol, committed changes with
  capacity, and is exactly B's value once the rows fit.
- **Per-row BF entry footprint, pinned by two observations.** Cap 8 retained exactly 1 full BF
  row (2nd row's failure threshold ≈ 2E + 2h > 8 GiB → E > 3.92 GiB/row); cap 16 retains all 4
  (4(E + h) ≤ 16 GiB → E + h ≤ 4.0 GiB). Together: **E_BF ≈ 3.9–4.0 GiB/row** (~2× the B row's
  ~1.6–1.9 GiB). Note the margin: 4 BF rows fill the 16 GiB cap essentially to the brim — cap 16
  is the *smallest passing* cap by design, and a 5th concurrent 192k row would need cap 24.
- **Registration and errors**: `ready` at every snapshot of every arm; 0 compilation errors;
  0 journal error-class lines; dmesg 21 → 21 (last such lines Nov 30, pre-existing);
  probe-391 present after every repeat round and after deploy.

## 4. Deploy (pre-registered: smallest passing cap → 16)

Deploy steps (all recorded, `data/records.jsonl` rec=deploy): preflight production program sha
`bbd1589a3001` + production deck sha `40c35808829f` confirmed → verified backups written
(`llm.loom.pre-bfcache.20261206T000443Z`, `inkling-apu-pool64.json.pre-bfcache.20261206T000443Z`,
each with `.sha256` sidecar) → production deck rewritten (capacity 8→16 + notes only) → BF program
staged + sha-verified → atomic mv → serve unit restarted on production deck → wait-ready
(t=3.0 s) → guard restarted → **readback via the production deck's package path = `854354a3579f`** ✓.

**Post-deploy 2-round soak on production** (BF window's own protocol):
- post-warm: 4×192k concurrent, all `cached=0` (valid-warm).
- post-repeat: **4/4 rows cached 188413–188416**, TTFT 19.8/23.6/23.3/23.4 s, wall 58.0 s,
  pool committed 34.691 / limit 64.0, reg ready, 0 errors, dmesg 21→21, journal 0.
- probe-391 verified in the deploy `verify` step and in the gate.

**Verdict: DEPLOY-OK** (gate: `data/GATE.txt`, `data/GATE.json`).

## 5. Live production state (independently re-verified after the run)

- Units `loom-serve-apu` + `loom-pool-guard-apu` both `active`; `/dev/kfd` held by the serve unit only (PID 770304 = unit MainPID).
- Serve ExecStart unchanged: production deck path, `--memory_bytes=64gib`, `--pool_backing=elastic`, port 8402.
- Production deck (sha `890fbb841b69`): name `inkling-apu-pool64`, `model.path`
  `/home/austinsr/models/Inkling-attnv2-pool64/model.json`, `prefix_cache_capacity: 16`, rows 4,
  context 196608, prefill 4096, max_tokens 16384, draft_depth 0, notes updated.
- Production program on disk: `854354a3579f` (BF). Backups verify against sidecars:
  `llm.loom.pre-bfcache.20261206T000443Z` (`bbd1589a3001`, 5,855,563 B) OK; deck backup
  (`40c35808829f`) OK.
- `/v1/status`: model `inkling-apu-pool64`, registration `ready`, 0 compilation errors, ctx 196608;
  pool limit 64.0 / committed 34.691 GiB. `/v1/models`: `['inkling-apu-pool64']`.
- dmesg `page fault|GCVM|oom`: 21 (all pre-existing); journal error-class since 22:49Z: 0.

**Rollback path (untested, available):** restore both `.pre-bfcache.20261206T000443Z` files
(sidecar-verified), `systemctl restart loom-serve-apu loom-pool-guard-apu`, re-verify readback =
`bbd1589a3001`.

## 6. Integrity record

- Precommit anchor `674a623d` (2026-12-05T22:49:51Z) recorded at init (`data/plan_commit.json`);
  gate check G-D0: **PASS** (all 63 graded records postdate the anchor).
- 63 records in `data/records.jsonl`: 40 soak rows (all ok=True), 10 pool snaps, 4 serves
  (readback-sha verified per arm), 4 probe-391, deploy, verify-live, init/stage/preflight.
- Soak prompt shas all match `soakprompts.json` pins (driver aborts on drift; zero drift).
- Files deployed to the box sha-verified identical to the repo copies (10 files, listed in
  `run.log` stage/preflight records).
- Known blip during deployment of *this tooling* (not the service): the initial tar to the box
  used a misplaced `--strip-components=1` and unpacked into `$HOME`; recovered by moving the
  exact file set into `~/apu-bfcache-20261205` (no pre-existing files touched — verified by
  mtime enumeration), then sha-verified all 10 files before launch.

## 7. Answer to the standing question

*Was the BF program's soak failure a capacity problem or a real regression?*
**A capacity problem.** At 16 GiB the BF program restores full 4/4 prefix coverage, cuts repeat
wall to ~58 s, matches the B program's pool footprint exactly (34.691 GiB), adds a ~25%
cold-prefill speedup, and runs clean (0 errors, 0 new GPU faults). The 8 GiB cache simply cannot
hold ~2 BF rows (~3.9–4.0 GiB/row each), and the cap-8 eviction churn is what produced the
apparent +4.56 GiB pool charge. The BF program is deployed to production at cap 16 — the
smallest pre-registered passing configuration.

## Records

- `data/GATE.{json,txt}` — gate verdict + full per-arm table
- `data/records.jsonl` — every measurement (63 records)
- `data/baseline.json` — dmesg baseline at window start
- `data/plan_commit.json` — precommit anchor
- `run.log`, `launch.log` — driver log / launcher log
- `gate.py`, `driver.py`, `commonbd.py`, `plan.json`, `PLAN.md`, `soakprompts.json`, `work/gate_test.py`
