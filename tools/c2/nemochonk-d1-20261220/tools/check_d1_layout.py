#!/usr/bin/env python3
"""check_d1_layout.py — static layout checker for the D1 candidate (no device, no card).

Ground truth: PLAN-ARCHITECT-v2.md D1 section + the kernel file header contract
(candidate/program/kernel/nc_glue_mxfp4_prep.loom). Verifies, fail-closed:

  1. Geometry identities per glue kind: OUT = IN + DP + SC, DP = N*K/2, SC = N*K/32,
     IN = N*row_in with row_in = K*34/32 (Q8_0), and the +444,530,688 B/step delta.
  2. Kernel addressing: per-kind constants parsed from the kernel file, then an
     address-space proof — read region == Q8 region [0, IN), data write region ==
     [IN, IN+DP), scale write region == [IN+DP, OUT), pairwise disjoint, in-bounds.
  3. Policy table in nc_weights.loom: 38 bytes, table[b]==1 iff b in the 28-block
     MoE set, blk.40 unrepresentable, 10 rodata defs decoding to the expected
     config key / suffixes / root-command names.
  4. Candidate tree state: the three patched files match patch-report.json shas,
     the new kernel file matches records/d1-kernel-sha.txt, and every other .loom
     file is byte-identical to its d7abdb56-tree source (base 0f0e1e17 tree or the
     committed d7abdb56 snapshot overlay).
  5. decl/launch rewrite counts in nc_verify.loom / nc_epoch.loom.
  6. records/algo-equivalence.json: 0 mismatches, selftest sha matches.

Exit 0 iff every check passes.
"""
import hashlib, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
CAND = os.path.join(ROOT, "candidate")
REPO = "/home/user/projects/loom-optimized"
BASE_TREE = os.path.join(REPO, "tools/c2/nemochonk-20261218/upstream/gguf-loom-0f0e1e17")
SNAP = os.path.join(REPO, "tools/c2/nemochonk-d7abdb56-rebase-20261219/upstream/gguf-loom-d7abdb56")
IDENTITY = os.path.join(REPO, "tools/c2/nemochonk-d7abdb56-rebase-20261219/records/identity.json")
CAND_PROG = os.path.join(CAND, "program")

FAILS = []
def ck(cond, msg):
    if not cond:
        FAILS.append(msg)

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()

# ---------------------------------------------------------------- geometry
# Ground truth from the kernel header contract + PLAN-ARCHITECT-v2 D1:
#   kind: (tensor, K, N, IN=Q8 bytes, DP=data plane, SC=scale plane, OUT=view,
#          rb_in=Q8 row, rb_data=K/2, rb_sc=K/32, NB=K/32)
KINDS = {
    "su": ("blk.N.ffn_up_shexp.weight",   3072, 4096, 13369344, 6291456, 393216, 20054016, 3264, 1536, 96, 96),
    "sd": ("blk.N.ffn_down_shexp.weight", 4096, 3072, 13369344, 6291456, 393216, 20054016, 4352, 2048, 128, 128),
    "lu": ("blk.N.ffn_latent_up.weight",   768, 3072,  2506752, 1179648,  73728,  3760128,  816,  384,  24,  24),
    "ld": ("blk.N.ffn_latent_down.weight", 3072,  768,  2506752, 1179648,  73728,  3760128, 3264, 1536,  96,  96),
}
for kind, (name, K, N, IN, DP, SC, OUT, rb_in, rb_data, rb_sc, NB) in KINDS.items():
    ck(OUT == IN + DP + SC, f"{kind}: OUT != IN+DP+SC")
    ck(DP == N * K // 2, f"{kind}: DP != N*K/2")
    ck(SC == N * K // 32, f"{kind}: SC != N*K/32")
    ck(IN == N * rb_in, f"{kind}: IN != N*row_in")
    ck(rb_in == K * 34 // 32, f"{kind}: row_in != Q8_0 row (K*34/32)")
    ck(rb_data == K // 2 and rb_sc == K // 32 and NB == K // 32, f"{kind}: plane strides")
DELTA_PER_BLOCK = 2 * (20054016 - 13369344) + 2 * (3760128 - 2506752)
ck(DELTA_PER_BLOCK == 15876096, f"delta per block {DELTA_PER_BLOCK} != 15876096")
ck(DELTA_PER_BLOCK * 28 == 444530688, "delta total != 444530688")

# ---------------------------------------------------------------- kernel addressing
kern_path = os.path.join(CAND_PROG, "kernel", "nc_glue_mxfp4_prep.loom")
kern_src = open(kern_path).read()

def const_in(section, name):
    m = re.search(rf"%{name} = index\.constant (\d+) : (?:index|offset)", section)
    return int(m.group(1)) if m else None

for kind, (name, K, N, IN, DP, SC, OUT, rb_in, rb_data, rb_sc, NB) in KINDS.items():
    sec = re.search('export\\("nc_glue_quant_' + kind + '_kern"\\).*?\\n}(?:\\n|\\Z)', kern_src, re.S)
    ck(sec is not None, f"{kind}: kernel section not found")
    if not sec:
        continue
    s = sec.group(0)
    c_rb_in, c_rb_data, c_rb_sc = const_in(s, "rb_in"), const_in(s, "rb_data"), const_in(s, "rb_sc")
    c_dp, c_rep, c_nb, c_cwg = const_in(s, "dp"), const_in(s, "rep_off"), const_in(s, "nb_lim"), const_in(s, "cwg")
    c34, c16, c1o = const_in(s, "c34"), const_in(s, "c16"), const_in(s, "c1o")
    ck((c_rb_in, c_rb_data, c_rb_sc, c_dp, c_rep, c_nb, c_cwg) == (rb_in, rb_data, rb_sc, DP, IN, NB, N),
       f"{kind}: kernel constants {(c_rb_in, c_rb_data, c_rb_sc, c_dp, c_rep, c_nb, c_cwg)} != "
       f"expected {(rb_in, rb_data, rb_sc, DP, IN, NB, N)}")
    ck((c34, c16, c1o) == (34, 16, 1), f"{kind}: block/word strides {(c34, c16, c1o)} != (34, 16, 1)")
    # fixed addressing text
    ck("%in_dp = index.add %in_org, %rep_off : offset" in s, f"{kind}: data base not anchored at replica start")
    ck("%in_sc = index.add %in_dp, %dp : offset" in s, f"{kind}: scale base not derived from data plane size")
    ck("%sc_org = index.add %in_sc, %ro_bo_s : offset" in s, f"{kind}: scale plane not offset past data plane")
    # address-space proof (in_off = 0 convention; ranges via stride arithmetic)
    read_hi = c_cwg * c_rb_in                      # Q8 read region [0, read_hi)
    data_lo, data_hi = c_rep, c_rep + c_cwg * c_rb_data
    sc_lo, sc_hi = c_rep + c_dp, c_rep + c_dp + c_cwg * c_rb_sc
    ck(read_hi == IN, f"{kind}: read region {read_hi} != Q8 region IN={IN}")
    ck((data_lo, data_hi) == (IN, IN + DP), f"{kind}: data write region != [IN, IN+DP)")
    ck((sc_lo, sc_hi) == (IN + DP, OUT), f"{kind}: scale write region != [IN+DP, OUT)")
    ck(sc_hi <= OUT, f"{kind}: scale write exceeds OUT")
    ck(read_hi <= data_lo, f"{kind}: read region overlaps data plane")
    ck(data_hi <= sc_lo, f"{kind}: data plane overlaps scale plane")

copy_sec = re.search('export\\("nc_glue_copy_kern"\\).*?\\n}(?:\\n|\\Z)', kern_src, re.S)
ck(copy_sec is not None, "copy kernel section missing")
if copy_sec:
    c_cwg = const_in(copy_sec.group(0), "cwg")
    ck(c_cwg == 3264, f"copy kernel workgroups {c_cwg} != 3264")
    ck(c_cwg * 256 * 16 == 13369344, "copy kernel coverage != max IN (13,369,344)")
    ck(13369344 % 16 == 0 and 2506752 % 16 == 0, "copy kernel sizes not multiples of 16")

# ---------------------------------------------------------------- policy table
BLOCKS = [3, 4, 5, 7, 8, 9, 10, 12, 13, 14, 15, 17, 18, 19, 20,
          22, 23, 24, 25, 27, 28, 29, 30, 32, 33, 34, 36, 37]
policy_src = open(os.path.join(CAND_PROG, "nc_weights.loom")).read()
m = re.search(r'@nc_w_gtbl\s*=\s*bytes\("([0-9a-f]+)"\)', policy_src)
ck(m is not None, "policy table rodata @nc_w_gtbl not found")
if m:
    data = bytes.fromhex(m.group(1))
    ck(len(data) == 38, f"policy table {len(data)} bytes != 38")
    ck(set(data) <= {0, 1}, "policy table has non-0/1 bytes")
    ck(sum(data) == 28, f"policy table has {sum(data)} set blocks, expected 28")
    on = [b for b in range(38) if data[b] == 1]
    ck(on == BLOCKS, f"policy table block set != the 28-block MoE set")
    # blk.40 is unrepresentable (table covers 0..37) AND the eligibility helper bounds n < 38
    ck("%n_ok = scalar.cmpi ult, %n_i, %c38 : i32" in policy_src, "eligibility helper missing n < 38 bound")
# the 10 rodata defs
expect_rodata = {
    "@nc_w_gkey": "nc.glue_prep_input",
    "@nc_w_suf_su": ".ffn_up_shexp.weight",
    "@nc_w_suf_sd": ".ffn_down_shexp.weight",
    "@nc_w_suf_lu": ".ffn_latent_up.weight",
    "@nc_w_suf_ld": ".ffn_latent_down.weight",
    "@nc_w_root_su": "nc_prep_glue_su_mxfp4",
    "@nc_w_root_sd": "nc_prep_glue_sd_mxfp4",
    "@nc_w_root_lu": "nc_prep_glue_lu_mxfp4",
    "@nc_w_root_ld": "nc_prep_glue_ld_mxfp4",
}
for sym, want in expect_rodata.items():
    mm = re.search(rf'{re.escape(sym)}\s*=\s*bytes\("([0-9a-f]+)"\)', policy_src)
    ck(mm is not None, f"{sym} rodata missing")
    if mm:
        ck(bytes.fromhex(mm.group(1)).decode() == want, f"{sym} decodes != {want!r}")
ck("blk.40" not in policy_src.split("@nc_w_gtbl")[1][:200] if "@nc_w_gtbl" in policy_src else True,
   "blk.40 reference near policy table")
# helper funcs + branch present
for sym in ("@nc_glue_eligible", "@nc_glue_stage", "nc.glue_prep_input"):
    ck(sym in policy_src, f"policy missing {sym}")
# the D1-inserted rodata block (from @nc_w_gkey through @nc_w_root_ld) must not
# encode blk.40; the pre-existing @nc_w_blk40 rodata is d7abdb56 MTP handling.
_gk = policy_src.find("@nc_w_gkey")
_rld = policy_src.find("@nc_w_root_ld")
ck(0 < _gk < _rld, "D1 rodata block bounds not found in policy")
if 0 < _gk < _rld:
    _block = policy_src[_gk:_rld + 200]
    ck("626c6b2e3430" not in _block, "blk.40 encoded in the D1-inserted rodata block")

# ---------------------------------------------------------------- tree state
patch_report = json.load(open(os.path.join(ROOT, "records", "patch-report.json")))
for f, info in patch_report["files"].items():
    cur = sha256(os.path.join(CAND_PROG, f))
    ck(cur == info["sha256_after"], f"{f}: sha {cur[:16]} != patch-report {info['sha256_after'][:16]}")
ck(patch_report["policy"]["table_bytes"] == 38, "patch-report policy bytes != 38")
ck(patch_report["policy"]["rodata_defs_added"] == 10, "patch-report rodata defs != 10")
ck(patch_report["policy"]["table_blocks"] == BLOCKS, "patch-report block set != 28-block set")

ksha_file = os.path.join(ROOT, "records", "d1-kernel-sha.txt")
ck(os.path.exists(ksha_file), "records/d1-kernel-sha.txt missing")
if os.path.exists(ksha_file):
    parts = open(ksha_file).read().split()
    ck(sha256(kern_path) == parts[0], "kernel sha vs records/d1-kernel-sha.txt")

# per-file provenance vs the d7abdb56 tree (base 0f0e1e17 + snapshot overlay)
overlay = {}
ident = json.load(open(IDENTITY))
for c in ident["changed_files"]:
    if c["materialized_in_package"]:
        overlay[c["path"]] = c["sha256_d7abdb56"]
PATCHED = {"program/nc_weights.loom", "program/nc_verify.loom", "program/nc_epoch.loom"}
NEW = {"program/kernel/nc_glue_mxfp4_prep.loom"}
cand_files = set()
for r, _, fs in os.walk(CAND_PROG):
    for f in fs:
        if f.endswith(".loom"):
            cand_files.add(os.path.relpath(os.path.join(r, f), CAND).replace(os.sep, "/"))
ck(len(cand_files) == 80, f"candidate has {len(cand_files)} .loom files, expected 80 (79 + 1 new)")
ck(NEW <= cand_files, "new kernel file missing from candidate")
bad = []
for rel in sorted(cand_files):
    if rel in PATCHED or rel in NEW:
        continue
    cur = sha256(os.path.join(CAND, rel))
    if rel in overlay:
        src = os.path.join(SNAP, rel)
    else:
        src = os.path.join(BASE_TREE, rel)
    if not os.path.exists(src):
        bad.append(f"{rel}: no source in base/snapshot")
    elif sha256(src) != cur:
        bad.append(f"{rel}: differs from its d7abdb56 source")
ck(not bad, f"non-patched files not byte-identical to the d7abdb56 tree: {bad[:5]}")
# the 6 overlay files must still carry their d7abdb56 sha in the candidate
for rel, want in overlay.items():
    if rel in cand_files:
        ck(sha256(os.path.join(CAND, rel)) == want, f"{rel}: overlay sha drift")

# ---------------------------------------------------------------- decl / launch counts
for prog, exp_pos in (("nc_verify.loom", 504), ("nc_epoch.loom", 224)):
    src = open(os.path.join(CAND_PROG, prog)).read()
    decls_new = len(re.findall(r'command\.parameter %parameters, "blk\.\d+\.ffn_(?:(?:up|down)_shexp|latent_(?:up|down))\.weight" : view<(?:20054016|3760128)xi8>', src))
    decls_old = len(re.findall(r'command\.parameter %parameters, "blk\.\d+\.ffn_(?:(?:up|down)_shexp|latent_(?:up|down))\.weight" : view<(?:13369344|2506752)xi8>', src))
    ck(decls_new == 112, f"{prog}: new glue decls {decls_new} != 112")
    ck(decls_old == 0, f"{prog}: stale glue decls {decls_old} != 0")
    positions = 0
    for ln in src.splitlines():
        if "command.parameter" in ln or ".launch" not in ln:
            continue
        positions += len(re.findall(r"%b\d+_(?:su|sd|lu|ld)\b", ln))
    ck(positions == exp_pos, f"{prog}: glue launch positions {positions} != {exp_pos}")
rg = re.findall(r'command\.parameter %parameters, "blk\.\d+\.ffn_gate_inp\.weight" : view<3145728xi8>',
                open(os.path.join(CAND_PROG, "nc_verify.loom")).read())
ck(len(rg) == 28, f"router decls {len(rg)} != 28 (router must stay untouched)")

# ---------------------------------------------------------------- algo record
algo = json.load(open(os.path.join(ROOT, "records", "algo-equivalence.json")))
ck(algo["mismatches"] == 0, "algo-equivalence record has mismatches")
ck(algo["total_blocks"] == 201527, f"algo total {algo['total_blocks']} != 201527")
ck(algo["selftest_sha256"] == sha256(os.path.join(ROOT, "tools", "selftest_quant_algo.py")),
   "selftest sha vs record")

# ---------------------------------------------------------------- report
report = {
    "kind": "d1-layout-check",
    "checks_failed": FAILS,
    "geometry": {k: {"tensor": v[0], "K": v[1], "N": v[2], "IN": v[3], "DP": v[4],
                     "SC": v[5], "OUT": v[6], "row_in": v[7], "NB": v[10]}
                 for k, v in KINDS.items()},
    "totals": {"delta_per_block": DELTA_PER_BLOCK, "delta_28_blocks": DELTA_PER_BLOCK * 28},
    "policy": {"table_bytes": 38, "blocks_set": len(BLOCKS), "blk40": "unrepresentable (table covers 0..37)"},
}
if FAILS:
    print(json.dumps(report, indent=1))
    print("LAYOUT_CHECK_FAILED:", len(FAILS), "failures")
    for f in FAILS:
        print(" -", f)
    sys.exit(1)
print("LAYOUT_CHECK_OK:", json.dumps(report["totals"]))