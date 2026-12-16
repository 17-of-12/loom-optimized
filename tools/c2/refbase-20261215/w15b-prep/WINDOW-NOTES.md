# W15-B window invocation notes — the origins-tap package for the Lane 1 driver

Written 2026-12-16 from `tools/c2/refbase-20261215/w15b-prep/`. Nothing was deployed and no card
window was opened by this lane; these notes are the operating instructions for the driver who does.
Evidence: `records/capture-patch-20261216.json`, `records/corpus-20261216.json`,
`evidence/{tool,artifact}-shas.txt`. The task itself: *"Lane 1 prep: extend tool_call corpus past
4,090 tokens + a records-row capture patch for 534f6e73 (#1)"* — the corpus half is registered
already (see `REPORT.md`), this file covers the capture half.

---

## 1. The artifact set (exactly four files)

| file | sha256 | replaces (deployed pin) |
|---|---|---|
| `work/llm.origins-tap.loom` | `529a9fb580c9d86d9e48f8f3c5236e71fd53e024b88e88d8f0069a6006431b01` | `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` = `534f6e73…` (`w8a-combined/build/casper-deployed.w8a-combined.loom`) |
| `work/storage.origins-tap.loom` | `13aa06568ec7f056ac92fcd823b3d87188d2fc64ff971c702794ea3c450a2e4a` | `program/storage.loom` = `5133094f…` (trap-42 pin, `w10a-deploy/evidence/preflight-inputs/storage.loom`) |
| `work/prepare.origins-tap.loom` | `e4d7e9b58238931efb03769493e42ae281706dda9e749b382d2d5773ccbfa5c6` | `program/prepare.loom` = `3a111c8a…` (`tools/c2/apu-profile-20261202/pkg/prepare.loom`) |
| `work/control.origins-tap.loom` | `f54a14dfb022b7bbc9136f734ef0651215e9db79c775a607d1cb941dc3f0a3fb` | `program/control.loom` = `ebe653e0…` (`w10a-deploy/evidence/preflight-inputs/control.loom`) |

Regenerate with `python3 bin/patch_origins_tap.py` (0.4 s) or prove an existing copy with
`python3 bin/patch_origins_tap.py --check` — the patcher sha-checks all four bases and refuses if
any moved, so *installing from a copy is only sound if `--check` passes on that copy.*

**What the package does:** adds `kernel.def export("g_ink_origins_tap")` and **one**
`kernel.launch` at the head of `@llm_advance` (`@llm_verify` untouched — the deck is draft0),
`config.def @llm.origins_tap = true` + `@llm.origins_tap_tail`, extends slot 0 by 65 536 B
unconditionally, publishes the tail address per stage in `prepare.loom`, rewrites `@capture_epoch`
so every span's residual triple names its 64 B dump row, and carries the kl-patch-seq h5 block
(`@prepare_request` + the SELECT/"wanted" arming) that the deployed `control.loom` lacks.
It changes **no existing kernel body**: `g_ink_copy_buf` and `g_ink_moe_topk` compile
byte-identically from base and from the patched file (§3 of the record).

**What it measures:** per decode step, for every span the device metadata marks live, the row

```
[0] magic 0x4749524f ('ORIG')   [1] span index        [2] span's row (metadata packet field 3)
[3] span's start (packet field 1)
[4] origins[row][0] read slot   [5] origins[row][1] write slot
[6] origins[row][2] cov          [7] origins[row][3] fork name
```

at byte `llm.origins_tap_tail + span*64` of slot 0 — i.e. W11-A's receipts R1 (zero-filled row),
R2 (what the host wrote) and R3 (fork word vs the start the step ran with) **read back from the
device** rather than trusted from the C side.

## 2. Preconditions (fail closed, and say which one failed)

1. The four deployed files hash to the pins in §1's right-hand column. If `program/llm.loom` is not
   `534f6e73…`, stop: this patch was built against that program and nothing else.
2. `service.loom` and `model.json` are **not** produced here (see §6.2). The driver must run
   `inkling/bin/kl-patch-seq.py`'s service/model hunks on the host (they self-refuse on anchor
   mismatch) — the same gap W11-B recorded — or prove that the deployed `service.loom` already
   declares `@prepare_request`.
3. One `loom-serve` per device (AGENTS.md §4): stop the production unit before starting the tap
   build; on casper that is GPU 1 / `loom-serve-gfx12`, and GPU 0 / `loom-serve-qwen35` /
   `casper-gpu-api` stay untouched. Check the serial investigation drain (`pi-dispatch ./bin/status`)
   before opening any window.
4. `bin/trap52_check.py` passes on the copy being installed (it re-verifies the base pins, the
   unchanged `@allocation` count, the slot-0 geometry and the single launch site).

## 3. Procedure

0. Back up the four program files (+ `service.loom`, `model.json`) with `.sha256` sidecars and
   `sha256sum -c` them (the W10-A/W11-B restore pattern — the restore is only provable if the
   backup was hashed).
1. Stop the service; confirm the unit is down and the GPU is idle (`rocm-smi -d 1`).
2. Install the four files from §1 as the program set. No builds on the host — the hsacos are already
   proven in `build/hsaco/` and the service compiles/loads from source as usual.
3. Deck: `draft_depth 0`, `context_capacity 196608`, `prefill_capacity 4096`, **`max_sessions 1`**
   (the tap tail is one row per span of a single command; W11-B's conclusion carries over — run the
   four sessions sequentially, not concurrently), `rows` ≥ spans per append, `max_tokens 8192`.
   Production `memory_bytes` unchanged: this package grows slot 0 by 64 KiB (W11-B's grew 1 MiB), so
   the materialize risk is smaller but not zero — if the service refuses at materialize, stop and
   restore, do not hand-edit `storage.loom` on the host.
4. Start the service, wait for `/v1/models` (bounded, 96 × 10 s as in W11-B).
5. **Bounded probe (first hard checkpoint):** create one session, append 512 tokens, read the
   capture stream's residuals for that epoch. Expect `ceil(512/4096)`… i.e. the prefill span's row:
   magic `0x4749524f`, `span == index`, and a record that is all-zero (a fresh row is zero-filled —
   `o-row0-fresh` in the emulator set pins exactly this). Two failed attempts → stop, restore,
   report the bytes verbatim; do not iterate on the host.
6. **Capture:** the window's purpose is ≥ 1 H-A rotation, so the driver must run enough single-token
   appends to rotate `row 0 → row 1` and read the row pair (the R2 half of the W14-B A1 field and the
   fork ordering of R3). The read-back contract is in §4.
7. Stop; restore §0's backup; `sha256sum -c`; remove the drop-in; `daemon-reload`; restart; verify
   the four pins come back exactly as in §1's right column, `/v1/models` answers, and one short
   content-level completion works (the W10-A restore verification, not just `systemctl is-active`).

## 4. What the driver reads back, and the checks to apply

The capture stream hands the driver one residual range per span (`@capture_epoch` now emits
`(span, tail + span*64, 64)` instead of the base's `2x3xi64` records), so the driver's decoder is
just: read 64 B → unpack 8 little-endian i64 → check

* `v[0] == 0x4749524f` — a stale row (never written) fails this and must be **rejected, not
  guessed**; the kernel writes nothing for spans it does not consider live, which is the whole
  fail-closed design;
* `v[1] == span index` and `v[3] == the start the driver asked for` (for a single-token append the
  start is the prompt length — this is the half of R3 that is checkable from the driver side);
* `v[2]` is the row the metadata names, and `(v[4], v[5], v[6], v[7])` is the record content; the
  host-side expectation (W11-A `CONTRACT-RECORDS2` / W14-B A1) is `(row_from, row_to, cov, fork)` —
  compare against the same epoch's `--emit-outputs2` capture when both paths run on the host, and
  record *both* blobs in the window evidence so a drift is visible instead of argued.

Reference bytes the driver can diff against (generated by the emulator run, byte-exact):
`work/expected/*.dump.raw` — e.g. `o-full-128.dump.raw` holds the exact 8 192 B a 128-span command
must produce, and `bin/verify_fixtures.py` decodes any dump into the fields above
(`python3 bin/verify_fixtures.py` after re-pointing `LANE`, or read the row directly).

## 5. Deck constants, and where they came from

| constant | value | source |
|---|---|---|
| context capacity | 196 608 | the registered production deck `w10a-deploy/evidence/preflight-inputs/prod-deck.json` (`inkling-4x192k-agent`), and the W15-B task |
| prefill capacity | 4 096 | same |
| spans at full depth | 48 = ceil(196608/4096) | derived; the patcher and `bin/trap52_check.py` both hard-code 48 and agree |
| production `draft_depth` | 2 | `prod-deck.json` — **the W15-B deck uses 0** (draft0), so the window is not measuring the production config; state that in every claim |
| workgroup size / max dump rows | 128 | the kernel's `workgroup_size` and `index.assume` bound; 48 ≤ 128, and `o-full-128` exercises the whole width |
| slot-0 growth | 65 536 B = 1024 rows × 64 B | `storage.loom` patch; the deck needs 48 rows = 3 072 B, margin 62 464 B |

## 6. Open items the driver must close before opening the window

1. **Nothing about this package has ever been run on the card.** Compile + emulator + static checks
   are all this lane can offer (`records/capture-patch-20261216.json` states the scope and the
   not-proved list). The first real materialize is itself a measurement; budget the W8-A-sized
   recovery (restore from the §0 backup) as a normal outcome, not an incident.
2. **`service.loom` / `model.json` are outside this patcher** — the local evidence dir has no
   `service.loom` to check, so the driver either runs `kl-patch-seq.py`'s own service/model hunks on
   the host or proves the deployed file already carries `@prepare_request`. Installing this
   `control.loom` while the service still points at an ABI it cannot satisfy is the likely first
   failure mode.
3. **Two tap packages, one program.** `w11b-expert-tap/work/llm.expert-tap.loom` and
   `w15b-prep/work/llm.origins-tap.loom` are different patched children of the same `534f6e73`;
   installing both needs a combined file that neither lane has built. If the window wants E *and*
   the records receipts at once, that merge (plus its own parity compiles) comes first.
4. **The host half of R2** (what `model.c:1148-1153` wrote) is produced by W11-A / W14-B's host
   capture path, not by this package; the window needs that artifact too or the comparison is
   one-sided.
