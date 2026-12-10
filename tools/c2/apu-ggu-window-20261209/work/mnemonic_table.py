#!/usr/bin/env python3
"""Per-mnemonic execution table for both arms, in wave and iteration units.

Inputs are the emulator's own instruction-mix JSONs (the same files `extract_counters.py`
reads); k=36 is the K-loop trip count, derived from the matrix family (v_wmma executions per
wave / v_wmma sites in the body) and identical for both arms.

Column semantics: `per_wave` counts everything the wave executed, in-loop and out-of-loop;
`per_iter` divides by k and is only the *in-loop* count for mnemonics that never execute
outside the loop (matrix, the LDS payload ops). For everything else `per_iter` is an upper
bound on the in-loop count, which is why `site_census`-style attribution matters; the file
records both so a reader can tell them apart.
"""
import json, os

B = 'tools/c2/apu-ggu-tile2-20261209'
K = 36
WAVES = {'base': 1152, 'variant_n128': 576}          # workgroups x waves_per_workgroup
MIX = {'base': f'{B}/work/base-instr-mix.json',
       'variant_n128': f'{B}/work/variant-instr-mix.json'}

out = {}
for arm, path in MIX.items():
    mix = json.load(open(path))
    w = WAVES[arm]
    assert mix['wave_instructions'] / w > 0
    fams = {}
    for name, rec in mix['mnemonics'].items():
        fams.setdefault(rec['family'], []).append(dict(
            mnemonic=name, executions=rec['executions'],
            per_wave=round(rec['executions'] / w, 3),
            per_iter=round(rec['executions'] / w / K, 3)))
    out[arm] = dict(mix=path, dispatch_id=mix['dispatch_id'], grid=mix['grid'],
                    workgroups=mix['workgroups'], waves_per_workgroup=mix['waves_per_workgroup'],
                    wave_instructions=mix['wave_instructions'],
                    per_wave_instructions=round(mix['wave_instructions'] / w, 3),
                    families={f: dict(total=round(sum(r['executions'] for r in rows) / w, 3),
                                      rows=sorted(rows, key=lambda r: -r['executions']))
                              for f, rows in sorted(fams.items())})

os.makedirs(f'{B}/counter', exist_ok=True)
with open(f'{B}/counter/base-vs-variant.mnemonics.json', 'w') as f:
    json.dump(out, f, indent=1)
print(f'wrote {B}/counter/base-vs-variant.mnemonics.json')
for arm, d in out.items():
    print(arm, {f: v['total'] for f, v in d['families'].items()})
