#!/usr/bin/env python3
"""Lane W15-C: assemble the fixed Port A tree, fail-closed.

Fixed tree = W2-D fp8-KV base (w2d-porta-impl/tmp_ref)
           + W13-A sequence control (program/control/sequence.loom + model.json edits,
             from w13a-p1-sequence/tmp_ref, hash-pinned to the records)
           + W14-A 5-line conv-origin fix (167772160 -> 83886080 at the five
             reader-side sites; result must be byte-identical to the W14-A
             device-verified patched files).

Contract (same class as W2-D apply_option_a.py):
  A1 every source file's sha256 must equal the pinned value before it is read;
  A2 the unpatched hooks files must carry the exact f16 fingerprint (cee64e4a /
     707ba781) -- patching twice or patching a hand-edited file aborts;
  A3 every patched site names a 1-based line and the EXACT expected text;
     site counts are pinned (4 in hooks_mix, 1 in hooks_experts);
  A4 after patching, the result must hash to the W14-A device-verified file;
  A5 every other file must be byte-identical to the w2d base (except the two
     W13-A overlay files); any drift aborts.
Writes PINS.json (source hashes + tree hashes). --verify re-hashes everything.
"""
import hashlib
import json
import os
import shutil
import sys

BASE = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215"
W2D = os.path.join(BASE, "w2d-porta-impl", "tmp_ref")
W13A = os.path.join(BASE, "w13a-p1-sequence", "tmp_ref")
W14A = os.path.join(BASE, "w14a-nanbracket", "patched")
LANE = os.path.join(BASE, "w15c-porta-fixed")
TREE = os.path.join(LANE, "tree")
UNPATCHED = os.path.join(LANE, "unpatched_tree")

# Pins from the records (see records/w15c-tree-pins.json provenance block).
PIN = {
    # W14-A record: "/package/w13a_pkg_untouched = ... hooks_mix.loom sha256 cee64e4a90a930b0e80ffd8d586689ea9e19ac930c38faca97471c7e2291583a = pristine tmp_ref tree"
    "hooks_mix_unpatched": "cee64e4a90a930b0e80ffd8d586689ea9e19ac930c38faca97471c7e2291583a",
    "hooks_experts_unpatched": "707ba781101131c6431c705410e9fc031c22f9f9b7bc4ebc8fbaa342f8be811d",
    # W13-A record m0 + W14-A record: sequence.loom sha f3bbd3ab...; W14-A: model.json sha256 1832d2e3... == W13
    "sequence_loom": "f3bbd3ab979e0570523f42bdcbe4f4ebcb46fd0da9a527a1f49f4f0106e15d27",
    "model_json_w13a": "1832d2e3e7b0b3bb8bb5e74ae081b2c4822e667bf9d1939833c598951e8f6c55",
    # W14-A record: patched file hashes (device-verified)
    "hooks_mix_patched": "517106bb6596ec434f0d30fec2ee3bd9509eaeaa0354fd78338eb5f53e92571f",
    "hooks_experts_patched": "f401b0b22d6a08a77b58d22e9f323ef9f979c8ee7acd4910ee69e9e2a8ae6d53",
}
# The five W14-A sites: file -> {line: exact expected text}. Values only; SSA names
# stay %i167772160 in the device-verified patch (W14-A REPORT: "register names still
# read %i167772160"), so the patch is value-only.
SITES = {
    "program/dispatch/hooks_mix.loom": {
        67: "  %i167772160 = index.constant 167772160 : index",
        132: "  %i167772160 = index.constant 167772160 : index",
        150: "  %i167772160 = index.constant 167772160 : index",
        189: "  %i167772160 = index.constant 167772160 : index",
    },
    "program/dispatch/hooks_experts.loom": {
        100: "  %i167772160 = index.constant 167772160 : index",
    },
}
PATCHED_LINE = "  %i167772160 = index.constant 83886080 : index"


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def rel_files(root):
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for fn in sorted(filenames):
            p = os.path.join(dirpath, fn)
            out.append(os.path.relpath(p, root))
    return sorted(out)


def die(msg):
    print(f"ABORT: {msg}", file=sys.stderr)
    sys.exit(1)


def main():
    verify = "--verify" in sys.argv
    if verify:
        pins = json.load(open(os.path.join(LANE, "records", "w15c-tree-pins.json")))
        bad = 0
        for section, key in (("tree", "tree"), ("unpatched", "unpatched_tree")):
            root = os.path.join(LANE, pins["paths"][key])
            for rel, want in pins["files"][section].items():
                got = sha(os.path.join(root, rel))
                if got != want:
                    print(f"MISMATCH {section}/{rel}: want {want} got {got}")
                    bad += 1
        sys.exit(1 if bad else 0)

    # --- A2: source fingerprints -------------------------------------------
    hm = os.path.join(W2D, "program/dispatch/hooks_mix.loom")
    he = os.path.join(W2D, "program/dispatch/hooks_experts.loom")
    if sha(hm) != PIN["hooks_mix_unpatched"]:
        die(f"w2d hooks_mix.loom is not the pristine fingerprint: {sha(hm)}")
    if sha(he) != PIN["hooks_experts_unpatched"]:
        die(f"w2d hooks_experts.loom is not the pristine fingerprint: {sha(he)}")
    seq_src = os.path.join(W13A, "program/control/sequence.loom")
    mj_src = os.path.join(W13A, "model.json")
    if sha(seq_src) != PIN["sequence_loom"]:
        die(f"w13a sequence.loom hash drift: {sha(seq_src)}")
    if sha(mj_src) != PIN["model_json_w13a"]:
        die(f"w13a model.json hash drift: {sha(mj_src)}")

    # --- A1: full source manifests ------------------------------------------
    w2d_manifest = {rel: sha(os.path.join(W2D, rel)) for rel in rel_files(W2D)}
    w13a_manifest = {rel: sha(os.path.join(W13A, rel)) for rel in rel_files(W13A)}
    # The two trees must differ in exactly the two declared overlay files.
    only_w2d = set(w2d_manifest) - set(w13a_manifest)
    only_w13a = set(w13a_manifest) - set(w2d_manifest)
    differing = {r for r in set(w2d_manifest) & set(w13a_manifest)
                 if w2d_manifest[r] != w13a_manifest[r]}
    if only_w13a != {"program/control/sequence.loom"} or differing != {"model.json"} or only_w2d:
        die(f"unexpected w2d-vs-w13a tree delta: only_w13a={only_w13a} differing={differing} only_w2d={only_w2d}")

    # --- copy base -> fixed tree ---------------------------------------------
    if os.path.exists(TREE):
        shutil.rmtree(TREE)
    shutil.copytree(W2D, TREE)
    # verify the copy
    tree_manifest = {rel: sha(os.path.join(TREE, rel)) for rel in rel_files(TREE)}
    for rel, want in w2d_manifest.items():
        if tree_manifest.get(rel) != want:
            die(f"copy drift {rel}: {tree_manifest.get(rel)} != {want}")

    # --- W13-A overlay --------------------------------------------------------
    shutil.copy2(seq_src, os.path.join(TREE, "program/control/sequence.loom"))
    shutil.copy2(mj_src, os.path.join(TREE, "model.json"))
    if sha(os.path.join(TREE, "program/control/sequence.loom")) != PIN["sequence_loom"]:
        die("overlay sequence.loom hash mismatch")
    if sha(os.path.join(TREE, "model.json")) != PIN["model_json_w13a"]:
        die("overlay model.json hash mismatch")

    # --- A3: the 5-line fix ---------------------------------------------------
    for rel, sites in SITES.items():
        p = os.path.join(TREE, rel)
        lines = open(p).read().splitlines(keepends=True)
        for ln, expected in sites.items():
            actual = lines[ln - 1].rstrip("\n")
            if actual != expected:
                die(f"{rel}:{ln} expected {expected!r} got {actual!r}")
        n_before = sum(1 for l in lines if "index.constant 167772160" in l)
        if n_before != len(sites):
            die(f"{rel}: expected exactly {len(sites)} occurrences of 167772160, found {n_before}")
        for ln in sites:
            lines[ln - 1] = PATCHED_LINE + "\n"
        open(p, "w").write("".join(lines))

    # --- A4: byte-equality with the W14-A device-verified files ---------------
    if sha(os.path.join(TREE, "program/dispatch/hooks_mix.loom")) != PIN["hooks_mix_patched"]:
        die("patched hooks_mix.loom != W14-A device-verified file")
    if sha(os.path.join(TREE, "program/dispatch/hooks_experts.loom")) != PIN["hooks_experts_patched"]:
        die("patched hooks_experts.loom != W14-A device-verified file")

    # --- A5: everything else byte-identical to the w2d base -------------------
    final_manifest = {rel: sha(os.path.join(TREE, rel)) for rel in rel_files(TREE)}
    overlay = {"program/control/sequence.loom", "model.json"}
    patched = set(SITES)
    for rel, want in w2d_manifest.items():
        if rel in overlay or rel in patched:
            continue
        if final_manifest.get(rel) != want:
            die(f"unexpected drift in {rel}")
    if set(final_manifest) != set(w2d_manifest) | {"program/control/sequence.loom"}:
        die("file set changed unexpectedly")

    # --- unpatched control tree (for the L0 negative control + parity baseline)
    if os.path.exists(UNPATCHED):
        shutil.rmtree(UNPATCHED)
    shutil.copytree(W13A, UNPATCHED)
    unp_manifest = {rel: sha(os.path.join(UNPATCHED, rel)) for rel in rel_files(UNPATCHED)}
    for rel, want in w13a_manifest.items():
        if unp_manifest.get(rel) != want:
            die(f"unpatched copy drift {rel}")

    # --- PINS.json -------------------------------------------------------------
    pins = {
        "record": "w15c-tree-pins",
        "lane": "W15-C (implement-qwen4) Port A",
        "date": "2026-12-16",
        "host": "venus",
        "paths": {"tree": "tree", "unpatched_tree": "unpatched_tree"},
        "provenance": {
            "base": f"{BASE}/w2d-porta-impl/tmp_ref (W2-D fp8-KV Port A tree)",
            "sequence_control": f"{BASE}/w13a-p1-sequence/tmp_ref (W13-A authored sequence.loom + model.json)",
            "fix": f"{BASE}/w14a-nanbracket/patched (W14-A device-verified 5-line conv-origin fix)",
            "record_pins": {
                "hooks_mix_unpatched": "w14a-nanbracket-record.json /package/w13a_pkg_untouched (cee64e4a... = pristine)",
                "sequence_loom": "w13a-m0-link.json authored.program/control/sequence.loom + w14a record (f3bbd3ab...)",
                "model_json_w13a": "w14a-nanbracket-record.json /package/path/model_json (1832d2e3... == W13)",
                "hooks_mix_patched": "w14a-nanbracket-record.json attempt2 / patched/hooks_mix.loom (517106bb...)",
                "hooks_experts_patched": "w14a-nanbracket-record.json attempt2 / patched/hooks_experts.loom (f401b0b2...)",
            },
        },
        "sources": {"w2d_base": w2d_manifest, "w13a": w13a_manifest},
        "files": {"tree": final_manifest, "unpatched": unp_manifest},
        "fix_sites": {rel: sorted(sites) for rel, sites in SITES.items()},
    }
    os.makedirs(os.path.join(LANE, "records"), exist_ok=True)
    with open(os.path.join(LANE, "records", "w15c-tree-pins.json"), "w") as f:
        json.dump(pins, f, indent=1)
        f.write("\n")
    print(f"OK: tree assembled at {TREE}")
    print(f"    files: {len(final_manifest)} (base {len(w2d_manifest)} + sequence.loom)")
    print(f"    hooks_mix.loom    -> {final_manifest['program/dispatch/hooks_mix.loom']}")
    print(f"    hooks_experts.loom-> {final_manifest['program/dispatch/hooks_experts.loom']}")
    print(f"    unpatched control tree at {UNPATCHED} ({len(unp_manifest)} files)")


if __name__ == "__main__":
    main()