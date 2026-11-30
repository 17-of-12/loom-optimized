#!/usr/bin/env bash
# The only correct order for a commit in this tree.
#
# The manifest must be regenerated AFTER staging, because it is built from `git ls-files`
# (the index) and from `git ls-files` only. Stage-then-manifest is correct; manifest-then-
# stage leaves every newly added file out of the manifest while every existing entry still
# verifies, so `sha256sum -c` passes and CI is happy. That happened three times - twice by
# hand and once to the gate that was written to catch it.
set -euo pipefail
cd "$(dirname "$0")/.."

[ -f .git/MERGE_HEAD ] && { echo "commit.sh: merge in progress; resolve and commit manually" >&2; exit 2; }

git add -A
bash tools/make-manifest.sh
git add SHA256SUMS
python3 .github/check_manifest.py
python3 .github/check_links.py

if [ -z "${1:-}" ]; then
  echo "commit.sh: staged and verified; pass a message file to commit" >&2
  echo "  git status --short | head" >&2
  exit 0
fi

MSG_FILE=$1
[ -f "$MSG_FILE" ] || { echo "commit.sh: no such message file: $MSG_FILE" >&2; exit 2; }
git -c user.name="${GIT_AUTHOR_NAME:-17 of 12 Research}" \
    -c user.email="${GIT_AUTHOR_EMAIL:-austinsr@17of12.com}" \
    commit -F "$MSG_FILE"
echo "commit.sh: committed $(git log --format=%h -1)"
