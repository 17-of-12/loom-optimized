# apu-attn-chain-20261208 — work/ and records/

Device-vs-oracle verification of the attention split/combine family on the rocjitsu
gfx1151 emulator. CPU only; no card, no service, no deploy. Read `../REPORT.md`.

## Files

| file | role |
|---|---|
| `attn_oracle.py` | the four kernel bodies written a second time (dense / swa / swa-span split + combine), the exact-rational score, the single-shot reference, the Q8 tail, and the three oracle mutations |
| `attn_chain.py` | fixtures (`CASES`), specs, compile, the two-dispatch chain driver, the staged scoring with named steps, the five controls, the records |
| `records/*.json` | one record per case: manifest (fixtures + sha256, kernel shas, dispatch wall times, arena bound/margin), every step's `max_abs` / `n_exact` / bound / first disagreement, the fixture-degeneracy block, and the five control scorings |
| `records/summary.json`, `records/controls.json` | the two cross-case tables, as printed |
| `runs/` | the same records as written by the last sweep (identical to `records/`) |

## Reproduce

```bash
cd /home/user/projects/loom-optimized/tools/c2/apu-attn-chain-20261208/work
python3 attn_chain.py --list                                  # 20 cases, s_eff 1..64
timeout 3000 python3 attn_chain.py --all --controls --timeout 600   # 6 m 28 s
python3 attn_chain.py --case dense-nk17 --controls             # one case, 1.3 s
python3 attn_chain.py --case dense-nk129 --no-run --out <dir>  # re-score only
```

Scratch (fixtures, hsacos, run dirs, plugin logs) goes to
`/home/austinsr/tmp/apu-attn-chain-20261208/` — never `/tmp` (usrquota tmpfs, AGENTS trap
22) and never into this tree. `--rundir` moves it; `--out` moves the records.

Every dispatch is `run_bridge.sh <dir> <spec> 600` (the third argument is a `timeout`
inside the bridge) under a `subprocess.run(timeout=...)`, and every kernel invocation in
this work is ≤ 1.0 s of emulator time.

## The one thing to keep

`COMPOSE_max_abs / amax` is 0.0037 .. 0.0040 on all 20 cases at every split count from 1 to
64. The combine's own resolution is `amax/254 = 0.00394*amax`, so the composed device
output is at the quantisation floor of a single-shot reference everywhere measured — and
`q8` (device int8 codes that differ from the oracle's) is 0/3072 (0/12288 for the 4-token
spans) in every case.