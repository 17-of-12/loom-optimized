# kv6-final-candidate-20261219 — the final combined 6-bit program

**Candidate** `out/llm.int6final.loom`
sha256 `b608deabae20a32d5110dbaca5003e71575b8810626ea9eb2a56c494014f13bd` (8 250 500 B)
**Verdict `tested`** — far fix + q1safe + q2/q4 `all`, 20/20 roots compile clean, every
kernel family reproduces its own campaign's recorded outputs byte-for-byte.
Numerical equivalence (G4/G5) on the *combined* program is **not** claimed.
Consolidated record: `records/final-candidate.json`
sha256 `6bc1459614d4a4cfd9060f3deccb1662cbb45c2d4ed9a32b545e8559d6da3695`.

## 1. Pins — every value re-measured, not copied from the brief

| pin | value | measured from | ok |
|---|---|---|---|
| far-fix program | `c787053c9342454d…` | `kv6-reader-far-fix-20261219/out/llm.int6g16.loom` | ✓ |
| far-fix generator | `9bf8ecaa7f7b9ef4…` | `kv6-reader-far-fix-20261219/gen_kv6_apu.py` (copied here, same sha) | ✓ |
| storage | `3c4ec0f62a46cd41…` | `out/storage.int6g16.loom` (15 734 B) | ✓ |
| superseded base | `4dd2db5336557a10…` | `work/base_old.loom` | ✓ |
| s52 input program | `bad809057596ff90…` | `s52-restore-20261212/programs/patched.loom` | ✓ |
| q1 engine | `688e1038…` (task-quoted; no engine copy exists here) | `kv6-q1-safe-verify-20261219` | quoted |
| optimized-combine candidate | `e5cd3f4b…` | `kv6-optimized-combine-20261219/out/llm.int6opt.loom` | ✓ |

Pin checks run as code in `build_final.py` / `build_final_record.py`; a wrong pin aborts
the build instead of landing in the report.

## 2. Derivation

* `work/base.loom` = the far-fix program. `gen_kv6_apu.py` (sha `9bf8ecaa…`) run from this
  campaign regenerates it byte-exactly: `work/base.regen.loom` → `c787053c…` (`logs/gen-base-regen.log`).
* q1 comes from the verified **q1safe** engine (`work/q1safe.parent.loom`), q2/q4 from the
  verified **`all`** variant (`work/q2q4all.parent.loom`); `build_final.py` pins both.
* **Composition order proved irrelevant**: q1→q2q4 and q2q4→q1 both yield
  `b608deab…` (`records/build.json → order_independence_on_far_fix_base`, with the
  transform logs each engine emitted).
* **The far fix is not lost**: the far def body copied over from `work/base.loom`
  byte-for-byte (`far_def_carried_over_from_base`, body sha `382f10ca…`), and the
  compiled far HSACO is `7667b976…` in both programs — the far-fix campaign's own file.
* All 12 `records/build.json` checks pass.

Program diffs (`records/program-diff-*.txt`, via the loom kernel-diff tooling):

| comparison | defs | identical bodies | differing bodies |
|---|---|---|---|
| final vs far-fix base | 280 | 277 | **3** (q1, q2, q4) |
| final vs old base `4dd2db53…` | 280 | 276 | **4** (far, q1, q2, q4) |
| far-fix vs old base | 280 | 279 | 1 (far) |

## 3. Compile matrix (20 roots, gfx1151)

`compile_matrix.py` sha256 `551216581b04bab568d81575eaefae32353047430d782efa93c7487b44f1b01b`;
compiler `/home/austinsr/loom-0.3.0/.venv/bin/loom-compile`, target `amdgpu:gfx1151`;
root set = the 19 stage-1 roots (survey set == far-fix set, `root_set_provenance.identical:
true`) **plus** the supplementary `g_dsp_attn_split_full_v2` — 20 roots per program.
`all_pass: true`: rc 0 on all 40 compiles, zero spills (metric pinned to
`allocation.spill_count`, the convention of the fix/far-fix/q1/q2q4 campaigns), all rows
launchable, zero `unsupported`. 17 of 20 HSACOs are byte-identical between the two
programs; the 3 that differ are exactly the transform targets.

| root | base (`c787053c`) | candidate (`b608deab`) |
|---|---|---|
| `g_ink_attention_flash2_far` | 185 VGPR / 52 SGPR / 50 % / 18 944 B LDS · `7667b976` | identical (far fix carried over) |
| `g_ink_attn_split_span_q1` | 148 / 104 / 56 % · `cb8424d2` | **92 / 72 / 100 % · `f4e47035`** (q1safe) |
| `g_ink_attn_split_span_q2` | 170 / 80 / 50 % · `943619e6` | **114 / 90 / 75 % · `ec14cec5`** (q2 `all`) |
| `g_ink_attn_split_span_q4` | 220 / 106 / 37 % · `d6a97731` | **191 / 106 / 50 % · `58103390`** (q4 `all`) |

All three candidate HSACOs equal the ones their own campaigns recorded
(`candidate_q1/q2/q4_matches_parent_record`), and every report JSON for a non-target root
is byte-identical to the base report (`candidate_report_bytes_equal_base_report_for_non_target_roots`).

Pairing checker (`check_pairing_kv6.py`): **pass** on both programs — 160 sites, 0 failures,
0 warnings, 23 ignored; the site set is identical base vs candidate
(`records/pairing-site-compare.txt`).
Stage-1 isolated test (`test_stage1_isolated.py`): **PASS** (T1 `768`/`128` position bytes;
T2 writer patch, unapply round-trip, output sha `775cc171…`).

## 4. L1 evidence (gfx1151 emulator, `run_bridge.sh` PRESET=gfx1151)

Re-run here, then compared byte-for-byte with the upstream records by the generic
comparator `l1/compare_runs.py` (skips only the bridge transcripts that embed the run
path; a JSON that differs is retried with path-valued keys stripped and reported as
`identical_after_normalization`, so a changed number can never hide).

| family | harness (copy in `l1/…`) | result here | byte compare vs the parent's runs |
|---|---|---|---|
| **far** | `kv6-reader-far-fix-20261219` (adapted `drive.sh`/`build_record.py`) | **tested**: doc PASS ×3 arms, prefix-vs-new **FAIL** ×3 (as designed), 18/18 negative controls failed as designed, fixture identical to the far2 manifest | 247/247 files identical (`records/l1-far-run-compare.json`) |
| **q1 candidate** | `l1/q1/candidate` (copy of `kv6-optimized-combine-20261219/l1/q1/candidate`, itself the q1-safe candidate harness) | **tested**: arms base/sensK/sensV/sensF/short all `PASS`, 6/6 negative controls failed as designed | 127 files (116 identical + 11 path-normalised) **PASS** |
| **q1 base** | `l1/q1/base` (copy of `kv6-optimized-combine-20261219/l1/q1/base`, upstream `kv6-reader-q1-20261219`) | **tested** (same arm set) | 127 files (116 + 11) **PASS** |
| **q2/q4** | `kv6-optimized-combine-20261219/l1/q2q4` (verbatim `drive.sh`) | 4 bridge runs rc 0; `q2` **BIT_IDENTICAL**, `q4` **BIT_IDENTICAL** (pm/pl/po each identical) | 61 files identical **PASS** vs `kv6-q2q4-opt-20261219/runs` |
| **writers** (3 roots) | `kv6-writer-l1-clean-20261219`, `kv6-writer-w1-20261219` | `records/writers-transfer.json`: all 3 kernels agree with **3 recorded references each** (`d48b39c7`, `3dfad043`, `7762ed14`), base == candidate | upstream verdicts copied through: store **PASS**, store_lv **PASS** (6 arms; the per-arm `unsupported` rows are poison coincidences resolved by their PASS twins), sconv1 **PASS** |
| **chains + split** | `kv6-chain-writer-reader-20261219`, `kv6-chain-writer-q1-20261219`, `kv6-reader-l1-20261219` | `records/chains-transfer.json`: `all_chains_resolved: true` — every recorded HSACO (incl. the chain's pre-fix-program build) matches a program compiled here | upstream verdicts PASS / PASS / tested, with record shas |

The far harness needed the pre-fix kernel's measured outputs (`runs/old{base,deep,gate}`,
69 MB) copied in, because its root-cause section compares the prefix oracle against the
*old* kernel's run — those bytes cannot be regenerated from this candidate.

Provenance of every copied file: `records/adapted-hashes.json`
(`l1/adapted_hashes.py` sha256 `76533c9169f74ed1d9ecad1f2b6c092da18ed750f64ca48c93241fb32c47f28b`:
35 copied files, 0 issues; 13 scripts authored here; each
`drive.sh`/`build_record.py` copy documents its one-line `ROOT` change).

## 5. Verdict and remaining gates

`tested` for: composition (diff set exactly q1/q2/q4 on the far-fix base, order-independent,
regenerable), compilation (20/20 roots, zero failures/spills), pairing, stage-1 isolated
test, and L1 behaviour of every kernel family against its own upstream record.

Not done, in order of cost:
1. **G4/G5 numerical oracle on the combined program** — each transform is verified in its
   own campaign and the HSACOs here are byte-identical to those verified artefacts, but no
   single L1 run of the *combined* attention chain has been executed.
2. **L2** (rocprofiler counters / profile window) for the combined program.
3. **Card** — no loom-skills card published; promoting far-fix + q1safe + q2/q4 onto the
   fleet card is a separate step.
4. `gen_kv6_apu.py --opt` in `kv6-generator-opt-20261219` is still pinned to the old base
   `4dd2db53…`; porting the far-fix base into that generator (task F3) stays open.

## Friction

* **Harness scripts hardcode absolute paths** (`ROOT=`/`OUT=`) instead of deriving them from
  `__file__`. Every campaign that reuses a harness has to patch one line and then re-prove
  its copy is otherwise unchanged (`l1/far/build_record.py`, both q1 `drive.sh`, and the
  sibling campaigns hit the same thing). One shared `l1lib` (or `ROOT` defaulting to
  `dirname(__file__)` with a flag override) would delete a whole class of copied-file
  bookkeeping.
* **Artefact naming has two conventions**: harnesses use `far_fixed.hsaco` /
  `q1_fixed.hsaco`, compile matrices use `<root>.hsaco` (`g_ink_attention_flash2_far.hsaco`).
  Every cross-campaign comparison needs a name map; one convention (root name + target) and
  the map disappears.
* **The brief's fact list has drifted from the tree**: `kv6-reader-l1` is actually
  `kv6-reader-l1-20261219`; "19 stage-1 roots" only reaches the 20 files the survey matrix
  actually compiles once the supplementary `g_dsp_attn_split_full_v2` is counted; the q1safe
  pin `688e1038…` cannot be re-measured from this campaign (no engine copy exists here).
  Pins should carry full shas *and* the file they were taken from.
* **Fixture/run trees dominate the on-disk cost**: the campaign is 662 MB, of which
  483 MB is `l1/` (far 178 MB + q1 214 MB + q2q4 91 MB) and most of that is `.raw` fixtures
  identical across campaigns. A shared, content-addressed fixture cache would make re-runs
  cheap enough to stop copying run directories around.
* Nothing else: no existing campaign was edited, no card touched, no strix/casper mutation,
  no commit made (all paths live under `tools/c2/kv6-final-candidate-20261219/`).
