#!/usr/bin/env bash
# Regenerate SHA256SUMS from the files git tracks, and only those.
#
# The manifest used to be built by walking the working tree, which is not the
# same set as the tree that ships: untracked caches (__pycache__/, .pytest_cache/)
# got entries that exist on one machine and nowhere else, so `sha256sum -c`
# failed in CI with "FAILED open or read" and main could not be merged into.
# Deriving from `git ls-files` makes that class of drift impossible.
set -euo pipefail
cd "$(dirname "$0")/.."
git ls-files -z \
  | grep -zv -e '^SHA256SUMS$' -e '__pycache__/' -e '^\.pytest_cache/' \
  | sort -z \
  | xargs -0 sha256sum > SHA256SUMS
n=$(wc -l < SHA256SUMS)
echo "make-manifest: $n entries, all tracked"
if sha256sum -c --quiet SHA256SUMS 2>/dev/null; then
  echo "make-manifest: verification clean"
else
  echo "make-manifest: VERIFICATION FAILED" >&2; exit 1
fi
