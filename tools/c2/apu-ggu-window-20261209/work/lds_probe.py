#!/usr/bin/env python3
"""lds_probe.py - find the maximum per-workgroup LDS loom-compile accepts for gfx1151.

Takes the deployed base kernel text (work/base-kernel.loom, extracted from
llm.loom c8ab834b...) and rebuilds single-kernel modules whose three
buffer.alloca<workgroup> sizes sum to a target byte count, then compiles each
with the SDK 0.3.0 loom-compile --target=amdgpu:gfx1151 and reads
local_memory_bytes / residency out of the compile report.

x_stage carries the extra bytes (w_stage and w2_stage stay at 9216 B, the
value the base uses), so the target is reached without touching the padded row
widths the base kernel declares.
"""
import json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
LANE = os.path.dirname(HERE)
BASE = os.path.join(HERE, 'base-kernel.loom')          # lines 4911-5477 of the program
PROGRAM = os.path.join(HERE, 'base.loom')             # llm.loom c8ab834b... (symlink)
KERNEL_LO, KERNEL_HI = 4911, 5477                     # the m128i kernel's line range
LOOM = '/home/austinsr/loom-0.3.0/.venv/bin/loom-compile'
K = 'g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i'
W_BASE = 9216                      # w_stage and w2_stage, unchanged
X_BASE = 18432                     # x_stage at 128x72xf16

def module_for(total):
    """Full program text with the m128i kernel's x_stage resized so the workgroup's
    LDS totals `total` bytes (w_stage/w2_stage keep the base 9216 B each). The
    kernel is patched inside the full program because it references the
    module-local @g_nvfp4_deq16_low; patching only its own line range keeps every
    other kernel byte-identical."""
    x = total - 2 * W_BASE
    if x < X_BASE:
        raise SystemExit('target %d below base x_stage %d + 2*%d' % (total, X_BASE, W_BASE))
    body = open(BASE).read()
    assert ('%%x_bytes = index.constant %d : offset' % X_BASE) in body
    body = body.replace('%%x_bytes = index.constant %d : offset' % X_BASE,
                        '%%x_bytes = index.constant %d : offset' % x, 1)
    lines = open(PROGRAM).read().split('\n')
    head, tail = lines[:KERNEL_LO - 1], lines[KERNEL_HI:]
    return '\n'.join(head + body.rstrip('\n').split('\n') + tail)

def compile_size(total, outdir):
    os.makedirs(outdir, exist_ok=True)
    src = os.path.join(outdir, 'p%d.loom' % total)
    with open(src, 'w') as f:
        f.write(module_for(total))
    hs = os.path.join(outdir, 'p%d.hsaco' % total)
    rp = os.path.join(outdir, 'p%d.report.json' % total)
    p = subprocess.run([LOOM, src, '--target=amdgpu:gfx1151', '--format=amdgpu-hsaco',
                        '--root=@' + K, '--output=' + hs,
                        '--compile-report=summary', '--compile-report-output=' + rp],
                       capture_output=True, text=True)
    row = {'target_bytes': total, 'rc': p.returncode}
    err = (p.stderr or '').strip().splitlines()
    row['stderr_first'] = err[0][:200] if err else ''
    if os.path.exists(rp):
        r = json.load(open(rp))
        e = r.get('entries')
        if isinstance(e, dict) and 'rows' in e:
            ent = e['rows'][0]
        elif isinstance(e, list):
            ent = e[0]
        else:
            ent = {}
        tr = ent.get('target_resources') or r.get('target_resources') or {}
        row['local_memory_bytes'] = ent.get('local_memory_bytes')
        res = tr.get('residency', {})
        row['current_tier'] = res.get('current_tier')
        row['launchable'] = res.get('launchable')
        ulr = res.get('unique_limiting_resource') or {}
        row['limiting'] = ulr.get('name')
    if os.path.exists(hs):
        row['hsaco_bytes'] = os.path.getsize(hs)
    else:
        row['hsaco_bytes'] = None
    return row

if __name__ == '__main__':
    targets = [int(a) for a in sys.argv[1:]] or [36864, 55296, 65536, 65552, 69632, 69640, 98304, 131072, 131080]
    out = os.path.join(LANE, 'probe')
    rows = [compile_size(t, out) for t in targets]
    txt = '\n'.join(json.dumps(r) for r in rows)
    open(os.path.join(out, 'probe-results.jsonl'), 'w').write(txt + '\n')
    print(txt)
