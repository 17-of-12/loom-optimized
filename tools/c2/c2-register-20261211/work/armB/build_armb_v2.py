#!/usr/bin/env python3
"""Build the C2 arm-B APU program, v2 (schedulable cnt_done zero-init).

Why v2 exists
  v1 (build_armb.py, program sha b3690433) converted the two pre-existing dead
  %cnt256 command-scratch allocations from plain buffer.alloca to
  buffer.alloca.init so the merged kernel's cnt_done is 0 at the first dispatch
  of each command execution. Registration of b3690433 on strix-play failed
  (error code 12, 'source operation `buffer.alloca.init` is not representable in
  a portable command schedule'): the portable command schedule
  (hrx-system loom/src/loom/target/arch/cmd/lower/schedule.c,
  loom_cmd_schedule_source_action) has no mapping for LOOM_OP_BUFFER_ALLOCA_INIT
  (only LOOM_OP_BUFFER_ALLOCA -> ALLOCATION), and the cmd-plan normalization
  pipeline (program_plan.c) does not run the materialize-buffer-constants pass
  that would expand it. The op is therefore not representable in this program's
  registration path on SDK 0.3.0.

v2 surgery (APU-WINDOW-PREREG arm-B spec, a/b/c unchanged):
  (a) the 96 live gemm-branch pair sites (48 in @llm_advance: topk_lv+bucket;
      48 in @llm_verify: topk+bucket) are replaced by one
      g_moe_route_bucket_split128i launch each (grid = tokens+1 via the def's
      launch config; cnt_done = %cnt256);
  (b) removal of EXACTLY the 14 dead-MoE defs named in
      tools/c2/c2-route-20261210/work/defs_census.json (zero launch sites each);
  (c) the merged kernel def is added verbatim from
      tools/c2/c2-route-20261210/work/g_moe_route_bucket_split128i.loom
      (sha256 8b9a7cba...; L1 5/5 PASS, both targets, SDK 0.3.0);
  (d') cnt_done zero-init in a SCHEDULABLE form (replaces v1 step d):
      - the two pre-existing %cnt256 allocations stay PLAIN
        (byte-identical to the base program; no allocation-set change at all);
      - a new 256-byte zero kernel def g_cnt256_zero (1 workgroup, 64 threads,
        each thread stores one i32 zero; no workgroup scratch) is added;
      - in each of @llm_advance and @llm_verify one
            kernel.launch @g_cnt256_zero[%c1](%cnt256) : [index](buffer)
        is inserted immediately after the %cnt256 allocation, i.e. unconditionally
        and before the first merged-kernel launch of the command.
      Semantics: the portable command schedule issues command-body launches in
      program order on the same queue, so the zero-init launch completes before
      the first merged dispatch; the dispatch boundary makes its plain stores
      visible to the merged kernel's device-scope acquire/release cnt_done
      traffic (the same guarantee the merged kernel's own end-of-run reset
      relies on). cnt_done is therefore 0 at the first merged dispatch of every
      command execution; the merged kernel self-resets it after every run.
      Pool neutrality: zero new allocations (the zero kernel has no scratch);
      the per-execution command-scratch allocation set is IDENTICAL to the base
      program (stronger than v1, which changed two allocations' op kind).

Every step is count-asserted; any mismatch aborts before writing output.
Deterministic: re-running on the same inputs reproduces the same output sha.
"""
import hashlib, json, re, sys

BASE = "/home/user/projects/inkling/tmp/reproduce/apu/llm.loom"
BASE_SHA = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
KERNEL = "/home/user/projects/loom-optimized/tools/c2/c2-route-20261210/work/g_moe_route_bucket_split128i.loom"
KERNEL_SHA = "8b9a7cbaaa1e129183783d880a07cf8305e4a56e0472d0b1c92bad96237262c2"
CENSUS = "/home/user/projects/loom-optimized/tools/c2/c2-route-20261210/work/defs_census.json"
OUT = sys.argv[1] if len(sys.argv) > 1 else "llm.armB.v2.loom"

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

pos2line = lambda p: src.count("\n", 0, p) + 1
adv_sites = [m for m in matches if 67536 <= pos2line(m.start()) <= 86990]
ver_sites = [m for m in matches if 86996 <= pos2line(m.start()) <= 105197]
if (len(adv_sites), len(ver_sites)) != (48, 48):
    die("pair-site command split (%d advance, %d verify) != (48, 48)"
        % (len(adv_sites), len(ver_sites)))

text = pair_re.sub(lambda m: MERGED.format(rb=m.group("rb"), dns=m.group("dns")), text)

# --- (d') zero-init kernel launches (SCHEDULABLE form of v1 step d) ----------
# %c1 is defined at the top of both commands (before the %cnt256 allocation),
# so the launch line is well-formed at the insertion point. Top-level launches
# in these commands use 3-space indent (matching the sibling kernel.launch lines).
ZERO_LAUNCH = "   kernel.launch @g_cnt256_zero[%c1](%cnt256) : [index](buffer)"
alloc_line = "  %cnt256 = buffer.alloca<global> align(256) %count_size : buffer"
if text.count(alloc_line) != 2:
    die("plain %cnt256 alloca count %d != 2" % text.count(alloc_line))
text = text.replace(alloc_line, alloc_line + "\n" + ZERO_LAUNCH)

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
    removed.append((name, start + 1, end + 1))  # 1-based line numbers
# delete bottom-up so line numbers stay valid
for name, s, e in sorted(removed, key=lambda r: -r[1]):
    del lines[s - 1:e]
text = "\n".join(lines)

# --- (c)+(d') kernel defs inserted before the first command.def ---------------
ZERO_KERNEL = """kernel.def export("g_cnt256_zero") @g_cnt256_zero(%one: index) {
  %c1 = index.constant 1 : index
  %c64 = index.constant 64 : index
  kernel.launch.config workgroups(%c1, %c1, %c1) workgroup_size(%c64, %c1, %c1) : index
} launch(%cnt: buffer) {
  %zero = index.constant 0 : offset
  %cv = buffer.view %cnt[%zero] : buffer -> view<64xi32>
  %c0i32 = scalar.constant 0 : i32
  %lane_id = kernel.workitem.id<x> : index
  %lane = index.assume %lane_id [range(%lane_id, 0, 63)] : index
  view.store %c0i32, %cv[%lane] : i32, view<64xi32>
  kernel.return
}"""
ktext = open(KERNEL).read().rstrip("\n") + "\n"
m = re.search(r"^command\.def\b", text, re.M)
if not m:
    die("no command.def found to anchor the kernel insertion")
text = text[:m.start()] + ZERO_KERNEL + "\n\n" + ktext + "\n" + text[m.start():]

# --- post-build verification --------------------------------------------------
out_lines = text.split("\n")
def count(pat):
    return sum(1 for l in out_lines if re.search(pat, l))

checks = {
    "merged launches (expect 96)":        (count(r"kernel\.launch @g_moe_route_bucket_split128i\[%t\]"), 96),
    "zero-init launches (expect 2)":      (count(r"kernel\.launch @g_cnt256_zero\[%c1\]"), 2),
    "bucket_split128i launches (expect 0)": (count(r"kernel\.launch @g_moe_bucket_split128i"), 0),
    "topk_lv launches (expect 48, the dead inner-gemm sites)": (count(r"kernel\.launch @g_ink_moe_topk_lv"), 48),
    "topk launches (expect 96 = 48 adv solo + 48 ver solo)":   (count(r"kernel\.launch @g_ink_moe_topk\["), 96),
    "plain cnt256 alloca (expect 2, base-identical)": (count(r"%cnt256 = buffer\.alloca<global>"), 2),
    "alloca.init anywhere (expect 0)":    (count(r"alloca\.init"), 0),
    "merged kernel def (expect 1)":       (count(r'kernel\.def export\("g_moe_route_bucket_split128i"\)'), 1),
    "zero kernel def (expect 1)":         (count(r'kernel\.def export\("g_cnt256_zero"\)'), 1),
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

# zero-init launch must precede the first merged launch inside each command
adv = text.index("command.def public target(@device) @llm_advance()")
ver = text.index("command.def public target(@device) @llm_verify()")
end_ver = text.index("command.def public target(@device) @llm_dflash_warm()")
for label, lo, hi in (("advance", adv, ver), ("verify", ver, end_ver)):
    seg = text[lo:hi]
    zi = seg.find("kernel.launch @g_cnt256_zero")
    mi = seg.find("kernel.launch @g_moe_route_bucket_split128i")
    if zi < 0 or mi < 0 or zi > mi:
        die("zero-init launch ordering wrong in %s (zero=%d merged=%d)" % (label, zi, mi))
    print("PASS %-58s zero-init launch precedes first merged launch" % label)

open(OUT, "w").write(text)
print("\nWROTE %s" % OUT)
print("sha256 %s" % sha(OUT))
print("lines base=%d armBv2=%d" % (len(src.split('\n')), len(out_lines)))
print("defs removed (line spans in the post-(a)/(d') text):")
for name, s, e in sorted(removed, key=lambda r: r[0]):
    print("  %-40s lines %d-%d (%d lines)" % (name, s, e, e - s + 1))
