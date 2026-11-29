# REPRODUCE — bring-up on an R9700 (gfx1201)

**Rewritten 2026-11-29 from the deployment ledger.** The previous version of this file was written on
2026-11-22 and had become actively wrong: it documented `deploy-fp8-4x192k.json` and
`cache_target_bytes=0`, while the live deployment is `deploy-fp8-4x192k-big.json` with a non-zero cache
target. Following the old file disabled the prefix cache and turned a 1.7 s repeat turn at 184K into
196 s. If a document in this repository disagrees with the numbers below, the deployment ledger wins.

**Scope.** This procedure assumes you already have: the card, the `hrx_loom` 0.3.0 SDK installed in its
own venv, and the upstream model package laid out where the deploy doc expects it. It does not cover
obtaining any of those.

## 1. What "correct" looks like

| item | value |
|---|---|
| program | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`, 5,849,037 B |
| prepare | `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54`, 16,165 B |
| device id | your card's `amdgpu://GPU-[serial]`; obtain with `loom-serve --list-devices` |
| listener | `0.0.0.0:8402`, model id `inkling-fp8-4x192k` |
| deployment doc | `deploy-fp8-4x192k-big.json` — `rows=4`, `max_sessions=4`, `context_capacity=196608`, `prefill_capacity=2048`, `max_tokens=4096`, `draft_depth=0`, **`prefix_cache_capacity` ≥ 2** |
| pool | `--pool_backing=elastic --memory_bytes=28gib` |
| capacity | 28 GiB / 16,384 B per token = 1,835,008 tokens; 4 × 192K = 786,432 in use at full occupancy |

Verify the program hashes **before** starting the service. If they do not match, stop: every number in
this repository was measured against those bytes.

## 2. The two configuration surfaces that bite

**The unit file is not the live configuration.** The systemd unit's own `ExecStart` points at a
different deploy doc; the live one comes from a drop-in:

```
/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf
[Service]
ExecStart=
ExecStart=/opt/loom/venv03/bin/loom-serve --device=amdgpu://GPU-[serial] \
  --model=/opt/loom/deploy-fp8-4x192k-big.json --pool_backing=elastic --memory_bytes=28gib
```

Editing the unit file changes nothing while the drop-in exists. `tools/serve-variant.sh` is the
supported way to swap variants; its `restore` subcommand refuses to run without an explicit backup and
verifies the program hash and a real completion afterwards.

**The prefix cache is a residency trade, not a free win.** Capacity 8 retains shared long heads
across requests (15.8 s → 0.19 s TTFT on a 122,880-token head) but in a shared-host configuration with
another model resident it prevented this service from becoming resident at all: every request,
including 4K, returned `503 model residency is waiting for capacity`. It was reverted to 2 on
2026-11-29. On a dedicated card, try 8; on a shared one, start at 2.

## 3. Start and verify

```bash
sha256sum /opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom \
          /opt/loom/Inkling-2-Mini-fp8kv/program/prepare.loom
sudo systemctl restart loom-serve-gfx12
systemctl is-active loom-serve-gfx12
curl -s localhost:8402/v1/models | head -c 400          # expect exactly one model id
curl -s localhost:8402/v1/chat/completions -H 'content-type: application/json' \
  -d '{"model":"inkling-fp8-4x192k","max_tokens":32,"messages":[{"role":"user","content":"hello"}]}'
```

`/v1/models` carries no capacity field in this SDK. Read capacity from the `logz` stream; a restore
check written against `/v1/models` will report null and look like a failure.

## 4. Known open defect (upstream SDK, not ours)

Aborted requests leak pool rows: `retained.cached_bytes` climbs toward the 28 GiB limit (observed
23.6 GiB of 30.0 GiB limit) and new model residency then waits indefinitely, returning 503 for every
request until the service restarts. Observed 2026-11-29 03:20Z. Until it is fixed upstream, prefer
restarting between heavy windows and watch `cached_bytes`, not just VRAM.

## 5. Benchmarking honestly

Read `docs/BENCHMARK-METHOD.md` before measuring anything, and note three rules that come from this
project's own record:

1. **Never compare across days.** Absolute throughput on this card drifts up to ~20 % between
   sessions. Only interleaved A/B ratios are trustworthy.
2. **A 1–3 % change needs ≥16 adjacent pairs.** Four pairs at 50 % power cannot exclude a 1.6 %
   regression, which is why the normquant gate returns `measurably_faster: false` and the deployment
   rests on bit-exactness rather than on speed.
3. **Instrument microseconds are not service microseconds.** The measurement harness folds different
   buffer base addresses into immediates than the service does; for some kernels that is byte-identical
   code and for others it is different code. Per-launch absolute times are for an instrument
   specialisation, not for what production runs.

## 6. Reproducing a program from the transforms

```bash
# default: the guarded U4 program 3037bff8…
./tools/reproduce_program.sh /tmp/out

# live: 113c95b7… (this is the argument you want)
./tools/reproduce_program.sh /tmp/out normquant
```

Every intermediate hash is pinned in the script; a mismatch aborts rather than producing a
plausible-looking artifact from the wrong input.

The script needs a base program plus three patcher sources that this snapshot does not redistribute,
so a fresh clone stops at the preflight with the full list and an exit code of 3:

```
$ ./tools/reproduce_program.sh
  missing: pinned FP8 base program       .../dist/pkg/inkling-kernel-handoff/programs/llm.fp8.loom
  missing: specialised attention body    .../tools/c2/bodies/L1_specialized.loom
  ...
reproduce_program: 5 required input(s) absent. ...
Base program expected sha256: d30ae3eba6cc097e6c12c28e840888232251ca181b41a8237b897751e7402877
```

That refusal is the intended behaviour of a v0.1.0 snapshot, not a packaging accident: making the
chain runnable needs the base program and the body sources to be redistributable, which is a licensing
question about derived model artifacts (see `NOTICE.md` section 3). What is reproduced end-to-end
today is the artifact identity and the gates, not the program build.
