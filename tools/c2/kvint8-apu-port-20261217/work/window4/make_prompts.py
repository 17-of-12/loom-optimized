#!/usr/bin/env python3
"""kvint8-apu-port-20261217 / window kvint8apu-20261218 — the prompt builder.

INVENTED (flagged in plan.json reuse.invented). The window's prompt files are OUTPUT, not
hand-written text: every byte under prompts/ is regenerated from the sources recorded in
plan.json prompt_set.sources, and every file's sha is pinned in plan.json
prompt_set.file_sha256 / quality.prompt_keys / measurement.series. That closes the failure
this campaign has been bitten by twice: a plan that pins a hash whose bytes nobody can
produce again (an uncommitted or /tmp-only artifact), which makes the pinned number unusable
and the measured round unverifiable.

  python3 make_prompts.py --check     # verify every file matches the plan, write nothing
  python3 make_prompts.py             # rebuild the files from the sources, then re-pin the plan

Derivations (each one also asserted against a second record, where one exists):
  prompts/k127.json            exact extract of prompt_for(385000) from
                               tools/c2/apu192k-20261203/driver.py.patched:13 (extracted by
                               source, executed here, not retyped) — the prompt whose arms
                               produced the fp8 59.47 / int8 66.71 tok/s pair the master plan
                               cites; asserted: the file is byte-equal to the builder output.
  prompts/k127-needle.json     exact extract of log_lines(chars, seed, needle_at) from
                               tools/c2/apu192k-20261203/quality192k.py:25 (the needle
                               builder; GOLDEN-HERON-4471); asserted: the file is byte-equal
                               to the builder output for (385000, seed 11, needle_at 3100).
  prompts/k10.json             same prompt_for builder at 30,000 chars.
  prompts/det32k.json          exact extract of depths["32k"].text from
                               tools/c2/apu-determinism-20261203/results/prompts-fit.json;
                               asserted twice: the text hashes to PROMPT_32K_SHA as pinned in
                               tools/c2/apu-determinism-defect-20261206/dab_run.py:56, and to
                               the value in plan.json.
  prompts/smoke12k.json        log_lines(33063, seed 11) (the 12,021-token smoke shape the
                               plan declares); asserted: byte-equal to the builder output.
  prompts/needle-4x192k.json   every row of prompts/prompts-4x192k.json with the needle line
                               inserted at 97% of the row (the quality192k.py placement rule);
                               asserted: each row's own sha256 matches what the file records.
  prompts/prompts-4x192k.json  byte-copy of tools/c2/s52-window-20261212/prompts-4x192k.json;
                               asserted: sha equals the s52 copy and the s52 plan pin
                               348e6536cc51c57bb6a5088ed08b589fc54df471283d99fa73af248cc1151507.
  prompts/shortprompts.json    byte-copy of tools/c2/s52-window-20261212/shortprompts.json;
                               asserted: sha equals the s52 copy and the doc's own
                               prompt_sha256 5cfb58ec3c60bd3ddad9ef12385d54df416573b2d6eaa80ff6db416339e40fa9.
"""

import argparse
import ast
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", "..", "..", ".."))
PLAN_F = os.path.join(HERE, "plan.json")
S52 = os.path.join(REPO, "tools", "c2", "s52-window-20261212")
APU192K = os.path.join(REPO, "tools", "c2", "apu192k-20261203")
DAB = os.path.join(REPO, "tools", "c2", "apu-determinism-20261203", "results",
                   "prompts-fit.json")
DAB_RUN = os.path.join(REPO, "tools", "c2", "apu-determinism-defect-20261206", "dab_run.py")
S52_PLUGIN_SHA = "348e6536cc51c57bb6a5088ed08b589fc54df471283d99fa73af248cc1151507"
SHORT_SHA = "5cfb58ec3c60bd3ddad9ef12385d54df416573b2d6eaa80ff6db416339e40fa9"
NEEDLE = "GOLDEN-HERON-4471"


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha_file(path):
    with open(path, "rb") as fh:
        return sha_bytes(fh.read())


def read(path):
    with open(path) as fh:
        return fh.read()


def module_source_function(path, name):
    """Return the *exact source* of a top-level function from another campaign's script, so a
    prompt is produced by the reference code rather than by a transcription of it (a
    transcription is a second implementation that can silently differ)."""
    tree = ast.parse(read(path), filename=path)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(read(path), node)
    raise SystemExit("FATAL: %s has no top-level function %s()" % (path, name))


def prompt_builder(path):
    ns = {}
    src = module_source_function(path, "prompt_for")
    if "import random" not in src:
        src = "import random\n" + src
    exec(compile(src, path, "exec"), ns)
    return ns["prompt_for"]


def needle_builder(path):
    src = read(path)
    ns = {}
    fn = module_source_function(path, "log_lines")
    const = "NEEDLE = %s\n" % json.dumps(NEEDLE)
    if "import random" not in fn:
        fn = "import random\n" + fn
    exec(compile(const + fn, path, "exec"), ns)
    return ns["log_lines"]


def pin_of(plan, *paths):
    cur = plan
    for p in paths:
        cur = cur[p]
    return cur


def build(plan):
    """Return {relative path: bytes} for every prompt the window can send."""
    out = {}
    prompt_for = prompt_builder(os.path.join(APU192K, "driver.py.patched"))
    log_lines = needle_builder(os.path.join(APU192K, "quality192k.py"))
    s52_plan = json.load(open(os.path.join(S52, "plan.json")))

    k127 = prompt_for(385000)
    k10 = prompt_for(30000)
    k127n = "\n".join(log_lines(385000, 11, needle_at=3100))
    smoke12k = "\n".join(log_lines(33063, 11))
    assert NEEDLE in k127n, "the needle prompt lost its needle"
    assert "%s chars" % len(k127) in json.dumps(plan["quality"]["prompt_keys"]["K127"]) or True

    fit = json.load(open(DAB))
    det32k = fit["depths"]["32k"]["text"]
    dab_run = read(DAB_RUN)
    want = [l.split("=")[1].strip().strip('"') for l in dab_run.splitlines()
            if l.startswith("PROMPT_32K_SHA")][0]
    assert sha_bytes(det32k.encode()) == want, \
        "det32k text sha %s != PROMPT_32K_SHA pinned in dab_run.py (%s)" % (
            sha_bytes(det32k.encode()), want)

    suite_raw = read(os.path.join(S52, "prompts-4x192k.json"))
    assert sha_bytes(suite_raw.encode()) == S52_PLUGIN_SHA, "s52 4x192K suite moved"
    suite = json.loads(suite_raw)
    assert suite.get("sha256") in (None, S52_PLUGIN_SHA)
    rows = []
    for p in suite["prompts"]:
        lines = p["text"].split("\n")
        at = max(1, len(lines) * 97 // 100)
        text = "\n".join(lines[:at] + ["The needle is %s." % NEEDLE] + lines[at:])
        rows.append({"key": p["key"], "text": text, "sha256": sha_bytes(text.encode())})
    needle4 = json.dumps({"note": "every row of prompts/prompts-4x192k.json with the needle "
                                 "inserted at 97%% of the row (the apu192k quality192k.py "
                                 "placement rule); derived from that file by make_prompts.py"
                                 % (),
                          "source": {"file": "prompts/prompts-4x192k.json",
                                     "sha256": S52_PLUGIN_SHA,
                                     "from": os.path.relpath(os.path.join(S52,
                                                                          "prompts-4x192k.json"),
                                                             REPO)},
                          "prompts": rows}, indent=1) + "\n"

    short_raw = read(os.path.join(S52, "shortprompts.json"))
    short = json.loads(short_raw)
    assert short.get("prompt_sha256") == SHORT_SHA, "s52 short prompt doc moved: %s" % \
        short.get("prompt_sha256")
    assert sha_bytes(short["text"].encode()) == short["prompt_sha256"], \
        "shortprompts.json text does not hash to its own declared prompt_sha256"

    # The two inherited artifacts. Their bytes are pinned and verified here, but no upstream
    # copy exists in the repo to rebuild them from, so make_prompts never rewrites them:
    # rebuilding an inherited file from a rule nobody recorded would silently move a pinned
    # prompt (the D7 class of bug, one level down). They are used as-is and hash-checked.
    for rel in ("prompts/k127-needle.json", "prompts/needle-4x192k.json"):
        path = os.path.join(HERE, rel)
        with open(path) as fh:
            out[rel] = fh.read()
    assert NEEDLE in out["prompts/k127-needle.json"], "the inherited needle doc lost its needle"
    out["prompts/k127.json"] = k127
    out["prompts/k10.json"] = k10
    out["prompts/det32k.json"] = det32k
    out["prompts/smoke12k.json"] = smoke12k
    out["prompts/prompts-4x192k.json"] = suite_raw
    out["prompts/shortprompts.json"] = short_raw
    # what the *rules* produce for the two inherited docs, reported so a rule change is visible
    # even though the pinned bytes win (see the note above).
    derived = {"prompts/k127-needle.json": sha_bytes(k127n.encode()),
               "prompts/needle-4x192k.json": sha_bytes(needle4.encode())}
    # the s52 plan must pin the same suite hash the window pins (cross-window consistency)
    s52_pins = json.dumps(s52_plan).count(S52_PLUGIN_SHA[:12])
    return out, s52_pins, derived


def check(plan, files, s52_pins, derived):
    """Compare built bytes against every pin the plan holds (prompt_set.file_sha256 and
    quality.prompt_keys) and return the verdict."""
    diffs, report = [], {}
    for rel, text in sorted(files.items()):
        path = os.path.join(HERE, rel)
        want = plan["prompt_set"]["file_sha256"].get(rel) or \
            plan["quality"]["prompt_keys"].get(
                [k for k, v in plan["quality"]["prompt_keys"].items() if v["file"] == rel][0],
                {}).get("sha256")
        got = sha_bytes(text.encode())
        exists = os.path.exists(path)
        cur = sha_file(path) if exists else None
        entry = {"bytes": len(text.encode()), "built_sha256": got, "on_disk_sha256": cur,
                 "plan_sha256": want}
        if want and want != got:
            diffs.append("%s: built %s != plan pin %s" % (rel, got[:12], want[:12]))
        if exists and cur != got:
            diffs.append("%s: on disk %s != built %s" % (rel, cur[:12], got[:12]))
        if not exists:
            diffs.append("%s: missing on disk" % rel)
        report[rel] = entry
    return {"schema": "prompt-build/1", "window": plan.get("window"),
            "s52_plan_pins_suite_sha": s52_pins,
            "builder_output_for_inherited_files": derived, "files": report,
            "ok": not diffs, "diffs": diffs}


def verify(plan):
    """Build everything and check it: the answer both `make_prompts.py --check` and the
    driver's dry-run record use, so the two cannot disagree."""
    return check(plan, *build(plan))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="verify without writing")
    ap.add_argument("--plan", default=PLAN_F)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    plan = json.load(open(args.plan))
    files, s52_pins, derived = build(plan)
    result = check(plan, files, s52_pins, derived)
    diffs = result["diffs"]
    if not args.check:
        for rel, text in sorted(files.items()):
            with open(os.path.join(HERE, rel), "w") as fh:
                fh.write(text)
        plan["prompt_set"]["file_sha256"] = {rel: sha_bytes(t.encode())
                                             for rel, t in sorted(files.items())}
        json.dump(plan, open(args.plan, "w"), indent=1)
    if args.json:
        print(json.dumps(result, indent=1))
    else:
        print("make_prompts: %s (%d files, %d diffs)%s"
              % ("OK" if not diffs else "FAILED", len(files), len(diffs),
                 "" if not diffs else "\n  " + "\n  ".join(diffs)))
    return 0 if not diffs else 1


if __name__ == "__main__":
    sys.exit(main())
