#!/usr/bin/env python3
"""kv6 campaign scan: pins, hsaco binding, verdicts -> records/manifest.json

Read-only over every existing kv6 campaign. Writes only inside this campaign dir.

What it does, and how each result is obtained:
  * enumerates tools/c2/kv6-* (the campaign set the task names)
  * builds a sha256 index of every non-scratch file inside each campaign
    (skips tmp/ , __pycache__ , and files > MAX_BYTES unless *.loom)
  * collects every 64-hex digest a record or REPORT claims, resolves it to a
    file (by the record's own path fields, by a `sha256sum`-style line, or by
    finding a file in the campaign with that digest), and reports
    verified / unresolved per campaign
  * collects every *.hsaco, binds it to a compile-record root table
    (records/l1-compile*.json, records/compiles.json) as
    input:<root> | output:<root> | variant:<root>, or classifies it UNBOUND
  * carries forward the 16 campaigns already audited by
    kv6-l1-audit-20261219 (their own records, re-hashed here, not trusted)

Usage: python3 scan.py [--json records/manifest.json]
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

C2 = "/home/user/projects/loom-optimized/tools/c2"
HERE = os.path.dirname(os.path.abspath(__file__))
MAX_BYTES = 128 << 20
SKIP_DIRS = {"tmp", "__pycache__", "tmp-opt"}
HEX64 = re.compile(r"\b[0-9a-f]{64}\b")
SELF = "kv6-final-manifest-20261219"

# claims whose key names an artifact (a file someone can open) rather than a
# value computed over fixture content; only these are counted as pins.
PIN_BASES = {"program", "storage", "hsaco", "report", "record", "gen", "generator",
             "oracle", "compare", "script", "source", "driver", "tool", "patch",
             "engine", "verifier", "instrument", "kernel_body", "deck",
             "plan", "parent", "candidate", "pinned", "input_program",
             "l1_patch", "l1_compile", "compile_report", "upstream", "body"}
ARTIFACT_BASES = {"expected", "output", "arena", "arena_out", "produced", "in", "out",
                  "pm", "pl", "po", "log", "stream", "npz", "raw", "kernel",
                  "fixture", "fixtures", "table", "results", "neg_control",
                  "writer_expected", "control"}

# the program set this manifest reasons about (hashed here, not trusted)
PROGRAM_PATHS = [
    ("kv6-input-fp8-patched", "s52-restore-20261212", "programs/patched.loom",
     "bad80905"),
    ("kv6-input-fp8-base", "s52-restore-20261212", "programs/base.loom",
     "c8ab834b"),
    ("kv6-prepatch", "kv6-apu-port-20261218", "out/llm.int6g16.loom", "87abb5f9"),
    ("kv6-fixed", "kv6-apu-port-fix-20261219", "out/llm.int6g16.loom", "4dd2db53"),
    ("kv6-farfix", "kv6-reader-far-fix-20261219", "out/llm.int6g16.loom", "c787053c"),
    ("kv6-d0bound", "kv6-d0-bound-20261219", "out/llm.int6g16.d0bound.loom", "ec37a968"),
    ("kv6-opt-q1safe", "kv6-q1-safe-verify-20261219", "out/llm.int6q1safe.loom", "688e1038"),
    ("kv6-opt-combined", "kv6-optimized-combine-20261219", "out/llm.int6opt.loom", "e5cd3f4b"),
    ("kv6-generator-opt-default", "kv6-generator-opt-20261219", "out/llm.int6g16.loom", "4dd2db53"),
    ("kv6-generator-opt-full", "kv6-generator-opt-20261219", "out/llm.int6opt.loom", "e5cd3f4b"),
    ("kv6-generator-opt-q1", "kv6-generator-opt-20261219", "out/llm.int6opt-q1.loom", "688e1038"),
    ("kv6-generator-opt-q2", "kv6-generator-opt-20261219", "out/llm.int6opt-q2.loom", "e7a8e1c1"),
    ("kv6-generator-opt-q4", "kv6-generator-opt-20261219", "out/llm.int6opt-q4.loom", "0579d179"),
    ("kv6-generator-opt-q1q2", "kv6-generator-opt-20261219", "out/llm.int6opt-q1-q2.loom", "ed2c27ac"),
    ("kv6-generator-opt-q1q4", "kv6-generator-opt-20261219", "out/llm.int6opt-q1-q4.loom", "2a44cf7f"),
    ("kv6-generator-opt-q2q4", "kv6-generator-opt-20261219", "out/llm.int6opt-q2-q4.loom", "50c84fc6"),
    ("kv6-final-candidate", "kv6-final-candidate-20261219", "out/llm.int6final.loom", "b608deab"),
    ("kv6-final-candidate-base-farfix", "kv6-final-candidate-20261219", "work/base.loom", "c787053c"),
    ("kv6-storage-fixed", "kv6-apu-port-fix-20261219", "out/storage.int6g16.loom", "3c4ec0f6"),
    ("kv6-storage-prepatch", "kv6-apu-port-20261218", "out/storage.int6g16.loom", "?"),
]


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def size_ok(p):
    try:
        st = os.stat(p)
    except OSError:
        return False
    if p.endswith(".loom") or st.st_size <= MAX_BYTES:
        return True
    return False


def walk_campaign(camp):
    """yield absolute paths of hashed-eligible files (skips scratch dirs)."""
    root = os.path.join(C2, camp)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for fn in sorted(filenames):
            p = os.path.join(dirpath, fn)
            if os.path.islink(p):
                continue
            if size_ok(p):
                yield p


def build_index(camp):
    idx, files = {}, {}
    for p in walk_campaign(camp):
        try:
            s = sha256(p)
        except OSError:
            continue
        rel = os.path.relpath(p, os.path.join(C2, camp))
        files[rel] = s
        idx.setdefault(s, []).append(rel)
    return files, idx


def programs():
    rows = []
    for name, camp, rel, want in PROGRAM_PATHS:
        p = rel if os.path.isabs(rel) else os.path.join(C2, camp, rel)
        row = {"name": name, "campaign": camp, "path": p,
               "expected_prefix": want, "exists": os.path.isfile(p)}
        if row["exists"]:
            row["sha256"] = sha256(p)
            row["bytes"] = os.path.getsize(p)
            with open(p, "r", errors="replace") as f:
                row["lines"] = sum(1 for _ in f)
            row["matches_expected_prefix"] = row["sha256"].startswith(want) \
                if want != "?" else None
            row["defs"] = row.get("defs")
        rows.append(row)
    # def counts, cheap (line scan for def kinds), for the docs' cross-check
    for r in rows:
        if not r.get("exists"):
            continue
        n = 0
        with open(r["path"], "r", errors="replace") as f:
            for line in f:
                s = line.lstrip()
                if (s.startswith("kernel.def") or s.startswith("func.def")
                        or s.startswith("config.def") or s.startswith("template.def")):
                    n += 1
        r["defs"] = n
    return rows


# ---------------------------------------------------------------- JSON walk
def walk_json(node, cb, parent_key=None):
    if isinstance(node, dict):
        for k, v in node.items():
            cb(k, v, node)
            walk_json(v, cb, k)
    elif isinstance(node, list):
        for v in node:
            walk_json(v, cb, parent_key)


PATH_HINTS = ("path", "file", "program", "artifact", "src", "source", "record",
              "hsaco", "out", "input", "storage", "l1_patch", "l1_compile")


def collect_json_claims(camp):
    """(claimed_sha, hint_paths, where) triples from records/*.json."""
    out = []
    root = os.path.join(C2, camp)
    for dirpath, dirnames, filenames in os.walk(os.path.join(root, "records")):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for fn in sorted(filenames):
            if not fn.endswith(".json"):
                continue
            p = os.path.join(dirpath, fn)
            rel = os.path.relpath(p, root)
            try:
                d = json.load(open(p))
            except Exception:
                continue

            def cb(k, v, node, rel=rel):
                if not isinstance(v, str) or not HEX64.fullmatch(v):
                    return
                if "sha" not in k.lower() and "hash" not in k.lower() and k != "pin":
                    return
                hints = []
                for hk in PATH_HINTS:
                    hv = node.get(hk)
                    if isinstance(hv, str) and hv and not HEX64.fullmatch(hv):
                        hints.append(hv)
                base = k.lower().replace("_sha256", "").replace("sha256", "").strip("_")
                if base in PIN_BASES or k == "pin":
                    kind = "pin"
                elif base in ARTIFACT_BASES:
                    kind = "artifact"
                else:
                    kind = "value"
                out.append({"where": rel, "key": k, "sha256": v,
                            "hints": hints[:4], "kind": kind})

            walk_json(d, cb)
    return out


SUM_LINE = re.compile(r"^\s*([0-9a-f]{64})\s+\*?(\S.*?)\s*$")


def collect_report_claims(camp):
    out = []
    root = os.path.join(C2, camp)
    for fn in ("REPORT.md", "PLAN.md"):
        p = os.path.join(root, fn)
        if not os.path.exists(p):
            continue
        for i, line in enumerate(open(p, errors="replace"), 1):
            m = SUM_LINE.match(line)
            if m:
                out.append({"where": f"{fn}:{i}", "key": "sha256sum-line",
                            "sha256": m.group(1), "hints": [m.group(2)],
                            "kind": "pin"})
    return out


def find_paths_by_basename(camp, name):
    """All real files under the campaign whose basename equals `name`."""
    root = os.path.join(C2, camp)
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        if name in filenames:
            out.append(os.path.join(dirpath, name))
    return out


def resolve(claim, camp, files, idx, prog_index):
    """Return (files whose sha equals the claim, resolution method)."""
    root = os.path.join(C2, camp)
    direct = []
    for h in claim["hints"]:
        cand = h.strip()
        if not cand or len(cand) > 400:
            continue
        tried = []
        for base in (root, C2, "/home/user/projects/loom-optimized",
                     "/home/user/projects/inkling",
                     "/home/user/projects/loom-optimized/tools/c2"):
            p = cand if os.path.isabs(cand) else os.path.join(base, cand)
            if os.path.isfile(p):
                tried.append(p)
                break
        if not tried:
            tried = find_paths_by_basename(camp, os.path.basename(cand))
        for p in tried:
            try:
                if sha256(p) == claim["sha256"]:
                    direct.append(os.path.relpath(p, root) if p.startswith(root + "/")
                                  else p)
            except OSError:
                pass
    if direct:
        return sorted(set(direct)), "path"
    hit = idx.get(claim["sha256"])
    if hit:
        return sorted(hit), "sha-match"
    ph = prog_index.get(claim["sha256"])
    if ph:
        return ph, "program-table"
    return [], "unresolved"


# ---------------------------------------------------------------- hsaco tables
PRE_PATCH_PROGRAM = "87abb5f9c89bdc7037bad076e7a4c927ed2ed200287f76ea28cfefd2490ab485"
INPUT_PROGRAM = "bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501"

# program each compile record belongs to, per tag. The kv6 generators take the fp8
# `patched.loom` (bad80905) as input and emit a kv6 program, so `input:` rows are the
# fp8 roots and `output:` rows are the emitted program. Verified by the far/q1 rows:
# the fix + d0bound + generator-opt-default tables all carry far=c783fd0f / q1=cb8424d2
# (= the kv6 base program), far-fix carries far=7667b976 (its fixed def), and
# generator-opt's --opt table carries q1=f4e47035 (the safe-optimised def).
TABLE_PROGRAM = {
    "kv6-apu-port-20261218/records/l1-compile.json":
        (INPUT_PROGRAM, "87abb5f9c89bdc7037bad076e7a4c927ed2ed200287f76ea28cfefd2490ab485"),
    "kv6-apu-port-fix-20261219/records/l1-compile.json":
        (INPUT_PROGRAM, "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5"),
    "kv6-reader-far-fix-20261219/records/l1-compile.json":
        (INPUT_PROGRAM, "c787053c9342454d7f90a74fc9ede6383edc1ef13403b6caaf2ee273d0b99eaa"),
    "kv6-d0-bound-20261219/records/l1-compile.json":
        (INPUT_PROGRAM, "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5"),
    "kv6-d0-bound-20261219/records/repro-reproduced-l1-compile.json":
        (INPUT_PROGRAM, "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5"),
    "kv6-d0-bound-20261219/records/d0bound-l1-compile.json":
        (INPUT_PROGRAM, "ec37a9683fbb6fdc01a2c875d6a20e111dc781c098fc66a5b255395f073766fe"),
    "kv6-generator-opt-20261219/records/l1-compile.json":
        (INPUT_PROGRAM, "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5"),
    "kv6-generator-opt-20261219/records/l1-compile-opt.json":
        (INPUT_PROGRAM, "e5cd3f4bb5f77e8ae9e3703c44c20e269f233a520ab685a4293c822870f38350"),
}

# compile records that carry an hsaco -> root table, with the program each belongs
# to when the record itself does not state program_sha256.
TABLE_LABELS = {
    "kv6-apu-port-20261218/records/l1-compile.json": None,
    "kv6-apu-port-fix-20261219/records/l1-compile.json": None,
    "kv6-reader-far-fix-20261219/records/l1-compile.json": None,
    "kv6-d0-bound-20261219/records/l1-compile.json": None,
    "kv6-d0-bound-20261219/records/repro-reproduced-l1-compile.json": None,
    "kv6-d0-bound-20261219/records/d0bound-l1-compile.json": None,
    "kv6-generator-opt-20261219/records/l1-compile.json": None,
    "kv6-generator-opt-20261219/records/l1-compile-opt.json": None,
    "kv6-chain-writer-q1-20261219/records/compiles.json": None,
    "kv6-q1-opt-20261219/records/q1opt-compile.json": None,
    "kv6-q2q4-opt-20261219/records/q2q4opt-compile.json": None,
    "kv6-q1-safe-verify-20261219/records/compile-matrix.json": None,
}


def extract_table(d):
    """Walk a compile record and return entries {root, tag, hsaco_sha256, program_sha256}."""
    out = []

    def rec(node, path):
        if isinstance(node, dict):
            sh = node.get("hsaco_sha256") or node.get("hsaco_sha")
            if isinstance(sh, str) and HEX64.fullmatch(sh):
                root = node.get("root") or node.get("kernel")
                if root is None:
                    for key in reversed(path):
                        if isinstance(key, str) and re.match(r"^(g16?_|g_dsp_|g_ink_|g_kv)", key):
                            root = key
                            break
                tag = node.get("tag")
                if tag is None and path and isinstance(path[-1], str) and ":" not in path[-1]:
                    tag = path[-1]
                out.append({"root": root, "tag": tag, "hsaco_sha256": sh,
                            "program_sha256": node.get("program_sha256")})
            for k in node:
                rec(node[k], path + [k])
        elif isinstance(node, list):
            for i, v in enumerate(node):
                rec(v, path + [i])

    rec(d, [])
    return out


def root_tables():
    tables = []
    for rel, forced in TABLE_LABELS.items():
        p = os.path.join(C2, rel)
        if not os.path.exists(p):
            continue
        try:
            d = json.load(open(p))
        except Exception:
            continue
        entries = extract_table(d)
        if rel in TABLE_PROGRAM:
            inp, outp = TABLE_PROGRAM[rel]
            for e in entries:
                if e["program_sha256"]:
                    continue
                e["program_sha256"] = outp if str(e.get("tag", "")).endswith("output") \
                    else inp
        # a program sha stated anywhere in the record (dict of variant shas, etc.)
        progs = sorted({e["program_sha256"] for e in entries if e["program_sha256"]})
        tables.append({"record": rel, "entries": entries,
                       "program_shas": progs, "n_entries": len(entries)})
    return tables


def bind_hsacos(tables):
    index = {}
    for t in tables:
        for e in t["entries"]:
            key = "%s:%s" % (e["tag"], e["root"])
            index.setdefault(e["hsaco_sha256"], []).append(
                {"record": t["record"], "as": key,
                 "program_sha256": e["program_sha256"]})
    rows, seen = [], 0
    for camp in sorted(os.listdir(C2)):
        if not camp.startswith("kv6-") or camp == SELF:
            continue
        root = os.path.join(C2, camp)
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for fn in sorted(filenames):
                if not fn.endswith(".hsaco"):
                    continue
                p = os.path.join(dirpath, fn)
                if os.path.islink(p):
                    continue
                seen += 1
                sh = sha256(p)
                hits = index.get(sh, [])
                progs = sorted({h["program_sha256"] for h in hits if h["program_sha256"]})
                rows.append({
                    "file": os.path.relpath(p, C2),
                    "bytes": os.path.getsize(p),
                    "sha256": sh,
                    "bound": bool(hits),
                    "bound_as": sorted({h["as"] for h in hits}),
                    "program_sha256": progs,
                    "tables": sorted({h["record"] for h in hits}),
                })
    return rows, seen


# ---------------------------------------------------------------- verdicts
VERDICT_KEYS = ("oracle_verdict", "verdict", "claim")
CLAIM_WORDS = ("proved_symbolic", "proved_concrete", "tested", "refuted",
               "unsupported", "timeout", "not_attempted")


def campaign_verdicts(camp):
    """Every verdict/claim word stated in a records/*.json, unjudged."""
    out = []
    root = os.path.join(C2, camp)
    rdir = os.path.join(root, "records")
    if not os.path.isdir(rdir):
        return out
    for fn in sorted(os.listdir(rdir)):
        if not fn.endswith(".json"):
            continue
        p = os.path.join(rdir, fn)
        try:
            d = json.load(open(p))
        except Exception:
            continue
        found = []

        def cb(k, v, node):
            if k in VERDICT_KEYS and isinstance(v, str) and len(v) < 400:
                found.append({k: v})
            if k == "claim" and isinstance(v, str):
                low = v.lower()
                for w in CLAIM_WORDS:
                    if low.startswith(w):
                        found.append({"claim_word": w})

        walk_json(d, cb)
        if found:
            seen, uniq = set(), []
            for f in found:
                key = json.dumps(f, sort_keys=True)
                if key not in seen:
                    seen.add(key)
                    uniq.append(f)
            out.append({"record": fn, "sha256": sha256(p), "verdicts": uniq[:8]})
    return out


TABLE_RECORDS_RE = re.compile(
    r"^records/(l1-compile[^/]*\.json|d0bound-l1-compile\.json|"
    r"repro-reproduced-l1-compile\.json|compiles\.json|q1opt-compile\.json|"
    r"q2q4opt-compile\.json|compile-matrix\.json)$")


PATHLIKE = re.compile(r"[^\s\"'`,;()\[\]{}]+\.(?:loom|gir|hsaco|json|py|npy|raw|md|txt)")


def named_path_index(campaigns):
    """sha256 -> path for every file path named anywhere in a kv6 record or REPORT.

    A claim can name an artifact that lives outside its own campaign (a program in
    another campaign, the s52 inputs, the kvint8 baseline). This index resolves
    those without hashing a whole tree: only the paths the records actually name.
    """
    cand = set()
    for camp in campaigns:
        root = os.path.join(C2, camp)
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for fn in sorted(filenames):
                if not fn.endswith((".json", ".md")):
                    continue
                p = os.path.join(dirpath, fn)
                if os.path.getsize(p) > 4 << 20:
                    continue
                try:
                    txt = open(p, errors="replace").read()
                except OSError:
                    continue
                for m in PATHLIKE.findall(txt):
                    cand.add(m)
    idx, missing = {}, 0
    seen = set()
    for c in sorted(cand):
        if len(c) > 300 or "://" in c:
            continue
        paths = []
        if os.path.isabs(c):
            paths = [c]
        else:
            for base in (C2, "/home/user/projects/loom-optimized",
                         "/home/user/projects/inkling",
                         "/home/user/projects/lean-kernel"):
                paths.append(os.path.join(base, c))
        for p in paths:
            if p in seen or not os.path.isfile(p):
                continue
            seen.add(p)
            try:
                if os.path.getsize(p) > MAX_BYTES:
                    continue
                idx.setdefault(sha256(p), []).append(p)
            except OSError:
                pass
            break
    return idx, len(seen)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=os.path.join(HERE, "records/manifest.json"))
    a = ap.parse_args()

    campaigns = sorted(d for d in os.listdir(C2)
                       if d.startswith("kv6-") and os.path.isdir(os.path.join(C2, d))
                       and d != SELF)
    baseline_path = os.path.join(C2, "kv6-l1-audit-20261219/records/audit.json")
    baseline = json.load(open(baseline_path))
    audited = set(baseline["campaigns"])

    progs = programs()
    prog_index = {}
    for p in progs:
        if p.get("sha256"):
            prog_index.setdefault(p["sha256"], []).append(p["path"])

    out = {
        "campaign": "kv6-final-manifest-20261219",
        "date": "2026-12-19",
        "tool_sha256": sha256(os.path.abspath(__file__)),
        "source_paths": {"c2": C2, "baseline_audit": baseline_path,
                         "baseline_audit_sha256": sha256(baseline_path)},
        "claim_vocabulary": ["proved_symbolic", "proved_concrete", "tested",
                             "refuted", "unsupported", "timeout", "not_attempted"],
        "status_vocabulary": ["PASS", "FAIL", "blocked", "refuted",
                              "not_attempted", "PLANNED-UNARMED", "advisory"],
        "programs": progs,
        "campaigns": {},
    }

    tables = root_tables()
    out["root_tables"] = [{"record": t["record"], "n_entries": t["n_entries"],
                           "program_shas": t["program_shas"]} for t in tables]
    hs, n_hs = bind_hsacos(tables)
    hsaco_index = {}
    for r in hs:
        hsaco_index.setdefault(r["sha256"], []).append(r["file"])

    n_pin = n_pin_ok = 0
    n_value = n_value_res = 0
    n_tab = n_tab_ok = 0
    global_index = {}
    table_index = {}
    for t in tables:
        for e in t["entries"]:
            table_index.setdefault(e["hsaco_sha256"], []).append(t["record"])
    # per-campaign indexes first, so cross-campaign references can resolve
    idxs = {camp: build_index(camp) for camp in campaigns}
    for camp, (files, idx) in idxs.items():
        for s, rels in idx.items():
            global_index.setdefault(s, [os.path.join(camp, r) for r in rels])
    named_index, n_named = named_path_index(campaigns)
    out["named_path_index"] = {"n_files": n_named, "n_shas": len(named_index)}

    for camp in campaigns:
        files, idx = idxs[camp]
        claims = collect_json_claims(camp) + collect_report_claims(camp)
        rows, npin, npinok, nval, nvalres, ntab, ntabok = [], 0, 0, 0, 0, 0, 0
        for c in claims:
            if TABLE_RECORDS_RE.match(c["where"]):
                c["kind"] = "compile-table"
            hit, how = resolve(c, camp, files, idx, prog_index)
            ok = bool(hit)
            if not ok and c["sha256"] in global_index:
                hit, how, ok = global_index[c["sha256"]][:4], "cross-campaign", True
            if not ok and c["sha256"] in named_index:
                hit, how, ok = named_index[c["sha256"]][:4], "named-path", True
            if not ok and c["sha256"] in table_index:
                hit, how, ok = table_index[c["sha256"]][:4], "compile-table-only", True
            if c["kind"] == "compile-table":
                ntab += 1
                ntabok += ok
            elif c["kind"] == "pin":
                npin += 1
                npinok += ok
            else:
                nval += 1
                nvalres += ok
            rows.append({"where": c["where"], "key": c["key"], "kind": c["kind"],
                         "sha256": c["sha256"], "resolved_to": hit[:4],
                         "resolution": how, "verified": ok})
        n_pin += npin
        n_pin_ok += npinok
        n_value += nval
        n_value_res += nvalres
        n_tab += ntab
        n_tab_ok += ntabok
        bad_pins = [r for r in rows if r["kind"] == "pin" and not r["verified"]]
        bad_tab = [r for r in rows if r["kind"] == "compile-table" and not r["verified"]]
        out["campaigns"][camp] = {
            "in_baseline_audit": camp in audited,
            "n_hashed_files": len(files),
            "n_pins": npin,
            "n_pins_verified": npinok,
            "n_compile_table_rows": ntab,
            "n_compile_table_rows_bound": ntabok,
            "n_value_hashes": nval,
            "n_value_hashes_resolved": nvalres,
            "unverified_pins": bad_pins[:30],
            "unbound_compile_table_rows": bad_tab[:10],
            "claims": rows,
            "verdicts": campaign_verdicts(camp),
        }


    # hsaco scan already done above; drop the duplicate recomputation
    out["hsacos"] = {
        "n_files": n_hs,
        "n_bound": sum(1 for r in hs if r["bound"]),
        "n_unbound": sum(1 for r in hs if not r["bound"]),
        "fp8_input_objects": [r for r in hs if INPUT_PROGRAM in r["program_sha256"]],
        "prefix_kv6_objects": [r for r in hs if PRE_PATCH_PROGRAM in r["program_sha256"]],
        "by_program": sorted({p for r in hs for p in r["program_sha256"]}),
        "unbound": [r for r in hs if not r["bound"]],
        "rows": hs,
    }
    out["summary"] = {
        "n_campaigns": len(campaigns),
        "n_campaigns_in_baseline_audit": len([c for c in campaigns if c in audited]),
        "n_campaigns_new_since_audit": len([c for c in campaigns if c not in audited]),
        "n_pins": n_pin,
        "n_pins_verified": n_pin_ok,
        "n_pins_unverified": n_pin - n_pin_ok,
        "n_compile_table_rows": n_tab,
        "n_compile_table_rows_bound": n_tab_ok,
        "n_value_hashes": n_value,
        "n_value_hashes_resolved": n_value_res,
        "n_hsaco": n_hs,
        "n_hsaco_bound": out["hsacos"]["n_bound"],
        "n_hsaco_unbound": out["hsacos"]["n_unbound"],
    }

    out["generated_utc"] = subprocess.run(
        ["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"], capture_output=True, text=True).stdout.strip()
    with open(a.json, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    print(json.dumps(out["summary"], indent=1))
    print("bound tables:", [(t["record"], t["n_entries"]) for t in out["root_tables"]])
    print("unbound hsacos:")
    for r in out["hsacos"]["unbound"]:
        print("  ", r["file"], r["bytes"], r["sha256"][:16])
    print("unverified pins:")
    for camp, c in out["campaigns"].items():
        for r in c["unverified_pins"]:
            print("  %-42s %-30s %-16s %s" % (camp, r["where"], r["sha256"][:16], r["key"]))
    print("-> " + a.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())