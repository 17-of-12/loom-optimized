# C2 register lane — re-registration of the APU window for the APU (2026-12-11)

Task (L3): the C2 window is pre-registered for the wrong host. Re-register it for the
APU, or prove it must stay on casper. ~3 h, NO card.

## Verdict

**Re-registered for the APU. The window can be dispatched by an APU-bound lane.**
No casper access is required at any point in the APU-side window: the host decision
below, the arm-B build, and every static check were done on the repo host and
strix-play (read-only) only. The card window stays casper-bound and stays gated on
this window's live verdict.

The window itself (G1–G4) was **not executed** this lane — that is APU card time and
belongs to the dispatching lane. What this lane delivered: the corrected, buildable,
pin-verified pre-registration
(`APU-WINDOW-PREREG.md`), the arm-B program (sha pinned), and the static evidence
bundle (`records/*.json`, 3 files) that the window's gates rest on.

## Host decision (the L3 question, resolved)

The original pre-registration (`c2-route-20261210/APU-WINDOW-PREREG.md`) was already
the APU-side plan; the mismatch the bench3 lane found was that the campaign's other
pre-registration (`CARD-WINDOW-PREREG.md`) named the card host, so an APU-bound
dispatch could not find an executable plan and stopped. No proof that the APU window
"must stay on casper" was needed or produced — the APU window touches only
strix-play:

- the program under test is the APU production program (`c8ab834b…`, read live from
  the box this date),
- the merged kernel is L1-verified on `amdgpu:gfx1151` (the APU target) — and the
  original pre-registration already records that the kernel is **not portable to the
  card** (the card program `113c95b7…` has a different route family and is missing
  `topk_lv`/`split128i` entirely; the card window re-derives its own arm-B),
- every step of the window (stop / serve / measure / restore / verify) is the c1
  paired-measurement pattern on `loom-serve-apu` alone.

## What was done

1. **Re-verified the production pins live (read-only, 2026-12-11):** units
   `loom-serve-apu` + `loom-pool-guard-apu` active; live program sha256
   `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3`; live storage
   sha256 `5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f` (stock
   fp8kv); live deck sha256 `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07`;
   model `inkling-apu-pool64-d3-rebased` ready, idle, admission open; committed
   baseline snapshot recorded (`/v1/status`, see pre-registration).
2. **Mapped the real site structure** (correcting the original pre-registration's
   over-broad "topk 144 + topk_lv 96 + bucket 96" phrasing): 96 live gemm-branch
   pair sites (48 advance: `topk_lv`+`bucket_split128i`; 48 verify:
   `topk`+`bucket_split128i`); 96 solo `topk` sites (non-gemm branch, no bucket
   partner — cannot merge without adding allocations, which would break pool
   neutrality); 48 statically-dead inner `topk_lv` sites.
3. **Built arm B** (`work/armB/build_armb.py`, deterministic; 36/36 post-build
   content checks): 96 pair sites → 96 merged launches; exactly the 14 census dead
   defs removed (0 live references remain); merged kernel def inserted verbatim
   (byte-identical to the L1-verified `8b9a7cba…` file); the two pre-existing dead
   `%cnt256` command-scratch allocations converted plain→`alloca.init` with a 256-byte
   zero payload (the `cnt_done` fix the original pre-registration's "persistent
   workspace" phrasing could not build — there is no such workspace in scope; the
   dead allocation exists in both commands and was passed to zero launches in the
   base, verified by grep).
   **Arm-B program sha256: `b3690433fabb6219f15bac49d9c5a23e708588d0b18aa95183a4d93359591f36`**
   (107,461 lines; recorded before any serve, per the pre-registration's rule).
4. **Static verification (repo host, hrx-loom 0.3.0 wheel = the production APU SDK):**
   full-module compile `--target=amdgpu:gfx1151 --root=@g_moe_route_bucket_split128i`
   RC=0, zero diagnostics (base control RC=0); **negative control** — one merged-
   launch annotation broken → `error [TYPE/001]` at the launch line, proving the
   kernel-root compile type-checks the commands (clean RC=0 is a real full-module
   type check). The `alloca.init` op itself was probe-verified parseable/codegen-able
   on the production SDK (`work/armB/test_alloca_init.loom`).
5. **Proved the G3 precondition statically** (no new persistent buffer, pool-neutral):
   per-execution command-scratch allocation sets identical for all six commands
   (sole delta: the two plain→init conversions of the pre-existing dead allocations,
   same size/align); per-launch workgroup scratch of the merged kernel (5,120 B
   align 16) identical to the bucket kernel it replaces; `storage.loom` byte-identical;
   the 4,194,304 assume-range set byte-identical (13/13 lines).

## What remains for the dispatching lane

- Materialize the window scripts (c1 pattern) + gate `--selftest`; preflight pins
  per the pre-registration.
- Serve arm B (scratch package, one program file swapped, sha pinned above), run G1
  (content) → G3 (pool) → G2 (speed, 16 paired rounds, median ratio ≤ 1.0) → G4
  (defs gone from the live program — read back from the package during the run),
  restore + verify live sha back to `c8ab834b…`.
- Report the verdict (PASS / FAIL / INSUFFICIENT / DEPLOY-FAILED); a PASS is the
  live answer the card window's stop rule requires.

## Known residual risks (carried into the window, not resolvable statically)

- Per-execution re-initialization of `alloca.init<global>` command scratch under the
  production SDK runtime (docs say "per invocation"; the op is proven to compile).
  Backstops: the kernel self-resets `cnt_done` after every run; the window's no-
  drafting smoke precedes any measurement; a corruption would fail G1 immediately.
- The registration-time full command-program compile (the CLI rejects command roots
  by design) runs on the box at serve time; a compile failure there is a clean
  pre-measurement failure mode (DEPLOY-FAILED), not a wedge class — the program is
  type-checked end to end already, and `storage.loom` is the stock file (the C1
  trap-52 wedge was a mismatched program/storage pair; here storage is unchanged).

## Friction

- The original pre-registration's Arm-B spec was written from the census counts
  (144/96/96) without the per-branch structure; two of its four sub-specs were
  unbuildable as written (site-family over-broad; `cnt_done` "persistent workspace"
  does not exist in scope). Cost ~1 h of structure mapping to resolve both from the
  program text. A pre-registration should pin the site structure (per-branch, with
  line anchors) before build, not just the census totals.
- `loom-compile` has no CLI path to type-check a command-program root (it rejects
  them with `COMPILE/REQUEST: command-program roots require
  loomc_cmd_program_product_build`); the kernel-root + negative-control trick works
  and should be documented in the loom skill so the next lane doesn't rediscover it.
- `buffer.alloca.init` string literals use `hh` (hex-pair) escape syntax with a
  `bytes`/`utf8` keyword; the SDK reference pages (`alloca-init.md`) show the form,
  but the parser's error message for a bare escape (`unknown escape sequence`) is
  not actionable without them — 20 min lost to the syntax.
