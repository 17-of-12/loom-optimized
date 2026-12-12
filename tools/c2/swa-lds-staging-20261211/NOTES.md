# NOTES — how to reproduce, and what it cost

All steps local (this box, no card, no service). Wall times measured on this machine.

```bash
# 0. worktree + base (already done; recorded for the next lane)
cd /home/user/projects/loom-optimized
git worktree add -b swastage/build-20261211 /home/austinsr/wt/swastage HEAD
cd /home/austinsr/wt/swastage
cp /home/user/projects/inkling/tmp/reproduce/apu/llm.loom \
   tools/c2/swa-lds-staging-20261211/base.loom
# sha256 c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3  (110,227 lines)
# = lean-kernel:docs/51-DEPLOYED-KERNEL-INDEX-APU.md header sha

D=tools/c2/swa-lds-staging-20261211
P=/home/austinsr/loom/.venv/bin

# 1. patch (fail-closed: base sha pin, line anchors, SSA collision scan, brace balance)
python3 $D/patch_swa_staging.py $D/base.loom $D/variant.loom \
  --expect-sha256 c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3

# 2. L0: compile both arms (~90 s each)
$P/loom-compile $D/base.loom   --target=amdgpu:gfx1151 --format=amdgpu-hsaco --root=@g_ink_attn_split_swa --output=$D/base_swa.hsaco
$P/loom-compile $D/variant.loom --target=amdgpu:gfx1151 --format=amdgpu-hsaco --root=@g_ink_attn_split_swa --output=$D/variant_swa.hsaco

# 3. allocation checker: standalone + compare (the C1 wedge guard; ~40 s each)
S=/home/user/projects/loom-optimized/tools/c2/apu-swastage-20261211
python3 $S/allocation-check.py $D/base.loom
python3 $S/allocation-check.py $D/variant.loom
python3 $S/allocation-check.py $D/variant.loom --compare $D/base.loom $D/variant.loom

# 4. L1 bridge, byte-identity (gfx1151; ~90 s per leg; 4 legs)
cd $D
python3 run_l1.py near   # pos=10,   s_eff=2,  partial pages 6+5
python3 run_l1.py deep   # pos=1023, s_eff=64, full 8x8 pages
# outputs + shas: records/l1-{near,deep}.json; per-leg logs: l1/<shape>/<arm>/*.log
```

## Costs (measured)

| step | wall |
|---|---|
| patch | <1 s |
| one `loom-compile` (hsaco) | ~90 s |
| one `allocation-check.py` run | ~40 s |
| one L1 leg (bridge pair) | ~90 s |
| full gate sequence (both arms) | ~12 min |
| total lane (incl. two compile-fix rounds for the `range`/SUBRANGE proofs) | ~7 h wall, of which ~2 h were the two failed compile attempts and reading the bridge scripts |

## Gotchas hit (encoded in the patcher now)

1. **`range(x, lo, hi)` hi is inclusive** in this IR. The loop-IV page index needs
   `[range(%pg, 0, PGS-1)]`; writing `0, 8` fails SUBRANGE/011 on the view op.
2. New SSA names must not collide anywhere in the file (the patcher scans; the first draft
   collided on 8 names because it derived candidates from tokens).
3. The LDS page views + slot-index SSA must be declared in the region **replaced** by the body
   rewrite (inside `func`), not in the `main`-side view block — the first draft emitted the
   preamble twice and the file no longer parsed.
4. `run_bridge.sh` resolves `hsaco` relative to its workdir: the L1 runner copies
   `base_swa.hsaco` / `variant_swa.hsaco` into each leg's workdir.
5. The tick model's device is 16 CUs × 1 SIMD × 64 KB LDS — the compile preset's occupancy
   domain is 131,072 B (2-CU). They disagree 2× on the LDS pool; trust the device figure for the
   card (see `REPORT.md` §4).
