#!/usr/bin/env python3
"""sizes.py — for each 2026-12-19 campaign dir, print the size of *everything* on disk versus the
size of the files CAMPAIGN-INDEX.md says to commit. Makes the commit checklist reproducible.

    python3 tools/c2/kv6-night-docs-20261219/sizes.py            # the 8 example dirs
    ALL=1 python3 tools/c2/kv6-night-docs-20261219/sizes.py      # every 20261219 dir

`all`  = every file in the dir, minus what git already refuses anyway: root `.gitignore` `tmp/`,
         `__pycache__/`, `*.pyc`, plus `tmp8/` (a campaign-local ignore, e.g.
         kv6-comparator-hardening-20261219/.gitignore).
`keep` = the CAMPAIGN-INDEX list: REPORT.md, `*.loom`, top-level `*.json|*.md|*.py|*.sh|*.txt`,
         any `reports/` dir, and `decks/` + `*.hsaco` only for the four campaigns told to ship
         a sha'd deck/HSACO pair. Everything else (work/, runs/, runs8/, out/ except .loom,
         raw fixtures, .npz/.npy, .log, .out) is large and derived.
"""
import os

C2 = "/home/user/projects/loom-optimized/tools/c2"
SKIP = {"tmp", "tmp8", "__pycache__"}
EXT = {".json", ".md", ".py", ".sh", ".txt"}
SHAIPAK = {
    "kv6-apu-port-fix-20261219", "kv6-q1-safe-verify-20261219",
    "kv6-reader-far-fix-20261219", "kv6-final-candidate-20261219",
    "kv6-reader-dspfull-v2-20261219",
}
EXAMPLES = ("kv6-apu-port-fix-20261219", "kv6-q1-safe-verify-20261219", "kv6-reader-far-fix-20261219",
            "kv6-final-candidate-20261219", "kv6-final-manifest-20261219", "nemochonk-lowhanging-20261219",
            "kv6-window-plan-20261219", "nemochonk-profile-20261219")


def sizes(d):
    full = keep = 0
    base = os.path.join(C2, d)
    for root, dirs, files in os.walk(base):
        rel = os.path.relpath(root, base)
        if ({p for p in rel.split(os.sep)} - {"."}) & SKIP:
            continue
        for f in files:
            if f.endswith(".pyc"):
                continue
            n = os.path.getsize(os.path.join(root, f))
            full += n
            sub = "" if rel == "." else rel
            if (f == "REPORT.md" or f.endswith(".loom")
                    or (sub == "" and os.path.splitext(f)[1] in EXT)
                    or (d in SHAIPAK and f.endswith(".hsaco"))
                    or "reports" in set(Path(sub).parts)):
                keep += n
    return full, keep


from pathlib import Path  # noqa: E402  (used for sub-component split)

if __name__ == "__main__":
    dirs = (sorted(x for x in os.listdir(C2) if os.path.isdir(os.path.join(C2, x))
                   and x.endswith("20261219") and x != "kv6-night-docs-20261219")
            if os.environ.get("ALL") else list(EXAMPLES))
    tf = tk = 0
    for d in dirs:
        f, k = sizes(d)
        tf, tk = tf + f, tk + k
        print(f"{d:38s} {f / 1e6:8.1f} MB all  ->  {k / 1e6:7.1f} MB tracked")
    print(f"{'TOTAL (' + str(len(dirs)) + ' dirs)':38s} {tf / 1e6:8.1f} MB all  ->  {tk / 1e6:7.1f} MB tracked")
