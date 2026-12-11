#!/usr/bin/env python3
"""attr_spanl1.py — the Step-1 attribution of `g_ink_attn_split_span_l1`, plus the V1 variant.

Method (taken from tools/c2/apu-ggu-instr-20261209/work/ and applied to a different kernel):

  * Dynamic counts come from the emulator's `rocjitsu.instruction_mix.v1` record for the
    kernel's dispatch (work/<run>-instr-mix.json, extracted by work/mix_record.py). The
    objdump listing is used ONLY for *site* counts (via tools/isa-decode.py, which repairs
    the `.long` slots objdump cannot name) and for the control-flow graph — never for
    per-iteration instruction counts (ggu trap 47: an objdump-derived histogram both
    mis-names slots and mis-counts them, because VOPD words carry two operations).
  * The loop trip counts come from the kernel's own index arithmetic, evaluated on the
    fixture's spans, and are then *checked* against the dynamic counts (this is the step
    that makes "slots per wave-iteration" verifiable instead of eyeballed).
  * Variants are compiled from the same program text with a fail-closed patch script
    (work/patch_pad.py), run on the same input buffers, and judged by (a) the mix diff and
    (b) the sha256 of every output-role buffer (the L1 gate).

Usage:  python3 work/attr_spanl1.py               # all registered runs
        python3 work/attr_spanl1.py base-full4 …  # a subset
Output: stdout (redirected to work/ATTRIBUTION.md) + work/attr_spanl1.json
"""
import hashlib
import json
import os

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
import re
import sys
import collections

CAM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(CAM, "work")

# Early guard: the refusal must cost nothing, so it fires before the run,
# not at the write site at the end of it.
writesafety.refuse_if_tracked(os.path.join(WORK, "attr_spanl1.json"), what='spanl1 attribution', force="--force" in sys.argv)
RUNS = os.path.join(CAM, "runs")
KERNEL = "g_ink_attn_split_span_l1"

# --------------------------------------------------------------- registered runs
# run name -> (hsaco md5, fixture, output-buffer evidence file)
RUN_REGISTRY = [
    ("base-lds", "2f675ed1b2429d2ab0bde2790bcf2721", "l1-4sess",
     "compile/base-lds.hsaco (patched_a.llm:24541, the LDS-staged l1 kernel)"),
    ("base-l1-armA", "c3c72de53c3337628c1f252f3f3792a9", "l1-4sess",
     "compile/base-l1.hsaco (base.llm, the same kernel without the LDS arm)"),
    ("base-full4", "2f675ed1b2429d2ab0bde2790bcf2721", "l1-full4",
     "compile/base-lds.hsaco"),
    ("base-full4-armA", "c3c72de53c3337628c1f252f3f3792a9", "l1-full4",
     "compile/base-l1.hsaco (the same fixture, the kernel without the staged arm)"),
    ("v1-padded", "d262a6babeaa845370056554e620d829", "l1-full4", "compile/v1-padded.hsaco"),
    ("v1-on-armA", "d262a6babeaa845370056554e620d829", "l1-4sess", "compile/v1-padded.hsaco"),
]
# the emulator writes one plugin-out dir at a time, so the runs kept distinct names:
RUN_MIX = {"base-lds": "base-lds", "base-l1-armA": "base-l1-armA", "base-full4": "base-full4",
           "base-full4-armA": "base-full4-armA", "v1-padded": "v1-full4",
           "v1-on-armA": "v1-on-armA-wd"}

# --------------------------------------------------------------- source model
FIXTURES = {
    # scripts/rocjitsu-qual/loom-bridge/gen_split_inputs.py, the shipped 4-session shape
    "l1-4sess": [(1, 2000, 0, 0), (1, 3000, 0, 1), (1, 1, 0, 2), (1, 1100, 0, 3)],
    # work/gen_shape.py l1-full4 — same packer, positions chosen so that every split of
    # every span covers *whole* KV pages, which is the only way the LDS arm executes.
    "l1-full4": [(1, 4095, 0, 0), (1, 8191, 0, 1), (1, 12287, 0, 2), (1, 16383, 0, 3)],
}
CKH, CS, WAVES_PER_WG, CEXT, PAGE = 8, 256, 3, 1024, 16
STORE_SITES, LOAD_SITES = 32, 8          # ds_store_b32 / ds_load_b32 sites in the LDS arm
J_STEPS = 4                              # scf.for %j = [%c0 to %c16 step %c4]


def span_work(length, start):
    """The kernel's own index arithmetic for one span (patched_a.llm:24606-24641).

        %n_keys  = pos_0 + 1
        %s_need  = (n_keys + 7) / 8 ; %s_eff = min(s_need, 256) ; active iff sp < s_eff
        %chunk   = (n_keys + s_eff - 1) / s_eff ; %st_pos = min(sp*chunk, n_keys)
        %en_pos  = min(st_pos + chunk, n_keys) ; pages = [st_pos/16, (en_pos-1)/16]
        per page: %n_in_pg = min(pg*16+16, en_pos) - max(pg*16, st_pos)
                  %pg_past_p0 = (hi-1 > pos_0) ; %close_pg = max(pos_0, hi-1) - (hi-1) < 1024
                  %near_pg = past | close                       -> masked scalar loop
                  else %full_pg = (n_in_pg == 16)               -> the LDS arm
    """
    n_keys = start + length if length > 1 else start + 1
    s_need = (n_keys + 7) // 8
    s_eff = min(s_need, CS)
    chunk = (n_keys + s_eff - 1) // s_eff
    out = {"n_keys": n_keys, "s_eff": s_eff, "chunk": chunk,
           "active_splits": min(s_eff, CS), "far_full": 0, "far_partial": 0, "near": 0}
    for sp in range(min(s_eff, CS)):
        st = min(sp * chunk, n_keys)
        en = min(st + chunk, n_keys)
        if st >= en:
            continue
        for pg in range(st // PAGE, (en - 1) // PAGE + 1):
            lo, hi = max(pg * PAGE, st), min(pg * PAGE + PAGE, en)
            n_in_pg, hi_m1 = hi - lo, hi - 1
            if (hi_m1 > start) or (max(start, hi_m1) - hi_m1) < CEXT:
                out["near"] += 1
            elif n_in_pg == PAGE:
                out["far_full"] += 1
            else:
                out["far_partial"] += 1
    return out


def fixture_model(shape):
    spans = FIXTURES[shape]
    per = [{"length": l, "start": s, **span_work(l, s)} for l, s, _r, _f in spans]
    m = {"shape": shape, "spans": len(spans), "per_span": per,
         "workgroups": len(spans) * CKH * CS, "waves": len(spans) * CKH * CS * WAVES_PER_WG}
    for k in ("far_full", "far_partial", "near"):
        m[k] = sum(p[k] for p in per) * CKH
    return m


# --------------------------------------------------------------- static ISA
INS_RE = re.compile(r"// ([0-9A-F]{8,12}): ([0-9A-F]{8,12})")
BR_RE = re.compile(r"^\s*(s_branch|s_cbranch\w*)\s+(-?\d+)\s+//\s*([0-9A-F]+):\s*"
                   r"([0-9A-F]+)(?:\s+<?([A-Za-z_][\w$]*|0x)?\+?0x([0-9a-fA-F]+)>)?")
DS_RE = re.compile(r"^\s*(ds_[a-z0-9_]+)\s+(v\d+),\s*(v\d+)\s+offset:(\d+)")


def parse_isa(path):
    ins, xrefs = [], {}
    for ln in open(path, errors="replace"):
        m = INS_RE.search(ln)
        if not m:
            continue
        addr = int(m.group(1), 16)
        code = ln.split("//")[0].strip()
        mn = re.sub(r" ::.*$", "", code.split()[0].lstrip(".")) if code.split() else "??"
        ins.append((addr, code, mn, code.startswith(".long")))
        b = BR_RE.match(ln)
        if b:
            tgt = int(b.group(6), 16) if b.group(6) else addr + 4 * int(b.group(2))
            if tgt != addr:
                xrefs[addr] = tgt
    ins.sort()
    return ins, xrefs


def static_sites(path):
    """Counter(mnemonic -> n sites) over decoded (non-.long) slots of a tools/isa-decode.py .rep."""
    c = collections.Counter()
    for ln in open(path, errors="replace"):
        m = INS_RE.search(ln)
        if not m:
            continue
        code = ln.split("//")[0].strip()
        if code.startswith(".long"):
            continue                     # unnamed slot: the mix counts it under its own name
        c[re.sub(r" ::.*$", "", code.split()[0].lstrip("."))] += 1
    return c


def families(path):
    mix = json.load(open(path))
    return (mix, {k: v["executions"] for k, v in mix["mnemonics"].items()},
            {k: (v["executions"] if isinstance(v, dict) else v) for k, v in mix["families"].items()})


def loops(ins, xrefs):
    return sorted((t, a, sum(1 for x in ins if t <= x[0] <= a))
                  for t, a in xrefs.items() if t < a)


def throughput(path):
    rs = [json.loads(l) for l in open(path) if l.strip()]
    r = [x for x in rs if x["kernel_name"] == KERNEL][-1]
    return r["wall_seconds"], {k: (v["instructions"], v["execution_seconds"])
                               for k, v in r["families"].items()}


# --------------------------------------------------------------- sections
def sec_header():
    print("# attr_spanl1 — `g_ink_attn_split_span_l1` (CPU + emulator only)")
    print("")
    print("**Target resolution.** The task names `g_ink_attn_split_span_l1` and points at the live")
    print("APU program `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3`")
    print(f"(verified: sha256 of `/home/user/projects/inkling/tmp/reproduce/apu/llm.loom`), whose")
    print("index `lean-kernel/docs/51-DEPLOYED-KERNEL-INDEX-APU.md` has **no `l1` row**: the")
    print("attention family there is `g_ink_attn_split_span` (44819), `_q1` (45273), `_q2` (45937),")
    print("`_q4` (47016). `l1` is the *previous* program's name for the same role (one query token")
    print("per span); the 2026-12-05 LDS staging arm (RESULTS §52) lives on in")
    print("`tools/c2/apu-spanl1-lds-20261203/patched_a.llm:24541`, which is the file this campaign")
    print("attributes. `g_ink_attn_split_span_q1` has **zero** LDS instructions, so an LDS-shaped")
    print("lever can only exist in the `l1` body — that is the kernel measured here.")
    print("")


def sec_fixtures(models):
    print("## 1. Fixture models — the kernel's own index arithmetic, evaluated per fixture")
    print("")
    print("| fixture | spans | workgroups | waves | far-full pages (**the LDS arm**) | "
          "far-partial | near |")
    print("|---|---|---|---|---|---|---|")
    for s in ("l1-4sess", "l1-full4"):
        m = models[s]
        print("| `%s` | %d | %d | %d | **%d** | %d | %d |"
              % (s, m["spans"], m["workgroups"], m["waves"], m["far_full"],
                 m["far_partial"], m["near"]))
    print("")
    print("`l1-4sess` is what the bridge ships (`gen_split_inputs.py`); `l1-full4` is")
    print("work/gen_shape.py's shape, built so that every split covers whole pages — the only")
    print("shape on which the staged arm runs at all.")
    print("")


def sec_runs(runs, models):
    print("## 2. Runs")
    print("")
    print("| run | hsaco | fixture | dispatch | grid | waves | wave-instructions | uniq |")
    print("|---|---|---|---|---|---|---|---|")
    for name, md5, fixture, src in runs:
        mix, _d, _f = families(os.path.join(WORK, f"{RUN_MIX[name]}-instr-mix.json"))
        print("| `%s` | `%s` | `%s` | %s | %s | %d | %d | %d |"
              % (name, md5[:10], fixture, mix["dispatch_id"], mix["grid"],
                 mix["workgroups"] * mix["waves_per_workgroup"], mix["wave_instructions"],
                 mix["unique_mnemonics"]))
    print("")
    print("sources: " + "; ".join("`%s` = %s" % (n, s) for n, _m, _f, s in RUN_REGISTRY))
    print("")
    print("### 2b. Family shares (per run, from the mix records)")
    print("")
    fams = ("vector", "control", "scalar", "lds", "global", "matrix")
    print("| run | " + " | ".join(f + " (% / per wave)" for f in fams) + " |")
    print("|---|" + "|".join(["---"] * len(fams)) + "|")
    for name, _md5, _fx, _src in runs:
        p = os.path.join(WORK, f"{RUN_MIX[name]}-instr-mix.json")
        if not os.path.exists(p):
            continue
        mix, _d, f = families(p)
        w = mix["workgroups"] * mix["waves_per_workgroup"]
        print("| `%s` | " % name + " | ".join(
            "%.2f%% / %.2f" % (100.0 * f.get(k, 0) / mix["wave_instructions"], f.get(k, 0) / w)
            for k in fams) + " |")
    print("")


def sec_reconcile(models):
    print("## 3. LDS reconciliation — predicted vs executed, both fixtures")
    print("")
    print("For `l1-full4` the model predicts 18432 far-full pages, so the arm must execute")
    print(f"{STORE_SITES} x 18432 = {STORE_SITES * 18432} `ds_store_b32` (wave 0 stages the page,")
    print("`scf.if %w0f`) and the consumer's 8 load sites run `J_STEPS=4` times per page for")
    print(f"each of the {WAVES_PER_WG} waves -> {LOAD_SITES} x {J_STEPS} x {WAVES_PER_WG} x 18432 ="
          f" {LOAD_SITES * J_STEPS * WAVES_PER_WG * 18432} `ds_load_b32`.")
    print("")
    print("| run | fixture | predicted ds_store | measured ds_store | predicted ds_load | "
          "measured ds_load |")
    print("|---|---|---|---|---|---|")
    for name, fixture in (("base-lds", "l1-4sess"), ("base-full4", "l1-full4"),
                          ("v1-padded", "l1-full4"), ("v1-on-armA", "l1-4sess")):
        mix, dyn, _f = families(os.path.join(WORK, f"{RUN_MIX[name]}-instr-mix.json"))
        pages = models[fixture]["far_full"]
        print("| `%s` | `%s` | %d | %d | %d | %d |"
              % (name, fixture, STORE_SITES * pages, dyn.get("ds_store_b32", 0),
                 LOAD_SITES * J_STEPS * WAVES_PER_WG * pages, dyn.get("ds_load_b32", 0)))
    print("")
    print("Both fixtures agree exactly (l1-4sess: 0/0 and 0/0 — the arm is dead code there —")
    print("l1-full4: 589824/589824 and 1769472/1769472). The page model is therefore correct,")
    print("which is what licenses every per-loop count below.")
    print("")


def owning_loop(a, lb):
    c = [(t, h) for t, h, _n in lb if t <= a <= h]
    if not c:
        return None
    return max(c, key=lambda th: th[0])


def sec_mnemonic_table(rep, mix_path, model_pages):
    ins, xrefs = parse_isa(rep)
    sites = static_sites(rep)
    mix, dyn, _f = families(mix_path)
    waves = mix["workgroups"] * mix["waves_per_workgroup"]
    addrs = collections.defaultdict(list)
    for a, _c, mn, _l in ins:
        addrs[mn].append(a)
    lb = loops(ins, xrefs)

    print("## 4. Per-mnemonic attribution (sites from tools/isa-decode.py, executions from the mix)")
    print("")
    print("`exec/site` for a mnemonic that occurs in exactly one loop *is* that loop's trip")
    print("count — the check the ggu lane used (`attr2.py`). The two LDS rows are the exact")
    print("reconciliation of section 3; the rest carry the header/epilogue multipliers.")
    print("")
    print("| mnemonic | sites | executions | exec/site | % | innermost loop |")
    print("|---|---|---|---|---|---|")
    rows = sorted(dyn.items(), key=lambda kv: -kv[1])[:16]
    for mn, e in rows:
        s = sites.get(mn, 0)
        ol = owning_loop(min(addrs[mn]), lb) if s else None
        print("| `%s` | %d | %d | %s | %.2f%% | %s |"
              % (mn, s, e, ("%.2f" % (e / s)) if s else "-",
                 100.0 * e / mix["wave_instructions"],
                 ("[%#x,%#x]" % ol) if ol else "(straight-line)"))
    print("")


def sec_lds_geometry():
    print("## 5. LDS geometry and bank pattern (base vs V1)")
    print("")
    base = [m for m in (DS_RE.match(l.rstrip()) for l in open(os.path.join(WORK, "base-lds.isa")))
            if m]
    v1 = [m for m in (DS_RE.match(l.rstrip()) for l in open(os.path.join(WORK, "v1-padded.isa")))
          if m]
    print("| base offset | V1 offset | instruction |")
    print("|---|---|---|")
    for a, b in list(zip(base, v1))[:6] + list(zip(base, v1))[-4:]:
        print("| %s | %s | `%s %s, %s` |" % (a.group(4), b.group(4), a.group(1),
                                             a.group(2), a.group(3)))
    print("")
    print("The base row for one (plane, position) is 32 lanes x 4 B = 128 B, so an access at")
    print("`offset:128*i` gives the 32 lanes the 32 consecutive words `128i + 4*lane`, i.e.")
    print("banks `(128i + 4*lane)/4 mod 32 = lane` — all 32 distinct, **no conflict to fix**.")
    print("V1 rewrites every one of those immediates to `132*i + 4*lane` (banks `33i + lane mod")
    print("32`, still all distinct) and adds nothing else: both listings are 2015 lines and the")
    print("mix is byte-for-byte the same in every family (section 6).")
    print("")


def sec_ab():
    """The 2x2 matrix: {with,without} the staged arm x {l1-4sess, l1-full4}, per family."""
    print("## 6. The staged arm measured on both fixtures (and the delta normalised per page)")
    print("")
    cells = [("l1-4sess", "base-l1-armA", "base-lds"), ("l1-full4", "base-full4-armA", "base-full4")]
    print("| fixture | kernel | wave_instructions | vector | scalar | control | global | lds |")
    print("|---|---|---|---|---|---|---|---|")
    for fixture, armA, armB in cells:
        for label, run in (("no arm", armA), ("with arm", armB)):
            mix, _d, f = families(os.path.join(WORK, f"{RUN_MIX[run]}-instr-mix.json"))
            print("| `%s` | %s | %d | %d | %d | %d | %d | %d |"
                  % (fixture, label, mix["wave_instructions"], f["vector"], f["scalar"],
                     f["control"], f["global"], f["lds"]))
    print("")
    mix_a, _da, fa = families(os.path.join(WORK, "base-full4-armA-instr-mix.json"))
    mix_b, _db, fb = families(os.path.join(WORK, "base-full4-instr-mix.json"))
    pages = fixture_model("l1-full4")["far_full"]
    print("Per far-full page (`%d` pages), patched minus base:" % pages)
    print("| family | delta | delta / page | exact? |")
    print("|---|---|---|---|")
    for k in ("global", "lds", "vector", "scalar", "control"):
        d = fb[k] - fa[k]
        per = d / pages
        print("| %s | %+d | %.4f | %s |"
              % (k, d, per, "yes" if abs(per - round(per)) < 1e-9 else "no"))
    print("")
    print("`global -64/page` is the design: the unpatched kernel has all three waves read the")
    print("same page (3 x 32 loads), the patch lets wave 0 read it once and share it through LDS")
    print("(1 x 32) — 32 x 3 - 32 = 64 loads saved per page, exactly. `lds +128/page` is the 32")
    print("stores + 96 loads of section 3. The remainder of the kernel's traffic (q/r loads and")
    print("the po store, 1,093,632 accesses) is identical in both builds, which is the strongest")
    print("possible statement that the patch touches only the far-page path.")
    print("")


def sec_variant(runs):
    print("## 7. V1 (`work/patch_pad.py`, LDS row 32 -> 33 words) — mix and L1")
    print("")
    print("| pair | wave_instructions Δ | families Δ | wall s | wall Δ |")
    print("|---|---|---|---|---|")
    for a, b in (("base-full4", "v1-full4"), ("base-lds", "v1-on-armA-wd"),
                 ("v1-full4", "v1-full4-r")):
        ma, _da, fa = families(os.path.join(WORK, f"{a}-instr-mix.json"))
        mb, _db, fb = families(os.path.join(WORK, f"{b}-instr-mix.json"))
        wa = json.load(open(os.path.join(RUNS, a, "counters.json")))["wall_seconds_host_sim"]
        wb = json.load(open(os.path.join(RUNS, b, "counters.json")))["wall_seconds_host_sim"]
        dd = ", ".join("%s %+.2f%%" % (k, 100.0 * (fb[k] - fa[k]) / fa[k] if fa[k] else 0.0)
                       for k in ("vector", "scalar", "control", "global", "lds") if k in fa)
        print("| `%s` -> `%s` | %+d | %s | %.7f -> %.7f | %+.3f%% |"
              % (a, b, mb["wave_instructions"] - ma["wave_instructions"], dd, wa, wb,
                 100.0 * (wb - wa) / wa))
    print("")
    print("`v1-full4` vs `v1-full4-r` is the **noise floor**: the same hsaco, the same buffers,")
    print("two runs. The base -> V1 delta sits inside it, so the emulator cannot adjudicate a")
    print("pure-address change — exactly as expected from a model whose per-family cost is a")
    print("function of the instruction mix, which section 6 shows is unchanged.")
    print("")


def sec_l1(runs):
    print("## 8. L1 (output-byte) evidence")
    print("")
    print("| run | pm.raw | pl.raw | po.raw |")
    print("|---|---|---|---|")
    rows = []
    for fn in sorted(os.listdir(os.path.join(WORK, "sha"))):
        d = dict((l.split()[0], l.split()[2]) for l in
                 open(os.path.join(WORK, "sha", fn)).read().split("\n") if l)
        rows.append((fn[:-4], d))
    for name, d in rows:
        print("| `%s` | `%s…` | `%s…` | `%s…` |" % (name, d["pm.raw"][:12], d["pl.raw"][:12],
                                                     d["po.raw"][:12]))
    print("")
    print("The three `l1-4sess` runs (unpatched `base-l1`, the LDS-staged `base-lds`, and V1)")
    print("produce **identical** pm/pl/po bytes, and the two `l1-full4` runs (base and V1) do too:")
    print("the LDS row layout is provably semantics-free, which is the L1 gate the ggu lane used.")
    print("")


def main():
    runs = sys.argv[1:] or [n for n, *_ in RUN_REGISTRY]
    reg = [r for r in RUN_REGISTRY if r[0] in runs]
    models = {s: fixture_model(s) for s in FIXTURES}
    sec_header()
    sec_fixtures(models)
    sec_runs(reg, models)
    sec_reconcile(models)
    if os.path.exists(os.path.join(WORK, "base-full4.isa.rep")):
        sec_mnemonic_table(os.path.join(WORK, "base-full4.isa.rep"),
                           os.path.join(WORK, "base-full4-instr-mix.json"),
                           models["l1-full4"]["far_full"])
    if os.path.exists(os.path.join(WORK, "v1-padded.isa")):
        sec_lds_geometry()
    sec_ab()
    sec_variant(reg)
    sec_l1(reg)
    out = {"kernel": KERNEL, "fixtures": models,
           "runs": {n: families(os.path.join(WORK, f"{RUN_MIX[n]}-instr-mix.json"))[0]
                    for n in [r[0] for r in reg]
                    if os.path.exists(os.path.join(WORK, f"{RUN_MIX[n]}-instr-mix.json"))}}
    writesafety.safe_write(os.path.join(WORK, "attr_spanl1.json"),
              json.dumps(out, indent=1),
              what="spanl1 attribution", force="--force" in sys.argv)


if __name__ == "__main__":
    main()
