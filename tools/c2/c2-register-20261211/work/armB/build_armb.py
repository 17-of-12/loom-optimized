#!/usr/bin/env python3
"""Build the C2 arm-B APU program (this lane: c2-register-20261211).

Base: the live production APU program c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3
(local copy /home/user/projects/inkling/tmp/reproduce/apu/llm.loom, re-verified sha at run time).

Surgery (APU-WINDOW-PREREG arm-B spec, re-registered 2026-12-11):
  (a) the 96 live gemm-branch pair sites (48 in @llm_advance: topk_lv+bucket; 48 in
      @llm_verify: topk+bucket) are replaced by one g_moe_route_bucket_split128i
      launch each (grid = %t, the launch-argument tokens; cnt_done = %cnt256);
  (b) removal of EXACTLY the 14 dead-MoE defs named in
      tools/c2/c2-route-20261210/work/defs_census.json (zero launch sites each);
  (c) the merged kernel def is added verbatim from
      tools/c2/c2-route-20261210/work/g_moe_route_bucket_split128i.loom
      (sha256 8b9a7cba...; L1 5/5 PASS, both targets, SDK 0.3.0);
  (d) in both @llm_advance and @llm_verify, the pre-existing (dead) %cnt256
      command-scratch allocation changes from
          %cnt256 = buffer.alloca<global> align(256) %count_size : buffer
      to
          %cnt256 = buffer.alloca.init<global> align(256) bytes("<256 zero bytes>") : buffer
      so the merged kernel's cnt_done is guaranteed 0 at the first dispatch of
      every command execution (SDK 0.3.0 op semantics: "other spaces initialize
      independently per invocation"; the merged kernel self-resets cnt_done at
      the end of every run, so the one-time zero is sufficient). Same SSA id,
      same size (256 B), same alignment (256), same count (1 per command) ->
      the per-execution command-scratch allocation set is unchanged (trap 52 /
      docs-50 row 109 class: no new allocation, no arena growth).

Every step is count-asserted; any mismatch aborts before writing output.
"""
import hashlib, json, re, sys

BASE = "/home/user/projects/inkling/tmp/reproduce/apu/llm.loom"
BASE_SHA = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
KERNEL = "/home/user/projects/loom-optimized/tools/c2/c2-route-20261210/work/g_moe_route_bucket_split128i.loom"
KERNEL_SHA = "8b9a7cbaaa1e129183783d880a07cf8305e4a56e0472d0b1c92bad96237262c2"
CENSUS = "/home/user/projects/loom-optimized/tools/c2/c2-route-20261210/work/defs_census.json"
OUT = sys.argv[1] if len(sys.argv) > 1 else "llm.armB.loom"

def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()

def die(msg):
    print("ABORT:", msg, file=sys.stderr)
    sys.exit(1)

# --- inputs -----------------------------------------------------------------
if sha(BASE) != BASE_SHA:
    die("base program sha mismatch: %s" % sha(BASE))
if sha(KERNEL) != KERNEL_SHA:
    die("merged kernel sha mismatch: %s" % sha(KERNEL))
census = json.load(open(CENSUS))
dead14 = census["dead_moe"]
assert len(dead14) == 14, dead14

src = open(BASE).read()
text = src

# --- (a) the 96 pair sites ---------------------------------------------------
# Pair block, advance (gemm-then): topk_lv (8 args incl %info) + bucket.
# Pair block, verify  (gemm-then): topk   (7 args, no %info)   + bucket.
# %m_rb_N / %m_dns_N are per-block SSA names (N = 0..47); blocks 44-47 alias
# bias and dn_scale on the same SSA in the verify family.
pair_re = re.compile(
    r"^(    kernel\.launch @(g_ink_moe_topk(?:_lv)?)\[%t\]\(%t, %zero_i32, %rlogits, "
    r"(?P<rb>%m_rb_\d+), (?P<dns>%m_dns_\d+|%m_rb_\d+), %ids, %wts(?:, %info)?\) : "
    r"\[index\]\(index, i32, buffer, view<128xf32>, view<128xf32>, buffer, buffer(?:, buffer)?\))\n"
    r"(    kernel\.launch @g_moe_bucket_split128i\[%c1\]\(%t, %max_tiles, %info, %ids, "
    r"%tile_info, %tile_info64, %split_meta, %cnt128, %cnt64, %rowmap, %pos\) : "
    r"\[index\]\(index, index, buffer, buffer, buffer, buffer, buffer, buffer, buffer, buffer, buffer\))$",
    re.M)

MERGED = (
    "    kernel.launch @g_moe_route_bucket_split128i[%t](%t, %zero_i32, %max_tiles, "
    "%rlogits, {rb}, {dns}, %ids, %wts, %info, %tile_info, %tile_info64, %split_meta, "
    "%cnt128, %cnt64, %rowmap, %pos, %cnt256) : "
    "[index](index, i32, index, buffer, view<128xf32>, view<128xf32>, "
    "buffer, buffer, buffer, buffer, buffer, buffer, buffer, buffer, buffer, buffer, buffer)"
)

matches = list(pair_re.finditer(src))
n_adv = sum(1 for m in matches if m.group(2) == "g_ink_moe_topk_lv")
n_ver = sum(1 for m in matches if m.group(2) == "g_ink_moe_topk")
if (len(matches), n_adv, n_ver) != (96, 48, 48):
    die("pair-site match count (%d total, %d advance, %d verify) != (96, 48, 48)"
        % (len(matches), n_adv, n_ver))

# command-range split: advance 67536-86990, verify 86996-105197 (base line numbers)
pos2line = lambda p: src.count("\n", 0, p) + 1
adv_sites = [m for m in matches if 67536 <= pos2line(m.start()) <= 86990]
ver_sites = [m for m in matches if 86996 <= pos2line(m.start()) <= 105197]
if (len(adv_sites), len(ver_sites)) != (48, 48):
    die("pair-site command split (%d advance, %d verify) != (48, 48)"
        % (len(adv_sites), len(ver_sites)))

def repl(m):
    return MERGED.format(rb=m.group("rb"), dns=m.group("dns"))

text = pair_re.sub(repl, text)

# --- (d) %cnt256: plain alloca -> alloca.init with 256 zero bytes ------------
old_alloc = "  %cnt256 = buffer.alloca<global> align(256) %count_size : buffer"
new_alloc = '  %cnt256 = buffer.alloca.init<global> align(256) bytes("' + "00" * 256 + '") : buffer'
if text.count(old_alloc) != 2:
    die("plain %cnt256 alloca count %d != 2" % text.count(old_alloc))
text = text.replace(old_alloc, new_alloc)

# --- (b) remove exactly the 14 dead-MoE defs ---------------------------------
lines = text.split("\n")
removed = []
for name in dead14:
    start = None
    for i, l in enumerate(lines):
        if l.startswith('kernel.def export("%s")' % name):
            if start is not None:
                die("def %s found more than once" % name)
            start = i
    if start is None:
        die("def %s not found" % name)
    end = None
    for j in range(start + 1, len(lines)):
        if lines[j] == "}":
            end = j
            break
    if end is None:
        die("def %s: no closing brace" % name)
    removed.append((name, start + 1, end + 1))  # 1-based line numbers in BASE
# delete bottom-up so line numbers stay valid
for name, s, e in sorted(removed, key=lambda r: -r[1]):
    del lines[s - 1:e]
text = "\n".join(lines)

# --- (c) add the merged kernel def before the first command.def --------------
ktext = open(KERNEL).read().rstrip("\n") + "\n"
m = re.search(r"^command\.def\b", text, re.M)
if not m:
    die("no command.def found to anchor the kernel insertion")
text = text[:m.start()] + ktext + "\n" + text[m.start():]

# --- post-build verification --------------------------------------------------
out_lines = text.split("\n")
def count(pat):
    return sum(1 for l in out_lines if re.search(pat, l))

checks = {
    "merged launches (expect 96)":      (count(r"kernel\.launch @g_moe_route_bucket_split128i\[%t\]"), 96),
    "bucket_split128i launches (expect 0)": (count(r"kernel\.launch @g_moe_bucket_split128i"), 0),
    "topk_lv launches (expect 48, the dead inner-gemm sites)": (count(r"kernel\.launch @g_ink_moe_topk_lv"), 48),
    "topk launches (expect 96 = 48 adv solo + 48 ver solo)":   (count(r"kernel\.launch @g_ink_moe_topk\["), 96),
    "alloca.init cnt256 (expect 2)":    (count(r"%cnt256 = buffer\.alloca\.init<global>"), 2),
    "plain cnt256 alloca (expect 0)":   (count(r"%cnt256 = buffer\.alloca<global>"), 0),
    "merged kernel def (expect 1)":     (count(r'kernel\.def export\("g_moe_route_bucket_split128i"\)'), 1),
}
for name in dead14:
    checks["def gone: %s" % name] = (count(r'kernel\.def export\("%s"\)' % re.escape(name)), 0)
    tok = re.compile(r'(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])' % re.escape(name))
    live_refs = sum(1 for l in out_lines if tok.search(l) and not l.strip().startswith("//"))
    checks["live refs to %s (expect 0)" % name] = (live_refs, 0)

fail = False
for k, (got, want) in checks.items():
    ok = got == want
    fail |= not ok
    print(("PASS " if ok else "FAIL ") + "%-58s got=%d want=%d" % (k, got, want))
if fail:
    die("post-build verification failed")

open(OUT, "w").write(text)
print("\nWROTE %s" % OUT)
print("sha256 %s" % sha(OUT))
print("lines base=%d armB=%d" % (len(src.split('\n')), len(out_lines)))
print("defs removed (base line spans):")
for name, s, e in sorted(removed):
    print("  %-40s lines %d-%d (%d lines)" % (name, s, e, e - s + 1))
