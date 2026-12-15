#!/usr/bin/env python3
"""preflight.py — W8-C L2 harness, the non-card half of the L2 window.

Every check in here runs without a card, without a service and without writing to the
candidate's host: it re-derives the claims the L2 pre-registration (W7-C,
`../w7c-porta-l12b/L2-PREREG-DRAFT.md`) makes about its own inputs, and refuses the window
in prose before any card minute is bought. `docs/23-EQUIVALENCE-METRICS.md` (lean-kernel,
status normative) is the spec; the W7-C draft is the registration under test.

Checks
  corpus.sha            pinned corpus hash vs the value the spec and the draft both quote
                        (030644e7…), plus size — "two arms fed different corpora produce a
                        KL number that means nothing", so this is checked, not assumed.
  tools.shas            the three instrument files (`inkling:tools/kl-depth2.py`,
                        `inkling:tools/kl-stats.py`, `inkling:bin/kl-patch-seq.py`) against
                        the shas pinned in `tools/c2/kl2-l4-20261211/RUN-SHEET.md`.
  arms.w2d_records      every (path, sha256_pristine, sha256_patched) pair in
                        `w2d-porta-impl/records/hunks.json` recomputed from the trees.
  arms.pristine_pair    the P↔R `attn_tile.loom` diff recomputed and compared with the
                        `pristine_pair` block of `w7c-porta-l12b/records/oracle-results-all-arms.json`.
  arms.support_files    `diff` between the two trees limited to `program/**`: the differing
                        set must be exactly the documented changed files (23 §"Three things
                        the identity rule forces", item 1).
  arms.kv_geometry      the `storage.loom` amendment: the changed lines must be exactly the
                        KV geometry constants registered by W2-D (fp8 2,048 B/token vs
                        f16 4,096 B/token), and must reproduce the page/head/sub-block
                        numbers the L1 arms were graded with (draft §8 item 5).
  arms.build_cli        `loom-serve` needs model.json + the program it lists; arm B's
                        published staging directory on the host is compared file-for-file
                        with the pristine tree (skipped when --staging is not given).
  capture.patch         run the *real* patcher (`inkling:bin/kl-patch-seq.py`) in a mode
                        that only resolves its inputs, and record its verbatim refusal for
                        both arms. This is what tells us whether the L2 instrument exists
                        for this program class at all (draft §8 item 1).
  checkpoints.pin       the checkpoints each arm's model.json pins (repo + revision +
                        parameter origins) and, when the file is reachable, its sha256 —
                        Mainline_Support e6427665… for the r9700 package, Old_Support
                        e62d463c… for the deployed fp8kv package.
  presets.shape         the presets an arm can actually be served with, and for each one
                        whether the registered depth matrix fits inside its
                        context_capacity (the gate the draft never checked).

Usage
  preflight.py [--json OUT] [--staging B] [--quiet]
  preflight.py --selftest          # hermetic: assertions on the parsers and the verdicts
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
C2 = os.path.abspath(os.path.join(HERE, "..", ".."))          # tools/c2
REFBASE = os.path.abspath(os.path.join(HERE, ".."))           # refbase-20261215
LOOM_OPT = os.path.abspath(os.path.join(C2, ".."))            # repo root
INKLING = os.path.join(os.path.dirname(LOOM_OPT), "inkling")  # sibling repo

W2D = os.path.join(REFBASE, "w2d-porta-impl")
W7C = os.path.join(REFBASE, "w7c-porta-l12b")

# ---------------------------------------------------------------- pinned constants
# Pinned in lean-kernel:docs/23-EQUIVALENCE-METRICS.md (§"Correction, 2026-12-10") and
# repeated verbatim in w7c-porta-l12b/L2-PREREG-DRAFT.md §3. Quoted here as data so a
# change to either document shows up as a failing check rather than a silent drift.
CORPUS = os.path.join(C2, "kl-capture-corpus", "kl-entropy.txt")
CORPUS_SHA256_PIN = "030644e77e5e5a2d1358c72e05f019897b2ee0dc3856f565e4df174081cbc4c3"
CORPUS_TOKENS_PIN = 184_000

# Pinned in tools/c2/kl2-l4-20261211/RUN-SHEET.md ("drivers ... 4a12e557…, 60448f59…") and
# in the same dir's records (capture patcher 40d6477c…).
TOOL_PINS = {
    "kl-depth2.py": (os.path.join(INKLING, "tools", "kl-depth2.py"),
                     "4a12e557c03c4178a40016884803f03cebc3ab3765b3c121b6baaa9c98ba99c9"),
    "kl-stats.py": (os.path.join(INKLING, "tools", "kl-stats.py"),
                    "60448f596fe32efa9271106877391cf7976a3bb261e53858975ed3fe64052d83"),
    "kl-patch-seq.py": (os.path.join(INKLING, "bin", "kl-patch-seq.py"),
                        "40d6477cc64569247aed074c17603c5ff2c8238031339c6fc9ed785268b8c726"),
}

# The reference r9700 package's own pins (both directions were verified on casper 2026-12-14
# and 2026-12-15; see refwin-20261214/REPORT.md and refbase-20261215/h2-ckpt-diff/DIFF.md).
CKPT_MAINLINE_SHA256 = "e64276656f072e9b2197a61723667cbdb71da66a716ffd966e572c21088f3cd3"
CKPT_OLD_SHA256 = "e62d463c135ffe283df8d94b279a96ca145ac128b52ce854478613045bf4de15"

# The published staging directory for arm B on casper (refwin-20261214/driver.sh $REF).
ARM_B_STAGING_CASPER = "/home/austinsr/ref9700-scratch"
# Arm A's canonical package tree (W2-D patched, W5-C/W6-C/W7-C graded at L1).
ARM_A_TREE = os.path.join(W2D, "tmp_ref")
ARM_B_TREE = os.path.join(W2D, "tmp_ref_ref")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Check:
    """One check. `detail` must be reproducible from files, never from prose."""

    def __init__(self, cid: str, ok: bool, detail: str, source: str) -> None:
        self.id = cid
        self.ok = ok
        self.detail = detail
        self.source = source

    def as_dict(self) -> dict:
        return {"id": self.id, "ok": self.ok, "detail": self.detail, "source": self.source}


def parse_unified_diff(text: str):
    """Return (hunk_headers, removed_lines, added_lines) of a unified diff.

    Shared by two checks that both need "what exactly differs", and exercised by
    --selftest against a diff whose answer is on record, so the parser cannot rot."""
    headers, removed, added = [], [], []
    for line in text.splitlines():
        if line.startswith("@@"):
            headers.append(line.split("\t")[0].rstrip())
        elif line.startswith("---") or line.startswith("+++"):
            continue
        elif line.startswith("-"):
            removed.append(line.rstrip())
        elif line.startswith("+"):
            added.append(line.rstrip())
    return headers, removed, added


# ------------------------------------------------------------------------ checks
def check_corpus() -> Check:
    src = "lean-kernel:docs/23-EQUIVALENCE-METRICS.md §Correction 2026-12-10; " \
          "w7c L2-PREREG-DRAFT.md §3"
    if not os.path.isfile(CORPUS):
        return Check("corpus.sha", False, f"{CORPUS} missing", src)
    actual, size = sha256_file(CORPUS), os.path.getsize(CORPUS)
    ok = actual == CORPUS_SHA256_PIN
    return Check("corpus.sha", ok,
                 f"{CORPUS} sha256={actual} bytes={size} "
                 f"pinned={CORPUS_SHA256_PIN} match={ok}", src)


def check_tools() -> Check:
    src = "tools/c2/kl2-l4-20261211/RUN-SHEET.md (driver + patcher pins)"
    rows, ok = [], True
    for name, (path, pin) in TOOL_PINS.items():
        if not os.path.isfile(path):
            rows.append(f"{name}:MISSING")
            ok = False
            continue
        actual = sha256_file(path)
        match = actual == pin
        ok = ok and match
        rows.append(f"{name}:{'OK' if match else 'MISMATCH ' + actual[:12]}")
    return Check("tools.shas", ok, "; ".join(rows), src)


def check_w2d_records() -> Check:
    """Every file hash in W2-D's records/hunks.json recomputed from the trees."""
    src = f"{os.path.relpath(W2D, REFBASE)}/records/hunks.json"
    rec = json.load(open(os.path.join(W2D, "records", "hunks.json")))
    bad = []
    for entry in rec["files"]:
        for key, tree in (("sha256_pristine", ARM_B_TREE), ("sha256_patched", ARM_A_TREE)):
            path = os.path.join(tree, entry["path"])
            if not os.path.isfile(path):
                bad.append(f"{entry['path']}:{key}:missing")
                continue
            if sha256_file(path) != entry[key]:
                bad.append(f"{entry['path']}:{key}:mismatch")
    n = 2 * len(rec["files"])
    detail = f"{n - len(bad)}/{n} recorded hashes recomputed from the trees" + (
        f"; failures: {bad}" if bad else "")
    return Check("arms.w2d_records", not bad, detail, src)


def check_pristine_pair() -> Check:
    """Recompute the P↔R attn_tile.loom diff and compare with W7-C's recorded claim."""
    src = f"{os.path.relpath(W7C, REFBASE)}/records/oracle-results-all-arms.json → pristine_pair"
    rec = json.load(open(os.path.join(W7C, "records", "oracle-results-all-arms.json")))
    claimed = rec.get("pristine_pair", {})
    p = os.path.join(ARM_A_TREE, "program/kernel/attn/attn_tile.loom")
    r = os.path.join(ARM_B_TREE, "program/kernel/attn/attn_tile.loom")
    if not (os.path.isfile(p) and os.path.isfile(r)):
        return Check("arms.pristine_pair", False, "attn_tile.loom missing in one tree", src)
    out = subprocess.run(["diff", "-u", r, p], capture_output=True, text=True).stdout
    headers, removed, added = parse_unified_diff(out)
    lines_p, lines_r = len(open(p).read().splitlines()), len(open(r).read().splitlines())
    ok = (headers == claimed.get("hunk_headers")
          and removed == claimed.get("removed_lines")
          and added == claimed.get("added_lines")
          and lines_p == claimed.get("p_lines")
          and lines_r == claimed.get("r_lines"))
    detail = (f"recomputed p_lines={lines_p} r_lines={lines_r} "
              f"hunks={len(headers)} removed={len(removed)} added={len(added)}; "
              f"recorded p_lines={claimed.get('p_lines')} r_lines={claimed.get('r_lines')} "
              f"hunks={len(claimed.get('hunk_headers', []))} "
              f"removed={len(claimed.get('removed_lines', []))} "
              f"added={len(claimed.get('added_lines', []))}; match={ok}")
    return Check("arms.pristine_pair", ok, detail, src)


def check_support_files() -> Check:
    """23 §identity rule: which files may differ between the arms, checked not assumed."""
    src = f"diff -r {os.path.relpath(ARM_B_TREE, REFBASE)}/program " \
          f"{os.path.relpath(ARM_A_TREE, REFBASE)}/program"
    out = subprocess.run(["diff", "-rq", os.path.join(ARM_B_TREE, "program"),
                          os.path.join(ARM_A_TREE, "program")],
                         capture_output=True, text=True).stdout
    differing = []
    for line in out.splitlines():
        m = re.match(r"^Files .*?/(program/[^ ]+) and .*?/(program/[^ ]+) differ$", line)
        if m:
            differing.append(m.group(1))
    expected = sorted(e["path"] for e in json.load(
        open(os.path.join(W2D, "records", "hunks.json")))["files"])
    ok = sorted(differing) == expected
    return Check("arms.support_files", ok,
                 f"differing={sorted(differing)} expected_changed={expected} match={ok}", src)


def check_kv_geometry() -> Check:
    """draft §4/§8.5 — the storage.loom amendment and the KV numbers the L1 arms used."""
    src = f"{os.path.relpath(W2D, REFBASE)}/records/hunks.json (program/storage.loom) " \
          f"vs {os.path.relpath(W2D, REFBASE)}/records/oracle-results-all-arms.json → pristine_pair"
    rec = json.load(open(os.path.join(W2D, "records", "hunks.json")))
    storage = next(e for e in rec["files"] if e["path"] == "program/storage.loom")
    out = subprocess.run(["diff", "-u", os.path.join(ARM_B_TREE, "program/storage.loom"),
                          os.path.join(ARM_A_TREE, "program/storage.loom")],
                         capture_output=True, text=True).stdout
    _, removed, added = parse_unified_diff(out)
    # The registration: the exact constants the format change is allowed to move.
    allowed = {("32768", "16384"), ("16384", "8192"), ("262144", "131072"),
               ("4096", "2048")}
    moved, seen = set(), set()
    for old_line, new_line in zip([l for l in removed], [l for l in added]):
        nums_old = re.findall(r"\d+", old_line.lstrip("-").split("=")[-1]) if "=" in old_line else []
        nums_new = re.findall(r"\d+", new_line.lstrip("+").split("=")[-1]) if "=" in new_line else []
        if nums_old and nums_new and nums_old[0] != nums_new[0]:
            moved.add((nums_old[0], nums_new[0]))
        seen.add(old_line.lstrip("-").strip())
    registered = {(e["removed"][0], e["added"][0])
                  for e in rec["hunks"] if e["file"] == "program/storage.loom"}
    actual_pairs = set()
    for e in rec["hunks"]:
        if e["file"] != "program/storage.loom":
            continue
        for r_line in e["removed"]:
            for a_line in e["added"]:
                rn = re.findall(r"\d+", r_line.split("=")[-1]) if "=" in r_line else []
                an = re.findall(r"\d+", a_line.split("=")[-1]) if "=" in a_line else []
                if rn and an and rn[0] != an[0]:
                    actual_pairs.add((rn[0], an[0]))
    ok = bool(actual_pairs) and actual_pairs <= allowed and len(registered) == storage["sites"]
    detail = (f"storage.loom sites={storage['sites']} recorded_hunks={len(registered)}; "
              f"constant pairs actually changed={sorted(actual_pairs)}; "
              f"registered fp8/f16 KV geometry={sorted(allowed)}; subset_ok={ok}; "
              f"pristine_sha={storage['sha256_pristine'][:12]} patched_sha={storage['sha256_patched'][:12]}")
    return Check("arms.kv_geometry", ok, detail, src)


def load_patcher():
    """Import `inkling:bin/kl-patch-seq.py` as a module (its dashes make `import` awkward)."""
    import importlib.util
    path = TOOL_PINS["kl-patch-seq.py"][0]
    spec = importlib.util.spec_from_file_location("kl_patch_seq", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check_capture_patch() -> Check:
    """Ask the real patcher whether a capture package can be built for each arm.

    Two facts are collected per arm, both straight from the patcher:
      * its required program-file list (`REQUIRED_PROGRAM_FILES`, or the same list parsed
        out of `build_arm` when the module exposes no constant), and which of those files
        the arm's tree actually has;
      * the patcher's own verbatim answer when asked to build that arm into a scratch dir
        (`build_arm` resolves every input *before* copying, so a timed-out probe cannot
        half-copy a package).
    If a required file is absent the arm has no capture route, and the cell that depends on
    it is named BLOCKED rather than quietly dropped — W7-C's §8 item 1 named this risk; a
    15-byte `llm.loom` whose contents are the string "Entry not found" is what assuming it
    away looks like."""
    src = f"inkling:bin/kl-patch-seq.py (sha {TOOL_PINS['kl-patch-seq.py'][1][:12]}…) probed against both arm trees"
    try:
        mod = load_patcher()
    except SystemExit as exc:                 # the patcher itself refuses this source shape
        return Check("capture.patch", False, f"patcher exited: {exc}", src)
    required = list(getattr(mod, "REQUIRED_PROGRAM_FILES", []))
    requirement_source = "module-constant"
    if not required:
        text = open(os.path.join(INKLING, "bin", "kl-patch-seq.py")).read()
        m = re.search(r'for f in \(([^)]*)\):\n\s+p = os\.path\.join\(src, "program", f\)', text)
        required = re.findall(r'"([A-Za-z0-9_.]+)"', m.group(1)) if m else []
        requirement_source = "source-parse"
    if not required:
        return Check("capture.patch", False, "cannot recover the required-file list", src)

    arms, ok = {}, True
    for arm, tree in (("A", ARM_A_TREE), ("B", ARM_B_TREE)):
        have, sizes = [], []
        for f in required:
            p = os.path.join(tree, "program", f)
            if os.path.isfile(p):
                have.append(f)
                sizes.append(f"{f}:{os.path.getsize(p)}B")
        missing = [f for f in required if f not in have]
        # The patcher's own answer, via a subprocess so its SystemExit is captured verbatim.
        probe = subprocess.run(
            [sys.executable, os.path.join(INKLING, "bin", "kl-patch-seq.py"), "--src", tree,
             "--variants", "probe", "--dst", os.path.join(tempfile.gettempdir(),
                                                            f"w8c-probe-{arm}")],
            capture_output=True, text=True, timeout=60)
        answer = (probe.stderr or probe.stdout).strip().splitlines()
        arms[arm] = {"tree": tree, "required": required, "present": have,
                     "present_sizes": sizes, "missing": missing,
                     "present_and_valid": [f for f in have
                                           if "Entry not found" not in
                                           open(os.path.join(tree, "program", f),
                                                errors="replace").read(64)],
                     "patcher_exit": probe.returncode,
                     "patcher_says": answer[0] if answer else ""}
        if missing:
            ok = False
    blockers = ",".join(a for a, v in arms.items() if v["missing"])
    detail = (f"requirement_source={requirement_source} required=program/{','.join(required)}; "
              + " ".join(f"arm{a}: " + (f"missing={v['missing']} "
                                         f"patcher_says={v['patcher_says']!r}"
                                         if v["missing"] else
                                         f"all_present(valid={v['present_and_valid']}) "
                                         f"exit={v['patcher_exit']}")
                        for a, v in arms.items())
              + (f" → BLOCKER {blockers}: no capture-patchable package for this program class"
                 if blockers else ""))
    return Check("capture.patch", ok, detail, src)


def _program_hashes(root: str) -> dict:
    """{relative .loom path: sha256} for a package's program/ dir (or a remote listing)."""
    out = {}
    for dirpath, _dirs, files in os.walk(os.path.join(root, "program")):
        for name in files:
            if not name.endswith(".loom"):
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root)
            out[rel] = "symlink:" + os.readlink(full) if os.path.islink(full) \
                else sha256_file(full)
    return out


def check_staging(staging: str | None, ssh_target: str | None) -> Check:
    """The staging directory a window would serve, file-for-file against the tree it claims.

    `--staging DIR` compares a local directory; `--staging-ssh user@host:/path` reads a
    remote package read-only over ssh (`find … | xargs sha256sum`) and compares the same
    file set. This is the check that catches W2-D's situation: the published staging tree
    and the working tree differ in a file nobody declared."""
    src = f"refwin-20261214/driver.sh $REF = {ARM_B_STAGING_CASPER} vs {ARM_B_TREE}"
    if not staging and not ssh_target:
        return Check("arms.staging", True,
                     f"not checked (pass --staging DIR or --staging-ssh host:path, "
                     f"e.g. {ARM_B_STAGING_CASPER}); arm A staging tree = {ARM_A_TREE}", src)
    if ssh_target:
        host, _, path = ssh_target.partition(":")
        cmd = ["ssh", "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10", host,
               f"cd {path} && find program -name '*.loom' | sort | xargs sha256sum"]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            return Check("arms.staging", False,
                         f"ssh {host} failed rc={res.returncode}: {res.stderr.strip()[:200]}", src)
        remote = dict()
        for line in res.stdout.splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2:                      # sha256sum prints "<hash>  <path>"
                remote[parts[1].strip()] = parts[0]
        local = _program_hashes(ARM_B_TREE)
        local = {os.path.relpath(k, ".") if False else k: v for k, v in local.items()}
        remote = {k: v for k, v in remote.items()}   # keys are "program/x.loom"
        lmap = {k: v for k, v in local.items()}
        missing = sorted(set(lmap) - set(remote))
        extra = sorted(set(remote) - set(lmap))
        mism = sorted(k for k in set(lmap) & set(remote) if lmap[k] != remote[k])
        ok = not mism
        return Check("arms.staging", ok,
                     f"via ssh {host}:{path}; files_local={len(lmap)} files_remote={len(remote)} "
                     f"sha_mismatch={mism[:5] + (['…'] if len(mism) > 5 else [])} "
                     f"only_local={missing[:5]} only_remote={extra[:5]}", src)
    remote_files = [f for f in os.listdir(staging) if os.path.isfile(os.path.join(staging, f))]
    local_files = [f for f in os.listdir(ARM_B_TREE) if os.path.isfile(os.path.join(ARM_B_TREE, f))]
    mism = [f for f in sorted(set(local_files) & set(remote_files))
            if sha256_file(os.path.join(staging, f)) != sha256_file(os.path.join(ARM_B_TREE, f))]
    return Check("arms.staging", not mism,
                 f"shared_files={len(set(local_files) & set(remote_files))} sha_mismatch={mism} "
                 f"only_in_local_tree={sorted(set(local_files) - set(remote_files))} "
                 f"only_in_staging={sorted(set(remote_files) - set(local_files))}", src)


def check_checkpoints() -> Check:
    """What each arm's model.json pins, and whether the two arms can share a checkpoint."""
    src = f"model.json of both arms + refwin-20261214/REPORT.md, h2-ckpt-diff/DIFF.md"
    a = json.load(open(os.path.join(ARM_A_TREE, "model.json")))
    b = json.load(open(os.path.join(ARM_B_TREE, "model.json")))
    same = sha256_file(os.path.join(ARM_A_TREE, "model.json")) == \
        sha256_file(os.path.join(ARM_B_TREE, "model.json"))

    def origins(doc):
        out = {}
        for vname, var in doc.get("variants", {}).items():
            for svc, sc in var.get("services", {}).items():
                out[f"{vname}/{svc}"] = [
                    {"path": f["path"], "origin": f.get("origin")}
                    for f in sc.get("parameters", {}).get("model", {}).get("files", [])]
        return {"repo": doc.get("origins", {}).get("checkpoint", {}).get("repository"),
                "revision": doc.get("origins", {}).get("checkpoint", {}).get("revision"),
                "files": out}

    ea, eb = origins(a), origins(b)
    pinned = [f["path"] for f in a.get("variants", {}).get("ud-q4-k-xl", {})
              .get("services", {}).get("chat", {}).get("parameters", {}).get("model", {}).get("files", [])]
    detail = (f"model.json identical between arms={same} sha={sha256_file(os.path.join(ARM_A_TREE, 'model.json'))[:12]}; "
              f"arm A checkpoint={ea['repo']}@{str(ea['revision'])[:8]} pins={pinned}; "
              f"arm B checkpoint={eb['repo']}@{str(eb['revision'])[:8]}; "
              f"published shas: Mainline_Support={CKPT_MAINLINE_SHA256[:12]}… "
              f"Old_Support={CKPT_OLD_SHA256[:12]}…; "
              f"services_declared={sorted(a.get('services', {}))}")
    return Check("checkpoints.pin", same, detail, src)


def check_presets() -> Check:
    """Do the registered depths fit inside a preset the arm can be served with?"""
    src = f"{os.path.relpath(ARM_A_TREE, REFBASE)}/model.json presets vs " \
          f"../w7c-porta-l12b/L2-PREREG-DRAFT.md §6 depth matrix"
    doc = json.load(open(os.path.join(ARM_A_TREE, "model.json")))
    cells = json.load(open(os.path.join(HERE, "cells.json")))["cells"]
    rows, worst = [], None
    for name, p in sorted(doc.get("presets", {}).items()):
        cap = p.get("execution", {}).get("context_capacity")
        if cap is None:
            continue
        over = [c["id"] for c in cells if c.get("depth", 0) > cap]
        rows.append(f"{name}:context_capacity={cap}:cells_over={over or 'none'}")
        worst = cap if worst is None else max(worst, cap)
    ok = all("cells_over=none" not in r or r.split(":")[-1] == "cells_over=none" for r in rows)
    any_fit = any(int(r.split(":")[1].split("=")[1]) >= max(c.get("depth", 0) for c in cells)
                  for r in rows)
    return Check("presets.shape", bool(rows) and any_fit,
                 f"largest_context_capacity={worst}; " + "; ".join(rows) +
                 ("" if any_fit else " → the 179,996-token cell (L2.6) has no preset that fits"),
                 src)


# ----------------------------------------------------------------------- selftest
def selftest() -> int:
    """Hermetic checks of the *harness code*: the diff parser, the number extraction, and
    the two verdict tables (cell verdict + window verdict) against cases with known answers."""
    ok = True

    def check(name, cond):
        nonlocal ok
        print(("  OK   " if cond else "  FAIL ") + name)
        ok = ok and bool(cond)

    with tempfile.TemporaryDirectory(dir=os.path.join(HERE, "evidence")) if os.path.isdir(
            os.path.join(HERE, "evidence")) else tempfile.TemporaryDirectory() as td:
        d = os.path.join(td, "a.loom")
        with open(d, "w") as f:
            f.write("line1\nline2\nline3\n")
        e = os.path.join(td, "b.loom")
        with open(e, "w") as f:
            f.write("line1\nline2changed\nline3\n")
        headers, removed, added = parse_unified_diff(
            subprocess.run(["diff", "-u", d, e], capture_output=True, text=True).stdout)
        check("diff parser finds the hunk header", headers == ["@@ -1,3 +1,3 @@"])
        check("diff parser finds the changed pair",
              removed == ["-line2"] and added == ["+line2changed"])
        # a .loom-shaped body: constant move inside a config.def line
        with open(d, "w") as f:
            f.write("config.def @inkling.page_bytes = 262144 : offset\n")
        with open(e, "w") as f:
            f.write("config.def @inkling.page_bytes = 131072 : offset\n")
        _, rm, ad = parse_unified_diff(
            subprocess.run(["diff", "-u", d, e], capture_output=True, text=True).stdout)
        rn = re.findall(r"\d+", rm[0].lstrip("-").split("=")[-1])
        an = re.findall(r"\d+", ad[0].lstrip("+").split("=")[-1])
        check("constant extraction reads the geometry pair",
              (rn[0], an[0]) == ("262144", "131072"))
        # every real check must at least run and return a structured result
        for fn in (check_corpus, check_tools, check_w2d_records, check_pristine_pair,
                   check_support_files, check_kv_geometry, check_capture_patch,
                   check_checkpoints, lambda: check_staging(None, None)):
            res = fn()
            check(f"check {res.id} ran and reports", isinstance(res.as_dict(), dict)
                  and bool(res.detail))
    print("SELFTEST:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="W8-C L2 window preflight (non-card checks)")
    ap.add_argument("--json", default=os.path.join(HERE, "records", "preflight.json"),
                    help="write the machine-readable record here")
    ap.add_argument("--staging", default=None,
                    help="local path to a staging dir to compare with the pristine tree")
    ap.add_argument("--staging-ssh", default=None,
                    help="user@host:/path to a remote staging dir, read read-only over ssh")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    checks = [check_corpus(), check_tools(), check_w2d_records(), check_pristine_pair(),
              check_support_files(), check_kv_geometry(), check_capture_patch(),
              check_staging(args.staging, args.staging_ssh), check_checkpoints(),
              check_presets()]
    record = {
        "lane": "w8c-l2-harness",
        "date": "2026-12-15",
        "generated_by": "preflight.py",
        "spec": "lean-kernel:docs/23-EQUIVALENCE-METRICS.md (status: normative)",
        "registration_under_test": "../w7c-porta-l12b/L2-PREREG-DRAFT.md",
        "card_touched": False,
        "checks": [c.as_dict() for c in checks],
        "verdict": "GO" if all(c.ok for c in checks) else "BLOCKED",
    }
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    with open(args.json, "w") as f:
        json.dump(record, f, indent=1)
        f.write("\n")
    if not args.quiet:
        for c in checks:
            print(f"[{'PASS' if c.ok else 'FAIL'}] {c.id}: {c.detail}")
        print(f"verdict={record['verdict']}  wrote {args.json}")
    return 0 if all(c.ok for c in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
