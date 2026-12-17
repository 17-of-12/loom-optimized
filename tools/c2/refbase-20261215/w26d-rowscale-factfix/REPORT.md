# W26-D: g_row_scale_f16_tiles contract fact fix (multiple_of 256 -> 4)

Date: 2026-12-17 (pi-dispatch run 64fe741f-6d53-47b3-8d8b-fc67f1f3645a;
closes investigation 601be3b5-b5f5-4608-9026-fafe5f4a478a, filed by lane
w25b-c1-contract 2026-12-17).

Status: **fix built and verified in-repo. Deployment of the candidate
awaits an operator window (casper loom-serve-gfx12 :8402 is RUNNING; hands-off
policy). The fix is contract-audit only — the deployed program is behaviourally
already correct, so no urgency.**

## 1. The broken fact

Program: `w8a-combined/build/casper-deployed.w8a-combined.loom`
(sha256 `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb`,
84,701 lines, 5,904,465 bytes — byte-identical to the LIVE casper program
`/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom`, per w8a-combined REPORT.md
and the pins index).

`kernel.def export("g_row_scale_f16_tiles")` at line 43540 declares, line 43546:

    %k = index.assume %k_arg [range(%k_arg, 256, 65536), multiple_of(%k_arg, 256)] : index

Every launch of `@g_row_scale_f16_tiles` in `@llm_advance` (48 sites, inside
`scf.if %gemm`, one per expert) binds `%k_arg = %nFE` = `index.constant 1152`
(FFN width). 1152 = 4.5 x 256, so `multiple_of(%k_arg, 256)` is **false on
every launch** of every epoch with t >= 64 (the gemm branch active): 48
violations at (4096,4)/(4096,2)/(4096,1)/(2048,1)/(1024,1)/(512,1)/(256,1)/
(128,1)/(64,1), 0 at t <= 16. W25-B (w25b-c1-contract/REPORT.md §7) established
this is the **only broken contract fact in the whole program**, and that the
violating arms are measured deterministic, so the fact is inert, not a latent
mispredict.

## 2. Why multiple_of 4 is the correct contract

Kernel body (lines 43540-43622):

- `view<[rows]x[k4]x4xf32>` with `%k4 = index.div %k, 4` — exact column
  decomposition, requires **k % 4 == 0**.
- `scf.for %c = [%lane to %k4 step 256]` over 256 lanes — covers
  [0, k/4) for **any** k/4 (lane i handles indices i, i+256, ...), so
  k % 256 == 0 is not a requirement of the loop.
- At k=1152: k4=288, the loop runs 288/256+1 iterations with the
  `%bc < %k4` guard; all 288x4 columns are loaded/stored exactly once.

`multiple_of(%k_arg, 4)` is the true invariant, and 1152 satisfies it.
(Weaker than the issue's suggested `multiple_of 16`: a k=640 model would still
be correct, and the compiler is indifferent to which of 4/16/128 is declared —
see §3.)

`range(%k_arg, 256, 65536)` is left untouched: 1152 is in range (true), and the
range fact is **consumed** by the backend — w26b `rs_stripallk` (all k facts
removed) fails the build with `[TARGET/003]` rejected `index.div`
address-width `u32` / `amdgpu.address.u32`.

The two sibling kernels with the same fact line — `g_row_scale_f16` (:17589,
fact :17595) and `g_row_scale_f16_live_lv` (:84115, fact :84121) — are **not**
violated (their launches pass 256-aligned k; the contract matrix confirms 0
violations from them at every shape) and are left untouched.

## 3. The change

Two lines in the `_tiles` kernel block only (patcher:
`patch/patch_rowscale_fact.py`, fail-closed, sha-pinned source, exact-line
anchors, byte-parity assertion on all other lines, deterministic — second run
reproduces the identical output):

    43546:   %k = index.assume %k_arg [range(%k_arg, 256, 65536), multiple_of(%k_arg, 256)] : index
            ->
             %k = index.assume %k_arg [range(%k_arg, 256, 65536), multiple_of(%k_arg, 4)] : index
    43571:   // vector<4> steps (k is a multiple of 256): each step ...
            ->
             // vector<4> steps (k is a multiple of 4; 256 lanes stride by 256 over k/4
             // columns, so any k/4 is covered): each step ...

Output: `patch/llm.w8a-combined.rowscale-factfix.loom`
(sha256 `590f8834f647ca2835325da8376a71db8d71f80eeddec50967182bd802a284d0`,
sidecar `patch/llm.w8a-combined.rowscale-factfix.loom.sha256`).

Not a generator fix: the deployed program was generated from a
`gen_llm.py` whose kernel templates live in the inkling handoff starter
(`dist/pkg/inkling-kernel-handoff/skills/loom-skills/skills/loom-port-llm/starter/`,
`g_row_scale_f16` template fact at gen_llm.py:1853, `g_row_scale_f16_tiles`
derived by gen_moe.py:504-512). That tree is **untracked gitignored local
scratch** in the inkling repo (git ls-files empty; inkling AGENTS.md
2026-12-16 re-pin note), so there is no citable generator to fix — the
campaign program snapshots in this repo are the source of record, per
`records/pins-index-20261216.json` and docs/34-DEPLOYMENT-LEDGER.md.

## 4. Verification (this run, all local)

### 4.1 Compile parity — the fix is behaviourally inert

`loom-compile` (SDK 0.3.0, /home/austinsr/loom/.venv), `--root=@g_row_scale_f16_tiles
--format=amdgpu-hsaco`, base vs patched:

| target | base | patched |
|---|---|---|
| gfx1201 (rdna4) | c7185a2766805a1b7858421b39ff6f40769cf8f587104a269af48a6c4f569342 | identical |
| gfx1101 (rdna3) | a6ac3403e699587f4c780bd97698553954d3fa53647ae2e7e7ea2d07fe6b99ef | identical |

The gfx1201 sha also equals w26b-rowscale-overrun/work's independently built
`truefact4` artifact (their nofact/truefact128 arms match it too): the
`multiple_of` fact is compiler-inert for this kernel, so the corrected
contract cannot change codegen. Artifacts: `records/compile-{base,patched}-
{gfx1201,gfx1101}.hsaco`.

### 4.2 Contract matrix — 48 -> 0

Tooling: `../w26b-rowscale-overrun/work/{audit.py,check_contract.py}`
(fixed audit.py + W25-B check_contract.py; the two historical count-inflating
bugs documented in w25b-contract-matrix-20261217.json tool_fixes are fixed in
this copy). Full log: `records/check-contract-matrix-20261217.txt`;
per-program audit JSONs: `records/audit-{base,patched}.json`.

Shapes `4096:4 4096:2 4096:1 2048:1 1024:1 512:1 256:1 128:1 64:1 16:1 8:1 4:1
2:1 1:1` plus the illegal-shape regression guard `4100:4`, targets rdna3 +
rdna4:

| shape | base violated | patched violated |
|---|---|---|
| 4096:4, 4096:2, 4096:1, 2048:1, 1024:1, 512:1, 256:1, 128:1, 64:1 (each) | 48 | **0** |
| 16:1, 8:1, 4:1, 2:1, 1:1 | 0 | 0 |
| 4100:4 (illegal, out-of-catalog) | 529 | **481** (= 529 - 48) |

at both targets (rdna3 2,129 launches / rdna4 2,169 launches per large shape;
6,129 fact-checkable, unchanged by the fix). The 481 residual at the illegal
(4100,4) shape are the genuine token/row alignment violations
(@g_attention_fallback_list mo16, @g_gemm_q8_0_store_m256 mo256, flash2 mo16
twins, @g_gemm_f32_store mo64, ...) that remain correctly declared — the guard
still discriminates an illegal shape, so the fix did not loosen the audit.

## 5. Deployment

The candidate is ready but **not deployed**: casper loom-serve-gfx12.service
(:8402) is RUNNING, so per operator policy the redeploy/restart is the
operator's call (same standing as W25-C's control.loom candidate, still
awaiting a window). Because the violated fact is an unenforced
`index.assume` and the violating arms are measured deterministic (W25-A/B),
there is no urgency: a redeploy changes zero bytes of executable code
(§4.1) and only makes the contract audit truthful. When the window happens:
deploy `patch/llm.w8a-combined.rowscale-factfix.loom` (sha256
`590f8834...`), restart the service, re-hash on casper.

## 6. Lane inventory

- `patch/patch_rowscale_fact.py` — fail-closed patcher (pinned sha, anchors,
  byte-parity, idempotent).
- `patch/llm.w8a-combined.rowscale-factfix.loom` (+ `.sha256`) — candidate.
- `records/audit-{base,patched}.json` — per-program audit artifacts.
- `records/check-contract-matrix-20261217.txt` — full before/after matrix.
- `records/compile-{base,patched}-{gfx1201,gfx1101}.hsaco` — parity artifacts.
- Original `casper-deployed.w8a-combined.loom` untouched (sha 534f6e73...,
  byte-identical to live casper; the pins index and w8a KB entry pin that
  identity, so it must not be rewritten in place).
