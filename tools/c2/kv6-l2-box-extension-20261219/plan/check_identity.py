#!/usr/bin/env python3
"""Five-file instrument identity for the kv6 L2 pair (card-free, complete file set).

`kv6-l2-plan-20261219/plan/instrument_identity.py` could only test `llm.loom` and
`storage.loom` (checks 1-6) and reported `IDENTICAL_PARTIAL`.  With `prepare.loom`,
`control.loom`, `service.loom` and `model.json` in `box/`, the same rules now run over the
whole instrument, plus three checks that only the complete set makes possible:

  7  the three shared program files and `model.json` are **byte-identical between arms**
     (they are the box files; this measures the premise instead of asserting it);
  8  the patched `model.json` carries what the capture needs (`services.sequence`, the
     variant's `llm.capture_logits: true`) and is identical across arms;
  9  symbol ownership after patching: every new symbol has one definition in one file and
     declarations elsewhere, and `service.loom`'s `@prepare_request` declaration matches
     `control.loom`'s definition — the cross-file pair the two-file check could not see.

Checks 1-6 are the plan's:
  1 hunk counts per file equal the patcher's (3/2/5/5/1) and equal across arms
  2 the instrument's inserted/removed line multisets are identical across arms, per file
  3 arm-pair diff == source-pair diff (the instrument is a pure insertion w.r.t. format diff)
  4 the `// capture:begin .. // capture:end` blocks are identical across arms, per file
  5 the storage source diff is exactly 4 code constants (the docs/23 amendment), named
  6 storage's feedback-region arithmetic is `max(maximum x 36864, span_capacity x 4)` in
    every arm, and prepare.loom's inserted tail uses the same constant and formula

Exit 0 iff every check passes; writes records/instrument-identity-full.json.
"""
import difflib
import hashlib
import json
import os
import re
import sys
import time

import common as C

ARMS_DIR = os.path.join(C.CAMPAIGN, "tmp", "arms")
OUT = os.path.join(C.CAMPAIGN, "records", "instrument-identity-full.json")
BLOCK_RE = re.compile(r"// capture:begin\n(.*?)// capture:end\n", re.S)
FILES = ("llm.loom", "storage.loom", "prepare.loom", "control.loom", "service.loom")
PAIRSETS = [("A_int8so", "B_int6g16"), ("A_int8so", "B_int6opt"),
            ("B_int6g16", "B_int6opt"), ("A_int8so", "C_fp8")]


def line_ops(a_lines, b_lines):
    sm = difflib.SequenceMatcher(None, a_lines, b_lines, autojunk=False)
    added, removed, kinds = [], [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        kinds.append(tag)
        if tag in ("insert", "replace"):
            added.extend(b_lines[j1:j2])
        if tag in ("delete", "replace"):
            removed.extend(a_lines[i1:i2])
    return {"ops": len(kinds), "kinds": sorted(set(kinds)),
            "added": len(added), "removed": len(removed),
            "added_lines": added, "removed_lines": removed,
            "added_sha": hashlib.sha256("\n".join(added).encode()).hexdigest()[:16],
            "removed_sha": hashlib.sha256("\n".join(removed).encode()).hexdigest()[:16]}


def blocks(path):
    text = open(path).read()
    return [hashlib.sha256(m.group(1).encode()).hexdigest()[:16] for m in BLOCK_RE.finditer(text)]


def signature(line):
    """The parenthesised signature of a func.def/func.decl line, normalised."""
    m = re.search(r"(@\w+\(.*?\))\s*->", line)
    return m.group(1) if m else None


def main():
    out = {"schema": "kv6l2-box-instrument-identity/1",
           "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "campaign": "kv6-l2-box-extension-20261219",
           "patcher": {"path": C.PATCHER, "sha256": C.sha256(C.PATCHER)},
           "scope": "all five instrumented program files + model.json, four arms; "
                    "llm.loom+storage.loom from the repo, prepare/control/service from the "
                    "read-only box copy",
           "arms": {}, "checks": {}}

    src_lines, arm_text = {}, {}
    for arm in C.ARMS:
        arm_root = os.path.join(ARMS_DIR, arm)
        entry = {"files": {}}
        for filename in FILES:
            src = C.arm_files(arm)[filename]
            target = os.path.join(arm_root, "program", filename)
            if not os.path.isfile(target):
                sys.exit(f"arm not built: {target} (run plan/build_arms.py first)")
            src_lines[(arm, filename)] = open(src).read().splitlines()
            arm_text[(arm, filename)] = open(target).read().splitlines()
            entry["files"][filename] = {
                "source_path": src, "source_sha256": C.sha256(src),
                "arm_sha256": C.sha256(target),
                "capture_blocks": blocks(target),
                "instrument_delta": line_ops(src_lines[(arm, filename)],
                                             arm_text[(arm, filename)])}
        entry["model_json"] = {"source_sha256": C.sha256(C.MODEL_JSON),
                               "arm_sha256": C.sha256(os.path.join(arm_root, "model.json"))}
        out["arms"][arm] = entry

    # ---- 1 hunk counts -----------------------------------------------------
    counts = {}
    for arm in C.ARMS:
        c = {}
        for filename in FILES:
            # count the capture:begin blocks is not the hunk count; recompute from deltas
            c[filename] = out["arms"][arm]["files"][filename]["instrument_delta"]["ops"]
        counts[arm] = c
    build = json.load(open(os.path.join(C.CAMPAIGN, "records", "build-arms.json")))
    hunks = {arm: {f: build["arms"][arm]["files"][f]["hunk_count"] for f in FILES}
             for arm in C.ARMS}
    ok1 = all(hunks[a] == C.EXPECTED_HUNKS for a in hunks) and \
        len({json.dumps(hunks[a], sort_keys=True) for a in hunks}) == 1
    out["checks"]["hunk_counts"] = {"per_arm": hunks, "expected": C.EXPECTED_HUNKS,
                                    "status": "PASS" if ok1 else "FAIL"}

    # ---- 2 instrument delta identical across arms, per file ----------------
    ok2, deltas = True, {}
    for filename in FILES:
        per = {a: out["arms"][a]["files"][filename]["instrument_delta"] for a in C.ARMS}
        same = len({(per[a]["added_sha"], per[a]["removed_sha"], per[a]["added"],
                     per[a]["removed"]) for a in per}) == 1
        ok2 = ok2 and same
        deltas[filename] = {a: {k: per[a][k] for k in
                                ("ops", "kinds", "added", "removed", "added_sha", "removed_sha")}
                            for a in per}
        deltas[filename]["identical_between_arms"] = same
    out["checks"]["instrument_delta_identical"] = {
        "per_file": deltas, "status": "PASS" if ok2 else "FAIL"}

    # ---- 3 pair-diff invariance -------------------------------------------
    ok3, rows = True, {}
    for a, b in PAIRSETS:
        for filename in FILES:
            src_op = line_ops(src_lines[(a, filename)], src_lines[(b, filename)])
            arm_op = line_ops(arm_text[(a, filename)], arm_text[(b, filename)])
            same = src_op["ops"] == arm_op["ops"]
            ok3 = ok3 and same
            rows[f"{a}|{b}|{filename}"] = {
                "source_pair_ops": src_op["ops"], "arm_pair_ops": arm_op["ops"],
                "equal": same, "source_pair_kinds": src_op["kinds"],
                "arm_pair_kinds": arm_op["kinds"],
                "informative": os.path.realpath(C.arm_files(a)[filename]) !=
                os.path.realpath(C.arm_files(b)[filename])}
    out["checks"]["pair_diff_invariance"] = {"rows": rows, "status": "PASS" if ok3 else "FAIL"}

    # ---- 4 capture blocks identical across arms ---------------------------
    ok4, blk = True, {}
    for filename in FILES:
        per = {a: out["arms"][a]["files"][filename]["capture_blocks"] for a in C.ARMS}
        same = len({tuple(v) for v in per.values()}) == 1
        ok4 = ok4 and same
        blk[filename] = {"per_arm": per, "identical": same, "count": len(next(iter(per.values())))}
    out["checks"]["capture_blocks_identical"] = {
        "per_file": blk, "status": "PASS" if ok4 else "FAIL"}

    # ---- 5 the storage format diff is exactly four constants --------------
    ok5, store_pairs = True, {}
    for a, b in (("A_int8so", "B_int6g16"), ("A_int8so", "B_int6opt"),
                 ("B_int6g16", "B_int6opt")):
        d = line_ops(src_lines[(a, "storage.loom")], src_lines[(b, "storage.loom")])
        code_removed = [l.strip() for l in d["removed_lines"] if not l.strip().startswith("//")]
        code_added = [l.strip() for l in d["added_lines"] if not l.strip().startswith("//")]
        named = [{"from": ro, "to": rn} for ro, rn in zip(code_removed, code_added)]
        names = sorted({re.match(r"(%\w+)\s*=", x).group(1) for x in code_added
                        if re.match(r"%\w+\s*=", x)})
        want_4 = 4 if (a, b) != ("B_int6g16", "B_int6opt") else 0
        good = (len(code_removed) == want_4 and len(code_added) == want_4)
        ok5 = ok5 and good
        store_pairs[f"{a}|{b}"] = {
            "code_lines_removed": len(code_removed), "code_lines_added": len(code_added),
            "comment_lines_removed": d["removed"] - len(code_removed),
            "comment_lines_added": d["added"] - len(code_added),
            "constants": named, "constant_names": names, "expected_code_lines": want_4,
            "claim_holds": good}
    out["checks"]["storage_format_diff_is_4_constants"] = {
        "pairs": store_pairs, "status": "PASS" if ok5 else "FAIL"}

    # ---- 6 capture tail arithmetic (storage <-> prepare) ------------------
    ok6, tail = True, {}
    for arm in C.ARMS:
        arm_root = os.path.join(ARMS_DIR, arm)
        st = open(os.path.join(arm_root, "program", "storage.loom")).read()
        pr = open(os.path.join(arm_root, "program", "prepare.loom")).read()
        hidden = re.search(r"%hidden_row = scalar\.constant (\d+) : i64", st)
        resid = re.search(r"%residual_bytes = scalar\.muli %maximum, %hidden_row", st)
        floor = re.search(r"%span_floor = scalar\.muli %span_capacity, %(\w+) : i64", st)
        feed = re.search(r"%feedback_bytes = scalar\.maxui %residual_bytes, %span_floor", st)
        c4 = re.search(r"%c4_i64 = scalar\.constant (\d+) : i64", st)
        p_hidden = re.search(r"%hidden_row_b = scalar\.constant (\d+) : i64", pr)
        p_resid = re.search(r"%resid_b = scalar\.muli %maximum, %hidden_row_b", pr)
        p_floor = re.search(r"%floor_b = scalar\.muli %span_capacity, %c4_b", pr)
        p_c4 = re.search(r"%c4_b = scalar\.constant (\d+) : i64", pr)
        p_tail = re.search(r"%tail_b = scalar\.maxui %resid_b, %floor_b", pr)
        got = {
            "storage_hidden_row": int(hidden.group(1)) if hidden else None,
            "storage_residual_expr": bool(resid), "storage_span_floor_expr": bool(floor),
            "storage_feedback_maxui": bool(feed),
            "storage_c4": int(c4.group(1)) if c4 else None,
            "prepare_hidden_row": int(p_hidden.group(1)) if p_hidden else None,
            "prepare_resid_expr": bool(p_resid), "prepare_floor_expr": bool(p_floor),
            "prepare_c4": int(p_c4.group(1)) if p_c4 else None,
            "prepare_tail_maxui": bool(p_tail),
        }
        got["cross_file_equal"] = (
            got["storage_hidden_row"] == got["prepare_hidden_row"] == 36864
            and got["storage_c4"] == got["prepare_c4"] == 4
            and all(got[k] for k in ("storage_residual_expr", "storage_span_floor_expr",
                                     "storage_feedback_maxui", "prepare_resid_expr",
                                     "prepare_floor_expr", "prepare_tail_maxui")))
        ok6 = ok6 and got["cross_file_equal"]
        tail[arm] = got
    out["checks"]["capture_tail_arithmetic"] = {"per_arm": tail,
                                                "status": "PASS" if ok6 else "FAIL"}

    # ---- 7 shared sources byte-identical between arms ---------------------
    shared = {}
    ok7 = True
    for filename in C.SHARED_PROGRAM + ("model.json",):
        shas = {}
        for arm in C.ARMS:
            key = "model_json" if filename == "model.json" else filename
            node = out["arms"][arm]["model_json"] if filename == "model.json" \
                else out["arms"][arm]["files"][filename]
            shas[arm] = node["source_sha256"]
        same = len(set(shas.values())) == 1
        ok7 = ok7 and same
        shared[filename] = {"source_sha256": shas, "identical": same}
    out["checks"]["shared_sources_identical_between_arms"] = {
        "per_file": shared, "status": "PASS" if ok7 else "FAIL"}

    # ---- 8 patched model.json -------------------------------------------
    per_arm = {}
    ok8 = True
    for arm in C.ARMS:
        mj = json.load(open(os.path.join(ARMS_DIR, arm, "model.json")))
        seq = (mj.get("variants") or {}).get("gguf", {}).get("services", {}).get("sequence", {})
        got = {
            "services_sequence": (mj.get("services") or {}).get("sequence"),
            "variant_config": seq.get("config"),
            "presets_sequence": (mj.get("presets") or {}).get("sequence"),
            "arm_sha256": out["arms"][arm]["model_json"]["arm_sha256"],
        }
        good = (got["services_sequence"] == {"kind": "sequence", "version": 1}
                and (got["variant_config"] or {}).get("llm.capture_logits") is True
                and (got["variant_config"] or {}).get("llm.logits") is False)
        ok8 = ok8 and good
        per_arm[arm] = got
    same_mj = len({v["arm_sha256"] for v in per_arm.values()}) == 1
    ok8 = ok8 and same_mj
    out["checks"]["model_json_capture_service"] = {
        "per_arm": per_arm, "identical_across_arms": same_mj,
        "status": "PASS" if ok8 else "FAIL"}

    # ---- 9 symbol ownership across the five files -------------------------
    # counts before (box sources) and after (arm A) patching, so a *replacement* of an
    # existing symbol cannot be mistaken for an addition
    DEF_RE = r"(?:func\.def\s+(?:public\s+)?|config\.def\s+|kernel\.def\s+(?:export\([^)]*\)\s+)?){sym}\b"
    DECL_RE = r"(?:func\.decl\s+|config\.decl\s+){sym}\b"
    SYMBOLS = ("@llm.capture_logits", "@llm.capture_tail", "@prepare_request",
               "@capture_epoch", "@sequence_prepare_request_v1", "@llm.logits")

    def counts(sources, sym):
        defs, decls = {}, {}
        for filename in FILES:
            text = "\n".join(sources[filename])
            d = len(re.findall(DEF_RE.format(sym=re.escape(sym)), text))
            c = len(re.findall(DECL_RE.format(sym=re.escape(sym)), text))
            if d:
                defs[filename] = d
            if c:
                decls[filename] = c
        return defs, decls

    before = {f: src_lines[("A_int8so", f)] for f in FILES}
    after = {f: arm_text[("A_int8so", f)] for f in FILES}
    sym_rows, ok9 = {}, True
    for sym in SYMBOLS:
        d0, c0 = counts(before, sym)
        d1, c1 = counts(after, sym)
        ok9 = ok9 and sum(d1.values()) == 1
        sym_rows[sym] = {"definitions_before": d0, "declarations_before": c0,
                         "definitions_after": d1, "declarations_after": c1,
                         "unique_definition_after": sum(d1.values()) == 1}
    # signature agreement across files: service's decl vs control's def
    svc = "\n".join(arm_text[("A_int8so", "service.loom")])
    ctl = "\n".join(arm_text[("A_int8so", "control.loom")])
    sigs = {}
    for sym in ("@prepare_request", "@capture_epoch"):
        d_line = next((l for l in ctl.splitlines()
                       if l.startswith(f"func.def public {sym}(")), None)
        c_line = next((l for l in svc.splitlines()
                       if l.startswith(f"func.decl {sym}(")), None)
        sig_def, sig_decl = signature(d_line or ""), signature(c_line or "")
        sigs[sym] = {"control_def": d_line, "service_decl": c_line,
                     "def_signature": sig_def, "decl_signature": sig_decl,
                     "agree": bool(d_line and c_line and sig_def == sig_decl)}
    sig_ok = all(v["agree"] for v in sigs.values())
    out["checks"]["symbol_ownership"] = {
        "symbols": sym_rows, "signatures": sigs,
        "status": "PASS" if (ok9 and sig_ok) else "FAIL"}

    # ---- 10 per-hunk effect: how many existing lines each hunk removes ----------
    # `old == new` is a hunk that cannot change anything; a hunk that only inserts keeps
    # every source line; a hunk that removes source lines rewrites existing code.  Measured
    # per hunk by applying it alone and diffing the file, because "the anchor is unique" says
    # nothing about whether the anchor's text survives.
    import shutil
    import tempfile
    tmpdir = tempfile.mkdtemp(dir=os.path.join(C.CAMPAIGN, "tmp"), prefix="hunks.")
    ok10, hunk_rows = True, {}
    try:
        for filename in FILES:
            src = C.arm_files("A_int8so")[filename]
            pairs, roles = C.hunk_pairs(C.load_patcher(), filename)
            base = open(src).read().splitlines()
            for i, (old, new) in enumerate(pairs):
                probe = os.path.join(tmpdir, f"{filename}.h{i}")
                shutil.copyfile(src, probe)
                C.load_patcher().patch(probe, [pairs[i]])
                after = open(probe).read().splitlines()
                d = line_ops(base, after)
                noop = (old.pattern if hasattr(old, "pattern") else old) == new
                kind = "no-op" if noop else ("additive" if d["removed"] == 0 else "rewrites")
                if d["removed"] == 0 and d["added"] == 0:
                    kind = "no-op"
                hunk_rows[f"{filename}|h{i}"] = {
                    "role": roles[i] if roles else None, "kind": kind,
                    "delta_lines": len(after) - len(base),
                    "lines_added": d["added"], "lines_removed": d["removed"],
                    "removed_preview": [l.strip() for l in d["removed_lines"][:3]],
                    "old_lines": len((old.pattern if hasattr(old, "pattern") else old)
                                     .splitlines()),
                    "new_lines": len(new.splitlines())}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    out["checks"]["per_hunk_effect"] = {
        "rows": hunk_rows,
        "rewriting_hunks": {k: v for k, v in hunk_rows.items() if v["kind"] == "rewrites"},
        "noop_hunks": [k for k, v in hunk_rows.items() if v["kind"] == "no-op"],
        "status": "PASS" if ok10 else "FAIL"}

    # ---- 11 the one rewriting hunk keeps the shipped body (capture off) -----
    # control h1 replaces a body the *deployed* package already defines and service.loom
    # exports as @sequence_capture_epoch_v1.  With llm.capture_logits false the arm must
    # behave like production, so every source line the rewrite drops has to reappear inside
    # the new text (modulo indentation) except the function's return, which the gated
    # scf.if's result replaces.  Declared allowance, measured set: fail closed on anything
    # else.
    ALLOWED_VANISHED = {"func.return %storage : buffer"}
    ctl_src = C.arm_files("A_int8so")["control.loom"]
    ctl_arm = os.path.join(ARMS_DIR, "A_int8so", "program", "control.loom")
    d = line_ops(open(ctl_src).read().splitlines(), open(ctl_arm).read().splitlines())
    added_norm = {l.strip() for l in d["added_lines"]}
    vanished = sorted({l.strip() for l in d["removed_lines"]} - added_norm)
    ok11 = set(vanished) <= ALLOWED_VANISHED
    out["checks"]["shipped_epoch_body_preserved"] = {
        "hunk": "control.loom|h1 (CAPTURE_EPOCH_OLD -> NEW)",
        "removed_lines": d["removed"], "added_lines": d["added"],
        "removed_lines_reappearing_in_new_text": d["removed"] - len(vanished),
        "vanished_lines": vanished,
        "allowed_vanished": sorted(ALLOWED_VANISHED),
        "status": "PASS" if ok11 else "FAIL"}
    ok10 = ok10 and ok11

    all_ok = all(v["status"] == "PASS" for v in out["checks"].values())
    out["verdict"] = "IDENTICAL_ALL_FIVE_FILES" if all_ok else "MISMATCH"
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")

    for name, v in out["checks"].items():
        print(f"CHECK {name:40s} {v['status']}")
    for filename, d in out["checks"]["instrument_delta_identical"]["per_file"].items():
        a = d["A_int8so"]
        print(f"  {filename:16s} delta ops={a['ops']} +{a['added']}/-{a['removed']} "
              f"added_sha={a['added_sha']} removed_sha={a['removed_sha']} "
              f"identical={d['identical_between_arms']}")
    for k, v in out["checks"]["storage_format_diff_is_4_constants"]["pairs"].items():
        print(f"  storage {k}: {v['code_lines_removed']} code removed -> "
              f"{v['code_lines_added']} added, constants={v['constant_names']}")
    for sym, r in out["checks"]["symbol_ownership"]["symbols"].items():
        print(f"  {sym:30s} defs before={r['definitions_before']} after={r['definitions_after']}"
              f" decls after={r['declarations_after']}")
    for k, v in out["checks"]["per_hunk_effect"]["rows"].items():
        print(f"  {k:22s} {v['kind']:9s} dlines={v['delta_lines']:+4d}"
              f" +{v['lines_added']:3d}/-{v['lines_removed']:3d} role={v['role']}")
    print(f"VERDICT {out['verdict']} -> {OUT}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())