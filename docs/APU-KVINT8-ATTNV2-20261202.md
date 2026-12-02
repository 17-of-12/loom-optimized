# APU int8 KV × V2 attention: composition test on balthasar (2026-12-02)

Status: **the composition does not build.** The two patches overlap in `g_ink_attn_split`'s
K-read unit; the fail-closed chain halts at the first int8 stage in *both* orders. No
`Inkling-int8v2` package created; :8402 untouched.

## 1. Patch chain (defined order: V2 → int8 store → read → storage → dynfix)

Unmodified published patchers (`attnvar-20261202/patch_v2.py`, `kvint8-sidecar-20261201/patch_sidecar.py`,
`kvint8-dynfix-20261201/patch_dynstore.py`) on copies of stock. Chain + log: `loom-optimized/tools/c2/kvint8v2-20261202/{chain_int8v2.py,work/chain.log}`.

| stage | gates | result |
|---|---|---|
| 0 input | stock llm `113c95b7adade76d…`, storage `5133094f…` | OK (byte-identical to APU `Inkling-2-Mini-fp8kv`) |
| 1 V2 | 12/12 site pre-check; output sha assert | OK `9f9f0426a1bd3ea4…` (byte-identical to deployed `Inkling-attnv2`) |
| 2 int8 store | site pre-check anchor 1/1, K block 2/2 — disjoint, OK; **input sha pin** | **REFUSE** `9f9f0426… != 113c95b7…` → **chain halts** |
| 3–5 read / storage / dynfix | — | unreachable |

D1 (diagnostic; repinned store applied cleanly, then read-site audit of `g_ink_attn_split`):
pos_bytes 1/1, ko_base 1/1, **K read unit @ indent 14: 0 found, 2 expected**, indent-16
copies 2/2 — V2 *moved* the stock loop (re-indented into the partial-page else branch) and
replaced the full-page pool K read with a wave-0 staging burst (2 e4m3 pool→LDS loads) and
phase-2 LDS compute reads (2× `%ldsv[0,%j,%lane,0]`), none templated by the int8 read patch.
`stage_read` verbatim: `FAIL: stage_read/g_ink_attn_split/unit(14): expected 2, found 0`.

Order B (int8 first): int8 chain reproduces llm `37e60bdc…` / storage `02d7ffbb…`, dynfix
`e5395f7b…` (byte-identical to deployed `Inkling-int8v3`); **V2 then REFUSES at its stock
sha pin** (`e5395f7b… != 113c95b7…`). Both orders halt at the first published gate. The
"disjoint regions" premise holds for store/scale-arena/storage (pre-checks pass) but not
for `g_ink_attn_split`.

D3 (diagnostic; throwaway): V2 pin bypassed → `patch()` applies (near/far loop headers survive int8) →
artifact `7feb925c2a2c472b…` → `check_pairing.py`: **PAIRING FAIL — "paged K format split:
families ['e4m3','int8']"** (33 K sites; forced fast path reads int8 codes as e4m3). Forcing = silent corruption; the refusal is correct.

## 2. Verify before loading

- Compile gfx1151+gfx1201: **N/A** — no composed program (each constituent holds its 14/14-root compile gate: dynfix gate, attnvar variants gate).
- L1 check (`check_check.py`): **N/A** on the composed kernel — its oracle decodes the arena as e4m3, the wrong oracle for an int8 kernel. The right one is the int8 dequant oracle (int8 codes × f16 per-32-block scale from the `pool×16384` side arena, f64 split-K recompute, bit-exact single-key pin — `check_sidecar.py` design), plus V2's structural case: partial-page else path bit-identical to the non-V2 int8 kernel. Both oracles exist; only the composed kernel is missing.

## 3. Four-arm A/B at 127K (three pairs)

Not run: the `int8+V2` arm does not exist, and the interleaved design exists precisely to
compare it in-regime. Prior-window single wins (different regimes; not composable): V2
−48.6 % kernel / +35.7 % e2e vs stock (17.98→24.40 tok/s, contended); int8 11.44 tok/s @127K vs 7.06 fp8 (contended; light vs heavy differ).

| regime | arm | e2e tok/s | `g_ink_attn_split` µs/launch | pairs |
|---|---|---|---|---|
| — | fp8 stock | prior 17.98 (contended) | prior 3495 | — |
| — | fp8+V2 | prior 24.40 (contended) | prior 1798 | — |
| — | int8 stock | prior 11.44 (contended) | not profiled | — |
| — | int8+V2 | **does not exist** | **does not exist** | — |

## 4. Composition verdict

**They do not compose — they interfere at the patch level.** Both wins live in
`g_ink_attn_split`: V2 rewrites exactly the near/far per-token block, and the int8 K dequant
(`extf(i8)×d16` + side-arena scale load, two units) sits inside that block. The performance
question (add / multiply / interfere) is unmeasurable — no program exists with both wins
active, so no in-regime arithmetic can be computed. Measured: store/scale/storage halves
are site-disjoint and apply cleanly on V2-ified code; the kernel needs a *new* variant (int8 codes staged to LDS + per-token scale dequant in phase 2) with its own L1 gate — new kernel authoring, outside "apply the two patches" scope.

## 5. Quality on the composed arm

N/A — no composed package. (Prior windows: int8v3 recovered the 127K needle, 17×23→391; attnv2 recovered needle, 391.)

## 6. Restore read-back (:8402)

- `loom-serve` 0.3.0 pid 787634, deck **k-r8-p4096** (stock `Inkling-2-Mini-fp8kv`, llm `113c95b7…`), pool elastic 28 GiB, gfx1151; up 34 min at read-back.
- `/v1/status`: `id: k-r8-p4096`, `registration: ready`, parameters `phase: ready`, admission open, 0 queued / 0 active.
- One completion: "What is 17 x 23?" (max_tokens 128) → **"391"** (29 prompt / 49 completion).

## 7. Boundaries honored

Copies only (`tools/c2/kvint8v2-20261202/`); no APU package, no restart, `evidence/` untouched, no git commit, `timeout` on every remote call.
