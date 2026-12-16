# W16-A (implement-qwen4) — Port A fp8 KV reader, first device execution (decode / multi-step) — casper GPU 1

Date 2026-12-16. Workdir `tools/c2/refbase-20261215/w16a-porta-reader-window/`. No git commit (controller commits).
Executed the battery pre-registered in `w15c-porta-fixed/PLAN.md` (sha256 `60f9fbc3…930626`, unchanged).
Machine-readable record: `records/w16a-record.json`; artifact shas `records/ARTIFACT-SHAS.txt`.

## Verdict (one line)

**The fp8 KV reader executed on device for the first time and it does NOT read foreign memory** — all
562 captured rows (281 fp8 + 281 f16) finite, pad sentinel correct everywhere, anchor bit-identical,
determinism exact. **But the pre-registered reader-works pattern (rule 3) is REFUTED**: 11 top-1 flips
vs f16 at cache-read positions, one of them (CTOK@10, f16 margin 0.7603 ≥ 0.5) in the
**defect-evidence** band. Per plan rule 5: finite-but-divergent → escalate to the L2 content lane with
the numbers. Claim: tested (device, casper GPU 1, sequence control plane, positions 0..255, draft0).

## Prep / tree

- `assemble_tree.py --verify` rc=0; L0 gate re-run on the fixed tree: **PASS (0 errors, 4 ok)**
  (`3833856==48*79872`, `87719936==83886080+3833856`, `83886080==83886080`, `planes 8==kv_heads`).
- Staging: fp8 pkg = `cp -al` of W14-A's casper pkg (72/72 pkg-relevant files sha-match the venus
  fixed tree via transferred manifest); hooks `517106bb…571f` / `f401b0b2…a6d53`, model.json
  `1832d2e3…c6c55` (capture_id 31, width 200064), sequence.loom `f3bbd3ab…d27` — re-hashed
  post-transfer. f16 partner in place at `/home/austinsr/wt/w13a-sequence/pkg-f16` (hooks_mix
  `cee64e4a…583a` = pristine f16-consistent value; never written). GGUF `e6427665…f3cd3`
  (17,629,760,736 B) hash-verified on read-back, hardlinked in both pkgs. Production program files
  backed up first (`backup-prod/SHA256SUMS`, 5/5 OK); `/opt/loom` never written.
- Service: production stopped (8402/8405 verified free), lane on :8405 (`--pool_backing=elastic
  --memory_bytes=32256mib`), PID in `records/my.pid`, killed by PID only. Four decks registered via
  `POST /v1/models/register` (fp8, f16, fp8-cap99, f16-cap99), all co-resident, READY ≤10 s each;
  capture_width trap avoided (200064 kept; first probe returned a real 800256 B row).

## Battery A–D (as executed; every capture = 800256 B = 200064 f32, shape asserted)

Design note: the plan's B/C do not pin token ids or the append pattern, so I fixed them before the run
and both trees got identical inputs: B = 8-token prompt `[371,151451,149879,151194,149884,149876,
152652,149879]` ("The capital of France is the city of", row@7) + single-token appends of 150720 at
positions 8..12; BTOK = same 8 tokens one-per-request at positions 0..7 (each position ≥1 its own
span → cache read); CCHUNK = 256-token text in 64-token page chunks at positions 0/64/128/192; CTOK =
same 256 tokens one-per-request at positions 0..255 (pages crossed at 64/128/192); D = repeat of B.
Harness `w16a_battery.py` (`02cad66e…ef9ce`); 0 errors, 0 retries, 590 captures.

| battery | rows | top-1 flips vs f16 | max KL(fp8‖f16) | max\|Δlogit\| | min top-5 overlap |
|---|---|---|---|---|---|
| A (4-tok anchor) | 1 | 0 (bit-identical) | 0.0000 | 0.000 | 5 |
| B (pos 7..12) | 6 | 0 | 0.0175 | 1.608 | 4 |
| BTOK (pos 0..7) | 8 | 0 | 0.0014 | 0.817 | 5 |
| CCHUNK (63/127/191/255) | 4 | 0 | 0.0082 | 1.526 | 5 |
| CTOK (pos 0..255) | 256 | **11** | 0.2180 | 8.349 (@209) | 3 |
| D (repeat B) | 6 | — | — | — | sha-identical to B, 6/6 |

- **A**: fp8 sha256 `167124a8b6adbfb47ae7b2d887315e455374c42972ef39fe8ef2c6ce39bc93aa` == the
  W13-A/W14-A anchor, and f16 also reproduces it → rule 2 (window invalid) NOT fired.
- **Finiteness**: 0 NaN, 0 ±inf in any body, pad = −inf×6 on every row of both trees → rule 1
  (foreign-memory REJECT) NOT fired.
- **Determinism (D)**: rule 4 HOLDS — all 6 positions sha-identical to B.
- **Flips (all 11 in CTOK)**: 5 inconclusive-near-tie (f16 margin <0.05: pos 4, 62, 92, 147, 166),
  5 recorded mid-band (pos 9, 11, 55, 93, 153), **1 defect-evidence**: pos 10.
- **CTOK@10 detail**: f16 top-1 34325 (logit 20.0917, margin 0.7603); fp8 top-1 95453 (19.6741,
  margin 0.0804); same top-5 set {95453, 34325, 12, 62743, 143439}, top-2 re-ranked; max|Δlogit|
  1.181, KL 0.0513. The 95453-vs-34325 gap is −0.76 in f16 and +0.08 in fp8 — a ~0.26 logit shift
  reordered the top two. Full tables: `records/w16a-flip-top5.json`.

## f16 comparison + cap-99 bracket (plan's optional extension fired: finite-but-anomalous position)

Visit-0 tensor rows (capture_id 99, width 200064) captured at positions 9..12 on both trees
(`rows-99/`, 8 rows). Bracket, identical at every position 9..12:
- **Bit-identical**: xn, q, k, v, r, gate, small, q/k/v/r prep, row tail — every tensor up to the
  attention output. Reader *inputs* are tree-equal.
- **First divergence**: `ab` post-attn (attn_tile output, incl. KV append): max|Δ| 0.026 (pos 9),
  0.048 (pos 10), 0.071 (pos 11), 0.030 (pos 12) — exactly where the cached e4m3 K/V are read.
- **Propagation**: ob / cur post_attn / norm_ffn / router / experts / post_ffn diverge; amplification
  at pos 10 (y experts Δ 0.415, cur post_ffn Δ 0.620) — the flip position. 0 NaN anywhere.
- Reading: the signature is "reader executes on the quantized cache" (bounded, finite, deterministic,
  inputs equal), not "reader reads foreign memory". Whether the amplified divergence at pos 10 is a
  defect or expected e4m3 noise is the L2 lane's adjudication; the pre-registered band calls it
  defect evidence, and that is the recorded verdict.
## Restore receipt

- Lane killed by PID (`kill 2650603` from `records/my.pid`; no pkill); verified: no loom-serve
  processes, 8402/8405 free.
- `sudo -n systemctl start loom-serve-gfx12` → active; pins re-hashed after restore:
  `534f6e73…251bbb` llm.loom, `00c66e64…8607` model.json, `3a111c8a…e4d54` prepare.loom,
  `ab5de9d3…dbed` deck json — all exact.
- `/v1/models`: `inkling-4x192k-agent text ready ctx 196608`; real completion: chat "Say ok"
  max_tokens 2048 reasoning low → `finish_reason stop`, content `ok`, completion_tokens 91.

## What this window does not prove

Positions ≤255 only (≥8k depth is the L2 content lane); chat path unregistrable on this binary
(W13-A), no production-tree claim; no golden dequant equality (L1/L2); GGUF pairing by hash only;
flip-vs-noise adjudication at CTOK@10 left to L2 with the numbers above.

## Friction

Unclear directions: PLAN.md's row-size arithmetic is internally inconsistent ("800256 B = 4 × 200064
f32"; 800256 B is actually ONE row of 200064 f32 — the anchor file parses only that way), and B/C do
not pin the prompt ids or append pattern; I fixed both before running (recorded above). Rule-3's
"positions ≥ 1 in B and C" does not say which rows are cache-reads (within-first-span rows 7/63 are
not); I classified by span semantics and recorded the classification.
Surprising defaults: four 17.6-GB-parameter decks co-resided on one 32-GiB elastic pool with no
refusal (parameters lazily reserved, 16.4 GB each, no eviction) — I expected to serialize the trees
with restarts. `POST /v1/models/unregister` wants `{"model": name}`; `{"id": …}`/`{"name": …}` are
rejected ("model control accepts only a model selector").
Missing tooling: none (W14-A's analyze_row.py column map made the cap-99 bracket immediate).

## Pre-existing findings (max 5)

1. fp8-vs-f16 decode divergence grows in the per-token (one-span-per-position) regime: KL up to
   0.218, max|Δlogit| 8.35 at 256 tokens, with confident-position top-1 flips — L2 should bracket the
   e4m3 dequant path against a golden reference (the W2-D L1 object).
2. CTOK@10 shows quantization noise amplifying through residual+experts (post_ffn Δ 0.62 from an
   attn-output Δ of 0.048) — the amplification factor, not the read itself, flips a 0.76-margin top-1.
3. `assemble_tree.py --verify` is silent on success (rc=0 only) — indistinguishable from a verify
   that did not run; a one-line PASS receipt would help audits.
4. Production's ExecStart lives in a drop-in (`10-variant.conf`, deck `ab5de9d3…`), not the unit
   file; `systemctl cat` alone misrepresents what `systemctl start` runs.
5. W14-A's pkg was already byte-identical to the fixed tree (72/72) — future windows can stage from
   it directly, but the identity only proved out via a transferred manifest; a shared pin file would
   make that a one-command check.

---

## Correction, 2026-12-17 (added by W19-B; the text above is unchanged)

W17-D re-derived this report's headline table from the raw row dumps and found that **the two
headline figures do not belong to the same row, and the max-KL row's bytes were not retained**.
Nothing above is edited; this block states what the committed record actually supports.

From `tools/c2/refbase-20261215/w17d-fp8-kv-quality/REPORT.md` §2, check C1 (`:70-74`), which
recomputed every field on the 44 rows that are on disk (A 1, B 6, BTOK 8, CCHUNK 4, CTOK 19, D 6) and
agrees with `records/w16a-analysis.json` on **all 44 pairs, 0 field-level mismatches**:

> The CTOK column exposes a documentation defect (see Pre-existing findings): W16-A keeps 19 of the
> 256 CTOK rows on disk. The max-\|Δlogit\| row (pos 209) **is** on disk; the max-KL row (pos 16,
> KL 0.217996, top-1 agrees, f16 margin 1.7035 → fp8 margin 1.1962, max \|Δlogit\| 4.977) **is not**,
> so the headline 0.2180 exists only in the json.

(pipes escaped as in the source; the blockquote is otherwise verbatim. Re-verified 2026-12-17:
`rows-fp8/` holds 44 files, 19 of them CTOK.)

and the same check's recomputed CTOK row of the table (`:67`): `19 of 256` rows on disk,
`11 / 11` flips, **`0.051319 / 0.217996`** max KL (recomputed / published), `8.3494 / 8.3494`
max |Δlogit|.

From the same report's check C5 (`:110-117`), on the row that *is* on disk:

> … the record's own worst case is instructive — at **CTOK pos 209** the 8.349 logit shift sits on
> token 93306, whose probability is **2.8e-13** under f16 (4.8e-17 under fp8), while the top-1 token
> carries p = 0.9936 and its own margin 7.0438; that row's KL is only **0.003159** (recomputed,
> matches the json to 3e-16). Flips: 11 of 44 rows; exactly 1 unflipped row had a shift on the f16
> top-1 token larger than its own margin.

What this changes and what it does not:

- **Unchanged:** the 11 top-1 flips are recomputed 11/11, the anchor is bit-identical, determinism
  holds, and the CTOK@10 defect-evidence classification (f16 margin 0.7603, fp8 margin 0.0804) stands.
  Rule 5's escalation to the L2 content lane stands on those, not on the KL figure.
- **Changed:** the verdict table's `max KL` and `max |Δlogit|` columns must be read as **two different
  rows**. The largest KL available on disk is 0.051319 (pos 209 is not the max-KL row); 0.217996 is a
  json-only value whose row bytes were not kept. The largest |Δlogit| on disk (8.3494, pos 209) sits
  on a token with p_f16 = 2.8e-13, i.e. a tail token, and that row's KL is 0.003159.
- **Why |Δlogit| is a poor headline at all** (C5): over the 39 rows with KL > 0,
  `√(2·KL)/sd(Δlogit)` runs 0.057…1.231 (median 0.496), because the unweighted vocabulary variance is
  dominated by tail tokens. A row quoting this table should quote KL (or both, with their positions),
  never |Δlogit| alone.

The dedupe-relevant filing is `lean-kernel:docs/50-OPEN-ITEMS.md` rows 220-221 (row 221 is this
provenance defect). W17-D's own finding 1 (`REPORT.md:229-232`) is the source text.
