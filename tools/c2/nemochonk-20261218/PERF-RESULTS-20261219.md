# NemoChonk GGUF Loom package — strix-play performance window (2026-12-19)

Host: strix-play (gfx1151, 124.5 GiB GTT). Package: `loom-fun/NemoChonk-Nano-95B-A7B-Preview-loom`
@ `f4be381fb550afffb8acae3f51fd7815fb42c318`, fetched with `loom-fetch 0.3.0` to
`/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom`; 77 files verified by loom-fetch,
`model.json.lock` five assets total ~60.3 GB.

## Window discipline

`window-20261219/window.sh` snapshotted Inkling (`loom-serve-apu`, `loom-pool-guard-apu`, unit
files, program/storage/deck shas), stopped both units, started the published NemoChonk
`chat-1m` package on the same lone gfx1151 device with `--pool_backing=elastic` and the card's
`completion_spin_ns=4294967295`, ran the bench, and restored Inkling in an EXIT trap. Restore
verification: both units active, program `7f5aefe6…`, storage `8d386b65…`, deck `6db07d0a…`,
unit file diff empty, real completion `391`. Evidence: `window-20261219/window.log`,
`restore.txt`, `snapshot-shas.txt`, `snapshot-*.service`.

## Results (client-side streaming; usage completion tokens; greedy temp 0 except 4-stream temp 1.0)

Extended warm run (`window-20261219/extended-20261219.json`), `reasoning_effort=low`:

| test | prompt tokens | completion tokens | prefill tok/s | decode tok/s |
|---|---:|---:|---:|---:|
| short prompt | 23 | 244 | — | **68.05** |
| 2K doc | 2,061 | 64 | 2,170 | 60.73 |
| 32K doc | 32,029 | 64 | 2,599.5 | 60.46 |
| 128K doc | 127,600 | 64 | 2,316.6 | 55.37 |
| 256K doc | 255,160 | 64 | 2,058.3 | 55.71 |

Quick cold run (`window-20261219/quick-20261219.json`) also returned 391 for 17x23 and
65.5-68.6 tok/s short/2K (cold first request 4.57 s wall for 21 tokens).

### Four concurrent streams

- 4 x ~7.9K-token prompts, max_tokens 128, temp 1.0, warm (`extended`, rounds 1/2):
  each stream 18.0-20.6 tok/s decode; **aggregate decode 70.65 / 72.31 tok/s**;
  aggregate including prefill 20.4 / 20.0 tok/s; per-stream prefill 435-449 tok/s.
- 4 x ~6.5K-token prompts in the first cold quick run: 17.8-19.8 tok/s per stream,
  aggregate decode not captured in that first pass; it was cold-cache.

### 4 x 160K sessions (the upstream-unverified shape)

`four_160k` in `extended-20261219.json`: four concurrent prompts of **159,990 tokens each**
(639,960 prompt tokens total), max_tokens 16, temp 1.0, reasoning_effort low:

- all 4 HTTP 200, all 4 admitted and completed; no refusal/503;
- wall 472.47 s; TTFT 470.96-472.05 s => **~339 tok/s per-stream prefill** (aggregate ~1,355 tok/s);
- 16 completion tokens each; decode rate 11.8-36.1 tok/s per stream over the short tail;
  aggregate decode steady **40.0 tok/s** (only 16 tokens per stream, so this is indicative,
  not a sustained 4x160K decode measurement);
- memory during the 4x160K run: ~77 GiB used / 124 GiB total, ~47 GiB available; no OOM.

### Comparison with upstream card

Upstream README/info (GMKtec EVO-X2, 123 W) currently reports 56.9 short / 61.0 at 2K /
54.8 at 32K decode, 2075 prefill 1K / 2394 2K / 2557 32K, 108.2 four-stream aggregate,
and ~52.9 GiB elastic memory. On our strix-play the same package measured 68.1 short /
60.7 2K / 60.5 32K / 55.4 128K / 55.7 256K decode and 2.17K/2.60K/2.32K/2.06K prefill;
four-stream aggregate decode was **70.7-72.3 tok/s** vs card 108.2 (different prompt shapes,
no upstream c4_steady.py copied/run here; our 4-stream measurement is a streaming client
approximation, not the card's exact harness). The 4x160K shape upstream had not recorded is
now demonstrated to admit and complete at ~340 tok/s per-stream prefill / 40 tok/s aggregate
short-tail decode.

## Caveats

- Prompt sizes were constructed by repeated text and measured from server `usage.prompt_tokens`;
  no local tokenizer was installed, so the nominal 2K/32K/128K/256K/160K targets vary slightly
  around the actual token counts shown.
- Our decode_tok_s = (completion_tokens - 1) / (last token time - first token time) from streaming
  chunks; reasoning and content both count in completion tokens; offload temperature 0 except
  four-stream (1.0). Upstream `perf.py`/`c4_steady.py` was not downloaded or run, so this is a
  direct client measurement, not a claim of exact harness parity.
- MTP is active in the package's default `chat-1m` preset (`draft_depth 7`); the per-request API
  does not expose draft acceptance counters here; the 4-stream aggregate is with whatever the
  preset does, not a forced undrafted arm.
- No KL/golden gate was run in this window; upstream card's KL gate is "no evidence"; golden and
  compare pass are published gate records, not re-run here.
- 4x160K completion was only 16 tokens per request; sustained 4x160K decode needs a longer
  max_tokens follow-up (and a warm-prefix or row-by-row 160K prefill test).
