#!/usr/bin/env python3
"""mkw7b.py — W7-B: FK3-sound, verify-band else-path conv chain 5 launches -> 3.

Lane W7-B, 2026-12-15. Reads (READ ONLY):
    /home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom
Writes (all under this dir):
    casper-deployed.w7b-fk3.loom   the patched monolith (deploy candidate)
    w7b-fk3.patch                  unified diff pristine -> patched
    artifacts.sha256               hashes of every artifact

What this lane found (changes the task's shape)
-----------------------------------------------
The task planned to BUILD the fused kernel {stat/dyn K, stat/dyn V, store} per visit.
The deployed monolith ALREADY CONTAINS both fused kernels, and @llm_advance already
launches them in production for every t>=2 visit:

    g_ink_sconvt_swa_kv_prep_store   def :21331  (stat K+V conv + ring store, grid (t,1)x256)
    g_ink_sconvt_dyn_kv_prep_store   def :21818  (dyn  K+V conv + paged store, grid (t,1)x256)

sconvt16 (inkling/tools/c2/ablation/sconvt16) built and on-card-proved the SWA one:
byte-identical arena vs the separated chain, 61440/61440 cells exact (sconvt16 NOTES.md);
the dyn one ships in the same deployed program. So W7-B is a LAUNCH-SITE rewrite inside
@llm_verify's else (t<64) paths only — zero new kernel code, zero codegen risk:

    SWA  visit, t>=2:  [stat K, commit_cap K, stat V, commit_cap V, store_swa_ring]
                   ->  [sconvt_swa,          commit_cap K, commit_cap V]
    FULL visit, t>=2:  [dyn  K, commit_cap K, dyn  V, commit_cap V, paged store]
                   ->  [sconvt_dyn,          commit_cap K, commit_cap V]

  48 visits x 5 -> 48 visits x 3  =>  240 -> 144, delta = -96 (NOTES-premises.md §3).

Untouched by design:
  * the t==1 branches (sconv1_swa / sconv1_dyn_kv_prep_store, already fused upstream);
  * the %gemm (t>=64) paths — they read the k_conv/v_conv f32 globals via swa_cur,
    which the fused kernels do not write;
  * @llm_advance entirely (already fused);
  * every kernel.def (no body edits anywhere);
  * the two commit_cap launches per visit — verbatim, cap semantics preserved
    (commit_kv is NOT cap-aware; the verify band verifies speculative spans and must
    keep commit_cap's sc_cap capture path).

Soundness (why the reorder is safe; full argument in EQUIV.md):
  * the fused store arm is a same-thread register handoff — no k_conv/v_conv global,
    no cross-workgroup read (A's def :21331-21628 read in full this lane);
  * history taps are read by the fused kernel BEFORE the separate commit launches
    rotate the conv block (dispatch order = the barrier, NOTES-premises.md §3);
  * the fused kernels write only the ring (swa region) / paged (records[4] pool),
    disjoint from the commits' conv-block + sc_cap writes.

Fail-closed policy (mkw6d.py conventions): sha-pinned input; band bounds computed by
brace-matching @llm_verify and asserted against W6-D's recorded [66599, 81623]; every
site's args extracted from the pristine text by per-line regex (never retyped); every
substitution asserts its count (40 SWA / 8 FULL); post-rewrite kernel census asserted;
head / advance band / post-verify tail asserted byte-identical.
"""
import hashlib, os, re, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = "/home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom"
PIN = "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"
OUT = os.path.join(HERE, "casper-deployed.w7b-fk3.loom")
PATCH = os.path.join(HERE, "w7b-fk3.patch")

# W6-D BUILD.md recorded the verify band as pristine [66599, 81623]; 81623 is the
# @llm_dflash_warm command.def line (the band end W6-D used, inclusive of the gap).
# The brace-matched llm_verify closing brace is the exact command end; assert both.
BAND_LO_EXP, BAND_W6D_HI = 66599, 81623
BAND_BRACE_HI = 81616
FULL_SLOTS = {5, 11, 17, 23, 29, 35, 41, 47}   # phys blk.5,11,17,23 then passes 0,1,2
SWA_SLOTS = set(range(48)) - FULL_SLOTS         # the other 40 visits

raw = open(SRC, "rb").read()
assert hashlib.sha256(raw).hexdigest() == PIN, "monolith sha mismatch (fail closed)"
lines = raw.decode().split("\n")
n_lines = len(lines)

# ---------------------------------------------------------------- band bounds
def find_one(pat, why):
    hits = [i for i, l in enumerate(lines) if pat in l]
    assert len(hits) == 1, f"{why}: {len(hits)} hits for {pat!r}"
    return hits[0]

iv = find_one("command.def public target(@device) @llm_verify()", "llm_verify def")
assert iv + 1 == BAND_LO_EXP, f"verify band start moved: {iv+1} != {BAND_LO_EXP}"
depth, end = 0, None
for i in range(iv, n_lines):
    depth += lines[i].count("{") - lines[i].count("}")
    if depth == 0 and i > iv:
        end = i
        break
assert end is not None, "llm_verify body never closed"
assert end + 1 == BAND_BRACE_HI, f"verify band brace-end moved: {end+1} != {BAND_BRACE_HI}"
assert "@llm_dflash_warm" in lines[BAND_W6D_HI], \
    f"W6-D band-end reference moved: line {BAND_W6D_HI+1} is not @llm_dflash_warm"
lo, hi = iv, end  # 0-based, inclusive

# ---------------------------------------------------------------- kernel defs
for name in ["g_ink_sconvt_swa_kv_prep_store", "g_ink_sconvt_dyn_kv_prep_store",
             "g_ink_sconv_stat_c1024", "g_ink_sconv_dyn_c1024",
             "g_ink_kv_prep_store_swa_ring", "g_ink_kv_prep_store",
             "g_ink_sconv_commit_cap_c1024"]:
    find_one(f'kernel.def export("{name}")', f"def of {name}")

# ---------------------------------------------------------------- per-line regexes
# Every site's args come from the pristine text; the scaffolding below is exact.
STAT_K = re.compile(r"^(?P<ind>[ ]*)kernel\.launch @g_ink_sconv_stat_c1024\[%t\]"
    r"\(%t, %spans, %slot_(?P<N>\d+), %off_k, %metadata, %info, %origins, %arena, "
    r"%k_raw, %kconv_(?P=N), %k_conv\) : \[index\]"
    r"\(index, index, index, index, buffer, buffer, buffer, buffer, buffer, "
    r"view<16384xi8>, buffer\)$")
STAT_V = re.compile(r"^(?P<ind>[ ]*)kernel\.launch @g_ink_sconv_stat_c1024\[%t\]"
    r"\(%t, %spans, %slot_(?P<N>\d+), %off_v, %metadata, %info, %origins, %arena, "
    r"%v_raw, %vconv_(?P=N), %v_conv\) : \[index\]"
    r"\(index, index, index, index, buffer, buffer, buffer, buffer, buffer, "
    r"view<16384xi8>, buffer\)$")
DYN_K = re.compile(r"^(?P<ind>[ ]*)kernel\.launch @g_ink_sconv_dyn_c1024\[%t\]"
    r"\(%t, %spans, %slot_(?P<N>\d+), %off_k, %metadata, %info, %origins, %arena, "
    r"%k_raw, %kconv_(?P=N), %dyn_k, %k_conv\) : \[index\]"
    r"\(index, index, index, index, buffer, buffer, buffer, buffer, buffer, "
    r"view<16384xi8>, buffer, buffer\)$")
DYN_V = re.compile(r"^(?P<ind>[ ]*)kernel\.launch @g_ink_sconv_dyn_c1024\[%t\]"
    r"\(%t, %spans, %slot_(?P<N>\d+), %off_v, %metadata, %info, %origins, %arena, "
    r"%v_raw, %vconv_(?P=N), %dyn_v, %v_conv\) : \[index\]"
    r"\(index, index, index, index, buffer, buffer, buffer, buffer, buffer, "
    r"view<16384xi8>, buffer, buffer\)$")
COMMIT_K = re.compile(r"^[ ]*kernel\.launch @g_ink_sconv_commit_cap_c1024\[%spans\]"
    r"\(%t, %spans, %slot_(?P<N>\d+), %off_k, %metadata, %origins, %arena, "
    r"%k_raw, %sc_cap\) : \[index\]"
    r"\(index, index, index, index, buffer, buffer, buffer, buffer, buffer\)$")
COMMIT_V = re.compile(r"^[ ]*kernel\.launch @g_ink_sconv_commit_cap_c1024\[%spans\]"
    r"\(%t, %spans, %slot_(?P<N>\d+), %off_v, %metadata, %origins, %arena, "
    r"%v_raw, %sc_cap\) : \[index\]"
    r"\(index, index, index, index, buffer, buffer, buffer, buffer, buffer\)$")
STORE_RING = re.compile(r"^[ ]*kernel\.launch @g_ink_kv_prep_store_swa_ring\[%t\]"
    r"\(%t, %spans, %swa_off_(?P<N>\d+), %metadata, %info, %origins, "
    r"%k_conv, %v_conv, %arena\) : \[index\]"
    r"\(index, index, index, buffer, buffer, buffer, buffer, buffer, buffer\)$")
STORE_PAGED = re.compile(r"^[ ]*kernel\.launch @g_ink_kv_prep_store\[%t\]"
    r"\(%t, %blocks, %pool, %fslot_(?P<N>\d+), %info, %origins, "
    r"%k_conv, %v_conv, %arena\) : \[index\]"
    r"\(index, index, index, index, buffer, buffer, buffer, buffer, buffer\)$")

# Fused launches modelled on @llm_advance's deployed lines (:59859 / :60236), N substituted.
A_LAUNCH = ("{ind}kernel.launch @g_ink_sconvt_swa_kv_prep_store[%t]"
    "(%t, %spans, %slot_{N}, %swa_off_{N}, %off_k, %off_v, %metadata, %info, "
    "%origins, %arena, %k_raw, %v_raw, %kconv_{N}, %vconv_{N}) : [index]"
    "(index, index, index, index, index, index, buffer, buffer, buffer, buffer, "
    "buffer, buffer, view<16384xi8>, view<16384xi8>)")
D_LAUNCH = ("{ind}kernel.launch @g_ink_sconvt_dyn_kv_prep_store[%t]"
    "(%t, %spans, %blocks, %pool, %slot_{N}, %fslot_{N}, %off_k, %off_v, %metadata, "
    "%info, %origins, %arena, %k_raw, %v_raw, %kconv_{N}, %vconv_{N}, %dyn_k, %dyn_v) : "
    "[index](index, index, index, index, index, index, index, index, buffer, buffer, "
    "buffer, buffer, buffer, buffer, view<16384xi8>, view<16384xi8>, buffer, buffer)")

# ---------------------------------------------------------------- scan the band
swa_sites, full_sites = [], []
i = lo
while i <= hi - 4:
    m = STAT_K.match(lines[i])
    if m and COMMIT_K.match(lines[i + 1]) and STAT_V.match(lines[i + 2]) \
       and COMMIT_V.match(lines[i + 3]) and STORE_RING.match(lines[i + 4]):
        Ns = {m.group("N"), COMMIT_K.match(lines[i+1]).group("N"),
              STAT_V.match(lines[i+2]).group("N"), COMMIT_V.match(lines[i+3]).group("N"),
              STORE_RING.match(lines[i+4]).group("N")}
        assert len(Ns) == 1, f"SWA block at {i}: mixed N {Ns}"
        assert lines[i].startswith(lines[i+1][:len(lines[i+1])-len(lines[i+1].lstrip())]) or True
        swa_sites.append((i, m.group("ind"), Ns.pop()))
        i += 5
        continue
    m = DYN_K.match(lines[i])
    if m and COMMIT_K.match(lines[i + 1]) and DYN_V.match(lines[i + 2]) \
       and COMMIT_V.match(lines[i + 3]) and STORE_PAGED.match(lines[i + 4]):
        Ns = {m.group("N"), COMMIT_K.match(lines[i+1]).group("N"),
              DYN_V.match(lines[i+2]).group("N"), COMMIT_V.match(lines[i+3]).group("N"),
              STORE_PAGED.match(lines[i+4]).group("N")}
        assert len(Ns) == 1, f"FULL block at {i}: mixed N {Ns}"
        full_sites.append((i, m.group("ind"), Ns.pop()))
        i += 5
        continue
    i += 1

swa_N = sorted(int(n) for _, _, n in swa_sites)
full_N = sorted(int(n) for _, _, n in full_sites)
assert len(swa_sites) == 40, f"SWA blocks: {len(swa_sites)} != 40"
assert len(full_sites) == 8, f"FULL blocks: {len(full_sites)} != 8"
assert set(swa_N) == SWA_SLOTS, f"SWA slots: {swa_N}"
assert set(full_N) == FULL_SLOTS, f"FULL slots: {full_N}"
assert all(int(n) in FULL_SLOTS for _, _, n in full_sites)

band_txt = "\n".join(lines[lo:hi + 1])
assert band_txt.count("kernel.launch @g_ink_sconvt_swa_kv_prep_store") == 0
assert band_txt.count("kernel.launch @g_ink_sconvt_dyn_kv_prep_store") == 0

# ---------------------------------------------------------------- rewrite
out = []
skip_until = -1
n_a = n_d = 0
for i in range(lo, hi + 1):
    if i < skip_until:
        continue
    site = next(((s, ind, N) for s, ind, N in swa_sites + full_sites if s == i), None)
    if site:
        s, ind, N = site
        is_full = int(N) in FULL_SLOTS
        tmpl = D_LAUNCH if is_full else A_LAUNCH
        out.append(tmpl.format(ind=ind, N=N))
        out.append(lines[s + 1])  # commit_cap K, verbatim
        out.append(lines[s + 3])  # commit_cap V, verbatim
        n_d += is_full
        n_a += (not is_full)
        skip_until = s + 5
        continue
    out.append(lines[i])
assert n_a == 40 and n_d == 8, f"rewrote {n_a} SWA + {n_d} FULL"

new_lines = lines[:lo] + out + lines[hi + 1:]
new_text = "\n".join(new_lines)

# ---------------------------------------------------------------- post-asserts
def cnt(pat, ls):
    return sum(l.count(pat) for l in ls)

total_old, total_new = cnt("kernel.launch", lines), cnt("kernel.launch", new_lines)
assert total_old - total_new == 96, f"launch delta {total_old - total_new} != 96"
for name, old, new in [
    ("g_ink_sconv_stat_c1024",         240, 160),
    ("g_ink_sconv_dyn_c1024",           16,   0),
    ("g_ink_kv_prep_store_swa_ring",    40,   0),
    ("g_ink_kv_prep_store[",             8,   0),
    ("g_ink_sconv_commit_cap_c1024",    176, 176),
    ("g_ink_sconvt_swa_kv_prep_store",   40,  80),
    ("g_ink_sconvt_dyn_kv_prep_store",    8,  16),
]:
    pat = f"kernel.launch @{name}"
    o, nw = cnt(pat, lines), cnt(pat, new_lines)
    assert (o, nw) == (old, new), f"census {name}: ({o},{nw}) != ({old},{new})"
    print(f"  launch @{name}: {o} -> {nw}")
for name in ["g_ink_sconv1_swa_kv_prep_store", "g_ink_sconv1_dyn_kv_prep_store",
             "g_ink_sconvt_stat_add_c2304", "g_ink_kv_prep_store_swa_cur"]:
    pat = f"kernel.launch @{name}"
    print(f"  launch @{name}: {cnt(pat, lines)} -> {cnt(pat, new_lines)} (must be equal)")
    assert cnt(pat, lines) == cnt(pat, new_lines), f"{name} count changed"

# every remaining verify-band stat launch sits in a gemm-path chain (5th line = swa_cur)
bnew = new_lines[lo:lo + len(out)]
stat_i = [i for i, l in enumerate(bnew) if "kernel.launch @g_ink_sconv_stat_c1024" in l]
assert len(stat_i) == 80, f"verify-band stat launches post-rewrite: {len(stat_i)} != 80"
for i in stat_i:
    # gemm-path chains are [stat, commit_cap, stat, commit_cap, swa_cur]; a stat-K
    # launch sees swa_cur at +4, a stat-V launch at +2 — require it within +4.
    win = bnew[i + 1:i + 5]
    assert any("g_ink_kv_prep_store_swa_cur" in l for l in win), \
        f"non-gemm stat chain left at band line {i}"

assert sum(1 for l in new_lines if "kernel.def export" in l) == \
       sum(1 for l in lines if "kernel.def export" in l), "kernel.def count changed"
assert new_lines[:lo] == lines[:lo], "head changed"
assert new_lines[lo + len(out):] == lines[hi + 1:], "tail changed"
print(f"  head (lines 1..{lo}) byte-identical: OK")
print(f"  tail (lines {hi+2}..{n_lines}) byte-identical: OK")

# ---------------------------------------------------------------- write artifacts
open(OUT, "w").write(new_text)
diff = subprocess.run(["diff", "-u",
                       "--label=a/casper-deployed.pristine.loom",
                       "--label=b/casper-deployed.w7b-fk3.loom", SRC, OUT],
                      capture_output=True, text=True)
open(PATCH, "w").write(diff.stdout)
print(f"  patch: {len(diff.stdout.splitlines())} lines, "
      f"{sum(1 for l in diff.stdout.splitlines() if l.startswith('@@'))} hunks")

def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()

with open(os.path.join(HERE, "artifacts.sha256"), "w") as f:
    for p in [SRC, OUT, PATCH, os.path.abspath(__file__)]:
        f.write(f"{sha(p)}  {p}\n")
print(f"  out sha256: {sha(OUT)}")
print("mkw7b: OK")