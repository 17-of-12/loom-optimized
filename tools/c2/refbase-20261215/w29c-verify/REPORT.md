# W29-C — independent verification of the determinism closure records

Date: 2026-12-17. Lane: **W29-C (implement-halogen)** — no card, no service, no commit.
Machine-readable record: `w29c-verify/records/w29c-verification-20261217.json`
(sha256 `54d94f01258e15866ae6abd7dc6c6af458c0f3ae988c29f55feffc3a87b65fbb`).

Scope verified: `w28c-fair-share`, `w28b-admit-logz`, `w27b-ordered-submit`, `w27a-packing-order`,
`w26a-armd`, `w25a-alignment`, `w22a-exact-bisect`, the six production pins + `model.json`, and
`gate/derive.py --check`. W29-A's `docs/DETERMINISM-BOUNDARY-20261217.md` is a concurrent draft: it
was used only as the citation surface (its §8 table is checked as C20), never as evidence.

Scratch (nothing in the lane trees was touched): `/tmp/w29c-20261217T063759Z` (lane copy + the
independent `vk/kverify`), `/tmp/w29c-build2` (fresh `work/build.sh` build), `/tmp/w29c-patch-A` and
`/tmp/w29c-patch-B` (patch applications), `/tmp/rb_{ref,prop,bal}_{O1,O2}` (suite binaries at -O1/-O2),
`/tmp/w29c-fairsim-rerun.txt`, `/tmp/w29c-mkrecords-stdout.txt`, `/tmp/w29c_new_record`,
`/tmp/w29c-packprobe-rerun.txt`, `/tmp/w29c-fairsim.diff`.

---

## 1. Re-runs

| # | what | command (run from `/home/user/projects/loom-optimized` unless noted) | receipt |
|---|---|---|---|
| R1 | W28-C harness rebuilt from source | `cp -r tools/c2/refbase-20261215/w28c-fair-share /tmp/w29c-build2; rm -f /tmp/w29c-build2/work/fairsim /tmp/w29c-build2/work/build/*.o; bash /tmp/w29c-build2/work/build.sh` | `BUILD OK: work/fairsim`; recompiled `fairsim` = `99256f7c187412b1cf219f044471186257c89939a68ed5b681a0f8882697508f`, `cmp -s` silent vs committed `work/fairsim` |
| R2 | fairsim output | `/tmp/w29c-build2/work/fairsim > /tmp/w29c-build2/out.txt` (also `/tmp/w29c-fairsim-rerun.txt`) | 638 lines, sha256 `24b7c534d0b4e3aa551e3ff476e9f83e63d64858b6d2b247bd0bf294f511b5d4` == `tests/fairsim-output.txt`; `diff -q` silent, `diff` output file `/tmp/w29c-fairsim.diff` is 0 bytes |
| R3 | the three W25-C suites | recompiled `build/suite_ref|suite_prop|suite_bal` from `work/packing_ref.c` / `packing_proposed.c` / `packing_variant_b.c` + `build/suite.cc` at `-O1` and `-O2` (`/tmp/rb_*_{O1,O2}`), executed | stdout per variant == committed `tests/w25c-suite-with-{reference,proposed,variant-b}-packing.txt` (`c2eb4cd19a6c890c…`, `7e891359db7ecdc5…`, `a8b0fad9b8cbbe72…`); `-O1` and `-O2` builds agree |
| R4 | record generator | `python3 bin/mkrecords.py` (scratch copy) → `records/w28c-fairsim-20261217T064005Z.json` | json-equal to committed `records/w28c-fairsim-20261217T063248Z.json` **apart from `generated_utc`**; stdout: `cells=37, cells_where_deployed_k_gt_1=20, proposed=0, variant_b=2`, `w27a cells compared=21 agreeing=21`, `W27-A rule predicted 36/37 cells` |
| R5 | patches vs the pinned packer | fresh dir; copy `w25c-abi-v1-surface/sources/packing.c` (`75f0f1dd65d809b945f5ec5221789bd7ad26c1564511a4a301b7a099b4de525b`); `patch -p1 --dry-run` then `patch -p1` with `patch/packing.c.patch`, repeated with `patch/packing_variant_b.c.patch` | both dry-runs clean; patch A result `2664f17756d6b91c0f18…` == `work/packing_proposed.c`; patch B result `96eec32160f177c2f4f7…` == `work/packing_variant_b.c` (both byte-identical) |
| R6 | independent k recomputation (not W28-C's code) | compiled `/tmp/w29c-20261217T063759Z/vk/kverify_geompart.cc` → `vk/kverify`; re-parsed `tests/fairsim-output.txt` + the record | `/tmp/w29c-kverify.txt`: all 37 cells re-derived (`ref_k_ordered/ref_k_assign/prop_k_*/bal_k_*`); record totals reproduced — ref k>1 in 20 cells, k==1 in 17, `ref.epochs == prop.epochs` 37/37 |
| R7 | W28-B correlator | `python3 tools/c2/refbase-20261215/w28b-admit-logz/bin/w28b-correlate.py records/w5 /tmp/w29c-20261217T063759Z/w28b-map-rerun.{json,md}` | rerun json `b0ed3ef33b0943f0f8d5d3eb82cf5d80406e6ab157717acaacd5fd504ce564b9` == committed `records/w5/w28b-admit-map.json`; rerun md `0901726d8e54e71092cded75014feef80b8691094709cebd4f4a1d5744569a48` == committed `.md` |
| R8 | W27-A probe | executed the committed `w27a-packing-order/work/packprobe` (sha `8b9f180244ef8c490f91c4c651db49577a19a6c573d3b5a8b48ddb49b1f365bd`) from scratch | stdout sha256 `490c8599f117d50a4452cde4f8e1f9e51022d6abf12d1ee63c534212e6b44d99` == `records/packprobe-all-cursors.txt` (byte-identical) |
| R9 | raw-record recomputation | re-parsed all 18 W28-B round JSONs + all 18 SSE captures; all 32 W27-B round JSONs (both trees); W25-A / W22-A fingerprint tables; W26-A pairing + rowdiff JSONs | see §2 — every published count and every fingerprint reproduced |
| R10 | gate | `python3 gate/derive.py --check` | `derive: registries and rendering match the records` (exit 0) |

## 2. Claim checks

| check | claim | verdict | evidence (independent, not from the lane's prose) |
|---|---|---|---|
| C1 | `work/build.sh` reproduces `work/fairsim` | **PASS** | R1: byte-identical binary (`99256f7c…`) from source |
| C2 | fairsim stdout == `tests/fairsim-output.txt` | **PASS** | R2: sha `24b7c534…`, empty diff |
| C3 | three suite outputs match the committed `tests/*.txt` | **PASS** | R3: all three stdout hashes equal |
| C4 | `bin/mkrecords.py` regenerates the 37-cell record | **PASS** | R4: json-equal except `generated_utc` |
| C5 | both patches apply byte-identically to pinned `packing.c` `75f0f1dd…` | **PASS** | R5: `== work/packing_proposed.c` (`2664f177…`) and `== work/packing_variant_b.c` (`96eec321…`) |
| C6 | 37-cell k table: k recomputed for all 37; `epochs_ref == epochs_proposed` 37/37; patch A k=1 37/37; variant B k=8 in exactly 2 cells | **PASS** | R6 + record fields: ref `{1:17, 2:4, 3:2, 4:11, 8:3}`; prop k=1 ×37; bal k=8 only for `rows8 8x600 cap4096 span4 [span-limited]` and `rows8 8x4096 cap4096 span4 [span-limited, deep]`; `k_rule_w27a` matches measured in 36/37 (documented `chunk==prompt` exception) |
| C7 | W28-B `w28b-admit-map.{json,md}` are the correlator's real output | **PASS** | R7: both files byte-reproduced |
| C8 | row assignment strict FIFO `acc_i → row_i` in 18/18 rounds, 4 prepared per round | **PASS** | 18/18 rounds (`scanA` 6, `scanC` 4, `scanB1` 4, `scanB2` 4) → rows exactly `(0,1,2,3)` in capture order; 72/72 prepared records; 72/72 `admit` records pair 1:1 with them |
| C9 | truncation shape constant `r0:1025, r1:1025, r2:1025, r3:1021, r3:4`, epoch 4096/4096, 18/18 | **PASS** | exactly **one** distinct span set across all 18 captures: `((0,1025),(1,1025),(2,1025),(3,1021),(3,4))`; equals the grant shape W28-C's reference packer computes for 4×1025/cap 4096 |
| C10 | stagger arms 1 fingerprint; concurrent arms not | **PASS** | scoring window `records/w5`: A 6/6/**3** `[3,2,1]` 4/15; C 4/4/**1** `[4]` 6/6; B1 4/4/**2** `[3,1]` 3/6; B2 4/4/**1** `[4]` 6/6 — all four match the committed `*-fptable.txt`. Earlier window `records/`: A 6/6/4 `[3,1,1,1]` 3/15; C 4/4/1 6/6; B1 4/4/3 `[2,1,1]` 1/6; B2 4/4/1 6/6 — also match |
| C11 | the truncated session in stagger rounds is the last-accepted one and its family is `626ab98305e1…` (W27-B's control-truncated family) | **PASS** | all 8 stagger rounds (`w5/scanC` ×4, `w5/scanB2` ×4) carry `s0 ad60636f / s1 16c21b81 / s2 b72e9333 / s3 626ab983…`; W27-B arm-A `s3` set is `{212782b979, 626ab98305}` and `626ab983…` appears exactly in arm-A rounds 3 and 5 — the control's own truncated rounds; the full hash matches `626ab98305e1d77a40b89229a71e816e4a88b372bf774a492fac76cdc71ad1ca` |
| C12 | removing `admission_overtakes` changes nothing observable | **PASS with correction (D2)** | behaviour identical (`acc_i→row_i` 8/8 variant rounds and 4/4 live stagger rounds), but the captures contain a second record type the correlator ignores: `admit.overtake_budget` = 0 for the 40 live-deck admits and **4** for the 32 key-absent-variant admits — so the variant did run with budget 4, and `prepared.overtake_budget` is a placeholder |
| C13 | W27-B verdict `0325da70…`: arm A **3** distinct fps (not 4); stagger arms 1 fp; `s3` family == control's truncated family | **PASS** | recomputed from `records/rounds-by-depth/*/**/x4_*.json`: A 6 files → 3 distinct `[2,2,2]` 3/15 (matches the table and the verdict); B250 6 `[6]`, B1000 6 `[6]`, BEG 4 `[4]`, C8192 6 `[6]` — all match their tables; `records/casper-rounds` and `records/rounds-by-depth` are byte-identical for all 32 files |
| C14 | W27-A `packprobe-all-cursors.txt` is the binary's output; `k-table.json` agrees with W28-C | **PASS** | R8 byte-identical; W28-C `w27a_crosscheck` = 21 cells compared / 21 agreeing, reproduced by R4 |
| C15 | W26-A: 12 pairing cells, 4 differ; the REPORT's numbers reproduce | **PASS** | the 4 differing cells and all 8 shared shas match `REPORT.md` (`fb1af6228e11/903bf48ade69`, `ee0fd09585c1/285c7d98392f`, `8c7763e45163/68ce42caba17`, `8c83801311ce/8be3981780e5`); `rowdiff/*` rule-4 totals = **OK 31 / WARN 0 / IMPOSSIBLE 0** (3+3+5+3+3+4+3+3+1+1+1+1); the four `max|Δv|` figures (1.2768352 / 0.5991488 / 3.0047050 / 6.6732366-ish, printed 1.27684 / 0.599149 / 3.0047 / 6.67324) match `w26a-verdict-summary.json` to the digit |
| C16 | W25-A tables a1–a4 match the raw fingerprints | **PASS** | a1 1023/4 → `[6]`; a2 2047/2 → `[6]`; a3a 1024/4 → `[6]`; a3b 1023/2 → `[4]`; a4 1028/4 → 3 `[2,2,2]` 3/15; verdict's `round_fps_in_order` equals the raw fp sequence exactly |
| C17 | W28-C's 4×1026 cell (Σ 4104, "[W22-A, the 2-deviant rounds]") corresponds to W22-A | **PASS (arithmetic + records)** | 4×1026 = 4104 ✓. W22-A rows4 `1026`: 4 files / 4 valid / 3 distinct, `[2,1,1]`, 1/6 — matches the label; per-session families show rounds 2 and 3 each deviating in **two** sessions (s0+s3 and s1+s3), s2 never — which is DETERMINISM-BOUNDARY §7's "rounds 2-3 each deviated in two sessions". **Caveat (as the task anticipated): W22-A captured no pack plan**, so the grant shape cannot be cross-checked from W22-A; only Σ and the fingerprint structure can |
| C18 | `gate/derive.py --check` passes | **PASS** | R10 |
| C19 | the six production pins + `model.json` resolve to real files | **PASS** | deck `7581042b` (2 files incl. `w18a-deck-deploy/evidence/prod-deck.draft0.json`), program `534f6e73` (3, incl. `w10a-deploy/evidence/casper-work/llm.loom.candidate`), control `ebe653e0` (4), prepare `3a111c8a` (5, incl. `evidence/programs/prepare.loom`), storage `5133094f` (12), service `a390abcf` (3), `model.json` `00c66e64` (3) — all present in `SHA256SUMS` |
| C20 | the artifact-hash table W29-A publishes (§8) matches the tree | **PASS with 1 error (D1)** | 14/15 rows verified; the W26-A pairing hash is wrong (see D1) |

## 3. Discrepancies

| id | severity | finding | action |
|---|---|---|---|
| **D1** | minor | `docs/DETERMINISM-BOUNDARY-20261217.md` §8 (revision `c98c57d0a1a3de7b…`) quotes `w26a-armd/records/w26a-pairing.json` as `6baf8d54e5aff8750bf2265195783c8a710cae638b3264dc675723153a38e3d1`. The file's actual sha256 — and `SHA256SUMS` line 14361, and the git blob — is `638eb9f5b5b9358a169847658056ea283d658a6bf0a3378566754a1c298ad027`. The quoted `6baf8d54…` string exists nowhere else in the repo. All 14 other §8 rows verify exactly. | filed: investigation `81af7e4a-aac6-4cbe-97e8-37f3828af115` (category `documentation`) |
| **D2** | substantive | `w28b-admit-logz/bin/w28b-correlate.py` parses `prepared`, `request_begin`, `stream`, `snapshot`, `text_activity`, `span`, `epoch` — but **never `admit`**. The captures contain 72 `admit` records (4 per round × 18) that disagree with `prepared`: `admit.session` is 1–4 where `prepared.session` is 0 everywhere; `admit.overtake_budget` is 0 for the 40 live-deck admits (scanA 24, scanC 16) and **4** for the 32 key-absent-variant admits (scanB1 16, scanB2 16); `admit.queue_ns` is populated where `prepared.queue_ns` is 0. W28-B REPORT §2/§3 therefore reports `overtake_budget: 0` for the variant deck and leaves open *"key absent ⇒ budget 0"* vs *"budget 4 but head-skip never fires"* — its own captures answer it: **absent ⇒ 4** (W27-A's `configuration.c:291` reading). `admit.overtakes` reads 0 in 72/72, so the behavioural conclusion (no head-skip, FIFO rows) stands; only the *"indistinguishable from outside"* wording and the missing field mapping are wrong. W29-A's current §7 already uses the admit values (0 live / 4 variant) and is correct. | filed: investigation `f6428f67-19b9-46dc-94d6-a00382d08b6b` (category `code-review`) |
| **D3** | cosmetic | W28-B REPORT §2 cites "`records/w5/w28b-admit-map.md` … map sha256_16 `b0ed3ef33b0943f0`" — `b0ed3ef33b0943f0…` is the hash of `w28b-admit-map.**json**`; the `.md` is `0901726d8e54e710…`. Both verified by re-running the correlator; DETERMINISM-BOUNDARY's current revision labels the two correctly. | noted, no separate investigation |
| **D4** | cosmetic | The task's fact list names `w26a-armd/records/w26a-pairing.json` etc. — the path exists; nothing in the W26-A lane is internally inconsistent (12 cells / 4 differ / rule-4 OK 31 / the four `max|Δv|` values all reproduce). The only wrong number is the hash W29-A quotes for it. | covered by D1 |

Nothing else in the six lanes disagreed with its raw data: every recomputable count, fingerprint set,
repertoire, pairwise fraction and hash checked above matched to the digit. Two earlier-session notes
were retired rather than repeated because the current W29-A revision no longer contains the cited
strings (a `5.4` section reference and a `0.6937` figure): W28-C has no §5.4 (its packer pin is
documented in §1 and §5) and `0.6937` is now absent from the doc — recorded here for the record,
nothing to fix.

## 4. Record

* `w29c-verify/REPORT.md` (this file)
* `w29c-verify/records/w29c-verification-20261217.json` — 20 checks, 4 discrepancies (2 filed),
  67 artifact hashes (48 repo artifacts + 19 scratch re-run products)

The full artifact hash list lives in the JSON; the repo-artifact subset is:

| sha256 | artifact |
|---|---|
| `d71090b845d085582a8556bd1cec81e5a632219fa13c37720bee831fc8c669ac` | tools/c2/refbase-20261215/w28c-fair-share/REPORT.md |
| `4f94f96ed9ae1c54b2cdeb2519b7575d1014c8eafc9dabf2d724b8b3bb02b662` | tools/c2/refbase-20261215/w28c-fair-share/work/fairsim.cc |
| `e196eada4f9da980383f4f4c2c0348dd89455e6701dd31094015fbdd993d0f3e` | tools/c2/refbase-20261215/w28c-fair-share/work/build.sh |
| `99256f7c187412b1cf219f044471186257c89939a68ed5b681a0f8882697508f` | tools/c2/refbase-20261215/w28c-fair-share/work/fairsim |
| `75f0f1dd65d809b945f5ec5221789bd7ad26c1564511a4a301b7a099b4de525b` | tools/c2/refbase-20261215/w28c-fair-share/work/packing_ref.c |
| `2664f17756d6b91c0f182491ac013158e21860039c3eda3533978d4d492fc9da` | tools/c2/refbase-20261215/w28c-fair-share/work/packing_proposed.c |
| `96eec32160f177c2f4f732095e665b396754dea4c1f9c5861b437ee5e7781fd3` | tools/c2/refbase-20261215/w28c-fair-share/work/packing_variant_b.c |
| `a38d5456a5903a7554f8247b71234b1a0488161c6420863f43b7f984023f2958` | tools/c2/refbase-20261215/w28c-fair-share/patch/packing.c.patch |
| `3c27b28a31b786b032f5f7ccbff3f093c9ec166fddb4455906e9ab1324e271c4` | tools/c2/refbase-20261215/w28c-fair-share/patch/packing_variant_b.c.patch |
| `804ad5de3a29b0352a45d9fe6b60128f71f1f1a17d5ada4fcf8c3f92b1abf4bc` | tools/c2/refbase-20261215/w28c-fair-share/bin/mkrecords.py |
| `24b7c534d0b4e3aa551e3ff476e9f83e63d64858b6d2b247bd0bf294f511b5d4` | tools/c2/refbase-20261215/w28c-fair-share/tests/fairsim-output.txt |
| `c2eb4cd19a6c890cbbf717d5932506d046c57e617df3c18476e810ecf2cee50e` | tools/c2/refbase-20261215/w28c-fair-share/tests/w25c-suite-with-reference-packing.txt |
| `7e891359db7ecdc56d84a8cce686cd0386fa25612004ef88630ff4bf4e9768a8` | tools/c2/refbase-20261215/w28c-fair-share/tests/w25c-suite-with-proposed-packing.txt |
| `a8b0fad9b8cbbe72f85e537e6516f44594244a52152724fecf99ece374ca7524` | tools/c2/refbase-20261215/w28c-fair-share/tests/w25c-suite-with-variant-b-packing.txt |
| `139d4a597355ddffc0ea7b281fcf641a09249ef6fa1eb43c4fbe1af6a3ce15d5` | tools/c2/refbase-20261215/w28c-fair-share/records/w28c-fairsim-20261217T063248Z.json |
| `038811a6a8f48225b4a1b64318554c525bb584441196fa87c937844a238277e5` | tools/c2/refbase-20261215/w25c-abi-v1-surface/tests/source-pins.sha256 |
| `ec6f790907a337fcb8e14d5c19a8b7073242d95d3c9a81d8939134b84bc66642` | tools/c2/refbase-20261215/w28b-admit-logz/PLAN.md |
| `ee8c7b4734706f3ef00bebba0d6fbad14f4fd4563d301efc4023413022b5acfc` | tools/c2/refbase-20261215/w28b-admit-logz/REPORT.md |
| `54250c50fce65779d2238277798216d9fd8b6688a1b72270e2b5d413a884cc43` | tools/c2/refbase-20261215/w28b-admit-logz/bin/w28b-correlate.py |
| `b0ed3ef33b0943f0f8d5d3eb82cf5d80406e6ab157717acaacd5fd504ce564b9` | tools/c2/refbase-20261215/w28b-admit-logz/records/w5/w28b-admit-map.json |
| `0901726d8e54e71092cded75014feef80b8691094709cebd4f4a1d5744569a48` | tools/c2/refbase-20261215/w28b-admit-logz/records/w5/w28b-admit-map.md |
| `d5af06ae410e0a91c8e32ca9a81eedee420268dc143bbf4e61ce6aa2a4a580b1` | tools/c2/refbase-20261215/w28b-admit-logz/records/w5/w28b-verdict.json |
| `a0f5b344b3d3a64abf6addd435b960c4033fbfa26974d7efc626c3080bac0e16` | tools/c2/refbase-20261215/w28b-admit-logz/records/w28b-admit-map.json |
| `a54b7afb3ac1639b04bbc6c66747ae5c4cdf20a2b2677951156e1e1401b5c825` | tools/c2/refbase-20261215/w28b-admit-logz/work/stage/w28b-noovertake-deck.json |
| `e20102cfbb11898bcae0de746f15dc1ddebbead1c210cfe270f5abc06dc0ffd5` | tools/c2/refbase-20261215/w27b-ordered-submit/PLAN.md |
| `0325da707e2f2a2bcd2389e0335b5e23ce2bdfc795284af105256d8c00bac079` | tools/c2/refbase-20261215/w27b-ordered-submit/records/w27b-verdict-20261217.json |
| `e85a55e41dce55c169a8b905e21d6019ab7147c034e635bbc39c738bae484515` | tools/c2/refbase-20261215/w27b-ordered-submit/records/w27b-family-map.json |
| `70c2999d1fbd4689c57129b7eb138c0c3330baf544ddb1957e0bbfa007a9a848` | tools/c2/refbase-20261215/w27b-ordered-submit/records/w27b-fp-table-A.json |
| `8c9c518ebeb3e96e6aceda53c7167edaf0561de6c1b9936c8c0e77e962774067` | tools/c2/refbase-20261215/w27b-ordered-submit/records/w27b-fp-table-B250.json |
| `199a694002040d8c3a4d1579842bac607f9f6174ebc4867c3eba54bf6e218742` | tools/c2/refbase-20261215/w27b-ordered-submit/records/w27b-fp-table-B1000.json |
| `078cc201ecdc9e75f21d4604141cdaedac5e84847d9a9c3759fc75dd973f5532` | tools/c2/refbase-20261215/w27b-ordered-submit/records/w27b-fp-table-BEG.json |
| `b2d27c33e579f17c514bfc4c40796886825db3635d5a8c9a5fe7ea621da0db38` | tools/c2/refbase-20261215/w27b-ordered-submit/records/w27b-fp-table-C8192.json |
| `46d72f310cb7c52cd68711ea39b163972fd3dfe141a522d4e780f3c7138affbc` | tools/c2/refbase-20261215/w27b-ordered-submit/work/w27b-prefill8192-deck.json |
| `f0e4c47a24854589e97ef82b42b6283f9a6ef78842090cab2ac5b9bb2c0ec13e` | tools/c2/refbase-20261215/w27a-packing-order/REPORT.md |
| `bb92e693b38b2445f73421af9baaa58a0bb16dc959bc34304dbb4ab36fbfa4d6` | tools/c2/refbase-20261215/w27a-packing-order/records/k-table.json |
| `490c8599f117d50a4452cde4f8e1f9e51022d6abf12d1ee63c534212e6b44d99` | tools/c2/refbase-20261215/w27a-packing-order/records/packprobe-all-cursors.txt |
| `1f4b5aabba35308465560bfe185971d2a8fb454767be6c2d9eceeb8f5dd39665` | tools/c2/refbase-20261215/w27a-packing-order/work/packprobe.c |
| `8b9f180244ef8c490f91c4c651db49577a19a6c573d3b5a8b48ddb49b1f365bd` | tools/c2/refbase-20261215/w27a-packing-order/work/packprobe |
| `61769ac2531f3ae929dc68624a8f5a0820dc4893582a7975aa49d0e75963e015` | tools/c2/refbase-20261215/w26a-armd/REPORT.md |
| `638eb9f5b5b9358a169847658056ea283d658a6bf0a3378566754a1c298ad027` | tools/c2/refbase-20261215/w26a-armd/records/w26a-pairing.json |
| `2599493e9b8fef9279a865f106e3caacac46cf8e3145a17bd991f62b5d26a7a3` | tools/c2/refbase-20261215/w26a-armd/records/w26a-verdict-summary.json |
| `f972d5983f1cb018af577001e3b49c802034aa7c267b49a3b29624293973f249` | tools/c2/refbase-20261215/w25a-alignment/records/w25a-alignment-verdict-20261217.json |
| `0b96734385488d8fc7e0a0aa7166b0d8b9270e91e8481ba7a65c2358383456be` | tools/c2/refbase-20261215/w25a-alignment/records/w25a-round-fingerprints.json |
| `ad7253fb55e803e1fec268ddcf33f06eb1919f40e6902aa402fa35f7807be0a5` | tools/c2/refbase-20261215/w25a-alignment/records/w25a-fp-table-a4.json |
| `ad10a7f141515d459d5485e3f2c2a67c7780836c6245d213d909840abc5d0d8a` | tools/c2/refbase-20261215/w22a-exact-bisect/records/w22a-fp-table-rows4.json |
| `bcfb314822ba2577df23eec17a2ba5259ff60c72e9997dec1c1151b213f9ba2f` | tools/c2/refbase-20261215/w22a-exact-bisect/records/w22a-fp-table-rows1.json |
| `92a89e3e8109ff625f92a6b78cbbe250696a930112d27e48ecd7800dc88df091` | SHA256SUMS |
| `c98c57d0a1a3de7b5fce3d6123ca6bd1df68967abbbca279a216d766a5b3bebd` | docs/DETERMINISM-BOUNDARY-20261217.md |

Scratch re-run products (19, all hashes re-verified against the files on disk) are listed in the JSON:
the recompiled `fairsim` (99256f7c… at `/tmp/w29c-20261217T063759Z` and `/tmp/w29c-build2`), the six
`-O1`/`-O2` suite binaries (`/tmp/rb_*_{O1,O2}`: 7173d87b / 35727301 / 462fb359 / 63e899c1 / de335557 /
5a46fcc4), the two fairsim stdout captures (24b7c534…), the regenerated record (c138fb41…), the
independent `kverify` source+binary (e4a8b486… / c97caf6a…), the W28-B correlator rerun
(b0ed3ef3… / 0901726d…), the packprobe rerun (490c8599…), and the two patched copies
(2664f177… / 96eec321…).

---

## Friction

**Unclear directions**
1. `w29c-verify/REPORT.md` + `records/w29c-verification-20261217.json` — relative to what was unstated
   (the repo root here; `tools/c2/<campaign>-<date>/` is the AGENTS.md convention, which the task's
   plain `w29c-verify/` breaks). I used the task's literal path at the repo root.
2. "No git commit" (task) vs AGENTS.md "Always git commit after file changes" — the task wins, so the
   new files are uncommitted; say the word and they can be committed.
3. Task item 2(d) ("cross-check W28-C's 4×1026 cell Σ=4104 against W22-A raw? … just note") could only
   be a structure/arithmetic check; whether that is the intent is ambiguous, and it is the only item
   where the cited lane holds no pack plan.

**Surprising defaults**
1. `cp -a` between two paths on this tree fails with "preserving permissions … Operation not
   supported" (NFS) and aborts under `set -e`; `cp -r` is needed. Nothing warns you.
2. W28-B's `records/` holds two windows and both `w28b-admit-map.json` (old) and `records/w5/…` exist;
   the task's "sha16 b0ed3ef33b0943f0" belongs to `w5/w28b-admit-map.**json**`, which the W28-B report
   cites as the `.md`. Easy to verify the wrong file.
3. W27-B keeps two byte-identical round trees (`records/casper-rounds/<arm>/x4_*.json` and
   `records/rounds-by-depth/<arm>/<depth>/x4_*.json`); naive path mapping between them yields "all
   files differ" false alarms.

**Missing tooling**
1. No `admit` parsing in `bin/w28b-correlate.py` (D2) — the single richest determinism field
   (`session`, `overtake_budget`, `overtakes`, `prepare_ns`, `queue_ns`) sits unread in every capture.
2. No verifier that the docs' §8-style pin tables match `SHA256SUMS`; the D1 class of error (a hash
   quoted that matches no file) is only caught by hand. A `check-doc-pins` script over
   `docs/DETERMINISM-BOUNDARY-*.md` would cost ~20 lines.
3. `gate/derive.py` covers only registered campaigns, so the `w2*` refbase lanes have no gate at all —
   their REPORT/records are the artifact (as W28-C itself notes) and nothing binds a report to them.

## Pre-existing findings (max 5)

1. **D2** — `w28b-correlate.py` ignores `admit` records; W28-B §2/§3 mis-states the variant deck's
   `overtake_budget` as 0 when its own captures say 4. Filed `f6428f67-19b9-46dc-94d6-a00382d08b6b`.
2. **D1** — wrong sha256 for `w26a-armd/records/w26a-pairing.json` in
   `docs/DETERMINISM-BOUNDARY-20261217.md` §8. Filed `81af7e4a-aac6-4cbe-97e8-37f3828af115`.
3. **D3** — W28-B REPORT §2 attributes the correlator JSON's hash to the `.md` file (cosmetic).
4. All 24 `.jsonl` captures under `w28b-admit-logz/records` are **exactly 19275 bytes** each while
   every file hashes distinctly (36 unique hashes across the 18 `.jsonl` + 18 `.stream` files in
   `records/w5`, 18 more under `records/`). Not an error — determinism predicts identical record
   content, and the identical 4×1025 grant shape explains it — but a fixed byte size across every
   capture is worth one look by whoever owns the capture tool (`logz/` side) in case the captures are
   truncated at a buffer boundary rather than at end-of-round.
5. W22-A's 4×1026 cell is documented as deviating in two sessions per round while the single-epoch
   model predicts one (W27-A §2.3 open discrepancy, restated in DETERMINISM-BOUNDARY §7); my
   reconstruction of the fingerprint table is consistent with that statement but adds no new evidence.
