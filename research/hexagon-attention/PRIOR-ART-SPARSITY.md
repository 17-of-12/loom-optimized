# PRIOR-ART-SPARSITY — can published evidence calibrate `f_cert(1e-2) >= 0.5`?

Scope: all-web. The question is whether the pre-registered kill in
`lean-kernel/docs/56-CERTIFIED-ATTENTION-CONTRACT.md` §5 — *"`f_cert(1e-2) < 0.5` at 33k for the
best bound/block size -> stop"* — is a bar that a real model can plausibly clear, and what eps /
block-size grid the falsifier should report. Every number below was read back from the cited page
on 2026-12-14 (arXiv HTML or `abs` page, or `raw.githubusercontent.com`), not from memory. Where a
source does not report something, the entry says **not reported** rather than approximating.

Three sources are load-bearing, and they say three different things:

| source | what it measures | sparsity at eps = 1e-2 (omitted-mass tolerance) |
|---|---|---|
| QUEST (arXiv 2406.10774) | **budget** sparsity (top-k pages), no certificate, no eps | not reported as a mass fraction; lossless at 1/6–1/10 of KV, and >= 90 % per-layer by a +0.01-ppl criterion |
| TV top-k theory (arXiv 2512.07647) | **oracle + certificate**, eps = TV = omitted mass exactly | oracle `f = 0.53–0.60` on BERT at n <= 512; **`f = 0.092`** on its own Gaussian long-context model; the deterministic certifying selector passes **0 %** of real queries |
| jonsmirl/ssa (github) | **certified** block and coordinate readers on a real LLM head | `f_cert = 0.0000` with block ball caps at 64-key blocks (0/32 queries, eta = 0.10 *and* 0.01); `f_cert = 0.283` only with 32-of-64-coordinate key probing |

The single most important reading: **the published evidence does not measure `f_cert` at 33k at
all.** The largest real-model certified measurement found anywhere is one Qwen2.5-0.5B head at 8,192
tokens. Every long-context sparsity claim in the literature is either an oracle count or an
accuracy-loss budget, never a certified skip fraction.

---

## 1. QUEST — arXiv 2406.10774 (MIT HAN Lab), *Quest: Query-Aware Sparsity for Efficient Long-Context LLM Inference*

`https://arxiv.org/abs/2406.10774` · full text `https://arxiv.org/html/2406.10774v2`

### 1.1 Mechanism (this is the "box" bound our contract calls QUEST-style)

- Page granularity, and the summary is **per-channel min/max of the keys in the page**:
  *"For each page, Quest utilizes maximum and minimum values of each feature dimension of the Key
  vector as the metadata to represent token information"* (§1).
- The page score is the box upper bound: `U_i = max(Q_i m_i, Q_i M_i)`, summed over channels:
  *"we get the upper bound of attention weights across all Key vectors on this page"* (§3.4).
  This is exactly the per-dimension min/max box in `docs/56` §5.
- Top-K pages are kept, `K` a free hyper-parameter: *"K is a preset constant (e.g. 128, 256)"* (§1).

### 1.2 Block (page) size

- **16 keys per page**, and 16 is the value used in its reported kernel/latency experiments: *"we compare
  Quest's approximate attention with the original attention of FlashInfer ... with a 16 page size"*
  (§4.3.1, "Approximate attention").
- The cost model is stated explicitly (§3.5): metadata load is `2M*L/S`, so total KV traffic is
  `1/S + K/PageNum` of dense. At S = 16 the summary itself is 1/8 of the KV bytes.

### 1.3 What sparsity it actually reports

| claim | number | where |
|---|---|---|
| per-layer query-aware sparsity, LongChat-7B, criterion = *"eliminating KV cache tokens while making sure the perplexity on PG19 increases less than 0.01"* | *"For the first two layers, the sparsity is below 10 %, while for the rest of the layers, the sparsity is larger than 90 %"* | Fig. 3 caption (§3.3) |
| LongBench lossless sparsity, 6 datasets (NarrativeQA, HotpotQA, Qasper, TriviaQA, GovReport, MultiFieldQA) | *"lossless performance ... with KV cache sparsity of 1/6, 1/6, 1/5, 1/10, 1/5, and 1/6"* — i.e. **keeps 10–20 %, skips 80–90 %**. (Their word "sparsity" denotes the *retained* budget ratio: the same paragraph's other anchor is *"Quest with a budget of 1K tokens can achieve comparable performance"*.) | §4.2.3, last paragraph |
| PG19, 32k context, LongChat-7b-v1.5-32k | token budget 4096 = *"approximately 1/8 of the total token length"*, ppl *"closely matches the oracle baseline"* -> **skips 87.5 %** | §4.2.1, Fig. 6 |
| passkey retrieval, **10k** context, LongChat-7b-v1.5-32k | accuracy 65 % / 99 % / 99 % / 99 % / 100 % at budgets 32 / 64 / 128 / 256 / 512 tokens -> 99 % at 64 tokens = **0.64 % kept, 99.4 % skipped** | Table 1 (i) |
| passkey retrieval, **100k** context, Yarn-Llama-2-7b-128k | 88 % / 92 % / 96 % / 100 % / 100 % at 256 / 512 / 1024 / 2048 / 4096 tokens -> lossless at 2048 = **2 % kept, 98 % skipped** | Table 1 (ii) |
| first two layers | Quest *excluded* from layers 0–1 in every experiment, because sparsity there is < 10 % | §3.3, §4.1 |

### 1.4 Attention mass captured at k pages — **not reported**

Fig. 4 is the only page-quality metric, and it is a **set recall, not a mass fraction**: *"Recall
rate is the ratio of tokens selected by different attention methods to tokens selected by the full
attention in each round of decoding"*, measured over *"tokens with Top-10 attention scores"* (§3.3,
Fig. 4). QUEST never defines an omitted-mass tolerance and never reports `sum_{kept} a_i` (searched the full
text for a mass/coverage bound: absent). **Inferred, not quoted:** the page score is used only as a
*ranking*, and nothing in the paper applies it as a bound on the discarded softmax mass of the
pages that were not selected.

**So QUEST cannot calibrate `f_cert(eps)` at all.** What it establishes is that 80–90 % of KV can be
dropped at *ppl +0.01 / LongBench-lossless* granularity on 7B models, with 16-token pages, on
PG19/passkey/LongBench. It is a budget-sparsity result, and its own Fig. 3 says the first two layers
are the exception.

### 1.5 Speedups (and the abstract/body disagreement)

- §4.3.1, Fig. 9: *"At sequence length 32K with token budget 2048, Quest speeds up self-attention by
  7.03×."*
- §4.3.2, Fig. 10: *"With sequence length 32K, token budget 2048, 4-bit weight quantization, Quest
  speedup end-to-end inference by 2.23×."*
- The current arXiv **abstract** states the opposite pairing: *"can achieve up to 2.23x
  self-attention speedup, which reduces inference latency by 7.03x."* One of the two is wrong; the
  body's Fig. 9/Fig. 10 captions are the specific, per-figure claims, and `docs/56` §1 cites the
  body's "7.03x self-attention", which agrees with Fig. 9 and not with the abstract.

---

## 2. *A Mathematical Theory of Top-k Sparse Attention via Total Variation Distance* — arXiv 2512.07647

`https://arxiv.org/abs/2512.07647` (submitted 2025-12-08) · full text `https://arxiv.org/html/2512.07647v1`

### 2.1 What it proves

1. **The tolerance *is* the quantity we care about.** Lemma 4.1 (tail–mass identity): for top-k
   truncation, `TV(P, P_hat)` *equals* the discarded softmax tail mass. So this paper's `eps` is
   numerically the same objective as `eps` in `docs/56` — omitted mass, not a proxy. Theorem 4.3 is
   the exact identity `TV(P,P_hat) = 1 - exp(-KL(P_hat || P))`.
2. **A deterministic bound from the boundary gap.** Theorem 4.5:
   `TV(P, P_hat) <= 1 / (1 + (k/(n-k)) exp(Delta_k))` with `Delta_k = s_(k) - s_(k+1)` (ordered
   logits), so a sufficient condition for `TV <= eps` is
   `Delta_k >= log((n-k)/k) + log((1-eps)/eps)` (§7.1, restated).
   Multi-gap and blockwise variants (Lemma 4.7) use several gaps instead of one.
3. **Output error factorizes.** Theorem 5.2: `||Attn - Attn_k||_2 = tau ||mu_tail - mu_head||_2`,
   `tau = TV(P,P_hat)`; Proposition 5.3: `<= tau * diam_{H,T}`; refinements via `Var_P(V)`
   (Proposition 5.4). Theorem 5.6 is the "best available certificate" (min over the available
   bounds).
4. **A closed-form Gaussian law** (§6): for iid `s_i ~ N(mu, sigma^2)`,
   **`k_eps/n ~ Phi_c(sigma + Phi^{-1}(eps))`**, `Phi_c` = complementary normal CDF.

### 2.2 Does it certify selection without scoring all keys? Only on paper, and not on real data

§7 gives `Delta_k`-Search (Algorithm 1): keys partitioned into cells with **centres `c_j` and radii
`r_j`**, unscored-cell cap `q.c_j + ||q||_2 r_j` — i.e. **the same enclosing-ball bound as `U_b` in
`docs/56` §3** — refine the worst cell until the gap condition holds.
Theorem 7.1: *"Whenever Algorithm 1 terminates, the returned set satisfies TV <= eps."*
`MC-Search` (Theorem 7.2) is the oracle variant that needs the exact ordered weights.

### 2.3 Empirical numbers

Setup (§8.1): bert-base-uncased, `output_attentions=True`, *"tokenized to average length n_bar ~ 15"*,
6048 attention distributions, `eps = 0.01`, `k` requested 16.

| statistic | value | where |
|---|---|---|
| observed truncation error at fixed k=16, eps=0.01 | TV mean 0.00782, median 0.00330, 95 % 0.0301 (so ~5 % of queries exceed eps under fixed-k) | §8.1 "Aggregate behavior" |
| **`Delta_k`-certificate pass rate** (the *selector* — the thing that decides without scoring all keys) | **1.79 %** of queries overall; **0.0 %** at every (n, eps) in Table 5 | §8.1 "Gap certificate"; Table 5 column "Gap pass (%)" |
| `MC-Search` (oracle) minimal certified k, eps = 0.01 | n=128: k=59.6 (**keeps 46.6 %, skips 53.4 %**); n=256: k=108.2 (**keeps 42.3 %, skips 57.7 %**); n=512: k=206.2 (**keeps 40.3 %, skips 59.7 %**) | Table 5 |
| their own summary of that | *"At eps = 0.01, the certified fraction k_mc/n is nearly constant (approx 0.4) across all lengths"*; *"For moderate tolerances (eps ~ 0.01–0.02), attention can be truncated to 30–40 % of keys"* | §8.6, "Results" and "Discussion" |
| **long-context, synthetic Gaussian logits `N(0,1)`** | `k_eps/n` at eps = 0.001 / 0.005 / 0.01 / 0.02 / 0.05 = **0.9818 / 0.9426 / 0.9079 / 0.8540 / 0.7409** for n = 4096, 8192, 16384 (all three lengths identical to 4 dp) | Table 6, §8.7 |
| real text beyond 512 tokens, or any LLM, or any >= 33k context | **not reported** | — |
| certified sparsity on an LLM | **not reported** (BERT-base only; GPT-class models absent) | — |

Read Table 6 plainly: **at eps = 1e-2 its own generative model allows skipping 9.2 % of the KV, not
50 %.** At eps = 0.05 it allows 25.9 %. The `f >= 0.5` regime appears in this paper only on real
BERT text at eps = 0.01 (0.53–0.60), where the logits are heavy-tailed relative to the Gaussian
idealization — the paper says so: *"reveal heavier-tailed logits than the Gaussian idealization"*
(abstract).

### 2.4 The load-bearing negative: the *certificate* fails where the *oracle* succeeds

Table 5's "Gap pass (%)" is 0.0 for all 15 (n, eps) cells, i.e. `Delta_k`-Search — the ball-cap
selector with a provable omitted-mass guarantee — certified **no query** on real BERT attention,
while the oracle `k_mc/n` was ~0.4. That is the same qualitative split jonsmirl measured on Qwen
(§3), on a different model, different bound implementation, and different tolerance definition. Two
independent codebases, same asymmetry.

---

## 3. jonsmirl/ssa — the certified-attention reference (`github.com/jonsmirl/ssa`)

`https://github.com/jonsmirl/ssa` — 362 tree entries, Python, last push 2026-09-11, self-described as
*"a working research artifact, not a production inference stack"* (`README.md`). The relevant modules
are `ssa/certified_attention.py`, `ssa/score_tail_certificate.py`, `ssa/partial_coordinate_attention.py`;
the records are `RESULTS.md` (189 KB) and `runs/*.json`.

### 3.1 Bound and block size — **ball**, not box

`ssa/certified_attention.py`:

```
63:    def __init__(self, K, V, block_size=64):
82:    def _balls(self, X):
84:        for start in range(0, len(X), self.block_size):
86:            mean = part.mean(axis=0)
88:            radius = np.linalg.norm(part - mean, axis=1).max()
138:        centers = beta * (self.key_means[:full] @ q)
139:        widths = beta * np.linalg.norm(q) * self.key_radii[:full]
144:        log_upper = np.log(b) + centers + widths + guard
```

So `U_b = log n_b + beta(q.mu_b + ||q|| r_b)` — exactly the enclosing-ball form in `docs/56` §3,
with `beta` the softmax scale. **Default block size 64**; values 64 and 32 appear in the experiments
(`ssa/score_tail_certificate.py:301` is `block_size=32`, and RESULTS.md's Qwen certificate run uses
64-key blocks). **There is no per-dimension min/max (box) variant anywhere in the repo** — the
summary family is isotropic ball, ellipsoidal/Mahalanobis (`ssa/anisotropic_bound.py:59-60`,
`ub = base + min(qn * R_iso, R_maha * ||half q||)`), Bennett, full covariance, and outlier peeling.
QUEST's box is therefore not implemented here, and **no source found in this search reports the
box-vs-ball certified-sparsity delta on real keys.** The closest published measurement is the
ellipsoid: on a Qwen-16K deep head, lossless B&B cost falls only *"100 % -> 96.6 %"* with the
ellipsoidal bound despite it being strictly tighter on *"100 % of (query,cluster) pairs"*
(RESULTS.md, "Routes to improvement", Route A). Tightening the container's *shape* bought 3.4 points,
not 50.

Stopping rule, `ssa/certified_attention.py`:

```
188:                log_mass = -np.logaddexp(0.0, log_z - log_u)     # P_omitted upper bound
```

i.e. `P_omitted <= e^{log_u} / (e^{log_z} + e^{log_u})` with **`log_z` the exact observed sum of
exponentials** — the same conservative denominator `docs/56` §3 prescribes and the proposal's
`m*exp(s_max)` gets wrong. Covariance and Bennett refinements return
`min(Bennett, worst-radius cap)` (RESULTS.md, "certified tree" section).

### 3.2 eps values it exercises

| knob | values | where |
|---|---|---|
| default `mass_tol` (ball reader) | **1e-3** | `ssa/certified_attention.py:114` |
| default `mass_tol` (score-tail reader) | **0.1** | `ssa/score_tail_certificate.py:353` |
| measured targets | **eta = 0.10 and 0.01** (and 1e-3 implied by the default) | RESULTS.md, "Geometry-routed score-tail certificate" |
| other budgets exercised | fixed 5 % block budget; 25 % value cap | RESULTS.md |

### 3.3 Measured certified sparsity on a real model — the decisive numbers

Fixture: Qwen2.5-0.5B, **layer-18, KV-head-0, 8,192-token causal prefix**, 32 queries,
`beta = 1/sqrt(64)`, **64-key blocks**, 16 tail levels (`RESULTS.md`, "Qwen-8K checkpoint";
fixture `/tmp/ssa_bennett_qwen_8192.npz`).

| bound (all admissible, zero oracle violations) | certified mass upper bound | slack (log units, see note) | certified queries |
|---|---|---|---|
| enclosing radius tree (the `docs/56` ball) | 1.000000000000 | 34.04 † | **0/32** |
| Bennett trace | 1.000000000000 | 33.42 † | 0/32 |
| Bennett covariance (exact within-node covariance, d^2 scalars/node) | 1.000000000000 | 28.03 † | 0/32 |
| peeled covariance t=4 | 0.999999999995 | 23.39 † | 0/32 |
| one residual threshold | 0.99999999999988 | 34.54 ‡ | 0/32 |
| 16-level tail profile (best) | **0.99999999999885** | **31.81 ‡** | **0/32** |

† median excess of the cap over the exact node log mass (the repo's two different statistics, quoted
separately because they are not the same quantity). ‡ the certificate's "hard margin", i.e. how far
the margin is from being nonpositive. The peeled-covariance 23.39 is the best slack any bound in the
repo achieved on this head, and it still certifies nothing.

- *"When allowed to continue to a certificate, every mode opens **6,247.25 visible keys / 98.16
  blocks** on average at both eta = 0.10 and 0.01."* -> **`f_cert(0.01) = f_cert(0.10) = 0.0000`.**
- At a nominal **10 % block budget** the plain radius tree *"opens 10.43 % of visible blocks and
  leaves 71.30 % mean / 74.50 % median actual attention mass"* — i.e. keeping 10 % of blocks keeps
  only ~29 % of the mass.
- Median cap slack on the same head, over 8,160 query/node pairs: radius 34.04 log units, Bennett
  trace 33.42, full covariance **28.03** — *"even exact within-node covariance does not make exact
  mass certification sparse on the tested raw post-RoPE Qwen geometry."*
- The authors' own diagnosis: *"the contiguous block partition plus its admissible mean/radius caps
  hides the individual-key score tail."*

### 3.4 The oracle contrast in the same run (what sparsity the workload *does* have)

- *"Exact top keys need a median **3.384 %** of visible keys to retain 90 % of true mass (249.72 mean
  keys)."* -> oracle skip fraction at 10 % omitted mass ≈ **0.966**.
- *"Exact top keys plus one exact residual maximum need a median **19.825 %**"* (1,175.91 mean keys) —
  and constructing either oracle scores all 6,247.25 keys, so neither is a router.
- Synthetic controls: a concentrated synthetic geometry certifies eta = 0.10 after **214.5 keys /
  3.84 blocks**; random and centroid-hidden-extreme controls revert to the full prefix (1,536.5 keys
  / 24.5 blocks).

### 3.5 The only positive certified-sparsity result in the repo: per-coordinate intervals, not blocks

`RESULTS.md`, "Partial-coordinate certified attention reads" (16 cached Qwen-8K layer-18/KV0 queries,
interval bounds built from unread **key-coordinate** extrema, 64 dimensions total):

| target omitted mass | coordinates probed | combined logical K/V read | certified | implied skip fraction |
|---|---:|---:|---:|---:|
| 10 % | 16/64 | 80.83 % | 16/16 | 0.192 |
| **10 %** | **32/64** | **49.71 %** | **16/16** | **0.503** |
| 10 % | 64/64 | 54.93 % | 16/16 | 0.451 |
| **1 %** | **32/64** | **71.74 %** | **16/16** | **0.283** |
| 1 % | 64/64 | 66.32 % | 16/16 | 0.337 |

Fresh multi-head GPU geometry (two WikiText-2 articles, three Qwen layers, four heads, 96 head queries
per setting; *"mean requested K/V bytes / dense"*, masked loads, **not** measured DRAM traffic):

| coordinates | mass target | requested K/V bytes | skip fraction | median sparse call vs dense BF16 |
|---|---:|---:|---:|---:|
| 32/64 | 10 % | 56.00 % | 0.440 | 8.570 ms vs 0.079 ms |
| 32/64 | 1 % | 81.25 % | **0.1875** | 9.914 ms vs 0.079 ms |
| 64/64 | 10 % | 55.14 % | 0.449 | 4.783 ms vs 0.079 ms |
| 64/64 | 1 % | 67.41 % | 0.326 | 7.429 ms vs 0.079 ms |

Two things to take from this table. (i) Even with **per-coordinate** key intervals — a strictly
stronger summary than any block ball or block box — certified skipping at a **1 %** mass tolerance is
**0.19–0.34**, not 0.5. (ii) The same implementation is **slower than dense in 192/192 timed calls**;
the certified line was closed on latency grounds, not correctness
(*"the requested byte reductions do not yield a speedup"*, README).

### 3.6 Key geometry (the reason the ball is loose)

`RESULTS.md` "The long-context / cross-architecture check": post-RoPE key **effective dimension**
8/64 (GPT-2) -> **17.6** (TinyLlama-1.1B) -> **30–39** (Qwen2.5-0.5B). Admissible exact
branch-and-bound prunes *"GPT-2 ~49 % on sharp heads, TinyLlama ~100 %, Qwen ~101 % (= synthetic)"* —
i.e. on Qwen post-RoPE keys an admissible bound prunes **nothing** (101 % of keys scored once the
split-block overhead is counted). A ball radius in d_eff ≈ 35 dimensions inflates by ~sqrt(35)
relative to the per-dimension max, which is precisely why the box matters and why 31.81 log units of
margin are missing.

---

## 4. Other published concentration measurements, and the analytic bridge

These are the "heavy hitter / attention sink" class. All of them measure something *weaker* than
`f_cert(eps)`; none defines an omitted-mass tolerance.

| source | measurement | number |
|---|---|---|
| H2O, `https://arxiv.org/abs/2306.14048` §3.1, Fig. 2(a) (OPT on WikiText-103) | fraction of attention **entries** below 1 % of the row max: *"we set the threshold as one percent of the maximum value in each row and calculate the corresponding sparsity ... the resulting attention score matrices are highly sparse, with a sparsity over 95 % in almost all layers"* | **> 95 % of entries** below 1 % of row max |
| H2O §1, §5 | KV budget at which quality is retained (OPT/LLaMA/GPT-NeoX, 4K–10K) | *"with 20 % heavy hitters"*; §3.1: *"only 5 % of the KV cache is sufficient for decoding the same output token"* |
| H2O §3.2 | structure of the concentration | *"accumulated attention scores of all the tokens in attention blocks adhere to a power-law distribution"* — heavy tail, no scale parameter reported |
| QUEST Fig. 3 (§1.3 above) | per-layer oracle sparsity at ppl +0.01 | **> 90 %** for layers >= 2, **< 10 %** for layers 0–1 |
| QUEST Table 1, §4.2–4.3 | budget sparsity at negligible accuracy loss | 87.5 % (PG19 32k), 98 % (passkey 100k), 80–90 % (LongBench) |
| jonsmirl §3.4 | oracle mass concentration, Qwen-8K L18 | **3.384 %** of keys hold 90 % of mass |
| TV paper Table 6 | Gaussian model, no certificate, no block structure | **9.2 %** skippable at eps = 1e-2 |

The spread is enormous (9 % to 97 %) because these are different quantities. The only ones that are
numerically comparable to our `eps` are jonsmirl's oracle (0.966 at eps = 0.10) and the TV paper's
oracle (0.53–0.60 at eps = 0.01 on BERT).

### 4.1 The analytic bridge: what `eps = 1e-2` and `f = 0.5` jointly require of the score distribution

This is **my computation** (not a quoted number) from the TV paper's Theorem-6 law, `f_oracle(eps) =
Phi(sigma + Phi^{-1}(eps))`, where `sigma` is the std of the attention logits **in softmax-score
units**. It reproduces their Table 6 to 4 dp for `sigma = 1` (0.9817 / 0.9425 / 0.9076 / 0.8540 /
0.7405), which validates the inversion:

```
f_oracle(eps)                 eps=0.1   eps=0.05  eps=0.01  eps=0.001  eps=1e-4
sigma = 1.0                    0.389     0.260     0.092     0.018     0.003
sigma = 1.5                    0.586     0.442     0.204     0.056     0.013
sigma = 2.0                    0.764     0.639     0.372     0.138     0.043
sigma = 2.3263 (bar)           0.852     0.752     0.500     0.222     0.082
sigma = 2.5                    0.888     0.804     0.569     0.278     0.111
sigma = 3.0                    0.957     0.912     0.750     0.464     0.236
```

Inverting, **`f_oracle(f) = 0.5` requires `eps = Phi_c(sigma)`**: sigma = 1.0 -> eps = 0.159;
1.5 -> 0.0668; 1.645 -> 0.05; 2.0 -> 0.0228; **2.326 -> 0.010**; 2.5 -> 0.0062; 3.0 -> 0.00135.

So the pre-registered gate `f_cert(1e-2) >= 0.5` is, under the only closed-form model in the
literature, **exactly the statement `sigma >= 2.33`** — and this is the *oracle* bound with zero
slack. For reference, inverting Table 5's measured BERT `k_mc/n` at eps = 0.01 gives implied
`sigma_eff` = 2.41 (n=128), 2.52 (n=256), **2.57** (n=512): real BERT text sits *just* above the bar
at n <= 512, which is consistent with its measured 0.53–0.60 and with nothing else in this document.

Reproduce: `python3 -c "from statistics import NormalDist as N; n=N(); print(n.cdf(2.3263+n.inv_cdf(1e-2)))"` -> `0.5`.

### 4.2 Why the box is unlikely to be the rescue either (derived here, not published)

`docs/56` §5 pre-commits: *"If the box dominates the ball, the geometric framing dies and QUEST-style
page selection stands alone."* On the published numbers the box cannot dominate by enough to matter,
because the deficit it must close is 20–35 **log units**:

- Published empirical shape gain: replacing the ball by the **ellipsoid** — a strictly tighter convex
  container than the ball, always admissible, verified tighter on 100 % of (query, cluster) pairs —
  cut lossless B&B cost only **100 % -> 96.6 %** on a Qwen-16K deep head (RESULTS.md, Route A). The
  best *mass* certificate in the repo (peeled covariance t=4) still needed **23.39** log units.
- **Inferred from Cauchy–Schwarz**, on this project's own dimensions: with per-dimension half-widths
  `r_i` and an enclosing radius `r >= ||r||_2`, the two radius terms are `||q|| r` (ball) and
  `sum_i |q_i| r_i` (box). For an isotropic within-block spread, `sum_i |q_i| r_i = ||q|| r sqrt(2/pi)
  = 0.798 ||q|| r`, i.e. the box buys **0.226 nats = 0.226 log units**; the absolute maximum any shape
  can buy over the ball at `d = 64` is `1/2 ln d = 2.08` nats (box = ball when the spread sits on one
  axis and `q` is one-hot on it). The measured deficit on Qwen is 23.39–34.04. **The box is at most a
  2-nat instrument against a 23-nat gap** — 10x too small even in its best case, and 100x too small
  in the isotropic case.
- Caveat, stated so the claim is not over-read: per *block* the ratio can be worse than sqrt(d) if the
  spread concentrates on a coordinate where `q_i` is small (then `sum_i|q_i|r_i -> 0`), so a
  block-selection algorithm could in principle exploit a few such blocks. That is exactly what the
  falsifier's `Delta` quantiles would show, and it is why the box should still be measured — but it
  cannot turn 0/32 into 0.5, and `docs/56` should not expect it to.

---

## 5. Verdict on the threshold, and the grid the falsifier should report

### 5.1 Is `f_cert(1e-2) >= 0.5` a reasonable bar?

**It is a reasonable bar to *state*, and it is above every measurement of the same quantity found
by this search — so the prior is FAIL, not PASS.** The honest framing is that it is currently a
*stretch/publication* bar rather than a *plausibility* bar. Three separate problems:

1. **It is set at the oracle level, not the certified level.** Published certified skip fractions on
   a real model at eps = 1e-2: **0.0000** (block ball, 64-key blocks, 0/32 queries, eta = 0.01),
   **0.19** (GPU, per-coordinate probing, 32/64 coords), **0.283** (CPU logical reads, same). No
   certified method found in this search reaches 0.5 at eps = 1e-2; the best is 0.34 (64/64 coords at
   eps = 1e-2). The 0.5 bar is 1.8–2.6× the best published certified result and ~infinitely above the
   block-summary result, which is the exact configuration `docs/56` proposes to measure.
2. **At eps = 1e-2 the oracle itself barely clears 0.5 on real text.** BERT `f = 0.53/0.58/0.60`
   (n = 128/256/512, Table 5), i.e. the gate is reached only because `sigma_eff ~ 2.5`; the paper's
   own long-context Gaussian model gives **0.092**. A pass therefore requires the model to be both
   sparse *and* to have near-zero bound slack — two conditions, of which only the first is plausible.
3. **The eps grid in `docs/56` §5 omits the only tolerance at which anything works.** 1e-1 is
   missing from `{1e-2, 1e-3, 1e-4}`. At eps = 0.10 the published certified fractions are **0.44–0.50**
   (condition on 32/64 coordinate probing) and jonsmirl's block reader still gives 0.0. Without the
   1e-1 point the falsifier cannot tell "the workload is not sparse" from "the tolerance was
   impossible" — and at 1e-1 there is at least a published operating point to compare against.

It is **not** too low to be meaningful: 0.5 is roughly where a certified block-sparse attention would
be worth a kernel (FULL-context attention is 73 % of prefill wave-instructions per token at 33k per
`docs/56` §2, so skipping half would be a real win). The problem is the opposite of the one the
dispatch anticipated: the bar is not so high that a pass would be uninformative — it is high enough
that a pass would be a *new result*, and no published artifact suggests it is reachable.

### 5.2 Recommended grid (explicit)

| dimension | recommendation | why |
|---|---|---|
| **eps** | **{1e-1, 1e-2, 1e-3, 1e-4}**, primary 1e-2 | 1e-1 added: the only tolerance where any published certified method skipped a real model (0.44–0.50). 1e-4 retained because it costs nothing on the same dump and separates "eps-limited" from "flat" (TV Table 6: f = 0.003 at sigma=1). |
| **block size** | **{16, 32, 64, 256}**, primary 64 | 16 is QUEST's deployed page size (§1.2) and the tightest summary; 64 is jonsmirl's default and its measured configuration; **256 is in `docs/56` but no source found in this search measures a 256-key block certificate** — include it to bound the trend, not to hope. 32 added because it is `score_tail_certificate.py`'s default. |
| **bound** | **both** the enclosing ball (`ssa/certified_attention.py:144` form) and the per-dimension min/max box (QUEST §3.4 form), report the better | the ball/box comparison is the stated falsifier of the geometric framing (`docs/56` §5), and **no source reports the box-vs-ball delta on real keys** — measuring it is new either way. Note §4.2: the box's best possible gain over the ball is `1/2 ln d = 2.08` nats at d=64, against the 23–34-nat deficit measured on Qwen, so measure it to *close* the question, not expecting it to pass. |
| **statistics** | `f_oracle(eps)`, `f_cert(eps)` for both bounds, **Delta = U_b - max_{k in b} s(q,k) quantiles (median, p90, in log units)**, exact `Z_obs`, and value-norm `M` quantiles | `Delta` decides and it needs no eps sweep. The requirement is `Delta >= log((1-eps)/eps) + log((n_unopened n_b)/k)`, i.e. **4.6 log units at eps = 1e-2** and **0 at eps = 0.5** (Theorem 4.5's condition, §2.1). jonsmirl's best bound is **31.81 log units short** of that — so on that head not even eps = 0.5 was certifiable. One dump yields `Delta` in minutes; a shortfall of tens of log units ends the direction before any kernel exists. |
| **reporting split** | per layer group: the 8 global visits (layers 5/11/17/23) vs the 40 SWA visits | QUEST's strongest effect is a layer split: < 10 % sparsity in layers 0–1, > 90 % after (§1.3). A single global `f` hides exactly the structure that decides a pass. |

### 5.3 Kill-criterion repair (recommended wording)

Keep the pre-registered kill, but split it into the two questions it currently conflates, because
they have different remedies:

- **K1 (sparsity).** `f_oracle(1e-2) < 0.5` at 33k, best block size -> the workload is not sparse;
  stop, and no bound engineering can save it. *Published base rate for this: BERT real text 0.53–0.60
  (marginal pass), Gaussian 0.09 (fail), Qwen-8K-L18 oracle 0.966 at eps = 0.10 (strong pass).*
- **K2 (bound slack).** `f_oracle(1e-2) >= 0.5` **and** `f_cert(1e-2) < 0.5` -> the block-summary
  bound is the bottleneck. This is the **predicted** outcome and it is not a reason to build the
  kernel; it is the finding, and its size is `Delta` in log units. *Published base rate for this:
  0/32 queries, 31.81 log units, two independent codebases (jonsmirl on Qwen, TV paper's
  Delta_k-Search at 0 % on BERT).*
- **Proceed** only if `f_cert(1e-2) >= 0.5` at some block size and some bound (ball or box); equivalently, if
  median `Delta` <= log((1-eps)/eps) ≈ 4.6 log units at eps = 1e-2 with the block-occupancy term
  included (that threshold is Theorem 4.5's condition restated, i.e. derived, not quoted).

### 5.4 What published result would predict we pass, and what would predict we fail

| predicts **PASS** | predicts **FAIL** |
|---|---|
| QUEST Fig. 3: >= 90 % per-layer sparsity at ppl +0.01 for layers >= 2 on a 7B long-context model — if Inkling's global layers look like that, `f_oracle(1e-2)` could be 0.6–0.9 | TV Table 6: the literature's own closed-form model gives **f = 0.092** at eps = 1e-2 |
| jonsmirl oracle: **3.384 %** of keys hold 90 % of Qwen-8K mass -> sparsity at eps = 0.10 is 0.966 | jonsmirl certified: **0/32 queries**, all 98.16 blocks opened, **31.81 log units** of margin missing, at exactly the configuration `docs/56` proposes |
| H2O: **> 95 %** of entries below 1 % of row max; power-law accumulated scores | jonsmirl geometry: post-RoPE effective dim **30–39** on Qwen, admissible B&B prunes **~101 %** (nothing) |
| BERT real text at eps = 0.01 needs only **k/n ≈ 0.40** (Table 5) — a heavy enough tail does clear the bar | ssa partial-coordinate: even **per-coordinate** intervals give only **0.19–0.28** at eps = 1e-2 |
| QUEST Table 1 (ii): 100k passkey lossless at **2 %** of KV | QUEST's own Fig. 3: layers 0–1 are **< 10 %** sparse — the certified fraction is layer-dependent, and 8 of 48 Inkling visits are exactly the global ones that matter |
| — | ellipsoidal (shape-tightened) bound, Qwen-16K deep head: lossless cost **100 % -> 96.6 %** although strictly tighter on **100 %** of (query, cluster) pairs (RESULTS.md, Route A) |

The pre-registration should therefore say in advance: **expect `f_oracle` in 0.3–0.9 (genuinely
unknown, worth one window) and `f_cert` in 0–0.3 (bounded above by every published certified
measurement).** A `f_cert(1e-2) >= 0.5` result would be, as far as this search can tell, the first
such number published for any real model — which is a reason to check it carefully (block/arena
geometry, `pool` launch argument, fp8 NaN codes per `docs/56` §3), not a reason to celebrate it.

---

## 6. What I could not find (verified absences)

- **No published `f_cert(eps)` on any real model at >= 33k context**, for any bound, any block size.
  Searches: the three sources above in full; arXiv API `abs:"certified" AND abs:"sparse attention"`
  (3 hits: 2609.08450 HPC-Ops Top-K — an exact-selector kernel paper with no mass sparsity numbers;
  2609.03949 VestigeKV; 2602.13804 Vashista Sparse Attention — a support-gap theorem plus
  *"stable constant-size effective support"* claimed, **no reported skip fraction**).
- **No box-vs-ball certificate comparison on real keys** in any source. QUEST uses the box but never
  certifies; jonsmirl certifies but only with a ball.
- **QUEST reports no attention-mass-captured-at-k-pages number**; its page-quality metric is top-10
  token set recall (Fig. 4).
- **No source reports the logit-spread `sigma`** that the TV paper's law needs; I could only *invert*
  Table 5 to `sigma_eff ≈ 2.4–2.6` for BERT. If the casper dump yields a per-head `sigma` (trivial,
  same dump), it predicts `f_oracle` before any certificate is computed — **this is the cheapest
  possible pre-check and nobody in the literature reports it.**

## Friction

Unclear directions: "certified-attention reference (jonsmirl/ssa)" was described as a reference for
certified attention; the repository is really a much larger and largely *negative* research record
(362 tree entries, 189 KB of RESULTS). I read the certificate modules and the three measured sections
(block ball, score tail, partial coordinate) and ignored the routing/10M/GRPO material, because only
those bear on `f_cert`. Say "certificate modules + RESULTS sections 2026-09-0x" in a future brief and
the lane saves the survey.

Surprising defaults: `curl` against `export.arxiv.org/api/query` over **http** returns 0 bytes with a
zero exit status in this environment; the same URL over **https** works. Cost one wasted call per
query — `-sS` did not surface it because the code was 200 with an empty body.

Missing tooling: no local PDF/HTML extraction path is pinned for arXiv, so I used `arxiv.org/html/`
+ a `re.sub`-strip into text and grepped that. It works on both 2026-era HTML papers but the math is
de-tokenised ("n n ", "T T"), which makes exact-string citation fiddly; I cited section/figure/table
identifiers instead of HTML offsets for that reason.

## Pre-existing findings

- `docs/56` §5 fixes the eps grid at `{1e-2, 1e-3, 1e-4}` and the kill at `f_cert(1e-2) < 0.5`, but never defines `f_oracle` as a separate gate — `lean-kernel/docs/56-CERTIFIED-ATTENTION-CONTRACT.md:88-96` — the contract lists oracle sparsity as statistic 1 and then never uses it in a decision, so a fail cannot distinguish "not sparse" from "bound too loose".
- `docs/56` §1 states "QUEST ... 7.03x self-attention speedup on its own evaluation" — correct against QUEST's Fig. 9 body text, but contradicted by QUEST's current arXiv abstract, which gives 2.23x self-attention / 7.03x latency; the contract should cite "Fig. 9" explicitly so the next reader does not think the contract is the error (`lean-kernel/docs/56-CERTIFIED-ATTENTION-CONTRACT.md:29-30`).
- QUEST §3.5's worked example is arithmetically impossible as written: 64K context at 16 keys/page is 4096 pages, so "the top 4K pages" is *all* pages and the claimed 8x memory reduction is 1.06x — `arxiv.org/html/2406.10774v2` §3.5. The formula is right, the numbers are not.
- `ssa/certified_attention.py:114` defaults `mass_tol = 1e-3` when the caller passes neither tolerance, and the reader's behaviour on failure-to-certify is to keep opening blocks — so the default configuration on any real head degenerates to a full read with extra per-check work (RESULTS.md measures 98.16/98.16 blocks opened at both 0.10 and 0.01) — `github.com/jonsmirl/ssa` `ssa/certified_attention.py:114` — a default that silently converts a certified reader into a dense one.
- The only measurement of `f_cert` on a real model in existence (Qwen-8K, 0/32 certified, 31.81 log units) is a GitHub status row and a RESULTS section — `github.com/jonsmirl/ssa` README status table (`Geometry-routed score-tail certificate ... the tested Qwen-8K head still requires a full read`) — not a paper, so `docs/56` §1 cites QUEST (which certifies nothing) and the TV theory (which certifies 0 % on real data) and no citation in the contract points at the one measurement of the quantity the contract is gated on.
