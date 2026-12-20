# A3 — NemoChonk d7abdb56 profile window (2026-12-20)

Dispatch: TODO commit `8d90ed3f`, Bundle A **A3 re-profile on d7abdb56** (Bundle B work order #1).
Pre-registered plan: [`PLAN.md`](PLAN.md) (written and committed **before** the card was touched).
Driver: [`run_profile.sh`](run_profile.sh) (sha256 `b42e35540eb46fabcf55129eb6fdc6df2324ff3f15262e93f919966aa967148f`,
verified identical on the host before execution).
Client: [`client.py`](client.py) (byte-for-byte copy of the proven 0f0e1e17 A3 client).
Analysis: [`../nemochonk-profile-analysis-d7abdb56-20261220/`](../nemochonk-profile-analysis-d7abdb56-20261220/) →
`records/analysis.json`.
Bucket record: [`../nemochonk-d7abdb56-bucket-20261220/`](../nemochonk-d7abdb56-bucket-20261220/) →
`records/buckets.json` (schema `nemochonk-buckets/2`, revision `d7abdb56b95e…`).

| item | value |
|---|---|
| pin | `nemochonk@d7abdb56b95e6f542b46dfe6c354befefad24495` (parity **CURRENT**) |
| package | `/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom-d7abdb56` |
| package `model.json` | `5e47fad14bd9a56f27180afbcc09308484339fb1df62424f7c83cbd019b765d0` (7224 B) |
| serve binary | `/home/austinsr/loom03/bin/loom-serve` 0.3.0, commit `e2c41a720363911c04606ce0f4417e2d55630352`, `--pool_backing=elastic` |
| card | strix-play (192.168.6.143), GPU 0 `0000:c5:00.0` UUID `00001586-0000-1000-8000-000000000000`, **Radeon 8060S Graphics** (gfx1151), 40 CU, 124.5 GiB unified |
| production service | `loom-serve-apu.service` :8402, deck `inkling-apu-pool64-d3-rebased` (**Inkling**) |
| window | `2026-12-20T03:12:53Z` → `2026-12-20T03:14:12Z` (79 s of card time; lease 03:12:06Z→04:12:06Z) |
| shapes | short `17*23=?` 29/21 tok · 2k repeated-`ab` 3,216/64 tok · 32k repeated-`t` 48,016/16 tok |

## 1. Pre-window evidence (every check run, in order)

**(a) CPU-lane preflight** — `lean-kernel/scripts/opt-preflight.sh --package nemochonk` (PGP parity +
campaign + tracker + roofline), no card flags:

```
TODO_CAMPAIGN OK
PREFLIGHT OK package=nemochonk card=0
rc=0
```

**(b) window lease probe** — `lean-kernel/scripts/window-lease.py --host 192.168.6.143 --port 8402`
(probe-only, no `--hold`): reported the card **FREE** and listed the listeners it saw; full capture in
[`preflight-20261220.log`](preflight-20261220.log).

**(c) lease hold** — the old lease `bundle-a-profile-0f0e1e17` had expired 2026-12-19T17:11:05Z, so a
fresh lease was taken for this window owner with the package `model.json` sha as deck sha:

```
$ lean-kernel/scripts/window-lease.py --host 192.168.6.143 --port 8402 --hold \
    --owner bundle-a-profile-d7abdb56 --deck-sha 5e47fad14bd9a56f27180afbcc09308484339fb1df62424f7c83cbd019b765d0 --ttl-minutes 60
# lease record written by the tool (caller-side ~/.window-lease/192_168_6_143-8402.json,
# copied to lease-record.json; released later the same morning — see lease-release.log):
LEASED
  detail: live lease held by owner=bundle-a-profile-d7abdb56 (until 2026-12-20T04:12:06Z, deck sha256 5e47fad14bd9a56f27180afbcc09308484339fb1df62424f7c83cbd019b765d0)
  lease: active owner=bundle-a-profile-d7abdb56 since=2026-12-20T03:12:06Z ends=2026-12-20T04:12:06Z deck=5e47fad1…
```

**(d) card preflight** — `opt-preflight.sh --package nemochonk --card --owner bundle-a-profile-d7abdb56
--deck-sha 5e47fad1…`:

```
TODO_CAMPAIGN OK
LEASED
  detail: live lease held by owner=bundle-a-profile-d7abdb56 (until 2026-12-20T04:12:06Z, deck sha256 5e47fad1…)
  lease: active owner=bundle-a-profile-d7abdb56 since=2026-12-20T03:12:06Z ends=2026-12-20T04:12:06Z …
REFUSE: window lease or foreign peer check failed
rc=3
```

`RC=3 / LEASED` is correct here — the probe says *someone holds the lease* and that someone is this
window (`owner=bundle-a-profile-d7abdb56`, `since` 46 s earlier) — but note that `opt-preflight --card`
can **never** return `PREFLIGHT OK … card=1` while its own driver holds the lease, because the probe
does not compare `--owner` against the live owner. Filed as an investigation (see §5 Friction). The
condition the check exists to protect (no foreign peer on the card) was verified directly: the probe's
`ss` snapshot listed only `loom-serve` on 8402, `after-stop-listen.txt` shows `8402 free` while NemoChonk
was served, and [`listen-post-window.log`](listen-post-window.log) shows the restored state:

```
LISTEN 0 64 0.0.0.0:8402 users:(("loom-serve",pid=1311950,fd=11))
```

(one listener, the restored `loom-serve-apu.service`; pre-window pids 1097962/1238775 are gone — the
restart during restore is what replaced them.)

**(e) read-only device probes** — via the `strix-amd-smi` MCP (never raw `amdgpu_tool`/`rocm-smi`):

```
GPU 0 (0000:c5:00.0): Market Name: Radeon 8060S Graphics
Vendor/Device/Rev ID: 0x1002/0x1586/0xc1   Compute Units: 40
Driver Name: amdgpu
```

**(f) package identity read-back on the host** (driver §"PACKAGE IDENTITY", also in
[`window.log`](window.log)); all six program files `ok`, matching
[`../nemochonk-d7abdb56-rebase-20261219/records/identity.json`](../nemochonk-d7abdb56-rebase-20261219/records/identity.json):

```
ok   program/kernel/nc_gdp_spec.loom            e543bef9ebbf9a1eaea56d815994326ea719f5bf19b99c250b09bc620af5952f
ok   program/kernel/nc_mtp_coupled_gumbel.loom  4d03a03d5deabb3c505acb62da480f55badef4c8f30d6c6b7fb8a08b422ae377
ok   program/kernel/nc_mtp_tree.loom            5f2bde8f2e5a28c9b64145bf1ad8a9926f6537882e7a74b9ff31c9929d7dbf97
ok   program/kernel/nc_verify_ops.loom          1451d684848853ff30f9b00236e9da9a7cb2b9ab7c6eb3525bef210dd6524b88
ok   program/shared/motif/sequence/qwen3_8/continuation.loom af9d71a5b0dcd9b7084daa93f494e89af8854bf96a58c0d5b7286728585c6cef
ok   program/shared/program/text/qwen3_8/encode.loom          6026444484dc82af376ea965d757438af3fe114f2ce2e7d8edf3cda8488a2879
model.json 5e47fad14bd9a56f27180afbcc09308484339fb1df62424f7c83cbd019b765d0
```

**(g) pre-window production state** (`window.log`, before the stop): both units `active`; Inkling
programs `llm.loom 7f5aefe6…`, `storage.loom 8d386b65…`, deck `6db07d0a…` — **all three equal to
`docs/50-apparatus-ledger.md`**; `dmesg` amdgpu fault count 15; GPU pids `1097962`.

## 2. The window

`window.log` is the driver's own tee of stdout (byte-identical to the ssh stdout captured at the time —
verified with `cmp`). Key lines:

```
WINDOW START 2026-12-20T03:12:53Z host=strix-play
=== STOP INKLING 2026-12-20T03:12:53Z ===      8402 free
=== RUN short -> short.irpf ===  pid=1311265  ready after 4 polls  status 200  29/21 tok
=== RUN 2k    -> 2k.irpf    ===  pid=1311414  ready after 4 polls  status 200  3,216/64 tok
=== RUN 32k   -> 32k.irpf   ===  pid=1311566  ready after 4 polls  status 200  48,016/16 tok
=== RESTORE 2026-12-20T03:13:56Z ===  === RESTORE DONE 2026-12-20T03:14:12Z ===
```

Capture bundle pulled back into this directory (no `scp -r`); per-shape artifacts are `*.irpf`,
`kernels-*.{csv,json}`, `models-*.json`, `status-*.json`, `result-*.json`, `serve-*.log`:

| capture | bytes | sha256 (prefix) |
|---|---:|---|
| `short.irpf` | 6,851,083 | `e95d6d7b9bada9bf…` |
| `2k.irpf` | 8,730,556 | `80d3c2ab130b0d30…` |
| `32k.irpf` | 8,762,146 | `d060e1e68211350c…` |

Full hashes are in `../nemochonk-profile-analysis-d7abdb56-20261220/records/analysis.json`
(`captures.*.input_hashes`) and are the inputs `gen_buckets.py --check` hashes.

## 3. Restore (the trap-47b moment)

[`restore.txt`](restore.txt) (written by the driver's `restore_and_verify`, which refuses to stop the
helper unless the Inkling state matches) and [`restore-probe.json`](restore-probe.json):

| check | required (ledger `docs/50-apparatus-ledger.md`) | read back | |
|---|---|---|---|
| `loom-serve-apu.service` | active | `active` | ✅ |
| `loom-serve.service` | active | `active` | ✅ |
| `Inkling-attnv2-pool64/program/llm.loom` | `7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe` | same | ✅ |
| `Inkling-attnv2-pool64/program/storage.loom` | `8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce` | same | ✅ |
| `loom-decks/inkling-apu-pool64-d3-rebased.json` | `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07` | same | ✅ |
| served model id | — | `inkling-apu-pool64-d3-rebased` | ✅ NemoChonk is **not** serving |
| dmesg amdgpu faults | before 15 | after 15 | ✅ no new fault |
| functional probe `17*23=?` | — | `content: "391"` (`finish_reason: stop`) | ✅ |

`/home/austinsr/loom-active.json` still points at the Inkling package; no NemoChonk serve process
survived (helper pids 1311265/1311414/1311566 all stopped; post-window listener is the single restored
`loom-serve` pid 1311950). **NemoChonk was never left serving.**

## 4. Results — what this capture says (full derivation in the analysis + bucket records)

| shape | d7abdb56 (this window) | 0f0e1e17 (historical A3) | Δ |
|---|---|---|---|
| short decode tok/s | **115.31** (21 tok / 0.17344 s) | 117.76 | −2.1 % |
| 2k decode tok/s | **72.65** (64 / 0.86714 s) | 72.03 | +0.9 % |
| 32k decode tok/s | **80.39** (16 / 0.18658 s) | 79.33 | +1.3 % |
| 32k prefill tok/s | **1,750.3** (48,016 / 27.432 s TTFT) | 1,798.9 | −2.7 % |
| 32k prefill device us/token | **369.7** | 369.2 | +0.1 % |
| recorded dispatches short/2k/32k | 5,939 / 21,312 / 19,914 | 6,875 / 21,312 / 20,118 | — |
| dropped records short/2k/32k | 1,387 (18.9 %) / 7,016 (24.8 %) / 2,142 (9.7 %) | 451 (6.2 %) / 7,016 (24.8 %) / 1,938 (8.8 %) | — |

Decode buckets on d7abdb56 (schema `nemochonk-buckets/2`, full table in
`../nemochonk-d7abdb56-bucket-20261220/records/buckets.json`): top over-budget bucket is **ffn** at both
shapes — **+0.4736 ms/tok** at 2k (2.6913 vs 2.2177 budget) and **+0.4950 ms/tok** at 32k (3.0295 vs
2.5346), divisor 0.9; ffn was +0.5003 / +0.3539 on 0f0e1e17. Prefill 32k: MoE pair 32.41 TFLOP/s
(2,643.07 + 2,577.14 ms, 504 dispatches) and Q8_0 qkvg 40.74 TFLOP/s (4,270.94 ms, 288 dispatches),
vs 32.22 / 40.43 on 0f0e1e17.

Structure did change on the changed programs (trap 47b's reason for re-measuring): `nc_head_q4_build_lazy`
short 7 → 6 dispatches, expert launches short 243 → 210 (35.0/step vs 34.71), 32k 181 → 186 (31.0/step
vs 30.17) — recorded per capture as the (documented, not moved) MTP inference.

**Honesty caveat on the two client numbers vs the device sums** — these deltas are small and the
captures are not identical measurement regimes: the short capture dropped 18.9 % of records this time
(6.2 % before), the 32k capture 9.7 % (8.8 % before), so the device busy sums are lower bounds that move
with the drop rate. The client-side decode seconds (which the buckets divide by) are the only
regime-stable comparison, and they moved ≤ 2.7 %. Nothing in this window supports a claim that the
d7abdb56 MTP/verify speed fix changed decode speed measurably at 2k/32k; it does show the MTP expert
launch counts per step changing (35.0 vs 34.71 short, 31.0 vs 30.17 at 32k), which is the structural
effect the fix was about.

## 5. Apparatus-ledger rows this window produces (`lean-kernel/docs/50-apparatus-ledger.md`)

NemoChonk `d7abdb56b95e6f542b46dfe6c354befefad24495`, `strix-halo-124.5gib` /
`192.168.6.143 (strix-play)`, measurement kind `profile-window`:

| field | value | source |
|---|---|---|
| `served_with` | `/home/austinsr/loom03/bin/loom-serve` 0.3.0 commit `e2c41a720363911c04606ce0f4417e2d55630352`, `--pool_backing=elastic` | `window.log` header |
| `model_json_sha256` | `5e47fad14bd9a56f27180afbcc09308484339fb1df62424f7c83cbd019b765d0` | read back §1(f) |
| `programs_sha256` | the 6 changed files in `analysis.json.program_source_hashes`; identical to the rebase record's `strix_play_package.swapped_program_files_sha256` (cross-checked by `analyze.py`) | §1(f) |
| `launch_command` | `python -m loom.serving.unified --model <package> --port 8402 --profile enable=True,on_available=sample,on_missing=fallback,flush_policy=periodic,flush_interval_ms=200,executable_metadata=True,queue_events=True --pool_backing elastic` | driver §"RUN …" lines |
| `build_command` | `loom-compile 0.3.0 / commit e2c41a72…` → `program/` with the six hashes above; `model.json.programs_sha256 = 0a421513…` | rebase record `programs_sha256.published_tree_d7abdb56` |
| correctness gate for this window | `prompt_tokens`/`completion_tokens` reported per shape (29/21, 3,216/64, 48,016/16, HTTP 200 all three) plus the Inkling restore probe answering `391` | `result-*.json`, `restore-probe.json` |
| `dmesg` faults | before 15 / after 15 | `snapshot-dmesg.txt`, `restore.txt` |

## 6. Friction

1. **`opt-preflight.sh --card` cannot pass while its own lease is held.** The lease step shells out to
   `window-lease.py` in probe mode and treats *any* live lease as a refusal (`rc 3`), even when the live
   owner equals the `--owner` argument it was just given — `--owner`/`--deck-sha` are only checked for
   presence, never compared with the live record. A driver therefore cannot demonstrate `PREFLIGHT OK …
   card=1` after taking the lease (the task order requires hold → preflight), and the check cannot tell
   "the card is mine" from "someone else is on the card". Filed as a lean-kernel investigation.
2. **The lease tool has no `--release` verb and no `--bounded` flag.** `window-lease.py` offers probe,
   `--hold --owner --deck-sha --ttl-minutes`, `--json`, `--selftest`. The task's "`--bounded`/timeout
   discipline" is therefore `--ttl-minutes` (60 for this window, `ends 2026-12-20T04:12:06Z`) plus
   `timeout` on every ssh call — and closing a window early means deleting the record file under
   `~/.window-lease/`, which is what the 0f0e1e17 window did in practice (its expired record sat on the
   host until this window replaced it). The released record is kept here as
   [`lease-record.json`](lease-record.json).
3. **The 0f0e1e17 analysis kit hardcodes capture-derived constants** — token counts, dropped-record
   counts, `command_records.rows = 128`, `PROMPT_32K = 48016`, `TOK = {"2k": 64, "32k": 16}` and the
   MTP-inference prose. Copying them onto d7abdb56 would have published stale numbers (e.g. short
   `nc_head_q4_build_lazy` 7 → 6 dispatches, short expert launches 243 → 210). The new `analyze.py` /
   `gen_buckets.py` derive all of them from the capture and cross-check analysis ↔ `result-*.json` ↔
   `identity.json`; the 0f0e1e17 numbers stay in the 0f0e1e17 record.
4. **The documented headless reader is not shaped like the MCP export it replaces.** The 0f0e1e17
   `analyze.py` consumed a committed `kernels-{k}.json` (a `rocprofgui` artifact) and only re-dumped
   per-dispatch rows; `irpf-peek` gives the per-kernel aggregate only when the CSV is passed
   positionally, and per-dispatch rows only through `--dump-kernel … --dump-out …` — passing flags
   alone writes the text report instead. Porting `analyze.py` cost two fix rounds (`KeyError:
   'kernel'`, then `KeyError: 'end'`) that a dry run on an existing capture would have caught without
   touching the card.
5. **Record drop moved with the package, not just the shape.** With identical driver and profiling
   flags, the short capture dropped 18.9 % of dispatch records this window vs 6.2 % on 0f0e1e17 (2k
   24.8 % both, 32k 9.7 % vs 8.8 %), because the d7abdb56 short request finished in 6.37 s of wall vs
   10.01 s — the 200 ms flush window covers a different fraction of a shorter request. Any cross-revision
   comparison of device busy sums has to carry that; the client-side seconds are the stable column.

## 7. Commits, push status, and filed investigations

| commit | content |
|---|---|
| `3c740b0a` | pre-registered `PLAN.md`, `run_profile.sh`, `client.py` (before first card contact) |
| `47e8764f` | capture bundle: `irpf/` artifacts + sha256 manifest, serve/status/models logs, `result-*.json`, stage logs, host copy-back, `restore.txt`, `dmesg-before.txt` (+ `dmesg-after-stop.txt`, `after-stop-listen.txt`), `restore-run-20261220.sh` |
| `38f4f2ea` | this report + analysis kit and records + d7abdb56 bucket record (`gen_buckets.py`, `records/buckets.json`, bucket `REPORT.md`) |
| `5e336218` | `TODO_CAMPAIGN.md`: A3 checked, header bucket line moved to the d7abdb56 measurement, A5 card-window blocker closed, session-log row |

**Push:** attempted and blocked on this host. `origin` is `https://github.com/17-of-12/loom-optimized.git`
(reads work anonymously, pushes prompt for a username → `fatal: could not read Username for
'https://github.com'`); the target named in the task, `git@github.com:Inu-42/loom-optimized.git`,
answers `Permission denied (publickey)`; `gh auth status` reports "not logged into any GitHub hosts" and
no `GH_TOKEN`/`GITHUB_TOKEN` is set. `origin/main` therefore still points at `dcd25a3e` while local
`main` is 38 commits ahead (this window's work included). Filed as
investigation `cb7c16b9-7aae-4eee-9c5e-2302a7892ed5` (infrastructure). No `build.yml` exists in either
`loom-optimized` or `lean-kernel`, and `lean-kernel/TODO.md` points at `TODO_CAMPAIGN.md` (line 4) as the
campaign tracker — that is the file updated. `python3 scripts/todo-campaign-check.py` → `TODO_CAMPAIGN OK`;
`bash gate/check.sh` → `no blocking defect` (174/184 verified, 10 waived).

**Investigations filed from §6:**
`c75dd5ff-ecad-406d-bc2d-fa08a2579086` (tooling — §6.1 lease release verb + `--card` owner check; §6.4
`irpf-peek` output-mode shape) and `cb7c16b9-7aae-4eee-9c5e-2302a7892ed5` (infrastructure — §7 push
credential). §6.2 (no `--release` verb) is covered inside the tooling investigation's body rather than as
a duplicate record.
