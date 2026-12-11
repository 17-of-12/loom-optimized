# KL L4 — L2 instrument run sheet (card day, after the C1/C2 window)

Pre-registered: `records/kl2-pre-registration-20261211.json`. Every sha below was read back
from the bench on 2026-12-11; if any check fails, stop — do not patch shas.

## State as of 2026-12-11 (build/preflight complete)

| item | location (bench `austinsr@192.168.6.143`) | sha256 (first 16) |
|---|---|---|
| arm packages | `/home/austinsr/kl-l4-20261211/caps/{base-seq,c1-seq}/` | see `window/kl-build.json` (`a4281a44…`) |
| arm decks | `window/deck-{base-seq,c1-seq}.json` | `da399122…` / `94ca0102…` |
| arm protocol | `window/kl2_arm.sh` | `dd8e3609…` |
| serve script | `window/serve_deck.sh` | `b6e14985…` (== apu-rebase-l2-20261207 copy) |
| capture kernel hsaco | `compile/{base-seq,c1-seq}.g_logits_capture.hsaco` (9,184 B) | `e08fe489…` (byte-identical across arms) |
| corpus | `/tmp/kl-entropy.txt` (tree copy in `tools/c2/kl-capture-corpus/`) | `030644e7…` |
| drivers | `tools/kl-depth2.py`, `tools/kl-stats.py` | `4a12e557…`, `60448f59…` |

Geometry (both arms): `kind sequence, max_sessions 1, rows 4, context 196,608, prefill 1,024,
draft_depth 3, 64 GiB pool`. Rationale: 512-token appends = 1 span each, capture slots
`min(196608/1024, 4) = 4 ≥ 1`; grid 4×196,608 positions × 20,480 B = 16.1 GiB, well inside the
pool. Mirror of the proven spangard card regime with APU production context/draft.

## 0. Preconditions (on the bench, before touching the service)

```bash
cd /home/austinsr/kl-l4-20261211
# production must be live and healthy (the C1/C2 window has finished and restored):
curl -s -m 10 http://127.0.0.1:8402/v1/models
systemctl is-active loom-serve-apu
# corpus still present (restore from the tree copy + re-verify if not):
sha256sum /tmp/kl-entropy.txt   # 030644e77e5e5a2d1358c72e05f019897b2ee0dc3856f565e4df174081cbc4c3
```

## 1. Arms (base first, then c1; ~2 h each incl. cold serve compile + capture)

```bash
cd /home/austinsr/kl-l4-20261211
bash window/kl2_arm.sh base-seq     # stops only after production is restored + verified
#   — if this arm's capture fails or restore fails: STOP. Do not run c1. Restore is
#     automatic (EXIT trap); a failed restore needs manual intervention on the bench.
bash window/kl2_arm.sh c1-seq
```

Each arm: preconditions (sha checks, no service touch) → snapshot production units+deck →
stop pool guard → `serve_deck.sh` arm deck (`PROBE_TIMEOUT=1500`, `--no-test`: the sequence
arm has no chat endpoint) → bounded capture probe (30×20 s) → capture driver
(`/usr/bin/python3 tools/kl-depth2.py … 512`, timeout 3600) → 360-row check →
`serve_deck.sh` production deck (FULL test) → verify (unit shas == snapshot, unit active,
`/v1/models`, real 17×23→391 completion) → restart guard.

Artifacts per arm: `window/run-<arm>/{log,probe.log,capture.log,kl2-<arm>.npz,deploy-*.log,
prod-*.unit,prod-deck.json,prod-shas}`.

## 2. Compare + record

```bash
cd /home/austinsr/kl-l4-20261211
/usr/bin/python3 tools/kl-stats.py window/run-base-seq/kl2-base-seq.npz window/run-c1-seq/kl2-c1-seq.npz | tee window/kl2-stats.txt
sha256sum window/run-*/kl2-*.npz window/kl2-stats.txt
```

Write `records/kl2-result-<date>.json` on the bench (KL stats, both npz shas + row counts,
arm/deck/tool shas from this sheet, production-restore evidence: final unit shas + the
17×23→391 line from the last `verify_production`), then pull it plus `window/kl2-stats.txt`
into `tools/c2/kl2-l4-20261211/records/` here and run `python3 gate/derive.py` if any number
lands in a table.

## Gates

- **Row gate**: exactly 360 rows per arm npz (184,000/512). Fewer → trap-3 stale/zero rows → arm invalid.
- **Restore gate**: after each arm, production unit+guard shas == pre-arm snapshot, unit active,
  `/v1/models` lists the production model, real completion 17×23 → 391.
- **KL gate** (pre-registered): full-vocab KL mean expected ≲ 1e-3 (C1 is a numerically-
  equivalent hoist; the f16/fp8 precedent was 3.04e-3). Mean > 1e-2 or top-1 agreement < 99% →
  C1 is not distributionally equivalent → the hoist must not ship without review.
