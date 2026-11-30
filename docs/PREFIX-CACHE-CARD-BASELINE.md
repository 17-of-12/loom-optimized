# Prefix cache on the gfx1201 card: measured baseline (for APU comparison)

Compiled 2026-11-30, read-only. Card host casper, loom-serve-gfx12 :8402, Inkling-2-Mini-fp8kv,
program 113c95b7, SDK 0.3.0. Numbers below are measured by the service (usage field or telemetry)
unless marked INFERRED. APU contrast: docs/STRIX-HALO-BALTHASAR.md. Live state verified today:
service active (up 2026-11-30 07:58 EST), running doc has prefix_cache_capacity = 2.

## 1. Card measurements, with provenance

| date / window | pfx cap | prompt tokens | cached_tokens (field) | TTFT cold -> repeat | source |
|---|---|---:|---|---|---|
| 11-28 probe 1c, cap8 scratch drop-in | 8 (telemetry) | 61,482 (head 61,440) | **61,440** (99.98 %) | 15.83 -> 0.188 s | tools/c2/engine-probes/probe1c-NOTES.md:72-87; raw runs/probe1c-cap8-cap8b.json (P2) |
| 11-28 probe 1c, production doc | 2 | 61,482 (head 61,440) | **4,096** (6.6 %) | 15.78 -> 15.02 s | probe1c-NOTES.md:89-104; raw runs/probe1c-cap2-cap2a.json (P2) |
| 11-28 K2, production after cap8 deploy | 8 (telemetry) | 122,926 (head 122,880 = 30 x 4,096) | **122,880** (H2, H2r, new sessions); control C1: 0 | 38.753 -> 0.286 s; C1 0 / 39.089 s | tools/c2/cap8-deploy-20261128/RESULTS.md:25-33; raw casper:cap8dep/benefit.json |
| 11-28 K2b, after 8-head soak churn | 8 | 122,926 | 0 (LRU-evicted); re-populate 122,880 | 39.208 -> 0.204 / 0.284 s | cap8-deploy-20261128/RESULTS.md:39-42; casper:cap8dep/churn.json |
| 11-29, 4 distinct ~124K heads, prod (2) and cap8 | 2, then 8 | ~124,433 x4 | **not recorded (wall-clock only)** | round2 = round1 (~43.2 s), 0/4 hits at both capacities | tools/c2/capwin-20261129/NOTES.md:36-44 |
| 11-29, same session, single ~124K head | 2 and 8 | ~124K | **not recorded** | 40.8/48.7 cold -> **0.6 s** back-to-back; **6.7 s** after 30 s-5 min idle | capwin-20261129/NOTES.md:42, 57-61 |
| 11-29 depth ladder, prod cap 2 | 2 | 48K / 96K / 124K | **not recorded** | 12.6 / 30.5 / 43 s cold; round2 identical (no distinct-head retention) | capwin-20261129/NOTES.md:76-94 |

Measured on the engine: every cached_tokens cell is usage.prompt_tokens_details.cached_tokens from
a real request; TTFTs are wall clock; capacity/endpoints/resident are text_memory telemetry
(probe1c-NOTES.md cost section; benefit.json marks; +229,552 resident tokens and ~2 GiB per pinned
deep head across the K2 phase, RESULTS.md:34-35, 101-103). INFERRED: the 11-29 conclusions
"retention budget of roughly one deep head" / "pool bytes bound retention, not the capacity field"
(capwin-20261129/NOTES.md:44-52, 88-92) rest on wall-clock misses with no field value.

## 2. The asymmetry, stated plainly

The APU failure is in a field the card evidence does cover: the APU reports cached_tokens 4,096 on an
immediate repeat of the identical 126,839-token prompt (STRIX-HALO-BALTHASAR.md:135-140). The card
reports exactly 4,096 on cross-session repeats under pfx cap 2 (probe 1c cap2 row) and the whole
122,880 under cap 8 (K2 row) - the APU value is the card's own cap-2 signature, not an unknown. The
11-29 warm numbers (0.6/6.7 s) are wall-clock only and same-session repeats: they show the session
path restores a deep head at cap 2, not cross-session prefix retention, and carry no field value.
Unresolved APU gaps: whether the repeat reused a session or opened a new one, and its TTFT -
neither recorded in this tree.

## 3. Deployment field diff (from the actual documents)

| field | card doc when 122,880 measured (11-28) | APU doc when 4096 measured (11-30) | card production now (live) |
|---|---|---|---|
| prefix_cache_capacity | **8** | **2** (kept at 2 by plan, STRIX-HALO-BALTHASAR.md:175-186) | **2** (live and /opt/loom docs; local copy byte-identical, sha 50b7453c) |
| rows / max_sessions | 4 / 4 | 1 / 1 (rung-1 override, :89) | 4 / 4 |
| context_capacity | 196,608 | 147,456 (rung 1) | 196,608 |
| prefill_capacity | 4,096 | 4,096 (same; sets the 4,096 granularity) | 4,096 |
| max_tokens / draft_depth / epochs | 32,768 / 0 / 1 | 32,768 / 0 / 1 | 32,768 / **2** / 1 (live doc is the draft195 arm doc) |
| pool | 28 GiB elastic, 1,835,008 tokens @ 16,384 B/tok | 28 GiB elastic (same) | 28 GiB elastic + --parameter_idle_ms=15000 |
| memory accounting | dedicated 32 GB VRAM (rocm-smi 19.95 -> 28.27 GB in K2) | system RAM via KFD (24.8 GiB resident at 127K, :98), co-tenants | dedicated 32 GB VRAM |
| device URI | amdgpu://GPU-<unique-id> (R9700 gfx1201) | amdgpu://0 fallback, unique_id 0 (:38, :84; gfx1151) | amdgpu://GPU-df296ae94fa9916a |

Fields plausibly capping retention that differ: prefix_cache_capacity (8 vs 2) - the only field with
a directly measured effect on this metric on the card (probe 1c: 4,096 at 2, 61,440 at 8).
rows/context differ in the APU's favour (smaller row charge vs the pool), not against it. Device
URI/backing differ but nothing ties either to retention, and the APU has more physical memory than
the card's pool, so pool fit is not a suspect. INFERENCE: the APU's 4,096 matches the card's cap-2
behaviour; the 122,880 success required the cap-8 doc, rolled back after 11-28 (capwin NOTES:4-6).

## 4. The single most informative test (described, not executed)

Run the K2 benefit-probe shape against current production: fresh salted 122,880-token head
(30 x 4,096) + 30-token tail; H1 new session (expect cached_tokens 0, TTFT ~39 s); H2 new session,
same head, different tail (read cached_tokens + TTFT).
- H2 = 122,880, ~0.3 s: current production (pfx cap 2, draft_depth 2) still retains 120K+ cross-
  session, so the APU is a genuine divergence - investigate the APU session/device path.
- H2 = 4,096, ~37-38 s: APU equals the card's current cap-2 baseline; fix is a one-field APU doc
  change (prefix_cache_capacity -> 8), with more pool margin on the APU (rows 1).
Cost: ~40-77 s GPU time worst case (two ~123K prefills); transient ~2 GiB row charge plus a ~2.0 GiB
deep-head pin (122,880 x 16,384 B) if retained, evicting any other lane's pinned head (perf only).
Risk (the documented one): the 28 GiB pool is at the wall for deep work
(resid-20261129/NOTES.md mechanism section): after a deep round committed plateaus ~27.5-28 GiB, and
one rejected deep round terminally kills registration (503 for every lane until restart). A 123K
prefill added while another lane is mid-window could cause exactly that outage. Gate: confirm no
active window (journal + text_memory telemetry, committed well below the wall), timeout each request
(300 s), operator ready to restart; at compile time no journal entries in the last 30 min and 0 %
GPU read/write (appeared idle; unconfirmed - the journal may not log requests).

## Not verifiable from here
- APU repeat: same session vs new session; its TTFT (neither recorded in this tree).
- cached_tokens for the 11-29 same-session 0.6/6.7 s hits (wall-clock only); live service's effective
  prefix_cache capacity from telemetry (derived from doc field = 2 + SDK auto-cap rule; no request sent).
