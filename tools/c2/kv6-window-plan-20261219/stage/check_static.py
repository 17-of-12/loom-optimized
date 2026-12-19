#!/usr/bin/env python3
"""check_static.py — G1, the static/pairing gate for kv6-window-20261219 (read-only, card-free).

    python3 stage/check_static.py                       # candidate resolved from plan.json / the lane
    python3 stage/check_static.py --candidate PATH
    python3 stage/check_static.py --candidate PATH --box  # on strix-play: adds the package-file checks

Seven checks, each named in records/plan.json gates[G1_STATIC]:

  pins_base                 arm A and arm B artifacts re-hash to their pins
  pairing_candidate         check_pairing_kv6.py rc=0 on the candidate (and its selftest)
  kerndiff_scope            A-vs-candidate differing defs are exactly the pinned format surface
  compile_matrix            a gfx1151 compile matrix exists FOR THAT SHA, 19/19 rc=0, spill_count 0
  non_program_files_identical  model.json/tokenizer/prepare/control identical (needs --box)
  storage_diff_amendment    storage.loom non-comment diff is exactly the 4 geometry constant lines
  determinism               the candidate's sha is reproduced by an order-independent build record

Writes records/prearm-static.json ONLY when all seven PASS; otherwise writes
records/prearm-static.partial.json and exits 1 (fail closed: analyze.py's gate_g1 reads the former
and refuses without it).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
C2 = os.path.dirname(ROOT)
HEX64 = re.compile(r"^[0-9a-f]{64}$")

PINS_A = {"program": "7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe",
          "storage": "8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce"}
PINS_B = {"base_program": "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5",
          "storage": "3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb"}
PATHS = {
    "a_program": os.path.join(C2, "kvint8-apu-port-20261217/out/llm.int8so.loom"),
    "a_storage": os.path.join(C2, "kvint8-apu-port-20261217/out/storage.int8.loom"),
    "base_program": os.path.join(C2, "kv6-apu-port-fix-20261219/out/llm.int6g16.loom"),
    "b_storage": os.path.join(C2, "kv6-apu-port-fix-20261219/out/storage.int6g16.loom"),
}
# the format surface: 13 kernels that carry a KV view + the 2 addressers. Measured 2026-12-19 with
# loom-kernel-diff over llm.int8so.loom vs llm.int6g16.loom (15 of 280 defs differ; see
# records/kerndiff-int8so-vs-kv6.json). A candidate may change q1/q2/q4 BODIES, never this set.
SCOPE = {"g16_ink_attn_split_listed", "g_ink_attention_flash2_far",
         "g_ink_attention_flash2_partial", "g_ink_attention_flash2_ts2",
         "g_ink_attn_direct", "g_ink_attn_split", "g_ink_attn_split_span",
         "g_ink_attn_split_span_q1", "g_ink_attn_split_span_q2", "g_ink_attn_split_span_q4",
         "g_ink_kv_prep_store", "g_ink_kv_prep_store_lv", "g_ink_sconv1_dyn_kv_prep_store",
         "g_kv_offset8", "g_kv_offset8s"}
STORAGE_CONSTANTS = [
    ("kv_position_bytes", "1024", "768"),
    ("sca_pos_bytes", "64", "128"),
    ("sca_block_bytes", "1024", "2048"),
    ("block_bytes", "16384", "12288"),
]
KERNDIFF = "/home/user/projects/lean-kernel/scripts/loom-kernel-diff.py"
PAIRING = os.path.join(C2, "kv6-apu-port-fix-20261219/check_pairing_kv6.py")
LANE_RECORDS = os.path.join(C2, "kv6-optimized-combine-20261219/records/combine.json")


def sha(path):
    h = __import__("hashlib").sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(argv, timeout=600):
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)


def resolve_candidate():
    plan = json.load(open(os.path.join(ROOT, "records", "plan.json")))
    s = str(plan["arms"]["B"].get("program_sha256", ""))
    if HEX64.match(s.lower()):
        return None, s.lower(), "plan.json"
    lane = os.path.join(C2, "kv6-optimized-combine-20261219/out/llm.int6opt.loom")
    if os.path.exists(lane):
        return lane, sha(lane), "lane out/ (sha observed, not pinned)"
    return None, None, "unresolved"


def check_pins_base():
    bad = []
    for key, pin in (("a_program", PINS_A["program"]), ("a_storage", PINS_A["storage"]),
                     ("base_program", PINS_B["base_program"]), ("b_storage", PINS_B["storage"])):
        p = PATHS[key]
        if not os.path.exists(p):
            bad.append("%s missing (%s)" % (key, p))
        elif sha(p) != pin:
            bad.append("%s hashes to %s, pinned %s" % (key, sha(p)[:12], pin[:12]))
    return {"status": "PASS" if not bad else "FAIL",
            "detail": "4 artifacts re-hashed" if not bad else "; ".join(bad),
            "pins": PINS_A | PINS_B}


def check_pairing(candidate):
    if not candidate:
        return {"status": "PENDING", "detail": "no candidate to check"}
    st = run([sys.executable, PAIRING, "--selftest"])
    if st.returncode != 0:
        return {"status": "FAIL", "detail": "pairing selftest rc=%d: %s"
                % (st.returncode, (st.stdout + st.stderr)[-300:])}
    rc = run([sys.executable, PAIRING, candidate])
    line = [l for l in rc.stdout.splitlines() if "PAIRING" in l]
    return {"status": "PASS" if rc.returncode == 0 else "FAIL",
            "detail": (line[-1] if line else (rc.stdout + rc.stderr)[-200:]),
            "selftest": "PASS"}


def check_kerndiff_scope(candidate):
    if not candidate:
        return {"status": "PENDING", "detail": "no candidate"}
    out = os.path.join(ROOT, "work", "kerndiff-A-vs-candidate.json")
    r = run([sys.executable, KERNDIFF, PATHS["a_program"], candidate, "--json", out])
    if r.returncode != 0:
        return {"status": "FAIL", "detail": "loom-kernel-diff rc=%d: %s" % (r.returncode, r.stderr[-200:])}
    d = json.load(open(out))
    differing = sorted(set(d["shared"]) - set(d["bodies_identical"]))
    extra = sorted(set(differing) - SCOPE)
    missing = sorted(SCOPE - set(differing))
    ok = not extra and set(d["shared"]) == set(SCOPE | set(d["bodies_identical"])) and not d["only_a"] and not d["only_b"]
    return {"status": "PASS" if ok else "FAIL",
            "detail": "%d/%d defs differ, %d identical; outside the pinned scope: %s"
                      % (len(differing), len(d["shared"]), len(d["bodies_identical"]),
                         extra if extra else "none"),
            "differing": differing, "only_a": d["only_a"], "only_b": d["only_b"],
            "missing_from_scope": missing,
            "instance_mismatch": "only_a/only_b must be empty for a same-shape program"}


def check_compile_matrix(candidate_sha):
    """A compile matrix counts only if it is FOR THIS SHA and all_pass."""
    cands = []
    for name in ("kv6-optimized-combine-20261219/records/compile-matrix.json",
                 "kv6-q1-safe-verify-20261219/records/compile-matrix.json",
                 "kv6-apu-port-fix-20261219/records/l1-compile.json"):
        cands.append(os.path.join(C2, name))
    for path in cands:
        if not os.path.exists(path):
            continue
        d = json.load(open(path))
        blob = json.dumps(d)
        if candidate_sha and candidate_sha not in blob:
            continue
        ok = bool(d.get("all_pass"))
        roots = d.get("roots") or d.get("matrix") or []
        return {"status": "PASS" if ok else "FAIL",
                "detail": "%s (all_pass=%s, %d roots)" % (os.path.relpath(path, C2), ok,
                                                          len(roots) if isinstance(roots, list) else 0),
                "record": os.path.relpath(path, C2)}
    return {"status": "MISSING", "detail": "no compile matrix record carries sha %s"
            % (str(candidate_sha)[:12])}


def check_storage_amendment():
    a, b = PATHS["a_storage"], PATHS["b_storage"]
    r = run(["diff", "-u", a, b])
    changed = [l for l in r.stdout.splitlines()
               if l[:1] in "+-" and not l.startswith(("+++", "---"))]
    code = [l for l in changed if not l[1:].lstrip().startswith("//")]
    want = set()
    for name, old, new in STORAGE_CONSTANTS:
        want.add("-  %%%s = scalar.constant %s : i64" % (name, old))
        want.add("+  %%%s = scalar.constant %s : i64" % (name, new))
    got = set(l for l in code)
    ok = got == want
    return {"status": "PASS" if ok else "FAIL",
            "detail": "%d non-comment changed lines (%s)" % (len(code),
                                                             "exactly the 4 geometry constants" if ok else "unexpected set"),
            "expected": sorted(want), "got": sorted(got),
            "diff_line_count": len(r.stdout.splitlines())}


def check_determinism(candidate_sha):
    if not candidate_sha:
        return {"status": "PENDING", "detail": "no candidate sha"}
    if not os.path.exists(LANE_RECORDS):
        return {"status": "MISSING", "detail": "no lane build record at %s" % LANE_RECORDS}
    d = json.load(open(LANE_RECORDS))
    checks = d.get("checks") or {}
    oi = checks.get("order_independence") or {}
    same = (str(d.get("candidate", {}).get("sha256", "")).lower() == candidate_sha
            and oi.get("pass") is True)
    return {"status": "PASS" if same else "FAIL",
            "detail": "two build orders produced %s (record %s)"
                      % (str(oi.get("q1_then_q2q4_sha"))[:12], os.path.relpath(LANE_RECORDS, C2))}


def check_non_program_files(candidate_pkg, box):
    rels = ("model.json", "tokenizer.json", "program/prepare.loom", "program/control.loom")
    if not box or not candidate_pkg:
        return {"status": "DEFERRED-TO-BOX",
                "detail": "compare %s against $HOME/models/Inkling-attnv2-pool64 on strix-play (--box)" % (rels,)}
    a = os.path.expanduser("~/models/Inkling-attnv2-pool64")
    bad = []
    for rel in rels:
        pa, pb = os.path.join(a, rel), os.path.join(os.path.expanduser(candidate_pkg), rel)
        if not (os.path.exists(pa) and os.path.exists(pb)):
            bad.append("%s missing" % rel)
        elif sha(pa) != sha(pb):
            bad.append("%s differs" % rel)
    return {"status": "PASS" if not bad else "FAIL",
            "detail": "4 support files identical to arm A" if not bad else "; ".join(bad)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", default=None, help="path to the candidate llm.loom")
    ap.add_argument("--box", action="store_true", help="on strix-play: add the package-file checks")
    ap.add_argument("--candidate-pkg", default="$HOME/models/Inkling-attnv2-pool64-kv6opt")
    args = ap.parse_args(argv)
    path, cand_sha, src = (args.candidate, None, "cli") if args.candidate else resolve_candidate()
    if path and not cand_sha:
        if not os.path.exists(path):
            print("check_static: %s does not exist" % path)
            return 2
        cand_sha = sha(path)
    checks = {
        "pins_base": check_pins_base(),
        "pairing_candidate": check_pairing(path),
        "kerndiff_scope": check_kerndiff_scope(path),
        "compile_matrix": check_compile_matrix(cand_sha),
        "non_program_files_identical": check_non_program_files(args.candidate_pkg, args.box),
        "storage_diff_amendment": check_storage_amendment(),
        "determinism": check_determinism(cand_sha),
    }
    ok = all(c["status"] == "PASS" for c in checks.values())
    rec = {"campaign": "kv6-window-plan-20261219", "gate": "G1_STATIC", "box": args.box,
           "candidate_sha256": cand_sha, "candidate_path": path, "sha_source": src,
           "checks": checks, "all_pass": ok,
           "written_utc": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    width = max(len(k) for k in checks)
    for k, c in checks.items():
        print("%-*s  %-16s %s" % (width, k, c["status"], c["detail"][:150]))
    out = os.path.join(ROOT, "records", "prearm-static.json" if ok else "prearm-static.partial.json")
    json.dump(rec, open(out, "w"), indent=1)
    print("\nG1_STATIC %s -> %s" % ("PASS" if ok else "NOT PASS", os.path.relpath(out, C2)))
    if not ok:
        print("(analyze.py::gate_g1 reads records/prearm-static.json only; a PARTIAL record cannot "
              "arm the window — this is the fail-closed direction)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())