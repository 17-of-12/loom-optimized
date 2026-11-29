#!/usr/bin/env python3
"""Fail if a relative link or image in a tracked Markdown file does not resolve.

Only relative targets are checked; external URLs are somebody else's uptime. Anchors are stripped
because this repository does not promise heading stability across revisions."""
import os, re, subprocess, sys

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
files = subprocess.run(["git", "ls-files", "*.md"], cwd=root, capture_output=True, text=True,
                       check=True).stdout.split()
link = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)")
fence = re.compile(r"```.*?```", re.S)
inline = re.compile(r"`[^`\n]*`")
# a link target that is a real relative path: no template markers, no shell fragments
pathlike = re.compile(r"^[A-Za-z0-9._~/-]+$")
bad = []
for rel in files:
    text = open(os.path.join(root, rel), encoding="utf-8").read()
    # strip code before scanning: NOTES.md files contain sed/awk snippets that look like links
    text = inline.sub("", fence.sub("", text))
    for target in link.findall(text):
        if target.startswith(("http://", "https://", "#", "mailto:", "sandbox:")):
            continue
        if not pathlike.match(target):
            continue
        path = target.split("#")[0]
        if not path:
            continue
        if not os.path.exists(os.path.join(root, os.path.dirname(rel), path)):
            bad.append(f"{rel}: {target}")
if bad:
    print("broken relative links:")
    for b in bad:
        print("  " + b)
    sys.exit(1)
print(f"links ok: {len(files)} markdown files")
