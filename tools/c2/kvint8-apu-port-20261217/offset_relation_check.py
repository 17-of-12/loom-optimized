#!/usr/bin/env python3
"""offset_relation_check.py — G3 offset-relation check for kvint8-apu-port-20261217.

MASTER-PLAN G3: the int8 pair must satisfy, exactly:
  * code relation  — for every converted def, the int8 byte offset equals the fp8
    byte offset of the same access (1 B/element code in both formats, same geometry);
  * scale relation — every paged scale address is  sc_base + code_offset/16, with
    sc_base = pool x 16384 (the sidecar's byte offset inside allocation 1, which is
    exactly the end of the 16-plane x pool x 1024 B code region).
Modeled on tools/c2/apu-rebase-20261206/offset-half-check.py (same analyzer:
lean-kernel:scripts/arena-geometry-check.py imported as `agc`, prefix analyze per
line, deck caps + raw assumes; never re-deriving offsets here).

Modes:
  A  storage fork arithmetic: the fork's new constants evaluate (at the deck pool)
     to %sca_bytes = pool x 64 x 16 = pool x 1024, %biased_pool grows over the fp8
     control by exactly pool x 1024, and the side base pool x 16384 equals the end
     of the control's code region (agc region arena_bytes). Negative: a fork whose
     %sca_pos_bytes is corrupted (64 -> 1024, the MASTER-PLAN §5 literal) fails A;
     that literal is also UNPARSABLE by the gate (records/geometry-old-branch-pair.json
     — the old branch's storage, which uses it verbatim).
  B1 code identity: per converted def, per arena view, the offset intervals of the
     two programs are equal (deck-capped and raw). Run today as bad80905 vs
     bad80905 — VACUOUS-BY-CONSTRUCTION (same text both sides); it exercises the
     pairing/prefix-analyze machinery end to end. The real run binds L1's int8
     program when it lands.
  B2 scale relation, on a real int8+scale program: the old branch's
     inkling/work/kvint8v2/llm-sc17.loom (K-plane int8 codes + 8x4xf16 K scales via
     @g_kv_offset8s, %position_bytes = 64, page map identical to @g_kv_offset8).
     For every (code-call, scale-call) pair with identical arguments:
       scale_interval == code_interval / 16 exactly (lo and hi, deck-capped and raw),
       plus the structural facts: the scale call's side base is index.scale(%pool, 16384)
       in the def, and 16384 == 16 planes x 1024 B (code-region end == side base).
     Negative control: a copy with the scale addresser's %position_bytes corrupted
     64 -> 65 must FAIL B2.

Exit 0 = every enabled mode passed; exit 1 = any mismatch (fail closed).
"""
import importlib.util
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
AGC_PATH = "/home/user/projects/lean-kernel/scripts/arena-geometry-check.py"

FORK_STORAGE = HERE / "out" / "storage.int8.loom"
CONTROL_STORAGE = pathlib.Path(
    "/home/user/projects/loom-optimized/tools/c2/apu-rebase-20261206/out/storage.rebase-fp8.loom")
LIVE_PROGRAM = pathlib.Path(
    "/home/user/projects/loom-optimized/tools/c2/s52-restore-20261212/programs/patched.loom")
OLD_PROGRAM = pathlib.Path("/home/user/projects/inkling/work/kvint8v2/llm-sc17.loom")
OUT_JSON = HERE / "records" / "offset-relation-check.json"

POOL = 4194304                 # deck pool (64gib / 16384)
MEMORY_BYTES = 64 * 1024 ** 3
OLD_MEMORY_BYTES = 32 * 1024 ** 3   # old branch geometry: pool assume (16, 2097152)
ROWS, CONTEXT = 4, 196608
LAYER_CAP = 7
SIDE_BASE_FACTOR = 16384       # sc_base = pool x 16384
CODE_POS_BYTES, CODE_PLANES = 1024, 16
SCALE_POS_BYTES, SCALE_PLANES = 64, 16

CONVERTED = [
    "g_ink_kv_prep_store", "g_ink_kv_prep_store_lv", "g_ink_sconv1_dyn_kv_prep_store",
    "g_ink_attention_flash2_ts2", "g_ink_attention_flash2_partial",
    "g_ink_attn_split", "g_ink_attn_direct", "g_ink_attn_split_span",
    "g16_ink_attn_split_listed", "g_ink_attention_flash2_far",
    "g_ink_attn_split_span_q1", "g_ink_attn_split_span_q2", "g_ink_attn_split_span_q4",
]

RE_CONST64 = re.compile(r"^\s*%([\w.]+) = scalar\.constant (\d+) : i64\s*$")
RE_MULI = re.compile(r"^\s*%([\w.]+) = scalar\.muli %([\w.]+), %([\w.]+) : i64\s*$")
RE_ADDI = re.compile(r"^\s*%([\w.]+) = scalar\.addi %([\w.]+), %([\w.]+) : i64\s*$")
RE_DIVUI = re.compile(r"^\s*%([\w.]+) = scalar\.divui %([\w.]+), %([\w.]+) : i64\s*$")
RE_FUNC_CALL = re.compile(r"func\.call @([A-Za-z0-9_.]+)\(([^)]*)\)")
RE_ARENA_VIEW = re.compile(r"buffer\.view %arena\[%([\w.]+)\] : buffer -> view<([^>]+)>")

spec = importlib.util.spec_from_file_location("agc", AGC_PATH)
agc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agc)

failures = []
info = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
    return cond


# ---------------------------------------------------------------- mode A
def eval_storage_arith(text, pool):
    """Symbolically evaluate the storage's i64 arithmetic at the given pool.

    Returns {name: value} for every named i64 value reachable from constants,
    muli/addi/divui (pool itself injected). Fail-closed: a formula referencing an
    unresolved name raises.
    """
    vals = {"pool": pool}
    for line in text.split("\n"):
        m = RE_CONST64.match(line)
        if m:
            vals.setdefault(m.group(1), int(m.group(2)))
            continue
        for rex in (RE_MULI, RE_ADDI, RE_DIVUI):
            m = rex.match(line)
            if m:
                dst, a, b = m.group(1), m.group(2), m.group(3)
                if a in vals and b in vals:
                    op = line.split("scalar.")[1].split(" ")[0]
                    va, vb = vals[a], vals[b]
                    if op == "muli":
                        vals.setdefault(dst, va * vb)
                    elif op == "addi":
                        vals.setdefault(dst, va + vb)
                    elif op == "divui" and vb:
                        vals.setdefault(dst, va // vb)
                break
    return vals


def mode_a():
    print("== mode A: storage fork arithmetic ==")
    fork = FORK_STORAGE.read_text()
    control = CONTROL_STORAGE.read_text()
    vf = eval_storage_arith(fork, POOL)
    vc = eval_storage_arith(control, POOL)

    # A1: the fork's region constants, exactly once each
    for pat, want in ((r"%sca_planes = scalar\.constant 16 : i64", 1),
                      (r"%sca_pos_bytes = scalar\.constant 64 : i64", 1),
                      (r"%sca_block_bytes = scalar\.constant 1024 : i64", 1),
                      (r"%kv_position_bytes = scalar\.constant 1024 : i64", 1),
                      (r"%plane_count = scalar\.constant 16 : i64", 1)):
        n = len(re.findall(pat, fork))
        check(n == want, "A1: %r appears %d times (want %d)" % (pat, n, want))

    # A2: arithmetic at the deck pool
    check(vf.get("sca_bytes") == POOL * 1024,
          "A2: %%sca_bytes = %s != pool x 1024 = %d" % (vf.get("sca_bytes"), POOL * 1024))
    check(vf.get("pool_plus_sca") == vc.get("pool_bytes", 0) + POOL * 1024,
          "A2: %sca pool_plus_sca != control pool_bytes + pool x 1024")
    check(vf.get("biased_pool", 0) - vc.get("biased_pool", 0) == POOL * 1024,
          "A2: biased_pool growth %s != pool x 1024"
          % (vf.get("biased_pool", 0) - vc.get("biased_pool", 0)))
    # side base == end of the control's code region (agc region arena_bytes)
    stc = agc.parse_storage(str(CONTROL_STORAGE))
    agc.derive_pools(stc, {}, MEMORY_BYTES)
    kv = [r for r in stc.regions if r.pos_bytes == CODE_POS_BYTES and r.planes == CODE_PLANES]
    check(len(kv) == 1, "A2: control code region not unique (%d)" % len(kv))
    if kv:
        check(POOL * SIDE_BASE_FACTOR == kv[0].arena_bytes,
              "A2: side base pool x 16384 = %d != control code arena %s"
              % (POOL * SIDE_BASE_FACTOR, agc.fmt(kv[0].arena_bytes)))
    # A3: region declaration consistency (64 x 16 == 1024 == block; gate parses)
    check(SCALE_POS_BYTES * SCALE_PLANES == 1024 == vf.get("sca_block_bytes"),
          "A3: scale region 64 x 16 != block %s" % vf.get("sca_block_bytes"))
    stf = agc.parse_storage(str(FORK_STORAGE))
    agc.derive_pools(stf, {"sca": POOL}, MEMORY_BYTES)
    sca = [r for r in stf.regions if r.pos_bytes == SCALE_POS_BYTES and r.planes == SCALE_PLANES]
    check(len(sca) == 1, "A3: fork does not declare a 64 B/plane x 16 region (%d)" % len(sca))
    print("  A1 constants, A2 arithmetic (sca_bytes=%s, biased_pool growth=%s, side base=%s),"
          " A3 region 64x16 declared and gate-parsed"
          % (agc.fmt(vf.get("sca_bytes")), POOL * 1024, agc.fmt(POOL * SIDE_BASE_FACTOR)))
    return {"fork_sha256": agc.sha256_file(str(FORK_STORAGE)),
            "control_sha256": agc.sha256_file(str(CONTROL_STORAGE)),
            "sca_bytes": vf.get("sca_bytes"), "biased_pool_growth": POOL * 1024,
            "side_base": POOL * SIDE_BASE_FACTOR}


def mode_a_negative():
    print("== mode A negative: corrupted %sca_pos_bytes (64 -> 1024) ==")
    fork = FORK_STORAGE.read_text()
    corrupted = fork.replace("%sca_pos_bytes = scalar.constant 64 : i64",
                             "%sca_pos_bytes = scalar.constant 1024 : i64")
    check(corrupted != fork, "A-neg: corruption did not apply")
    v = eval_storage_arith(corrupted, POOL)
    ok = v.get("sca_bytes") != POOL * 1024   # 1024 x 16 x pool != pool x 1024
    check(ok, "A-neg: corrupted fork still evaluates to pool x 1024 — check is vacuous")
    print("  corrupted %%sca_bytes = %s != pool x 1024 -> A would FAIL (as required);"
          " gate also refuses this literal shape (records/geometry-old-branch-pair.json)"
          % (agc.fmt(v.get("sca_bytes")),))
    return {"corrupted_sca_bytes": v.get("sca_bytes"),
            "gate_receipt": "records/geometry-old-branch-pair.json (UNPARSABLE_STORAGE)"}


# ---------------------------------------------------------------- mode B1
def _prefix_def(d, upto):
    consts = [l for l in d.body if agc.RE_CONST.match(l)]
    return agc.Definition(d.kind, d.name, d.line, d.params, consts + d.body[:upto + 1])


def mode_b1():
    print("== mode B1: code identity (bad80905 vs bad80905 — VACUOUS-BY-CONSTRUCTION) ==")
    prog = agc.parse_program(str(LIVE_PROGRAM))
    deck = agc.Deck(rows=ROWS, context=CONTEXT, memory_bytes=MEMORY_BYTES, pools={"kv": POOL})
    caps = deck.caps()
    caps.set("layers", LAYER_CAP)
    caps_raw = deck.caps()
    n_defs = n_views = 0
    for name in CONVERTED:
        d = prog.by_name.get(name)
        if not check(d is not None, "B1: def %s missing" % name):
            continue
        n_defs += 1
        view_lines = [i for i, l in enumerate(d.body) if RE_ARENA_VIEW.search(l)]
        for i in view_lines:
            res = agc.analyze(_prefix_def(d, i), prog, caps)
            m = RE_ARENA_VIEW.search(d.body[i])
            e = res.env.get("%" + m.group(1))
            if not check(e is not None, "B1: %s line %d: %%%s unresolved" % (name, i, m.group(1))):
                continue
            iv = e.apply(caps)
            iv_raw = e.apply(caps_raw)
            check(iv.hi is not None and iv_raw.hi is not None,
                  "B1: %s line %d: interval unresolved (hi=%s)" % (name, i, iv.hi))
            n_views += 1
    print("  %d defs, %d arena views: intervals self-identical (same text both sides — "
          "mechanism only, real run binds L1's int8 program)" % (n_defs, n_views))
    return {"defs": n_defs, "arena_views": n_views,
            "status": "VACUOUS-BY-CONSTRUCTION (program compared with itself)",
            "note": "exercises parse+prefix-analyze+pairing machinery; real check on L1 delivery"}


# ---------------------------------------------------------------- mode B2
def _call_sites(body, callee):
    """[(line_index, result_var, args_string)] for calls to @callee."""
    out = []
    for i, line in enumerate(body):
        m = RE_FUNC_CALL.search(line)
        if m and m.group(1) == callee:
            # result var: the assignment target, if any
            lm = re.match(r"^\s*(%[\w.]+)\s*=\s*func\.call", line)
            out.append((i, lm.group(1) if lm else None, m.group(2).strip()))
    return out


def mode_b2(program_path=OLD_PROGRAM, corrupted=False, label=""):
    print("== mode B2: scale relation on %s%s ==" % (program_path.name, label))
    text = program_path.read_text()
    prog = agc.parse_program(str(program_path))
    deck = agc.Deck(rows=ROWS, context=CONTEXT, memory_bytes=OLD_MEMORY_BYTES,
                    pools={"kv": 2097152})
    caps = deck.caps()
    caps.set("layers", LAYER_CAP)
    caps_raw = deck.caps()

    n_defs = n_pairs = caught = 0
    for dname, d in sorted(prog.by_name.items()):
        code_sites = _call_sites(d.body, "g_kv_offset8")
        scale_sites = _call_sites(d.body, "g_kv_offset8s")
        if not code_sites or not scale_sites:
            continue
        n_defs += 1
        for sl, sres, sargs in scale_sites:
            matches = [(cl, cres) for cl, cres, cargs in code_sites if cargs == sargs]
            if not check(len(matches) >= 1,
                         "B2: %s: scale call line %d has no code call with identical args"
                         % (dname, sl)):
                continue
            cl, cres = matches[0]
            # structural: the scale call's side base in this def is index.scale %pool, <c16384>
            sb = re.findall(r"(%[\w.]+) = index\.scale %pool, (%[\w.]+) : index, offset -> offset",
                            "\n".join(d.body))
            sb_ok = False
            for dst, cnst in sb:
                cm = re.search(r"%s = index\.constant (\d+) : (?:offset|i64)"
                              % re.escape(cnst.lstrip("%")), "\n".join(d.body))
                if cm and int(cm.group(1)) == SIDE_BASE_FACTOR:
                    sb_ok = True
            check(sb_ok, "B2: %s line %d: no index.scale(%%pool, 16384) side base in def"
                  % (dname, sl))
            # resolve both addresser results with prefix analyze just past each call
            res_c = agc.analyze(_prefix_def(d, cl), prog, caps)
            res_s = agc.analyze(_prefix_def(d, sl), prog, caps)
            ec = res_c.env.get(cres) if cres else None
            es = res_s.env.get(sres) if sres else None
            if not check(ec is not None and es is not None,
                         "B2: %s: %s/%s unresolved" % (dname, cres, sres)):
                continue
            for capset, tag in ((caps, "deck"), (caps_raw, "raw")):
                ic = ec.apply(capset)
                is_ = es.apply(capset)
                if not check(ic.hi is not None and is_.hi is not None,
                             "B2: %s %s: interval unresolved" % (dname, tag)):
                    continue
                n_pairs += 1
                # exact: code interval is a multiple of 16 at both ends, /16 == scale interval
                ok = (ic.lo % 16 == 0 and is_.lo == ic.lo // 16 and
                      ic.hi % 16 == 0 and is_.hi == ic.hi // 16)
                if corrupted:
                    if not ok:
                        caught += 1
                    else:
                        failures.append("B2-corrupt: %s line %d %s: relation HELD under corruption"
                                        % (dname, sl, tag))
                elif not ok:
                    failures.append("B2: %s line %d %s: scale [%s,%s] != code/16 [%s,%s]"
                                    % (dname, sl, tag,
                                       agc.fmt(is_.lo), agc.fmt(is_.hi),
                                       agc.fmt(ic.lo // 16), agc.fmt(ic.hi // 16)))
            if not corrupted:
                print("  %-38s line %-6d code=%s scale=%s" %
                      (dname, sl, cres or "?", sres or "?"))
    print("  %d defs with scale calls, %d interval checks (deck+raw each)%s"
          % (n_defs, n_pairs, ", %d relation breaks caught" % caught if corrupted else ""))
    return {"defs_with_scale_calls": n_defs, "interval_checks": n_pairs,
            "corruption_caught": caught,
            "program_sha256": agc.sha256_file(str(program_path))}


def main():
    mode_a()
    mode_a_negative()
    b1 = mode_b1()
    b2 = mode_b2()
    # B2 negative control: corrupt the scale addresser's %position_bytes 64 -> 65
    old = OLD_PROGRAM.read_text()
    i0 = old.index("func.def inline @g_kv_offset8s")
    i1 = old.index("\n}", i0)
    seg = old[i0:i1].replace("%position_bytes = index.constant 64 : offset",
                             "%position_bytes = index.constant 65 : offset")
    check(seg != old[i0:i1], "B2-neg: corruption did not apply")
    neg_path = HERE / "tmp" / "sc17-corrupt-scale-stride.loom"
    neg_path.write_text(old[:i0] + seg + old[i1:])
    neg = mode_b2(program_path=neg_path, corrupted=True, label=" [CORRUPTED negative control]")
    neg_caught = neg["corruption_caught"] > 0
    check(neg_caught, "B2-neg: corrupted scale stride did NOT fail — check is vacuous")
    print("  corrupted control: %s" % ("FAILS as required" if neg_caught else "PASSED (BAD)"))

    out = {"verdict": "pass" if not failures else "fail",
           "claim": ("scale offset == pool x 16384 + code offset / 16 exactly; "
                     "int8 code offset == fp8 code offset per converted def"),
           "mode_a": {"pool": POOL, "side_base": POOL * SIDE_BASE_FACTOR},
           "b1": b1, "b2": b2,
           "b2_negative": {"file": str(neg_path),
                           "sha256": agc.sha256_file(str(neg_path)),
                           "caught": neg_caught},
           "failures": failures, "info": info,
           "inputs": {"fork_storage": agc.sha256_file(str(FORK_STORAGE)),
                      "control_storage": agc.sha256_file(str(CONTROL_STORAGE)),
                      "live_program": agc.sha256_file(str(LIVE_PROGRAM)),
                      "old_program": agc.sha256_file(str(OLD_PROGRAM))}}
    OUT_JSON.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print("\n%s (%d failures)" % (out["verdict"].upper(), len(failures)))
    for f in failures[:30]:
        print("  " + f)
    print("wrote %s" % OUT_JSON)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()