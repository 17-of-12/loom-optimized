import json, os, sys, hashlib, glob

# --- write-safety (tools/writesafety.py): no driver writes committed evidence --
import os as _ws_os, sys as _ws_sys
_ws_d = _ws_os.path.dirname(_ws_os.path.abspath(__file__))
while _ws_d != _ws_os.path.dirname(_ws_d) and not _ws_os.path.exists(
        _ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    _ws_d = _ws_os.path.dirname(_ws_d)
if not _ws_os.path.exists(_ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    raise SystemExit("WRITESAFETY_MISSING: no tools/writesafety.py above %s" % _ws_d)
_ws_sys.path.insert(0, _ws_os.path.join(_ws_d, "tools"))
import writesafety
WS_WORK = writesafety.lane_work_for(__file__)
# -----------------------------------------------------------------------------
L1 = os.path.abspath('work/l1')
sys.path.insert(0, L1)
def sha(p):
    h = hashlib.sha256()
    h.update(open(p, 'rb').read())
    return h.hexdigest()
rec = {"schema": "fp4q2-l1-arms/1", "lane": "apu-kv-fp4q-20261209",
       "predecessor_lane": "apu-kv-fp4f-20261209 (commit 5abff84, merged; work/l1 and records/ copied forward)",
       "harness_change": {
           "summary": "one row model in gen_inputs (single `half()` accessor for the two "
                      "addressing models), and the oracle's fp4 answers; see the file comments",
           "changed_files": {f: sha(os.path.join(L1, f)) for f in
                             ("gen_inputs.py", "oracle.py", "chain3.py", "bounds.py")},
           "unchanged_files": {f: sha(os.path.join(L1, f)) for f in
                               ("chain-gate.py", "chain_metric.py", "controls.py")},
           "carried_from_predecessor": {
               "record": "records/l1-arms.json (schema fp4f-l1-arms/1)",
               "arms_A_and_B_were": "both REFUSED with `ARENA_ROW_MODEL` -- the fixture had no "
                                   "host representation for an fp4 position record; they now run"},
       },
       "maps": {
           "own": {"file": "work/l1/kernel-map.fp4q2-own.json", "name": "fp4q2",
                   "program": os.path.join(os.path.dirname(L1), 'out', 'llm.fp4f-final.loom'),
                   "program_sha256": sha(os.path.join(os.path.dirname(L1), 'out', 'llm.fp4f-final.loom')),
                   "hsaco_dir": os.path.join(os.path.dirname(L1), 'compile1151')},
           "rfp8": {"file": "work/l1/kernel-map.fp4q2-rfp8.json", "name": "fp4q2-rfp8",
                    "program": os.path.join(os.path.dirname(L1), 'out', 'llm.fp4f-final.loom'),
                    "program_sha256": sha(os.path.join(os.path.dirname(L1), 'out', 'llm.fp4f-final.loom')),
                    "hsaco_dir": os.path.join(os.path.dirname(L1), 'compile1151')},
           "ref": {"file": "work/l1/kernel-map.ref.json", "name": "rebase-fp8-honest",
                   "copied_from": "/home/user/projects/loom-optimized/tools/c2/apu-rebase-20261206/kernel-map.l1.json",
                   "program": "/home/user/projects/loom-optimized/tools/c2/apu-rebase-20261206/out/llm.rebase-fp8.honest.loom",
                   "program_sha256": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"},
       }}
arms = []
for d in sorted(glob.glob(os.path.join(L1, 'runs/chain3/*/chain3_results.json'))):
    r = json.load(open(d))
    s = r['shape']
    arm = {"arm": r.get('target'), "map": os.path.relpath(r.get('kernel_map', ''), os.path.dirname(L1)) if os.path.isabs(r.get('kernel_map','')) else r.get('kernel_map'),
           "run_record": os.path.relpath(d, os.path.dirname(L1)),
           "command": "python3 chain3.py --mode program --kernel-map %s --layer 7 --page-map identity"
                      % os.path.basename(r.get('kernel_map', '')),
           "shape": {"pool": s.get('pool'), "layer": s.get('layer'),
                     "pos_bytes": s.get('arena_plane_bytes'),
                     "addressing_model": (s.get('addressing') or {}).get('model'),
                     "addressing": (s.get('addressing') or {}).get('addressing'),
                     "kv_gap": (s.get('addressing') or {}).get('kv_gap'),
                     "plane_halves": {k: {kk: vv for kk, vv in (s.get('addressing') or {}).get('plane', {}).get(k, {}).items() if kk in ('off', 'bytes', 'payload', 'scale', 'group', 'carrier')}
                                      for k in ('k', 'v')},
                     "kernels": sorted((r.get('target') and list(s.get('kernels', {}).keys())) or [])},
           "reader_arena": r.get('reader_arena'),
           "stages": {}}
    for k, v in r['stages'].items():
        sc = v.get('score')
        if isinstance(sc, list):
            sc = {b.get('buffer'): {kk: vv for kk, vv in b.items() if kk != 'buffer'}
                  for b in sc if isinstance(b, dict)}
        arm['stages'][k] = {"rc": v.get('rc'), "last": v.get('last'),
                            "score": sc,
                            "max_offset": v.get('max_offset'), "arena_bytes": v.get('arena_bytes'),
                            "verdict": v.get('verdict')}
    arms.append(arm)
rec['arms'] = arms
# per-kernel geometries, straight from bounds.kernel_geometry (the same call §4's table cites)
import bounds
for a in arms:
    mp = os.path.normpath(os.path.join('work', a['map']))
    m = json.load(open(mp))
    a['map_kernels'] = m['kernels']
    a['geometries'] = {}
    for kind, sym in sorted(m['kernels'].items()):
        try:
            g = bounds.kernel_geometry(m['program'], sym)
            a['geometries'][kind] = {k: g[k] for k in
                                     ('pos_bytes', 'arena_elem', 'row_bytes', 'view_bytes')
                                     if k in g}
        except Exception as e:
            a['geometries'][kind] = {"error": "%s: %s" % (type(e).__name__, str(e)[:120])}

_ao = writesafety.resolve_out(_ws_os.path.join(_ws_os.getcwd(), 'records', 'l1-arms-fp4q2.json'),
                              what='L1 arms record', argv=_ws_sys.argv[1:], lane_work=WS_WORK)
with open(_ao, 'w') as _afh:
    json.dump(rec, _afh, indent=1)
    _afh.write('\n')
print('wrote', _ao, os.path.getsize(_ao), 'bytes')
