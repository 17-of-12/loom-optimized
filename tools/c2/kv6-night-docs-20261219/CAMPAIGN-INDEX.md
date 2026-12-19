<!--
CAMPAIGN-INDEX.md — the 2026-12-19 campaign set, its reports, its verdicts, and what to commit.
Written by the documentation lane /home/user/projects/loom-optimized/tools/c2/kv6-night-docs-20261219/
on 2026-12-19, ~07:30 EST. The tree is live: three campaign reports (kv6-final-candidate,
kv6-final-manifest, kv6-chain-writer-partial) landed while this document was being written and are
included; two lanes (kv6-chain-writer-far, kv6-reader-far) are still running.
Companions in this directory: SUMMARY.md (the consolidated report), OPEN-ITEMS-DRAFT.md (rows to
file), sizes.py (the measured sizes below), validate-50.py (checks the draft rows).
-->

# Campaign index — night of 2026-12-19 (`tools/c2`, 48 campaign directories + this one)

**Verified state of the repository** (`/home/user/projects/loom-optimized`, 2026-12-19 07:2x EST):

* `git log -1` → `35a064cb` *"nemochonk strix-play perf window 2026-12-19 …"*, committed 2026-12-18
  20:42 — **nothing from 2026-12-19 is committed**: `git status --short` shows 52 untracked entries,
  49 of them directories (39 `kv6-*` incl. this one, 8 `nemochonk-*`, 1 `apu-scaleout-mechanism-*`)
  and 3 stray files (`tools/kv6-optimized-combine-20261219` — 0 bytes, plus
  `tools/c2/nemochonk-20261218/window-20261219/{start,restore}-eval.sh`);
* tracked today: 17 253 files under `tools/c2/`, 83 under `docs/`. `*.pyc` are ignored since
  `4800dbbf` (2026-12-10, *"…drop 195 tracked .pyc"*): 2 723 `.pyc` on disk, **0 tracked** — byte
  code is not a problem here and never was;
* `docs/INDEX.md` **does not exist** (verified with `ls`) even though the brief assumed it might; the
  only registry in the repo is `gate/receipts.json` — **9 receipts, all `20261206`-era**
  (`r.roofline`, `r.draft`, `r.tiers`, `r.official_summary`, `r.official_concurrency`,
  `r.m3_summary`, `r.m3_rows`, `r.dab_summary`, `r.dab_rows`) — **zero** for any 2026-12-17/18/19
  campaign, which is why this document cites paths instead of rendering numbers (AGENTS §1);
* there is no `scripts/` directory in this repo (the `scan.py` an earlier draft cited is
  `tools/c2/kv6-final-manifest-20261219/scan.py`, a campaign script — see Friction).

Read in this order: this index → `OPEN-ITEMS-DRAFT.md` → `SUMMARY.md` → per-campaign `REPORT.md`.
Status values are the campaigns' own verdict words (`tested` / `PASS` / `refuted` / `blocked` /
`candidate_ready_for_window` / status strings), read from the named file, not invented here.

## 1 · u8 lineage and the writer fix (7 campaigns)

| directory | report | status (as written) | commit (measured, see §7) |
|---|---|---|---|
| `kv6-apu-port-fix-20261219` | `REPORT.md` | `tested` — 19/19 compile matrix, pairing PASS, stage-1 PASS; program `4dd2db53…`, storage `3c4ec0f6…` | **whole dir 11.5 MB** (the 19 HSACOs are inside `out/`; tracked precedent exists) |
| `kv6-g2-writer-20261219` | `REPORT.md` | `refuted` for `g_ink_kv_prep_store` arm A (superseded by apu-port-fix) | all 3.0 MB (records + 2 HSACOs + fixtures) |
| `kv6-g2-writer-audit-20261219` | `REPORT.md` | audit: the FAIL is trustworthy, weaknesses W1–W5 disclosed | all 0.0 MB |
| `kv6-writer-l1-clean-20261219` | `REPORT.md` | PASS ×6 arms (`records/l1-{S,LV}_*.json`, `pair-*.json`, `lv-vs-store.json`, `w1-audit-crosscheck.json`) | all 14.9 MB (2 HSACOs + 6 fixture pairs in `work/`) |
| `kv6-writer-w1-20261219` | `REPORT.md` | PASS — 3 arms, 0 differing arena bytes; `records/l1-writer-sconv1-6bit.json` sha `9e858dde…` | REPORT + records + `out/` (6.8 MB) |
| `kv6-writer-census-20261219` | `REPORT.md` | 10 store defs / 332 six-bit sites enumerated (REPORT says 11 → audit F7) | all 0.5 MB |
| `kv6-comparator-hardening-20261219` | `REPORT.md` | the original PASS records **stand** after hardening; claim `tested`; F6/F9 explicitly open | REPORT + `orig/` + `hardened/` + `records/` (0.1 MB of 900.6 — `staged/` is fixture bytes) |

## 2 · u6 readers (14 campaigns)

| directory | report | status | commit |
|---|---|---|---|
| `kv6-reader-l1-20261219` | `REPORT.md` | `tested`; comparator now known defective (rows 468, and its int8 twin row 449) | REPORT + scripts (13.5 MB all → 0.0 tracked) |
| `kv6-reader-q1-20261219` | `REPORT.md` | `tested`, 5 arms (base + 4 sensitivity); comparator sha misprint → row 477 | REPORT + scripts (118.5 → 0.1) |
| `kv6-reader-partial-20261219` | `REPORT.md` | `tested`, 3/3 arms vs the f64 oracle (kernel `e1c35129…`) | REPORT + scripts (108.8 → 0.1) |
| `kv6-reader-ts2-20261219` | `REPORT.md` | `tested` — PASS | REPORT + scripts (88.7 → 0.1) |
| `kv6-reader-span-20261219` | `REPORT.md` | PASS both kernels (`g_ink_attn_split_span`, `…_swa_span`) | REPORT + scripts (90.7 → 0.1) |
| `kv6-reader-listed-20261219` | `REPORT.md` | `tested` (kernel `254fbdb3…`, 53 728-byte output) | REPORT + scripts (137.5 → 0.1) |
| `kv6-reader-direct-20261219` | `REPORT.md` | `tested` for `g_ink_attn_direct`; `g_ink_attn_combine` is not an arena reader (see farzero-combine) | REPORT + scripts (30.2 → 0.1) |
| `kv6-reader-far-20261219` | **no REPORT** | in flight (probes + 3 compile outputs, `records/` empty) | nothing yet |
| `kv6-reader-far2-20261219` | `REPORT.md` | `blocked` / `unsupported` — every oracle mode FAILs on every arm | REPORT + scripts (174.8 → 0.3) |
| `kv6-reader-far-fix-20261219` | `REPORT.md` | `tested` — PASS all arms after D1/D1b/D2 fixes; program `c787053c…`, `l1-reader-far-fixed.json` sha `b06fee89…`; VGPR 231→185 | **whole dir 193.3 MB** |
| `kv6-reader-dspfull-20261219` | `REPORT.md` | premise **refuted** (the kernel is f16, not 6-bit); f16-contract L1 `tested` | REPORT + scripts (60.3 → 0.1) |
| `kv6-reader-dspfull-v2-20261219` | `REPORT.md` | 6-bit premise refuted; f16-contract `PASS` (47 232/47 232 sentinel bit-exact) — this is the variant the program launches (row 471) | **whole dir 621.1 MB** |
| `kv6-reader-farzero-combine-20261219` | `REPORT.md` | `tested` both targets (`g_ink_far_zero` 300/300 words zeroed; `g_ink_attn_combine` contract) | REPORT + scripts (9.3 → 0.0) |
| `kv6-reader-q2q4-oracle-20261219` | `REPORT.md` | `tested` — closes the q2/q4 numeric-oracle gap (row 469), `records/l1-reader-q2q4-6bit.json` sha `5fe390e3…` | REPORT + scripts (265.6 → 0.1) |

## 3 · u6 composed chains (4 campaigns)

| directory | report | status | commit |
|---|---|---|---|
| `kv6-chain-writer-reader-20261219` | `REPORT.md` | PASS, both cases (`records/l1-chain-writer-reader.json`) | REPORT + records (188.2 → 2.7) |
| `kv6-chain-writer-q1-20261219` | `REPORT.md` | PASS, all four arms (chain program `e2aff5b4…`) | REPORT + records (844.6 → 13.2) |
| `kv6-chain-writer-partial-20261219` | `REPORT.md` (landed 07:12) | PASS — writer's real arena bytes fed to `g_ink_attention_flash2_partial`, `failures: []`, 28 sibling records hashed | REPORT + records (77.2 → 0.7) |
| `kv6-chain-writer-far-20261219` | **no REPORT** | in flight (created 07:25, `work/` populated, `records/`+`out/` empty) | nothing yet |

## 4 · u6 program builds and the generator (5 campaigns)

| directory | report | status | commit |
|---|---|---|---|
| `kv6-q1-opt-20261219` | `REPORT.md` | candidate `safe` (92 VGPR / 100 % occupancy vs base 148 / 56 %); 9 variants; 2 rejected with reasons | REPORT + scripts + `out/` (148.0 → 82.7) |
| `kv6-q1-safe-verify-20261219` | `REPORT.md` | `candidate_ready_for_window`, `records/q1-safe-verify.json` sha `f2f6d4cb…`, HSACO `f4e47035…`; 5/5 reader arms bit-identical, 6/6 controls fail | **whole dir 366.4 MB** (row 470: not adopted under its own name) |
| `kv6-q2q4-opt-20261219` | `REPORT.md` | `tested` — 6/6 `BIT_IDENTICAL`; dynamic wave-inst −3.47 % (q2) / −2.62 % (q4); `l1_bitwise_ab.verdict: PASS` | REPORT + scripts + `runs/*/compare.json` (369.3 → 58.0) |
| `kv6-optimized-combine-20261219` | `REPORT.md` | `candidate_ready_for_window` — program `e5cd3f4b…`, `records/ba610533…`; not on-silicon, no tok/s | REPORT + records + `out/` (470.4 → 33.6) |
| `kv6-generator-opt-20261219` | `REPORT.md` | `all_pass: true` (41 checks, record sha `817c0d7c…`): `--opt` promoted into the generator, **default OFF**; engines re-pinned by sha | REPORT + `kv6opt.py` + `q1opt.py` + `q2q4opt.py` (179.3 → 66.5) |

## 5 · u6 audits, static gates and planning (8 campaigns)

| directory | report | status | commit |
|---|---|---|---|
| `kv6-l1-audit-20261219` | `REPORT.md` | 13 findings (2 high / 5 medium / 6 low); 63/63 pins re-hashed; 0 pre-patch HSACO in 183 | all 1.7 MB (`audit.py`, `sanity.py`, `scope_check.py`, `logs/`) |
| `kv6-geometry-audit-20261219` | `REPORT.md` | safe to proceed to the card window; pool 3 728 256, ≥70 % headroom; F1 advisory (answered by d0-bound) | all 0.1 MB (`check_kv6_geometry.py`) |
| `kv6-d0-bound-20261219` | `REPORT.md` | reproducible fix, 34/34 PASS; d0-safe program `ec37a968…` (inherited bound 4 194 304 is 599 184 positions short of the d0 pool) | all 25.2 MB |
| `kv6-resource-survey-20261219` | `REPORT.md` | no static blocker; the one decision-grade finding is q1 100 %→56 % (fixed by §4) | all 61.7 MB (`survey_compile.py` + compile reports) |
| `kv6-window-plan-20261219` | `REPORT.md` + `PLAN.md` | kit prepared, **cannot arm**: `stage/check_static.py` → 6 PASS + 1 DEFERRED-TO-BOX → NOT PASS (exit 1); `records/prearm-status.json` 8/8 pins, 17 carriers | all 0.6 MB (incl. its own `.gitignore`) |
| `kv6-l2-plan-20261219` | `REPORT.md` | `PLANNED-UNARMED` (`records/l2-plan.json`) — row 473 | all 0.2 MB (`plan/`) |
| `kv6-l2-box-extension-20261219` | `REPORT.md` | `LOCAL-PREPARATION-COMPLETE / CARD-STILL-REQUIRED` (`records/box-extension.json`) | all 0.9 MB (`box/` program copies + `plan/`) |
| `kv6-final-manifest-20261219` | `REPORT.md` (landed 07:10) | read-only audit of 42 kv6 dirs: verified pins, coverage matrix, defect list, claim set (`records/{manifest,coverage-matrix,sanity2,defects,scope-check}.json`) | all 2.6 MB (5 scripts + records) |

## 6 · NemoChonk (8) and the APU scale-out (1)

| directory | report | status | commit |
|---|---|---|---|
| `nemochonk-agent-slow-20261219` | `REPORT.md` | quantified: wall 4 069.0 s, wall−model 8.5 s (0.21 %), fit R² 0.9927, latch at turn 13 | all 0.2 MB (`analyze_session.py`, `simulate_cache.py`) |
| `nemochonk-prefix-test-20261219` | **no REPORT** | the p16/p64 × d7/d0 screening: its numbers live in `nemochonk-lowhanging-20261219` (row 482) | all 0.1 MB (PLAN + client + decks + tests) |
| `nemochonk-prefix-window-20261219` | `REPORT.md` | CONFIRMED: cap 16 evicts, cap 64 retains; 4 decks with shas; 5 `restore.txt` vs 10 windows (row 482) | all 0.3 MB (results + preflight + logs) |
| `nemochonk-profile-20261219` | **no REPORT** | raw HAL profiles `2k.irpf` / `32k.irpf` + kernel tables; analysed by the next campaign | 0.1 MB tracked; 30.6 MB all (the `.irpf` are the instrument output) |
| `nemochonk-profile-analysis-20261219` | `REPORT.md` | `records/analysis.json` sha `948049c2…`; the i8-peak line in §4 is retracted (row 481) | REPORT + `analyze.py` + records (5.5 → 0.1) |
| `nemochonk-kernel-review-20261219` | `REPORT.md` | hardware-bound verdict; C1–C6 candidates all blocked at L1 (row 480/481) | all 4.0 MB (`sources/` kernel copies) |
| `nemochonk-kernel-opt-20261219` | `REPORT.md` | C1 prototype evaluated statically, ceiling ≈3.6 % of prefill | all 9.8 MB (`sources/`, `variants/`) |
| `nemochonk-lowhanging-20261219` | `REPORT.md` | 5 ranked levers, 2 ship-ready; `verify.py` → `records/verify.txt` 137/137 | all 0.1 MB (`decks/nemochonk-p64-d7.json` sha `52e65461…`, `verify.py`) |
| `apu-scaleout-mechanism-20261219` | `REPORT.md` | **unresolved / mechanism refuted** → proposed amendment to `lean-kernel` row 458 | all 0.1 MB (`derive.py` + `records/analysis.json`) |

## 7 · Commit checklist (measured, not guessed)

`python3 tools/c2/kv6-night-docs-20261219/sizes.py` (in this directory) prints `MB all → MB tracked`
per campaign; `ALL=1` covers all 48. Rule, with the repo's own precedents:

* **always**: `REPORT.md`, `records/*.json`, the campaign's own top-level `.py` / `.sh` drivers,
  `decks/*.json`, `plan/`, `box/`, and the per-target `*.report.json` compile reports. Tiny, and
  they are the citation layer — an uncommitted record is invisible to every gate (AGENTS §3, and the
  ignore-with-reason precedent `.gitignore:/work/neg2/`);
* **`.loom` programs and their `.hsaco` code objects: always commit** — they are the artifact under
  test, and they are small (`kv6-apu-port-fix-20261219/out` holds 43 HSACOs totalling 821 336 bytes,
  ~19 KB each). The precedent for *not* doing this is explicit —
  `.gitignore` ignores `tools/c2/apu-rebase-20261206/records/compile-matrix/` with the note *"58 code
  objects, 145 MB, regenerable … The summary table IS tracked; these binaries are the artefacts
  behind it, not the record itself."* Follow the precedent: commit the 5 campaign dirs where the
  HSACO **is** the artifact (`kv6-apu-port-fix`, `kv6-g2-writer`, `kv6-writer-l1-clean`,
  `kv6-q1-safe-verify`, `kv6-final-candidate`) and leave the rest to their records;
* **never**: `tmp/`, `__pycache__/`, `*.pyc` (all root-ignored), the raw emulator fixtures —
  496 `*.raw`, 213 `*.npy`, 142 `*.npz` files over 1 MB — and the staging trees: `staged/`
  (861 MB in `kv6-comparator-hardening`), `work/`, `runs/`, `logs/`, and `compile/` mirrors of
  `out/`. Only one campaign ships its own `.gitignore` (`kv6-window-plan-20261219`); the other 47
  rely on the root file, which is why their bulk is untracked-but-visible. The measured split:
  **6 696 MB on disk across the 48 campaigns → 409 MB tracked** by the rule above (`du --total`
  agrees: 7.0 G including ignored `tmp/`).

Suggested `git add` (never `git add -A` — the tree is shared with concurrent lanes):

```
git add tools/c2/kv6-*20261219/REPORT.md tools/c2/kv6-*20261219/PLAN.md \
        tools/c2/kv6-*20261219/records tools/c2/kv6-*20261219/*.py tools/c2/kv6-*20261219/*.sh \
        tools/c2/nemochonk-*20261219 tools/c2/apu-scaleout-mechanism-20261219 \
        tools/c2/kv6-final-candidate-20261219/out tools/c2/kv6-g2-writer-20261219 \
        tools/c2/nemochonk-20261218/window-20261219 \
        tools/c2/kv6-night-docs-20261219
```

Two strays to decide on, both recorded as open items rather than deleted here: `tools/kv6-optimized-combine-20261219`
(0-byte file directly under `tools/`, mtime 2026-12-19 04:12 — a relative-path leftover of the
combine campaign; row 482) and `tools/c2/nemochonk-20261218/window-20261219/{start,restore}-eval.sh`
(2 files, never committed; add them with their parent or ignore them with a reason).

## 8 · What this lane proposes to build (as `lean-kernel` rows, not as code here)

Two gates, both filed in `OPEN-ITEMS-DRAFT.md` rather than written, because writing them in
`loom-optimized/gate/` would mean editing another tier's machinery without its gate:

1. **`loom-optimized/gate/provenance-check.py`** (row 478). `gate/` today ships `derive.py`,
   `check.sh`, `update_gate.py` and four registries, all bound to the single `BENCH-RECORD-20261206.md`
   rendering; nothing checks campaign artifacts. Spec: for every `tools/c2/*/records/*.json` declaring
   `inputs` / `program_sha256` / `provenance`, re-hash each path, fail on first mismatch, print
   `ok N pins`. It would have caught, mechanically, the misprinted comparator sha (row 477) and the
   0 pre-patch-HSACO question the audit answered by hand (63/63 pins).
2. **`scripts/check-bridge-coverage.py`** (rows 476, 480). Coverage rule set with four priority
   bands — P0 every program in a deck or an adoption path has a `docs/23`-class L1 fixture and a
   landing place in `docs/51`; P1 every campaign with records has a report; P2 every `*.loom` build
   mode has a namespace; P3 every documented artifact layout is the one the tool reads. It would
   catch this week's four no-report campaigns (row 482), the missing `nc_*` fixtures (row 480) and the
   six incompatible HSACO layouts (row 476) with one command.

## 9 · Friction

Short version here, full version in `SUMMARY.md` §5. The brief's `loom-optimized:docs/INDEX.md` does
not exist; `gate/receipts.json` registers 9 receipts and none of them is from this week, so a
documentation lane has no gate to run and can only cite paths; an earlier draft of this document
cited `scripts/scan.py`, which is a campaign script (`tools/c2/kv6-final-manifest-20261219/scan.py`),
not a repo tool — caught and corrected this session; the task's directory list omits 7 campaign dirs
that exist (found by `ls`, now all included); and three reports landed *while* this index was being
written, which is the live-tree hazard the same directory layout keeps producing — a campaign's state
is only knowable by reading it, not by listing it.
